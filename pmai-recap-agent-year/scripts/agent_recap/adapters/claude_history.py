"""Claude Code prompt history and stats cache: what pruned transcripts lose.

Claude Code deletes transcripts after weeks but keeps two small files in its
config folder (~/.claude, and $CLAUDE_CONFIG_DIR). This adapter reads both,
read-only, and adds only what the adapters before it did not count, so it is
listed after the claude-code and session-archive adapters:

- history tier: `history.jsonl`, one line per prompt typed at the prompt
  (display, pastedContents, timestamp in ms, project, sessionId). A session
  the claude-code adapter or the session archive already counted (same
  `opaque("claude-code", sessionId)` key) is skipped. The others add prompts
  as counts only: the time, never the text. The display is looked at in
  memory only, to skip slash commands ("/") and shell commands ("!"), to
  classify who wrote it (a relay header or a scheduler tag, as in
  transcripts) and to take the one-way opening signature that marks
  scheduled runs; then it is dropped. Pasted contents are never read.
- stats tier: `stats-cache.json`, `dailyModelTokens[].tokensByModel` per day
  and `modelUsage` (four token classes per model over the whole cache). For
  each cache day on which Claude Code has no token turns, one synthetic turn
  per model at local noon. Checked on a real cache: each model's
  tokensByModel sum equals its modelUsage inputTokens + outputTokens exactly,
  so cache reads and writes are missing from the daily figure; they are added
  in that model's modelUsage class proportions (an estimated class split).
"""

from __future__ import annotations

import datetime as dt
import json
import os
from collections import Counter, defaultdict
from typing import Dict, List, Optional, Tuple

from ..core import Accumulator, Prompt, SessionBatch, Tokens, Turn, opaque, parse_ts
from ..textsignals import signature
from .base import Adapter, normalize_model

HARNESS = "claude-code"
HISTORY_SRC = "claude history"
STATS_SRC = "claude stats cache"
NOT_PROMPTS = ("/", "!")  # slash commands and shell commands typed at the prompt
STATS_CLASSES = ("cache_read", "cache_write", "input", "output")
_USAGE_FIELDS = {"input": "inputTokens", "output": "outputTokens",
                 "cache_read": "cacheReadInputTokens", "cache_write": "cacheCreationInputTokens"}


