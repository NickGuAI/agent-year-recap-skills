"""Grok Build: counts only.

Reads <grok home>/sessions/<encoded folder>/prompt_history.jsonl for each
prompt's time and session. It never measures or keeps prompt text and reads
no transcript: the recap gets prompt counts, session counts, active days and
hours. Users who exclude Grok from capture can still see its share of time.
"""

from __future__ import annotations

import glob
import json
import os
import urllib.parse
from collections import defaultdict

from ..core import Accumulator, Prompt, SessionBatch, opaque, parse_ts
from .base import Adapter


class GrokAdapter(Adapter):
    name = "grok"
    label = "Grok Build"
    provides = ["sessions", "prompts (counts only)"]
    missing = ["model turns", "tokens", "prompt text measures (never read)", "skill loads", "subagents"]

    def default_roots(self):
        return [os.path.join(self.ctx.home, ".grok")]

    def collect(self, acc: Accumulator):
        report = self.new_report()
        files = []
        for root in self.roots():
            files += glob.glob(os.path.join(root, "sessions", "*", "prompt_history.jsonl"))
        if not files:
            report.notes.append("no Grok Build prompt history found")
            return report
        sessions = defaultdict(list)
        folders = {}
        for path in files:
            report.files += 1
            folder = urllib.parse.unquote(os.path.basename(os.path.dirname(path)))
            try:
                with open(path, "r", encoding="utf-8", errors="replace") as fh:
                    for line in fh:
                        try:
                            obj = json.loads(line)
                        except ValueError:
                            continue
                        ts = parse_ts(obj.get("timestamp"))
                        sid = obj.get("session_id") or path
                        obj = None  # the prompt text is dropped unread
                        if ts is None:
                            continue
                        sessions[sid].append(ts)
                        folders.setdefault(sid, folder)
            except OSError:
                report.unreadable += 1
        for sid, stamps in sessions.items():
            batch = SessionBatch(self.name, opaque(self.name, sid), tier="counts")
            batch.cwd = folders.get(sid)
            batch.project = self.ctx.labeler.label(batch.cwd)
            batch.prompts = [Prompt(ts=ts, origin="human", measured=False) for ts in stamps]
            before = len(acc.sessions)
            acc.add(batch)
            if len(acc.sessions) > before:
                report.sessions += 1
                s = acc.sessions[-1]
                report.saw(s.start)
                report.saw(s.end)
        report.status = "counts_only" if report.sessions else "not_found"
        report.tiers = {"counts": report.sessions}
        return report
