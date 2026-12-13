"""Codex: <codex home>/sessions/**/rollout-*.jsonl and archived_sessions/.

One model turn = one token_count event whose cumulative total moved. Codex
reports input (cached reads included), cached input, output (reasoning
included) and reasoning; cache writes appear only in newer versions. Subagent
threads carry their parent thread and depth in session_meta.source.

User input comes in three forms, and one input usually appears in two:

- `event_msg` / `user_message` (`message`: str), written until August 2026;
- `response_item` / `message` with role `user` (`content`: `input_text`
  parts), in every version. It also carries injected context (environment,
  AGENTS.md, skill text, plugin lists, image markers) and is the only form a
  subagent's opening brief takes;
- `event_msg` / `item_completed` with an item of type `UserMessage`
  (`content`: `text` and `local_image` parts), from September 2026.

The forms of one input are written milliseconds apart, the response item
first (checked on real rollouts: the same second in all but about 1 in 1,000,
never more than a second apart). Within a file, a later form with the same
digest within one second of an input read in another form is that input
again.

Forks replay history. A thread spawned with its parent's context (Codex 0.14x,
`forked_from_id` in its session_meta) begins with a copy of the parent's
rollout: the parent's session_meta line, then its messages, tool calls and
token_count events, all re-stamped with the fork's time (thousands of events
inside a second or two). The copies keep their cumulative totals, call sizes
and call ids, so keys are built from those, never from times:

- a turn: the cumulative usage vector plus the last call's vector, and for a
  thread's first call also its scope: in a fork, the id on the latest
  session_meta line (the parent's, inside the copy); elsewhere the file's own
  thread id (subagents that only repeat their parent's meta line stay apart);
- a prompt or brief: that scope, the cumulative total before it, and a
  digest of the whitespace-normalized text;
- a skill load or spawn: the tool call's id.

The parent's rollout sorts first (file names carry the start time), so it
claims these keys and every fork drops its copies; when the parent's file is
gone, the first fork counts the copied history once.

Work is split per rollout (all copies of one file name) for parallel.py:
`plan()` lists the units, `parse_unit()` reads one with no shared state, and
every turn, prompt, skill load and spawn carries a stable key so the parent
drops what an earlier unit (a copy or a fork) already counted.
"""

from __future__ import annotations

import glob
import hashlib
import json
import math
import os
import re
from typing import Dict, List, Optional, Set, Tuple

from ..core import Accumulator, SessionBatch, SkillLoad, Tokens, Turn, opaque, parse_ts
from ..projects import repo_name_from_url
from ..textsignals import is_wrapper, measure, word_count
from .base import (SKILL_PATH_RE, Adapter, UnitResult, WorkUnit, log_stem, mentions_skill, normalize_model,
                   open_lines, safe_mtime)


# A skill load is a command that reads a SKILL.md (cat, sed -n, head, ...),
# not one that merely lists or greps the skills folder.
_READ_CMD_RE = re.compile(
    r"^\s*(?:(?:bash|zsh|sh)\s+-l?c\s+['\"]?)?(?:cd\s+\S+\s*&&\s*)?"
    r"(?:cat|sed|head|tail|less|more|bat|nl|awk|Get-Content|type)\b"
)

# Content parts Codex injects into user messages; none is something a person
# or agent typed. Checked per part, so a prompt sent with an image keeps its
# text and drops the image markers. textsignals.is_wrapper() covers the rest
# (turn_aborted, subagent_notification, user_shell_command, ...).
_INJECTED_RE = re.compile(
    r"^\s*(?:<(?:environment_context|user_instructions|codex_internal_context|recommended_plugins|skill|"
    r"user_action|permissions[ _]instructions|system[\w-]*|developer_instructions|collaboration_mode|"
    r"apps_instructions|personality_spec|model_switch)(?=[\s>/])"
    r"|</?image(?=[\s>/])"
    r"|# AGENTS\.md instructions for)",
    re.IGNORECASE,
)
_ROLE_USER_RE = re.compile(r'"role"\s*:\s*"user"')