class ClaudeHistoryAdapter(Adapter):
    name = "claude-history"
    label = "Claude Code prompt history"
    feeds = HARNESS  # its sessions count under Claude Code
    parallel = False
    provides = ["prompt counts and times for sessions with no transcript (history.jsonl)",
                "daily tokens by model for days with no transcript (stats-cache.json, estimated class split)"]
    missing = ["prompt text measures (never read)", "model turns and tokens of history sessions",
               "folders, skills and subagents on stats-cache days", "the class split on stats-cache days (estimated)"]

    def default_roots(self) -> List[str]:
        roots = [os.path.join(self.ctx.home, ".claude")]
        env = os.environ.get("CLAUDE_CONFIG_DIR")
        if env:
            roots.append(env)
        return roots

    def collect(self, acc: Accumulator):
        report = self.new_report()
        roots = [root for root, _rank, _label in self.ranked_roots()]
        history_sessions = self._history(acc, report, roots)
        stats_days = self._stats(acc, report, roots)
        report.tiers = {"history": history_sessions, "stats": stats_days}
        if not report.files:
            report.notes.append("no Claude Code prompt history or stats cache found")
            report.status = "not_found"
        else:
            report.status = "ok" if stats_days else "counts_only"
        return report

    def _add(self, acc: Accumulator, report, batch: SessionBatch) -> bool:
        before = len(acc.sessions)
        acc.add(batch)
        if len(acc.sessions) == before:
            return False
        report.sessions += 1
        s = acc.sessions[-1]
        report.saw(s.start)
        report.saw(s.end)
        return True

    # -- history.jsonl ---------------------------------------------------
    def _history(self, acc: Accumulator, report, roots: List[str]) -> int:
        stamps: Dict[str, dict] = defaultdict(dict)   # session id -> prompt time -> (origin, opening signature)
        folder: Dict[str, str] = {}
        skipped = Counter()
        found = False
        for root in roots:
            path = os.path.join(root, "history.jsonl")
            if not os.path.isfile(path):
                continue
            found = True
            report.files += 1
            try:
                with open(path, "r", encoding="utf-8", errors="replace") as fh:
                    for line in fh:
                        try:
                            obj = json.loads(line)
                        except ValueError:
                            continue
                        if not isinstance(obj, dict):
                            continue
                        display = obj.get("display")
                        text = display if isinstance(display, str) else ""
                        first = text[:1]
                        origin = self.ctx.origin.classify(text) if first not in NOT_PROMPTS else None
                        sig = signature(text)
                        ts = parse_ts(obj.get("timestamp"))
                        sid = obj.get("sessionId")
                        project = obj.get("project")
                        obj = display = text = None  # prompt text and pasted contents dropped
                        if ts is None:
                            continue
                        if not isinstance(sid, str) or not sid:
                            skipped["no session id"] += 1
                            continue
                        if first in NOT_PROMPTS:
                            skipped["commands"] += 1
                            continue
                        if origin is None:
                            skipped["empty or wrapper lines"] += 1
                            continue
                        stamps[sid].setdefault(ts, (origin, sig))   # a copy in a second config folder counts once
                        if isinstance(project, str) and project:
                            folder.setdefault(sid, project)
            except OSError:
                report.unreadable += 1
        if not found:
            return 0
        known_days = set(acc.harness_days.get(HARNESS, ()))
        added = prompts = 0
        days = set()
        for sid in sorted(stamps, key=lambda k: (min(stamps[k]), k)):
            key = opaque(HARNESS, sid)
            if acc.has_session(HARNESS, key):
                skipped["sessions with a transcript or archive copy"] += 1
                continue
            batch = SessionBatch(HARNESS, key, kind="main", tier="history")
            batch.src = HISTORY_SRC
            batch.cwd = folder.get(sid)
            batch.project = self.ctx.labeler.label(batch.cwd)
            batch.prompts = [Prompt(ts=ts, origin=stamps[sid][ts][0], measured=False, sig=stamps[sid][ts][1], src=HISTORY_SRC)
                             for ts in sorted(stamps[sid])]
            if self._add(acc, report, batch):
                added += 1
                kept = [p.ts for p in batch.prompts if acc.window.contains(p.ts)]
                prompts += len(kept)
                days.update(acc.window.local(ts).date() for ts in kept)
        new_days = days - known_days
        report.notes.append(
            f"history tier: {prompts:,} prompts (times only) in {added:,} sessions with no transcript, "
            f"on {len(days)} days ({len(new_days)} with no other Claude Code activity); tokens added: 0")
        report.notes.append(
            f"history tier skipped {skipped['sessions with a transcript or archive copy']:,} sessions already counted, "
            f"{skipped['commands']:,} slash or shell commands, {skipped['empty or wrapper lines']:,} empty or wrapper lines, "
            f"{skipped['no session id']:,} entries without a session id")
        return added

    # -- stats-cache.json ------------------------------------------------
    def _stats(self, acc: Accumulator, report, roots: List[str]) -> int:
        win = acc.window
        token_days = set(acc.harness_token_days.get(HARNESS, ()))
        found = False
        filled: List[dt.date] = []
        covered = 0
        tokens_added = 0
        splits = []
        for root in roots:
            path = os.path.join(root, "stats-cache.json")
            if not os.path.isfile(path):
                continue
            found = True
            report.files += 1
            try:
                with open(path, "r", encoding="utf-8", errors="replace") as fh:
                    data = json.load(fh)
            except (OSError, ValueError):
                report.unreadable += 1
                continue
            if not isinstance(data, dict):
                report.unreadable += 1
                continue
            daily = [r for r in data.get("dailyModelTokens") or [] if isinstance(r, dict)]
            usage = data.get("modelUsage") if isinstance(data.get("modelUsage"), dict) else {}
            mode, shares = class_split(daily, usage)
            splits.append(mode)
            for row in sorted(daily, key=lambda r: str(r.get("date"))):
                try:
                    day = dt.date.fromisoformat(str(row.get("date")))
                except ValueError:
                    continue
                noon = dt.datetime.combine(day, dt.time(12), tzinfo=win.tz).timestamp()
                if not win.contains(noon):
                    continue
                if day in token_days:
                    covered += 1
                    continue
                by_model = row.get("tokensByModel") if isinstance(row.get("tokensByModel"), dict) else {}
                batch = SessionBatch(HARNESS, opaque(HARNESS, "stats-cache", day.isoformat()), kind="main", tier="stats")
                batch.src = STATS_SRC
                for model in sorted(by_model):
                    tokens = estimate_tokens(_int(by_model[model]), shares.get(model) or shares.get(None))
                    if tokens is None or not tokens.total():
                        continue
                    batch.turns.append(Turn(ts=noon, model=normalize_model(model), tokens=tokens, src=STATS_SRC,
                                            key=f"s|{day.isoformat()}|{model}"))
                if batch.turns and self._add(acc, report, batch):
                    token_days.add(day)
                    filled.append(day)
                    tokens_added += sum(t.tokens.total() for t in batch.turns)
        if not found:
            return 0
        span = f" ({min(filled).isoformat()} to {max(filled).isoformat()})" if filled else ""
        report.notes.append(
            f"stats tier: filled {len(filled)} days{span} with {tokens_added:,} tokens, one estimated turn per model "
            f"and day; {covered} cache days skipped because transcripts already have their tokens")
        if "input+output" in splits:
            report.notes.append(
                "stats tier: estimated class split: the cache's daily tokens by model count uncached input + output only "
                "(their sums equal modelUsage inputTokens + outputTokens); cache reads and writes are added in each "
                "model's modelUsage class proportions over the cache's window")
        elif "all classes" in splits:
            report.notes.append("stats tier: estimated class split: the cache's daily tokens by model cover all four "
                                "classes and are split in each model's modelUsage class proportions")
        elif "unverified" in splits:
            report.notes.append("stats tier: estimated class split: the cache's daily tokens by model match neither "
                                "input + output nor all four classes of modelUsage; read as input + output and scaled")
        return len(filled)


