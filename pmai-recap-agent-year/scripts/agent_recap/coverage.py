"""Coverage: what the numbers rest on, harness by harness and month by month.

Builds the numbers file's `coverage` block and the page's coverage line: each
harness's dates, what each store added, and every month whose activity comes
mostly from a store with less detail than the harness's own logs (the session
archive, counts-only logs, a prompt history, a stats cache).

A harness's month is tiered by the share of its model turns per tier
(`acc.month_tier_turns`); a month with sessions but no model turns (a prompt
history holds prompts only) is tiered by its sessions instead. The month is
"native" when native records are at least half; otherwise it takes the
largest other tier.
"""

from __future__ import annotations

import datetime as dt
from collections import Counter, defaultdict
from typing import Dict, Iterable, List, Optional, Tuple

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
NATIVE_MIN_SHARE = 0.5
TIER_ORDER = ("native", "archive", "counts", "history", "stats")
TIER_LABELS = {
    "native": "native",
    "archive": "mostly archive",
    "counts": "counts only",
    "history": "history only (prompt counts)",
    "stats": "stats only (tokens)",
}
# (word after the share, what the reader loses) for the "What is missing" list
TIER_GAPS = {
    "archive": ("archive", "no token counts"),
    "counts": ("counts only", "no token counts"),
    "history": ("history only", "prompt counts from its prompt history; no transcripts"),
    "stats": ("stats only", "daily token totals from its stats cache; no transcripts"),
}
SOURCES_HOW = ("what each store added after deduplication: the harness's own store is read first, then each "
               "--source folder in order, then the session archive; a session or message already counted is "
               "not counted again")


def _date(ts, tz) -> Optional[str]:
    return dt.datetime.fromtimestamp(ts, tz).date().isoformat() if ts else None


def _month_num(value) -> Optional[int]:
    """A month key as 1..12: an int, "YYYY-MM", "MM", "Aug" or a date."""
    if isinstance(value, (dt.date, dt.datetime)):
        return value.month
    if isinstance(value, int):
        return value if 1 <= value <= 12 else None
    text = str(value)
    if text[:3].title() in MONTHS and not text[:1].isdigit():
        return MONTHS.index(text[:3].title()) + 1
    part = text[5:7] if len(text) >= 7 and text[4] == "-" else text
    return int(part) if part.isdigit() and 1 <= int(part) <= 12 else None


def _rank(tier: str) -> int:
    return TIER_ORDER.index(tier) if tier in TIER_ORDER else len(TIER_ORDER)


def classify(counts) -> Tuple[Optional[str], Optional[float]]:
    """(tier, share of that tier) for one month's records by tier."""
    total = sum(v for v in counts.values() if v and v > 0)
    if not total:
        return None, None
    native = counts.get("native", 0) or 0
    if native / total >= NATIVE_MIN_SHARE:
        return "native", native / total
    others = [(t, v) for t, v in counts.items() if t != "native" and v and v > 0]
    tier, v = max(others, key=lambda tv: (tv[1], -_rank(tv[0])))
    return tier, v / total


def tier_label(tier: Optional[str]) -> Optional[str]:
    if tier is None:
        return None
    return TIER_LABELS.get(tier, f"{tier} only")


def _turn_months(acc) -> Dict[Tuple[str, int], Counter]:
    out: Dict[Tuple[str, int], Counter] = defaultdict(Counter)
    for key, counts in (getattr(acc, "month_tier_turns", None) or {}).items():
        try:
            harness, month = key
        except (TypeError, ValueError):
            continue
        mo = _month_num(month)
        if mo:
            out[(harness, mo)].update({t: v for t, v in dict(counts).items() if v})
    return out


def _session_months(acc, window) -> Dict[Tuple[str, int], Counter]:
    out: Dict[Tuple[str, int], Counter] = defaultdict(Counter)
    for s in acc.sessions:
        out[(s.harness, window.local(s.start).month)][s.tier] += 1
    return out


