"""Gemini CLI: <gemini home>/tmp/<project>/chats/session-*.json(l).

Older versions write one JSON object per session; newer ones write JSONL with
a header line, message lines and "$set" updates. Subagent chats sit in
chats/<parent session>/<id>.jsonl with kind "subagent". Each "gemini" message
is one model turn with input (cached included), cached, output, thoughts and
tool-prompt tokens.
"""

from __future__ import annotations

import glob
import json
import os
from typing import Optional

from ..core import Accumulator, SessionBatch, Tokens, Turn, opaque, parse_ts
from ..textsignals import measure
from .base import Adapter, normalize_model, safe_mtime


REFERENCED_FILES_MARKER = "--- Content from referenced files ---"


class GeminiCliAdapter(Adapter):
    name = "gemini-cli"
    label = "Gemini CLI"
    provides = ["sessions", "prompts", "model turns", "tokens (cache reads, uncached input, output, thinking)", "subagents"]
    missing = ["cache writes (not reported)", "skill loads", "spawn calls"]

    def default_roots(self):
        return [os.path.join(self.ctx.home, ".gemini")]

    def collect(self, acc: Accumulator):
        report = self.new_report()
        files = []
        for root in self.roots():
            files += glob.glob(os.path.join(root, "tmp", "*", "chats", "*.json"))
            files += glob.glob(os.path.join(root, "tmp", "*", "chats", "*.jsonl"))
            files += glob.glob(os.path.join(root, "tmp", "*", "chats", "*", "*.jsonl"))
        if not files:
            report.notes.append("no Gemini CLI chats found")
            return report
        self._seen = set()
        groups = {}
        for path in files:  # copies of one chat (from --source) share a file name
            groups.setdefault((os.path.basename(os.path.dirname(path)), os.path.basename(path)), []).append(path)
        for ident in sorted(groups):
            batch = None
            for path in sorted(groups[ident], key=lambda p: (safe_mtime(p), p)):
                report.files += 1
                try:
                    batch = self._read(path, batch)
                except (OSError, UnicodeDecodeError, ValueError):
                    report.unreadable += 1
            if batch is None:
                continue
            before = len(acc.sessions)
            acc.add(batch)
            if len(acc.sessions) > before:
                report.sessions += 1
                s = acc.sessions[-1]
                report.saw(s.start)
                report.saw(s.end)
        report.status = "ok" if report.sessions else "not_found"
        report.tiers = {"native": report.sessions}
        return report

    def _project(self, path: str) -> Optional[str]:
        proj_dir = path.split(os.sep + "chats" + os.sep)[0]
        marker = os.path.join(proj_dir, ".project_root")
        try:
            with open(marker, "r", encoding="utf-8") as fh:
                return fh.read().strip() or None
        except OSError:
            return None

    def _read(self, path: str, batch: Optional[SessionBatch] = None) -> Optional[SessionBatch]:
        header, messages = {}, []
        if path.endswith(".json"):
            with open(path, "r", encoding="utf-8", errors="replace") as fh:
                data = json.load(fh)
            if isinstance(data, dict):
                header = data
                messages = data.get("messages") or []
            elif isinstance(data, list):
                messages = data
        else:
            with open(path, "r", encoding="utf-8", errors="replace") as fh:
                for i, line in enumerate(fh):
                    try:
                        obj = json.loads(line)
                    except ValueError:
                        continue
                    if not isinstance(obj, dict):
                        continue
                    if i == 0 and "type" not in obj:
                        header = obj
                    elif "type" in obj:
                        messages.append(obj)
        sid = header.get("sessionId") or os.path.splitext(os.path.basename(path))[0]
        nested = os.path.basename(os.path.dirname(path)) != "chats"
        if batch is not None:
            self._add_messages(batch, sid, messages)
            return batch
        batch = SessionBatch(self.name, opaque(self.name, sid))
        if header.get("kind") == "subagent" or nested:
            batch.kind = "subagent"
            if nested:
                batch.parent_key = opaque(self.name, os.path.basename(os.path.dirname(path)))
        cwd = self._project(path)
        batch.cwd = cwd
        proj_dir = os.path.basename(path.split(os.sep + "chats" + os.sep)[0])
        batch.project = self.ctx.labeler.label(cwd) if cwd else (
            proj_dir if not _looks_hashed(proj_dir) else "unlabeled folder")
        start = parse_ts(header.get("startTime"))
        if start:
            batch.extra_ts.append(start)
        self._add_messages(batch, sid, messages)
        return batch

    def _add_messages(self, batch: SessionBatch, sid: str, messages) -> None:
        for msg in messages:
            if not isinstance(msg, dict):
                continue
            mid = msg.get("id")
            if mid:
                key = hash((sid, mid))
                if key in self._seen:
                    continue
                self._seen.add(key)
            ts = parse_ts(msg.get("timestamp"))
            if ts is None:
                continue
            mtype = msg.get("type")
            if mtype == "user":
                text = _text(msg.get("content"))
                if text:
                    # @file references are pasted in by the CLI, not typed
                    text = text.split(REFERENCED_FILES_MARKER, 1)[0]
                if not text or not text.strip():
                    continue
                origin = self.ctx.origin.classify(text, batch.kind == "subagent")
                if origin:
                    batch.prompts.append(measure(ts, text, origin))
            elif mtype == "gemini":
                tok = msg.get("tokens")
                tokens = None
                if isinstance(tok, dict):
                    inp = _num(tok.get("input"))
                    cached = _num(tok.get("cached"))
                    tokens = Tokens(
                        cache_read=cached,
                        cache_write=0,
                        input=max(0, inp - cached) + _num(tok.get("tool")),
                        output=_num(tok.get("output")),
                        thinking=_num(tok.get("thoughts")),
                        reported=("cache_read", "input", "output", "thinking"),
                    )
                batch.turns.append(Turn(ts=ts, model=normalize_model(msg.get("model")), tokens=tokens))


def _looks_hashed(name: str) -> bool:
    return len(name) >= 32 and all(c in "0123456789abcdef" for c in name.lower())


def _text(content) -> Optional[str]:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = [p.get("text") for p in content if isinstance(p, dict) and isinstance(p.get("text"), str)]
        return "\n".join(parts) if parts else None
    return None


def _num(v) -> int:
    try:
        return int(v or 0)
    except (TypeError, ValueError):
        return 0