def _int(v) -> int:
    try:
        return max(0, int(v or 0))
    except (TypeError, ValueError):
        return 0


def class_split(daily: List[dict], usage: dict) -> Tuple[str, Dict[Optional[str], Dict[str, float]]]:
    """What the daily figure counts, and per model (None: all models pooled)
    the tokens of each class per daily token.

    Mode "input+output" when every model's daily sum equals its modelUsage
    inputTokens + outputTokens, "all classes" when it equals all four classes,
    else "unverified" (read as input + output, the shape found on real caches).
    """
    sums = Counter()
    for row in daily:
        by_model = row.get("tokensByModel")
        if isinstance(by_model, dict):
            for model, n in by_model.items():
                sums[model] += _int(n)
    classes: Dict[Optional[str], Dict[str, int]] = {}
    pooled = Counter()
    for model, u in usage.items():
        if isinstance(u, dict):
            classes[model] = {c: _int(u.get(f)) for c, f in _USAGE_FIELDS.items()}
            pooled.update(classes[model])
    classes[None] = dict(pooled)
    checked = [m for m in sums if m in classes]
    io_match = bool(checked) and all(sums[m] == classes[m]["input"] + classes[m]["output"] for m in checked)
    all_match = bool(checked) and all(sums[m] == sum(classes[m].values()) for m in checked)
    mode = "input+output" if io_match else ("all classes" if all_match else "unverified")
    shares: Dict[Optional[str], Dict[str, float]] = {}
    for model, c in classes.items():
        base = sum(c.values()) if mode == "all classes" else c.get("input", 0) + c.get("output", 0)
        if base > 0:
            shares[model] = {cls: c.get(cls, 0) / base for cls in STATS_CLASSES}
    return mode, shares


def estimate_tokens(daily: int, share: Optional[Dict[str, float]]) -> Optional[Tokens]:
    """One day's tokens of one model, split into the four classes."""
    if daily <= 0 or not share:
        return None
    values = {cls: int(round(daily * share.get(cls, 0.0))) for cls in STATS_CLASSES}
    return Tokens(cache_read=values["cache_read"], cache_write=values["cache_write"], input=values["input"],
                  output=values["output"], thinking=0, reported=STATS_CLASSES)