def _cell(month: int, turns: Counter, sessions: Counter) -> dict:
    if sum(turns.values()):
        tier, share = classify(turns)
        basis = "turns"
    elif sum(sessions.values()):
        tier, share = classify(sessions)
        basis = "sessions"
    else:
        tier, share, basis = None, None, None
    return {"month": month, "tier": tier, "label": tier_label(tier),
            "share": round(share, 4) if share is not None else None, "basis": basis,
            "turns": sum(turns.values()), "sessions": sum(sessions.values()),
            "turns_by_tier": dict(turns), "sessions_by_tier": dict(sessions)}


def _harness_cells(turns, sessions) -> Dict[str, List[dict]]:
    names = {h for h, _ in turns} | {h for h, _ in sessions}
    return {h: [_cell(m, turns.get((h, m), Counter()), sessions.get((h, m), Counter())) for m in range(1, 13)]
            for h in names}


def harness_months(acc, window) -> Dict[str, List[dict]]:
    """Harness name -> twelve month cells (tier, label, share, basis, counts)."""
    return _harness_cells(_turn_months(acc), _session_months(acc, window))


def month_flags(acc, window, labels: Optional[Dict[str, str]] = None) -> Dict[int, dict]:
    """Month (1..12) -> {"tier", "archive_share", ...} over all harnesses,
    weighted by model turns (by sessions when the month has no turns).
    `not_native` names each harness whose own month is not native."""
    labels = labels or {}
    turns, sessions = _turn_months(acc), _session_months(acc, window)
    per_harness = _harness_cells(turns, sessions)
    out = {}
    for m in range(1, 13):
        t_all, s_all = Counter(), Counter()
        for (h, mo), c in turns.items():
            if mo == m:
                t_all.update(c)
        for (h, mo), c in sessions.items():
            if mo == m:
                s_all.update(c)
        cell = _cell(m, t_all, s_all)
        basis_counts = t_all if cell["basis"] == "turns" else s_all
        total = sum(basis_counts.values())
        not_native = []
        for h in sorted(per_harness, key=lambda n: labels.get(n, n)):
            hc = per_harness[h][m - 1]
            if hc["tier"] and hc["tier"] != "native":
                not_native.append(f"{labels.get(h, h)}: {hc['label']}")
        out[m] = {
            "tier": cell["tier"],
            "label": cell["label"],
            "share": cell["share"],
            "archive_share": round(basis_counts.get("archive", 0) / total, 4) if total else None,
            "native_share": round(basis_counts.get("native", 0) / total, 4) if total else None,
            "basis": cell["basis"],
            "not_native": not_native,
        }
    return out


def _pct(share: float) -> int:
    p = int(round(share * 100))
    if p == 100 and share < 1:
        return 99
    if p == 0 and share > 0:
        return 1
    return p


def _groups(cells: Iterable[dict]) -> List[List[dict]]:
    """Runs of consecutive non-native months with the same tier and basis."""
    runs: List[List[dict]] = []
    for c in cells:
        if not c["tier"] or c["tier"] == "native":
            continue
        last = runs[-1][-1] if runs else None
        if last and last["month"] == c["month"] - 1 and (last["tier"], last["basis"]) == (c["tier"], c["basis"]):
            runs[-1].append(c)
        else:
            runs.append([c])
    return runs


def gap_line(label: str, run: List[dict]) -> str:
    """e.g. "Codex: Aug 97% archive (no token counts)"; a run of months shows
    its first and last month and the range of shares."""
    first, last = run[0]["month"], run[-1]["month"]
    span = MONTHS[first - 1] if first == last else f"{MONTHS[first - 1]}–{MONTHS[last - 1]}"
    lo, hi = min(_pct(c["share"]) for c in run), max(_pct(c["share"]) for c in run)
    share = f"{lo}%" if lo == hi else f"{lo}–{hi}%"
    tier = run[0]["tier"]
    word, lost = TIER_GAPS.get(tier, (f"{tier} only", "less detail than its own logs"))
    basis = "share of sessions; " if run[0]["basis"] == "sessions" else ""
    return f"{label}: {span} {share} {word} ({basis}{lost})"


