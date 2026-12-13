"""Claude Code: <config dir>/projects/<folder>/<session>.jsonl transcripts.

Reads main transcripts and subagent transcripts (<session>/subagents/*.jsonl,
workflow agents in <session>/subagents/workflows/<workflow>/*.jsonl, or older
sidechain files). One model turn = one unique assistant message id
with a usage block. Usage gives cache reads, cache writes, uncached input and
output; newer versions also report thinking tokens inside output.

Parallel: plan() makes one work unit per session (all its copies, in read
order) and parse_unit() parses one unit with no shared state. Items carry
stable keys (turns, and the skill loads and spawn calls a message carried:
"m|<message id>"; prompts: "p|<uuid>"), so parallel.merge_result drops a
fork's or resumed session's copies of messages an earlier unit already
counted, exactly as one sequential pass would.
"""

from __future__ import annotations

import glob
import json
import os
import re
from typing import Dict, List, Optional

from ..core import Accumulator, SessionBatch, SkillLoad, Tokens, TOKEN_CLASSES, Turn, opaque, parse_ts
from ..textsignals import measure, word_count
from .base import (SKILL_PATH_RE, Adapter, UnitResult, WorkUnit, log_stem, mentions_skill, normalize_model,
                   open_lines, safe_mtime)

_DIR_TIME_RE = re.compile(r"(\d{4}-\d{2}-\d{2})T(\d{2}-\d{2}-\d{2})")
_COMMAND_RE = re.compile(r"<command-name>/?([^<\s]+)</command-name>")
_ARGS_RE = re.compile(r"<command-args>(.*?)</command-args>", re.S)


class _UnitState:
    """Dedupe state of one work unit (all copies of one session)."""
    __slots__ = ("seen_msgs", "seen_users", "thinking_missing")

    def __init__(self):
        self.seen_msgs = set()
        self.seen_users = set()
        self.thinking_missing = 0