class _UnitSeen:
    """Dedupe state for one unit (the copies of one rollout), never shared."""

    __slots__ = ("turns", "calls", "input_lines", "inputs")

    def __init__(self):
        self.turns: Set[str] = set()
        self.calls: Set[str] = set()
        self.input_lines: Set[Tuple[str, str, str]] = set()   # (form, timestamp, digest)
        self.inputs: Dict[str, Set[str]] = {}                 # prompt key -> forms read

    def claim_input(self, form: str, ts_text: str, ts: float, text: str, scope: str) -> Optional[str]:
        """Key of a new user input, or None for a copy of a line already read
        or for another form of an input already read. `scope` is the
        session_meta block id and cumulative total where the input sits."""
        digest = text_digest(text)
        line = (form, ts_text, digest)
        if line in self.input_lines:
            return None          # the same line in another copy of the rollout
        self.input_lines.add(line)
        sec = int(math.floor(ts))
        for s in (sec, sec - 1, sec + 1):
            forms = self.inputs.get(f"u|{s}|{digest}")
            if forms is not None and form not in forms:
                forms.add(form)  # the same input, written in another form
                return None
        key = f"u|{sec}|{digest}"
        if key in self.inputs:
            return None          # same text, same second, same form: counted once
        self.inputs[key] = {form}
        return _short_key("u", f"{scope}|{digest}")


_USAGE_FIELDS = ("input_tokens", "cached_input_tokens", "output_tokens", "reasoning_output_tokens", "total_tokens")


def _short_key(kind: str, body: str) -> str:
    """A compact stable key: kind plus a 96-bit digest of its parts."""
    return kind + "|" + hashlib.blake2b(body.encode("utf-8", "replace"), digest_size=12).hexdigest()


def text_digest(text: str) -> str:
    """One-way digest of the whitespace-normalized text (never written out)."""
    norm = " ".join(text.split())
    return hashlib.blake2b(norm.encode("utf-8", "replace"), digest_size=10).hexdigest()


def user_text(content, kinds=("input_text", "text")) -> str:
    """The typed text of a message's content parts: text parts only, each
    injected block (environment, AGENTS.md, skill text, image markers) dropped."""
    if isinstance(content, str):
        content = [{"type": kinds[0], "text": content}]
    if not isinstance(content, list):
        return ""
    out = []
    for part in content:
        if not isinstance(part, dict) or part.get("type") not in kinds:
            continue
        text = part.get("text")
        if isinstance(text, str) and text.strip() and not _INJECTED_RE.match(text) and not is_wrapper(text):
            out.append(text)
    return "\n".join(out)