def build_coverage(acc, reports: List[dict], window, machine_label: str, backup_hint: str = "") -> dict:
    labels = {r["name"]: r["label"] for r in reports}
    per_harness = harness_months(acc, window)
    matrix = []
    for name in sorted(per_harness, key=lambda n: (-sum(c["sessions"] for c in per_harness[n]), n)):
        matrix.append({"name": name, "label": labels.get(name, name), "months": per_harness[name]})

    gaps: List[str] = []
    last_month = window.last_day.month
    harness_counts = getattr(acc, "harness", None) or {}
    listed = [row["name"] for row in matrix] + sorted(h for h in harness_counts if h not in per_harness)
    for name in listed:
        label = labels.get(name, name)
        no_prompt = int((harness_counts.get(name) or {}).get("sessions_no_prompt", 0) or 0)
        if no_prompt > 0:
            gaps.append(f"{label}: {no_prompt:,} " + ("session has" if no_prompt == 1 else "sessions have")
                        + " model turns but no prompt read")
        cells = [c for c in per_harness.get(name, []) if c["month"] <= last_month]
        for run in _groups(cells):
            gaps.append(gap_line(label, run))
        active = [c["month"] for c in cells if c["tier"]]
        if active:
            empty = [MONTHS[c["month"] - 1] for c in cells if active[0] <= c["month"] <= active[-1] and not c["tier"]]
            if empty:
                gaps.append(f"{label}: no sessions found for {', '.join(empty)}")
    for r in reports:
        if r["status"] == "error":
            gaps.append(f"{r['label']}: adapter error ({'; '.join(r['notes'])[:160]})")
        if r["unreadable"]:
            gaps.append(f"{r['label']}: {r['unreadable']} files could not be read")
    not_found = [r["label"] for r in reports if r["status"] == "not_found" and not r.get("feeds")]

    # Each harness's span covers every counted session of it (native, archive,
    # prompt history or stats), using the same activity (prompts and model
    # turns) as the first active date.
    spans: Dict[str, Tuple[float, float]] = {}
    for s in acc.sessions:
        lo, hi = spans.get(s.harness, (s.start, s.end))
        spans[s.harness] = (min(lo, s.start), max(hi, s.end))
    harness_bits = []
    for r in reports:
        if r["name"] in spans:
            first, last = (_date(t, window.tz) for t in spans[r["name"]])
            r["first"], r["last"] = first, last
            harness_bits.append(f"{r['label']} ({first} to {last})")
    tokens_line = f"Tokens measured on {acc.token_turns:,} of {acc.turns:,} model turns"
    line = (f"Machine: {machine_label}. Harnesses: {', '.join(harness_bits) or 'none'} "
            "(dates are each harness's first and last prompt or model turn). "
            f"Dates: {window.first_day.isoformat()} to {window.last_day.isoformat()} ({window.tz_name}). "
            f"{tokens_line}.")
    if not_found:
        line += f" Not found here: {', '.join(not_found)}."
    if gaps:
        line += " Missing: " + "; ".join(gaps[:6]) + ("; more in the numbers file." if len(gaps) > 6 else ".")

    sources = []
    for (harness, src), c in sorted(acc.by_source.items(), key=lambda kv: (kv[0][0], -kv[1]["tokens"], -kv[1]["turns"])):
        sources.append({"harness": labels.get(harness, harness), "source": src, "sessions": c["sessions"],
                        "turns": c["turns"], "tokens": c["tokens"], "turns_with_tokens": c["token_turns"],
                        "prompts": c["prompts"]})
    return {
        "line": line,
        "sources": sources,
        "sources_how": SOURCES_HOW,
        "harnesses": reports,
        "months": matrix,
        "gaps": gaps,
        "tokens_measured_turns": acc.token_turns,
        "turns": acc.turns,
        "scheduled_openings": acc.repeat_openings,
        "dropped_outside_window": acc.dropped_outside_window,
        "backup_hint": backup_hint,
    }