class ClaudeCodeAdapter(Adapter):
    name = "claude-code"
    label = "Claude Code"
    parallel = True
    provides = ["sessions", "prompts", "model turns", "tokens (all five classes)", "subagents", "skill loads", "spawn calls"]
    missing = ["thinking tokens before late-2026 versions (counted inside output)"]

    def default_roots(self) -> List[str]:
        roots = [os.path.join(self.ctx.home, ".claude")]
        env = os.environ.get("CLAUDE_CONFIG_DIR")
        if env:
            roots.append(env)
        return roots

    def collect(self, acc: Accumulator):
        from .. import parallel
        return parallel.run_adapter(self, acc)

    def plan(self) -> List[WorkUnit]:
        files = []  # (path, rank, label)
        for root, rank, label in self.ranked_roots():
            proj = os.path.join(root, "projects")
            for pat in ("*.jsonl", "*.jsonl.zst"):
                found = glob.glob(os.path.join(proj, "*", pat))
                found += glob.glob(os.path.join(proj, "*", "*", "subagents", pat))
                found += glob.glob(os.path.join(proj, "*", "*", "subagents", "workflows", "*", pat))
                # Agent SDK stream transcripts: one folder per session
                found += glob.glob(os.path.join(proj, "*", "*", "transcript" + pat))
                files += [(f, rank, label) for f in found]
        # Copies of one session (the live file plus backups from --source) are
        # read into one batch: the harness's own store first, then each extra
        # folder in order; message ids and prompt ids dedupe the overlap.
        groups = {}
        for path, rank, label in files:
            stem = log_stem(path)
            if os.sep + "subagents" + os.sep in path:
                ident = (_parent_session(path), stem)
            elif stem.startswith("transcript"):
                ident = ("sdk", os.path.basename(os.path.dirname(path)))
            else:
                ident = ("", stem)
            groups.setdefault(ident, []).append((rank, safe_mtime(path), path, label))
        # Sessions in order of their earliest copy (rank, then age); the path
        # breaks ties so the order never depends on the folder listing.
        ordered = sorted((sorted(items) for items in groups.values()), key=lambda items: items[0][:3])
        return [WorkUnit(self.name, [(path, label) for _rank, _mtime, path, label in items], order=items[0][:2])
                for items in ordered]

    def parse_unit(self, unit: WorkUnit) -> UnitResult:
        result = UnitResult()
        state = _UnitState()
        batch = None
        for path, label in unit.items:
            result.files += 1
            try:
                batch = self._read(path, batch, label, state)
            except (OSError, UnicodeDecodeError, ValueError):
                result.unreadable += 1
        if batch is not None:
            # An Agent SDK stream transcript is written by a program driving
            # the SDK, and it never records the prompt that started the run.
            # With no prompt read at all, a program started it, not a person
            # (as Codex `exec` runs are marked).
            if (batch.kind == "main" and not batch.prompts and batch.started_by is None
                    and all(log_stem(path).startswith("transcript") for path, _label in unit.items)):
                batch.started_by = "automation"
            result.batches.append(batch)
        result.counters = {"thinking_missing": state.thinking_missing}
        return result

    def finish(self, report, counters) -> None:
        if not report.files:
            report.notes.append("no Claude Code transcripts found")
        report.tiers = {"native": report.sessions}
        missing = counters.get("thinking_missing", 0)
        if missing:
            report.notes.append(f"{missing} turns come from versions that do not split thinking from output")

    def _read(self, path: str, batch: Optional[SessionBatch], label: str, state: _UnitState) -> Optional[SessionBatch]:
        """Read one copy of a session into `batch`. Messages and prompts
        already read from an earlier copy in this unit are skipped; keys let
        the merge drop copies read by an earlier unit."""
        ctx = self.ctx
        in_subdir = os.sep + "subagents" + os.sep in path
        stem = log_stem(path)
        # Agent SDK stream transcripts: no timestamps on assistant lines, the
        # session id under "session_id", the folder in a system "init" line.
        sdk = stem.startswith("transcript")
        if sdk:
            stem = os.path.basename(os.path.dirname(path))
        parent_sid = _parent_session(path) if in_subdir else None
        last_prompt_text: Optional[str] = None  # last prompt *you* wrote (skill trigger)
        msg_index: Dict[str, int] = {}
        last_ts: Optional[float] = None
        pending: List[Turn] = []   # SDK turns seen before any timestamp
        sdk_cwd: Optional[str] = None
        runs_undated: List[float] = []   # SDK run lengths seen before any timestamp
        for line in open_lines(path):
            if sdk and batch is not None:
                # An SDK stream times only its user lines: tool results are the
                # turn's clock, and each run's result line gives its length.
                if '"tool_result"' in line and ('"type":"user"' in line or '"type": "user"' in line):
                    try:
                        tts = parse_ts(json.loads(line).get("timestamp"))
                    except (ValueError, AttributeError):
                        tts = None
                    if tts is not None:
                        for t in pending:
                            t.ts = tts
                        pending = []
                        last_ts = tts
                        batch.texts.append((tts, 0, None))
                    continue
                if '"type":"result"' in line or '"type": "result"' in line:
                    try:
                        dur = float(json.loads(line).get("duration_ms") or 0) / 1000.0
                    except (ValueError, TypeError, AttributeError):
                        dur = 0.0
                    if dur > 0:
                        if last_ts is None:
                            runs_undated.append(dur)
                        else:
                            batch.starts.append(last_ts - dur)   # the run ends at its last timed line
                            batch.texts.append((last_ts, 0, None))
                    continue
            # Cheap filters before JSON parsing (logs are compact JSON;
            # the spaced form is accepted too).
            is_user = '"type":"user"' in line or '"type": "user"' in line
            is_asst = '"type":"assistant"' in line or '"type": "assistant"' in line
            if not (is_user or is_asst):
                if sdk and sdk_cwd is None and '"cwd"' in line:
                    try:
                        sdk_cwd = json.loads(line).get("cwd")
                    except (ValueError, AttributeError):
                        pass
                continue
            if is_user and not is_asst and ('"type":"tool_result"' in line or '"type": "tool_result"' in line):
                continue
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            etype = entry.get("type")
            if etype not in ("user", "assistant"):
                continue
            if batch is None:
                sid = entry.get("sessionId") or entry.get("session_id") or stem
                sidechain = bool(entry.get("isSidechain"))
                if in_subdir:
                    key = opaque(self.name, parent_sid, stem)
                    batch = SessionBatch(self.name, key, kind="subagent",
                                         parent_key=opaque(self.name, parent_sid))
                elif sidechain and stem != sid:
                    key = opaque(self.name, sid, stem)
                    batch = SessionBatch(self.name, key, kind="subagent",
                                         parent_key=opaque(self.name, sid))
                else:
                    batch = SessionBatch(self.name, opaque(self.name, sid if sdk else stem))
                cwd = entry.get("cwd") or sdk_cwd
                batch.cwd = cwd
                batch.project = ctx.labeler.label(cwd)
                batch.src = label
            ts = parse_ts(entry.get("timestamp"))
            if ts is None:
                if not (sdk and etype == "assistant"):
                    continue
                ts = last_ts  # SDK assistant lines carry no time: use the last one seen
            else:
                if pending:
                    for t in pending:
                        t.ts = ts
                    pending = []
                last_ts = ts
            msg = entry.get("message") or {}
            if etype == "user":
                batch.starts.append(ts)   # any input but a tool result starts a model turn
                if entry.get("isMeta") or entry.get("isCompactSummary") or entry.get("isVisibleInTranscriptOnly"):
                    continue
                uid = entry.get("uuid")
                if uid:
                    if uid in state.seen_users:
                        continue
                    state.seen_users.add(uid)
                pkey = "p|" + uid if uid else None
                text = _user_text(msg.get("content"))
                if text is None:
                    continue
                cmd = _COMMAND_RE.search(text[:400])
                if cmd:
                    # Slash commands: a skill command is a skill load and its
                    # arguments are a prompt; built-ins (/model, /clear) are neither.
                    name = cmd.group(1)
                    batch.extra_ts.append(ts)
                    if name not in ctx.known_skills:
                        continue
                    batch.skills.append(SkillLoad(ts=ts, name=name, trigger="user", key=pkey))
                    args = _ARGS_RE.search(text)
                    text = (args.group(1) if args else "").strip()
                    if not text:
                        continue
                    origin = "agent" if batch.kind == "subagent" else "human"
                else:
                    origin = ctx.origin.classify(text, batch.kind == "subagent")
                    if origin is None:
                        continue
                prompt = measure(ts, text, origin)
                prompt.src = label
                prompt.key = pkey
                # the log's own turn origin: a scheduled prompt, a peer's message, a system prompt
                torigin = entry.get("turnOrigin")
                if torigin in ("scheduled", "peer", "task_notification"):
                    prompt.source = "notice" if torigin == "task_notification" else torigin
                elif entry.get("promptSource") == "system":
                    prompt.source = "system"
                batch.prompts.append(prompt)
                if origin == "human":
                    last_prompt_text = text
                continue
            # assistant
            mid = msg.get("id") or entry.get("requestId")
            mkey = "m|" + mid if mid else None
            content = msg.get("content") or []
            if mid:
                if mid not in state.seen_msgs:
                    state.seen_msgs.add(mid)
                    model = normalize_model(msg.get("model"))
                    usage = msg.get("usage")
                    if model is not None:
                        tokens = _tokens(usage) if isinstance(usage, dict) else None
                        if tokens is not None and "thinking" not in tokens.reported:
                            state.thinking_missing += 1
                        msg_index[mid] = len(batch.turns)
                        turn = Turn(ts=ts, model=model, tokens=tokens, src=label, key=mkey)
                        batch.turns.append(turn)
                        if ts is None:
                            pending.append(turn)
                elif mid not in msg_index:
                    # seen in an earlier copy of this session in this unit
                    continue
            if not isinstance(content, list) or ts is None:
                continue
            # every output line times the turn's end; visible text is the reply you read
            batch.texts.append((ts, sum(word_count(b["text"]) for b in content if isinstance(b, dict)
                                        and b.get("type") == "text" and isinstance(b.get("text"), str)), mkey))
            for block in content:
                if not isinstance(block, dict) or block.get("type") != "tool_use":
                    continue
                name = block.get("name")
                inp = block.get("input") or {}
                if name == "Skill":
                    skill = inp.get("skill") or inp.get("command") or inp.get("name")
                    if isinstance(skill, str) and skill:
                        skill = skill.lstrip("/").split()[0]
                        trigger = "user" if mentions_skill(last_prompt_text, skill) else "agent"
                        batch.skills.append(SkillLoad(ts=ts, name=skill, trigger=trigger, key=mkey))
                elif name in ("Read", "View") and isinstance(inp.get("file_path"), str):
                    m = SKILL_PATH_RE.search(inp["file_path"])
                    if m:
                        skill = m.group(1)
                        trigger = "user" if mentions_skill(last_prompt_text, skill) else "agent"
                        batch.skills.append(SkillLoad(ts=ts, name=skill, trigger=trigger, key=mkey))
                elif name == "Bash" and isinstance(inp.get("command"), str):
                    spawn = ctx.spawn_from_command(ts, inp["command"])
                    if spawn:
                        spawn.key = mkey
                        batch.spawns.append(spawn)
        if pending and batch is not None:
            # No timestamp anywhere in the file: date the turns from the
            # folder name (YYYY-MM-DDTHH-MM-SS) when it carries one, else drop.
            m = _DIR_TIME_RE.search(stem)
            when = parse_ts(m.group(1) + "T" + m.group(2).replace("-", ":") + "Z") if m else None
            for t in pending:
                t.ts = when
            if when is None:
                batch.turns = [t for t in batch.turns if t.ts is not None]
        if runs_undated and batch is not None:
            m = _DIR_TIME_RE.search(stem)
            when = parse_ts(m.group(1) + "T" + m.group(2).replace("-", ":") + "Z") if m else None
            if when is not None:
                for dur in runs_undated:
                    batch.starts.append(when)
                    batch.texts.append((when + dur, 0, None))
        return batch