class CodexAdapter(Adapter):
    name = "codex"
    label = "Codex"
    parallel = True
    provides = ["sessions", "prompts", "model turns", "tokens (cache reads, uncached input, output, reasoning)",
                "subagents", "skill loads (SKILL.md reads)", "spawn calls"]
    missing = ["cache writes before versions that report them (counted as 0)"]

    def default_roots(self):
        roots = [os.path.join(self.ctx.home, ".codex")]
        env = os.environ.get("CODEX_HOME")
        if env:
            roots.append(env)
        return roots

    def plan(self) -> List[WorkUnit]:
        """One unit per rollout file name: copies of one rollout (live file
        plus a backup from --source) are read into one batch, the harness's
        own store first, then each --source folder in order."""
        files = []  # (path, rank, label)
        for root, rank, label in self.ranked_roots():
            for pat in ("rollout-*.jsonl", "rollout-*.jsonl.zst"):
                found = glob.glob(os.path.join(root, "sessions", "**", pat), recursive=True)
                found += glob.glob(os.path.join(root, "archived_sessions", pat))
                files += [(f, rank, label) for f in found]
        groups: Dict[str, list] = {}
        for path, rank, label in files:
            groups.setdefault(log_stem(path), []).append((rank, safe_mtime(path), path, label))
        return [WorkUnit(adapter=self.name, items=[(path, label) for _rank, _mtime, path, label in sorted(groups[name])],
                         order=(name,))
                for name in sorted(groups)]

    def parse_unit(self, unit: WorkUnit) -> UnitResult:
        result = UnitResult()
        seen = _UnitSeen()
        batch = None
        for path, label in unit.items:
            result.files += 1
            try:
                batch = self._read(path, batch, label, seen)
            except (OSError, UnicodeDecodeError, ValueError):
                result.unreadable += 1
        if batch is not None:
            result.batches.append(batch)
        return result

    def finish(self, report, counters) -> None:
        if not report.files:
            report.notes.append("no Codex rollouts found")
        report.status = "ok" if report.sessions else "not_found"
        report.tiers = {"native": report.sessions}

    def collect(self, acc: Accumulator):
        from .. import parallel  # imported here: parallel is loaded by the caller
        return parallel.run_adapter(self, acc)

    def _read(self, path: str, batch: Optional[SessionBatch], label: str, seen: _UnitSeen) -> Optional[SessionBatch]:
        ctx = self.ctx
        sid = None
        own = None        # this file's thread id (its first session_meta)
        forked = False    # its first session_meta names forked_from_id: it opens with a copy
        block = None      # id on the latest session_meta line (the parent's inside a fork's copy)
        model = None
        prev_total = None
        prev_total_obj: dict = {}
        last_prompt_text: Optional[str] = None  # last prompt *you* wrote (skill trigger)
        for line in open_lines(path):
            head = line[:200]
            if '"session_meta"' in head:
                kind = "meta"
            elif '"turn_context"' in head:
                kind = "ctx"
            elif '"token_count"' in head:
                kind = "tokens"
            elif '"user_message"' in head:
                kind = "user"
            elif '"response_item"' in head and _ROLE_USER_RE.search(head):
                kind = "user_item"
            elif '"item_completed"' in head and '"UserMessage"' in line[:400]:
                kind = "user_done"
            elif '"response_item"' in head and '"agent_message"' in head:
                kind = "agent_msg"  # a parent agent's brief to a spawned (subagent) thread
            elif '"response_item"' in head and '"assistant"' in head:
                kind = "reply"      # the model's visible text (its words time and size the reply)
            elif '"task_started"' in head:
                kind = "start"      # a turn starts (also without a user message)
            elif ('"function_call"' in head or '"custom_tool_call"' in head or '"local_shell_call"' in head):
                kind = "tool"
            else:
                continue
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            payload = entry.get("payload") or {}
            if not isinstance(payload, dict):
                continue
            ts = parse_ts(entry.get("timestamp"))
            if kind == "meta":
                if own is None:
                    own = payload.get("id")
                    forked = bool(payload.get("forked_from_id"))
                block = payload.get("id") or block
                if batch is not None:
                    sid = sid or payload.get("id")
                    continue  # a resumed file or a second copy repeats the meta line
                sid = payload.get("id") or os.path.basename(path)
                batch = SessionBatch(self.name, opaque(self.name, sid))
                batch.src = label
                source = payload.get("source")
                if isinstance(source, dict):
                    sub = source.get("subagent")
                    batch.kind = "subagent"
                    if isinstance(sub, dict):
                        spawn = sub.get("thread_spawn") or {}
                        parent = spawn.get("parent_thread_id")
                        if parent:
                            batch.parent_key = opaque(self.name, parent)
                        if isinstance(spawn.get("depth"), int):
                            batch.provider_depth = spawn["depth"]
                elif source == "exec":
                    batch.started_by = "automation"
                batch.cwd = payload.get("cwd")
                git = payload.get("git") or {}
                url = git.get("repository_url") if isinstance(git, dict) else None
                batch.project = ctx.labeler.label(batch.cwd, url) if batch.cwd else (repo_name_from_url(url) or None)
                model = normalize_model(payload.get("model")) or model
                if ts:
                    batch.extra_ts.append(ts)
                continue
            if batch is None:
                sid = os.path.basename(path)
                batch = SessionBatch(self.name, opaque(self.name, sid))
                batch.src = label
            if kind == "ctx":
                model = normalize_model(payload.get("model")) or model
                continue
            if ts is None:
                continue
            ptype = payload.get("type")
            if kind == "start":
                if ptype == "task_started":
                    batch.starts.append(ts)
                continue
            if kind == "reply":
                if entry.get("type") == "response_item" and ptype == "message" and payload.get("role") == "assistant":
                    text = user_text(payload.get("content"), ("output_text", "text"))
                    if text and text.strip():
                        key = _short_key("x", f"{block if forked else own}|{prev_total or 0}|{text_digest(text)}")
                        if key not in seen.calls:
                            seen.calls.add(key)
                            batch.texts.append((ts, word_count(text), key))
                continue
            if kind == "tokens" and ptype == "token_count":
                info = payload.get("info")
                if not isinstance(info, dict):
                    continue
                total = info.get("total_token_usage") or {}
                last = info.get("last_token_usage") or {}
                total_sum = _num(total.get("total_tokens"))
                if prev_total is not None and total_sum == prev_total:
                    continue  # repeated emission, no new model call
                first_call = prev_total is None
                if prev_total is not None and total_sum > prev_total and total:
                    usage = _delta(total, prev_total_obj)
                else:
                    usage = last or total
                prev_total = total_sum
                prev_total_obj = total
                # Copies of one rollout (live file plus backup) and a fork's
                # replay of its parent share totals and call sizes, not times.
                cum = ",".join(str(_num(total.get(f))) for f in _USAGE_FIELDS)
                call = ",".join(str(_num(last.get(f))) for f in _USAGE_FIELDS)
                body = f"{cum}|{call}"
                if first_call or cum == call:
                    body += f"|{block if forked else own}"   # a first call: unrelated threads may open alike
                key = _short_key("t", body)
                if key in seen.turns:
                    continue
                seen.turns.add(key)
                batch.turns.append(Turn(ts=ts, model=model, src=label, key=key,
                                        tokens=_tokens(usage, "cache_write_input_tokens" in last or "cache_write_input_tokens" in total)))
                continue
            if kind in ("user", "user_item", "user_done"):
                if kind == "user" and ptype == "user_message":
                    raw = payload.get("message")
                    text = raw if isinstance(raw, str) and not _INJECTED_RE.match(raw) else ""
                elif kind == "user_item" and entry.get("type") == "response_item" and ptype == "message" \
                        and payload.get("role") == "user":
                    text = user_text(payload.get("content"), ("input_text", "text"))
                elif kind == "user_done" and ptype == "item_completed" and isinstance(payload.get("item"), dict) \
                        and payload["item"].get("type") == "UserMessage":
                    text = user_text(payload["item"].get("content"), ("text", "input_text"))
                else:
                    continue
                if not text or not text.strip():
                    continue
                key = seen.claim_input(kind, str(entry.get("timestamp")), ts, text, f"{block if forked else own}|{prev_total or 0}")
                if key is None:
                    continue
                origin = ctx.origin.classify(text, batch.kind == "subagent")
                if origin is None:
                    continue
                prompt = measure(ts, text, origin)
                prompt.src = label
                prompt.key = key
                batch.prompts.append(prompt)
                if origin == "human":
                    last_prompt_text = text
                continue
            if kind == "agent_msg":
                # Spawned threads get their brief as an agent_message, not as a
                # user message: in a subagent session it is the agent's prompt.
                if batch.kind != "subagent" or ptype != "agent_message":
                    continue
                content = payload.get("content")
                text = content if isinstance(content, str) else user_text(content, ("input_text", "text", "output_text"))
                if not text or not text.strip():
                    continue
                key = seen.claim_input(kind, str(entry.get("timestamp")), ts, text, f"{block if forked else own}|{prev_total or 0}")
                if key is None:
                    continue
                prompt = measure(ts, text, "agent")
                prompt.src = label
                prompt.key = key
                batch.prompts.append(prompt)
                continue
            if kind == "tool" and ptype in ("function_call", "custom_tool_call", "local_shell_call"):
                command = _command_text(payload)
                if not command:
                    continue
                call_id = payload.get("call_id")
                key = f"c|{call_id}" if call_id else _short_key("c", f"{entry.get('timestamp')}|{block}|{command}")
                if key in seen.calls:
                    continue
                seen.calls.add(key)
                if _READ_CMD_RE.match(command):
                    for skill in {m.group(1) for m in SKILL_PATH_RE.finditer(command)}:
                        trigger = "user" if mentions_skill(last_prompt_text, skill) else "agent"
                        batch.skills.append(SkillLoad(ts=ts, name=skill, trigger=trigger, key=key))
                spawn = ctx.spawn_from_command(ts, command)
                if spawn:
                    spawn.key = key
                    batch.spawns.append(spawn)
        return batch


