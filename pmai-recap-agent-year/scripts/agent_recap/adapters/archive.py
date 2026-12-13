"""Session archive: Markdown exports of older sessions (ai_session_export format).

Some harnesses prune local transcripts (Claude Code keeps weeks, not a year).
A machine that keeps a Markdown session archive can fill those gaps. Each file
has YAML-like frontmatter (source, session_id, date, message_count,
turn_models) and "## User [HH:MM]" / "## Assistant [HH:MM]" sections written in
the exporting machine's local time. Tool output and subagent chatter are
already removed, so archive sessions give prompts, assistant replies (a lower
bound on model turns) and models, but no tokens.

A session already read from a native store is skipped (same opaque key).
"""

from __future__ import annotations

import datetime as dt
import glob
import json
import os
import re
from typing import Dict, Optional, Tuple

from ..core import Accumulator, SessionBatch, Turn, opaque
from ..textsignals import chain_key, measure
from .base import Adapter, normalize_model

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None

SOURCE_TO_HARNESS = {
    "claude_code": "claude-code",
    "codex": "codex",
    "gemini": "gemini-cli",
    "dsh": "dsh",
    "opencode": "opencode",
}
_HEADER_RE = re.compile(r"^## (User|Assistant) \[(\d{1,2}):(\d{2})\]\s*$")