def _parent_session(path: str) -> str:
    """The session folder a subagent transcript sits under: the folder just
    above `subagents` (workflow agents sit two folders deeper)."""
    parts = path.split(os.sep)
    i = len(parts) - 1 - parts[::-1].index("subagents")
    return parts[i - 1]


def _user_text(content) -> Optional[str]:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "tool_result":
                return None
            if block.get("type") == "text" and isinstance(block.get("text"), str):
                parts.append(block["text"])
        return "\n".join(parts) if parts else None
    return None


def _tokens(usage: dict) -> Optional[Tokens]:
    try:
        cache_read = int(usage.get("cache_read_input_tokens") or 0)
        cache_write = int(usage.get("cache_creation_input_tokens") or 0)
        uncached = int(usage.get("input_tokens") or 0)
        output = int(usage.get("output_tokens") or 0)
    except (TypeError, ValueError):
        return None
    details = usage.get("output_tokens_details")
    reported = list(TOKEN_CLASSES)
    thinking = 0
    if isinstance(details, dict) and details.get("thinking_tokens") is not None:
        thinking = int(details.get("thinking_tokens") or 0)
        output = max(0, output - thinking)
    else:
        reported.remove("thinking")
    return Tokens(cache_read, cache_write, uncached, output, thinking, tuple(reported))
