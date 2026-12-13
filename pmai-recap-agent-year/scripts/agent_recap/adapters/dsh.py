"""DSH: ~/.dsh/sessions/<folder>/<session>/session.jsonl.zstd event logs.

The first event names the session, its folder, its parent session and its
delegation depth. user/message events are prompts; assistant/message events
are model turns with usage {inputTokens (uncached), cacheReadTokens,
outputTokens (reasoning included), reasoningTokens}. Files are decompressed
with the `zstd` command into memory; nothing is written.
"""

from __future__ import annotations

import glob
import json
import os
import shutil
import subprocess
from typing import Optional

from ..core import Accumulator, SessionBatch, Tokens, Turn, opaque
from ..textsignals import measure
from .base import Adapter, normalize_model


class DshAdapter(Adapter):
    name = "dsh"
    label = "DSH"
    provides = ["sessions", "prompts", "model turns", "tokens (cache reads, uncached input, output, reasoning)",
                "subagents (delegation depth)"]
    missing = ["cache writes (not reported)", "skill loads"]

    def default_roots(self):
        return [os.path.join(self.ctx.home, ".dsh")]

    def collect(self, acc: Accumulator):
        report = self.new_report()
        files = []
        for root in self.roots():
            files += glob.glob(os.path.join(root, "sessions", "**", "*.jsonl.zstd"), recursive=True)
            files += glob.glob(os.path.join(root, "sessions", "**", "*.jsonl"), recursive=True)
        if not files:
            report.notes.append("no DSH sessions found")
            return report
        if any(f.endswith(".zstd") for f in files) and not shutil.which("zstd"):
            report.status = "error"
            report.notes.append("DSH logs are zstd-compressed and the zstd command is not installed")
            return report
        for path in sorted(files):
            report.files += 1
            try:
                batch = self._read(path)
            except (OSError, subprocess.SubprocessError, UnicodeDecodeError, ValueError):
                report.unreadable += 1
                continue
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

    def _lines(self, path: str):
        if path.endswith(".zstd"):
            out = subprocess.run(["zstd", "-dc", "--", path], capture_output=True, check=True, timeout=120)
            return out.stdout.decode("utf-8", "replace").splitlines()
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            return fh.read().splitlines()

    def _read(self, path: str) -> Optional[SessionBatch]:
        batch: Optional[SessionBatch] = None
        model = None
        for line in self._lines(path):
            if '"type"' not in line[:40]:
                continue
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            etype = ev.get("type")
            if etype == "session" and batch is None:
                sid = ev.get("id") or path
                batch = SessionBatch(self.name, opaque(self.name, sid))
                parent = ev.get("parentSession")
                depth = ev.get("delegationDepth")
                if parent or (isinstance(depth, int) and depth > 0):
                    batch.kind = "subagent"
                    batch.parent_key = opaque(self.name, parent) if parent else None
                    batch.provider_depth = depth if isinstance(depth, int) else None
                batch.cwd = ev.get("cwd")
                batch.project = self.ctx.labeler.label(batch.cwd)
                created = ev.get("createdAt")
                if created:
                    batch.extra_ts.append(created / 1000.0)
                continue
            if batch is None:
                continue
            ts = ev.get("time") or ev.get("time0")
            if not ts:
                continue
            ts = ts / 1000.0
            data = ev.get("data") or {}
            if etype == "request/context":
                model = normalize_model(data.get("model")) or model
            elif etype == "user/message":
                text = _text(data.get("content"))
                if text:
                    origin = self.ctx.origin.classify(text, batch.kind == "subagent")
                    if origin:
                        batch.prompts.append(measure(ts, text, origin))
            elif etype == "assistant/message":
                usage = data.get("usage") or {}
                tokens = None
                if usage:
                    out = int(usage.get("outputTokens") or 0)
                    reasoning = int(usage.get("reasoningTokens") or 0)
                    tokens = Tokens(
                        cache_read=int(usage.get("cacheReadTokens") or 0),
                        cache_write=int(usage.get("cacheWriteTokens") or 0),
                        input=int(usage.get("inputTokens") or 0),
                        output=max(0, out - reasoning),
                        thinking=reasoning,
                        reported=("cache_read", "input", "output", "thinking"),
                    )
                batch.turns.append(Turn(ts=ts, model=model, tokens=tokens))
        return batch


def _text(content) -> Optional[str]:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = [c.get("text") for c in content if isinstance(c, dict) and isinstance(c.get("text"), str)]
        return "\n".join(parts) if parts else None
    return None