class ArchiveAdapter(Adapter):
    name = "session-archive"
    label = "Session archive"
    feeds = "several"  # its sessions count under each source harness
    provides = ["sessions, prompts, assistant replies and models for sessions native stores no longer hold"]
    missing = ["tokens", "tool steps (filtered by the exporter)", "subagents", "skill loads"]

    def default_roots(self):
        env = os.environ.get("AGENT_RECAP_ARCHIVE")
        return [env] if env else []

    def collect(self, acc: Accumulator):
        report = self.new_report()
        roots = self.roots()
        if not roots:
            report.notes.append("no session archive given (--archive DIR)")
            return report
        tz_name = self.ctx.extra_roots.get("session-archive-tz", [None])[0]
        tz = ZoneInfo(tz_name) if tz_name else dt.datetime.now().astimezone().tzinfo
        best: Dict[Tuple[str, str], Tuple[int, str, str]] = {}
        for root in roots:
            for source, harness in SOURCE_TO_HARNESS.items():
                for path in glob.glob(os.path.join(root, source, "*.md")):
                    report.files += 1
                    meta = _frontmatter(path)
                    if not meta:
                        report.unreadable += 1
                        continue
                    sid = meta.get("session_id")
                    if not sid:
                        continue
                    count = _int(meta.get("message_count"))
                    key = (harness, sid)
                    if key not in best or count > best[key][0]:
                        best[key] = (count, path, str(meta.get("date", "")))
        per_harness: Dict[str, int] = {}
        self._seen_chain = set()
        self.copies_skipped = 0
        # A fixed, meaningful order (not the folder listing's, which differs
        # between file systems): earliest session date first, then the shorter
        # file, so an original claims its messages before a resumed copy that
        # repeats them.
        ordered = sorted(best.items(), key=lambda kv: (kv[1][2], kv[1][0], kv[1][1]))
        for (harness, sid), (_count, path, _date) in ordered:
            key = opaque(harness, sid)
            if acc.has_session(harness, key):
                continue
            try:
                batch = self._read(path, harness, key, tz)
            except (OSError, UnicodeDecodeError, ValueError):
                report.unreadable += 1
                continue
            if batch is None:
                continue
            before = len(acc.sessions)
            acc.add(batch)
            if len(acc.sessions) > before:
                report.sessions += 1
                per_harness[harness] = per_harness.get(harness, 0) + 1
                s = acc.sessions[-1]
                report.saw(s.start)
                report.saw(s.end)
        report.status = "ok" if report.sessions else "not_found"
        report.tiers = {"archive": report.sessions}
        report.notes.append("archive sessions by harness: " + json.dumps(per_harness, sort_keys=True))
        report.notes.append(f"{self.copies_skipped} copied messages skipped (resumed or forked sessions repeat earlier ones)")
        return report

    def _read(self, path: str, harness: str, key: str, tz) -> Optional[SessionBatch]:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            text = fh.read()
        meta = _parse_frontmatter(text)
        if not meta:
            return None
        try:
            day = dt.date.fromisoformat(str(meta.get("date", "")).strip('"'))
        except ValueError:
            return None
        models = meta.get("turn_models") or []
        default_model = (meta.get("models_used") or [None])[0]
        batch = SessionBatch(harness, key, tier="archive")
        batch.src = "session archive"
        cwd = meta.get("project_directory")
        batch.cwd = cwd if isinstance(cwd, str) and cwd else None
        batch.project = self.ctx.labeler.label(batch.cwd)
        body = text.split("\n---\n", 1)[1] if "\n---\n" in text else text
        messages = []  # (role, ts, text, model)
        last_minutes = None
        index = -1
        role, ts, model_now, buf = None, None, None, []
        for line in body.splitlines():
            m = _HEADER_RE.match(line)
            if not m:
                buf.append(line)
                continue
            if role is not None:
                messages.append((role, ts, "\n".join(buf).strip(), model_now))
            buf = []
            role = m.group(1)
            minutes = int(m.group(2)) * 60 + int(m.group(3))
            if last_minutes is not None and minutes < last_minutes:
                day = day + dt.timedelta(days=1)
            last_minutes = minutes
            ts = dt.datetime.combine(day, dt.time(minutes // 60, minutes % 60), tzinfo=tz).timestamp()
            index += 1
            model_now = (models[index] if index < len(models) else default_model) if role == "Assistant" else None
        if role is not None:
            messages.append((role, ts, "\n".join(buf).strip(), model_now))

        # Resumed and forked sessions are separate archive files that repeat the
        # earlier conversation in order. Each message's key covers it and every
        # message before it in the file; when a file's first two or more
        # messages carry keys seen in another file, those leading messages are a
        # copy and are skipped. A single matching first line (the same "yes" in
        # two sessions in one minute) is not enough.
        keys, previous = [], None
        for role, ts, content, _model in messages:
            previous = chain_key(previous, harness, role, ts, content)
            keys.append(previous)
        copied = 0
        while copied < len(keys) and keys[copied] in self._seen_chain:
            copied += 1
        if copied < 2:
            copied = 0
        self.copies_skipped += copied
        self._seen_chain.update(keys)
        for role, ts, content, model in messages[copied:]:
            if role == "User":
                origin = self.ctx.origin.classify(content)
                if origin:
                    batch.prompts.append(measure(ts, content, origin))
            else:
                batch.turns.append(Turn(ts=ts, model=normalize_model(model), tokens=None))
        return batch


def _frontmatter(path: str) -> Optional[dict]:
    """Read only the header: lines up to the closing '---' (long sessions
    have long turn_models lists, so a fixed-size read is not enough)."""
    lines = []
    size = 0
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            for i, line in enumerate(fh):
                lines.append(line)
                size += len(line)
                if i > 0 and line.strip() == "---":
                    break
                if size > 4 * 1024 * 1024:
                    return None
    except OSError:
        return None
    return _parse_frontmatter("".join(lines))


def _parse_frontmatter(text: str) -> Optional[dict]:
    if not text.startswith("---"):
        return None
    end = text.find("\n---", 3)
    if end < 0:
        return None
    meta = {}
    for line in text[3:end].splitlines():
        if ":" not in line:
            continue
        key, _, value = line.partition(":")
        value = value.strip()
        if value.startswith("[") or value.startswith("{"):
            try:
                meta[key.strip()] = json.loads(value)
                continue
            except ValueError:
                pass
        meta[key.strip()] = value.strip('"')
    return meta


def _int(value) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0
