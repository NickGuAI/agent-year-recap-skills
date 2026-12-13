"""Herd runtime event logs (the retired Herd, HappyHerd's predecessor).

Herd wrote one normalized event log per agent run
(`<run>/transcript*.jsonl`, lines with schemaVersion, time, source, ev).
For Codex runs (source.provider "codex") the log carries the app-server's
`thread/tokenUsage/updated` events: cumulative and last-call usage per thread.
This adapter turns those into model turns, counted the way HappyHerd counts
them (the change in the cumulative total, else the last call), and user
message starts into prompts (counts only: `herd/user` is a person, anything
else, such as an orchestrator, an agent). Claude runs in these logs are not
read: their Claude Code transcripts carry message ids and are read by the
claude-code adapter. Sessions use the Codex thread id, so the session
archive's copies of them are skipped. There is no default folder: pass
`--source herd-runtime=DIR`.
"""

from __future__ import annotations

import glob
import json
import os
from typing import Dict, Optional

from ..core import Accumulator, Prompt, SessionBatch, Tokens, Turn, opaque, parse_ts
from .base import Adapter, open_lines

TOKEN_EVENT = "thread/tokenUsage/updated"
PROJECT = "Herd runtime"


class HerdRuntimeAdapter(Adapter):
    name = "herd-runtime"
    label = "Herd runtime (Codex runs)"
    feeds = "codex"  # its sessions count under the Codex harness
    provides = ["sessions", "prompts (counts only)", "model turns", "tokens (cache reads, uncached input, output, reasoning)"]
    missing = ["models (not logged)", "folders", "prompt text measures", "Claude runs (read from their own transcripts)"]

    def default_roots(self):
        return []

    def collect(self, acc: Accumulator):
        report = self.new_report()
        files = []
        for root, _rank, label in self.ranked_roots():
            for pat in ("transcript*.jsonl", "transcript*.jsonl.zst"):
                files += [(f, label) for f in glob.glob(os.path.join(root, "**", pat), recursive=True)]
        if not files:
            report.notes.append("no Herd runtime logs given (--source herd-runtime=DIR)")
            return report
        seen_usage = set()
        for path, label in sorted(files):
            report.files += 1
            try:
                batches = self._read(path, label, seen_usage)
            except (OSError, UnicodeDecodeError, ValueError):
                report.unreadable += 1
                continue
            for batch in batches.values():
                if acc.has_session(batch.harness, batch.key):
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

    def _read(self, path: str, label: str, seen_usage: set) -> Dict[str, SessionBatch]:
        batches: Dict[str, SessionBatch] = {}
        prev: Dict[str, dict] = {}
        for i, line in enumerate(open_lines(path)):
            if '"schemaVersion"' not in line[:40]:
                if i == 0:
                    return {}  # not a normalized event log (an Agent SDK transcript, read elsewhere)
                continue
            if '"codex"' not in line:
                continue
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            src = entry.get("source") or {}
            if src.get("provider") != "codex":
                continue
            sid = src.get("sessionId")
            ts = parse_ts(entry.get("time"))
            if not sid or ts is None:
                continue
            batch = batches.get(sid)
            if batch is None:
                batch = SessionBatch("codex", opaque("codex", sid))
                batch.project = PROJECT
                batch.src = label
                batches[sid] = batch
            ev = entry.get("ev") or {}
            raw = src.get("rawEventType") or ""
            if raw == TOKEN_EVENT:
                usage = (ev.get("payload") or {}).get("tokenUsage") or {}
                turn = _turn(ts, sid, usage, prev, seen_usage, label)
                if turn is not None:
                    batch.turns.append(turn)
            elif ev.get("type") == "message.start" and ev.get("role") == "user":
                origin = "human" if raw == "herd/user" else "agent"
                batch.prompts.append(Prompt(ts=ts, origin=origin, measured=False, src=label))
        return batches


def _num(v) -> int:
    try:
        return int(v or 0)
    except (TypeError, ValueError):
        return 0


def _snap(d: dict) -> tuple:
    return tuple(_num(d.get(k)) for k in ("totalTokens", "inputTokens", "cachedInputTokens",
                                           "cacheWriteInputTokens", "outputTokens", "reasoningOutputTokens"))


def _turn(ts: float, sid: str, usage: dict, prev: Dict[str, dict], seen: set, label: str) -> Optional[Turn]:
    total, last = usage.get("total") or {}, usage.get("last") or {}
    if not total and not last:
        return None
    snap = _snap(total)
    key = (sid, snap)
    if key in seen:
        return None  # repeated notice of the same cumulative total
    seen.add(key)
    before = prev.get(sid)
    prev[sid] = total
    if before is not None and _num(total.get("totalTokens")) >= _num(before.get("totalTokens")):
        use = {k: max(0, _num(total.get(k)) - _num(before.get(k))) for k in total}
    else:
        use = last or total
    inp, cached = _num(use.get("inputTokens")), _num(use.get("cachedInputTokens"))
    write = _num(use.get("cacheWriteInputTokens"))
    out, reasoning = _num(use.get("outputTokens")), _num(use.get("reasoningOutputTokens"))
    tokens = Tokens(cache_read=cached, cache_write=write, input=max(0, inp - cached - write),
                    output=max(0, out - reasoning), thinking=reasoning)
    return Turn(ts=ts, model=None, tokens=tokens, src=label)