def _num(value) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _delta(total: dict, prev: dict) -> dict:
    return {k: max(0, _num(total.get(k)) - _num((prev or {}).get(k))) for k in total}


def _tokens(usage: dict, has_cache_write: bool) -> Tokens:
    inp = _num(usage.get("input_tokens"))
    cached = _num(usage.get("cached_input_tokens"))
    write = _num(usage.get("cache_write_input_tokens"))
    out = _num(usage.get("output_tokens"))
    reasoning = _num(usage.get("reasoning_output_tokens"))
    reported = ("cache_read", "cache_write", "input", "output", "thinking") if has_cache_write else (
        "cache_read", "input", "output", "thinking")
    return Tokens(
        cache_read=cached,
        cache_write=write,
        input=max(0, inp - cached - write),
        output=max(0, out - reasoning),
        thinking=reasoning,
        reported=reported,
    )


def _command_text(payload: dict) -> str:
    for key in ("arguments", "input"):
        raw = payload.get(key)
        if isinstance(raw, str):
            if raw.startswith("{"):
                try:
                    obj = json.loads(raw)
                except ValueError:
                    return raw
                cmd = obj.get("cmd") or obj.get("command")
                if isinstance(cmd, list):
                    return " ".join(str(c) for c in cmd)
                if isinstance(cmd, str):
                    return cmd
                return raw
            return raw
    action = payload.get("action") or {}
    cmd = action.get("command") if isinstance(action, dict) else None
    if isinstance(cmd, list):
        return " ".join(str(c) for c in cmd)
    return ""
