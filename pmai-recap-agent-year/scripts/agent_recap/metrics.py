"""Panel numbers. Every number is a dict {value, how[, unit]} so the numbers
file says how each one was computed. Panels whose data does not exist carry
status "no_data" and a reason instead of numbers."""

from __future__ import annotations

import datetime as dt
import statistics
from collections import Counter, defaultdict
from typing import Dict, Iterable, List, Optional

from . import archetypes
from .charts import named_projects
from .core import (SLOT_SECONDS, TOKEN_CLASSES, TOKEN_LABELS, YOURS_BASIS, Accumulator, SessionSummary,
                   max_concurrency)
from .textsignals import PASTE_CHARS

WORDS_PER_PAGE = 500          # a single-spaced printed page
SHEET_MM = 0.1                # one sheet of office paper
EVEREST_M = 8849              # Mount Everest, metres
TYPING_WPM = 64               # a steady typist's speed
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def m(value, how: str, unit: Optional[str] = None, **extra) -> Dict[str, object]:
    out = {"value": value, "how": how}
    if unit:
        out["unit"] = unit
    out.update(extra)
    return out


def bounded(metric: Dict[str, object], bound: Optional[str]) -> Dict[str, object]:
    """Mark a number as a lower bound (at least) or an upper bound (at most)."""
    if bound:
        metric["bound"] = bound
    return metric


def no_data(reason: str, **extra) -> Dict[str, object]:
    out = {"status": "no_data", "reason": reason}
    out.update(extra)
    return out


def _pct(a: float, b: float) -> Optional[float]:
    return round(a / b, 4) if b else None


MIN_BREAK_HOURS = 2          # a night's longest gap must be at least this long
EVENING_HOUR, NOON = 18, 12  # a night's gap must begin between 18:00 and 12:00 next day


def _clock(minutes: float) -> str:
    """Minutes after midnight (may be < 0 or >= 1440) as HH:MM."""
    m = int(round(minutes)) % 1440
    return f"{m // 60:02d}:{m % 60:02d}"


def _day_hours(day: dt.date, tz) -> float:
    """Length of a local calendar day: 24, or 23/25 when the clocks change."""
    start = dt.datetime.combine(day, dt.time(0), tzinfo=tz).timestamp()
    end = dt.datetime.combine(day + dt.timedelta(days=1), dt.time(0), tzinfo=tz).timestamp()
    return round((end - start) / 3600, 2)


def _percentile(values, q):
    vals = sorted(values)
    if not vals:
        return None
    k = (len(vals) - 1) * q
    lo, hi = int(k), min(int(k) + 1, len(vals) - 1)
    return vals[lo] + (vals[hi] - vals[lo]) * (k - lo)


def work_rhythm(acc: Accumulator) -> Dict[str, object]:
    """Split days at each night's longest quiet gap (not at a fixed hour).

    For each morning date D, take the longest gap between two consecutive
    prompts of yours whose earlier prompt falls between 18:00 on D-1 and
    12:00 on D and whose later prompt comes before 18:00 on D. The day starts at the prompt after that gap; the evening
    before ended at the prompt before it. Nights whose longest gap is under
    MIN_BREAK_HOURS count as no-break nights and set neither end.
    """
    tz = acc.window.tz
    ts = sorted(acc.human_ts)
    best: Dict[dt.date, tuple] = {}
    for a, b in zip(ts, ts[1:]):
        la = dt.datetime.fromtimestamp(a, tz)
        if la.hour >= EVENING_HOUR:
            morning = la.date() + dt.timedelta(days=1)
        elif la.hour < NOON:
            morning = la.date()
        else:
            continue
        evening_next = dt.datetime.combine(morning, dt.time(EVENING_HOUR), tzinfo=tz).timestamp()
        if b >= evening_next:
            continue  # the gap must end before the next evening: it is a night, not a day off
        gap = b - a
        if morning not in best or gap > best[morning][0]:
            best[morning] = (gap, a, b)
    starts, finishes, no_break = [], [], 0
    for morning, (gap, a, b) in best.items():
        if gap < MIN_BREAK_HOURS * 3600:
            no_break += 1
            continue
        midnight = dt.datetime.combine(morning, dt.time(0), tzinfo=tz).timestamp()
        starts.append((b - midnight) / 60.0)      # minutes after midnight of the morning
        finishes.append((a - midnight) / 60.0)    # negative: the evening before
    return {"starts": starts, "finishes": finishes, "no_break": no_break, "nights": len(best)}


def _iso_week_label(key) -> str:
    year, week = key
    monday = dt.date.fromisocalendar(year, week, 1)
    return f"Week {week} (from {monday.isoformat()})"


def us_holidays(year: int) -> List[dt.date]:
    """US federal holidays (observed dates added when a fixed date falls on a weekend)."""
    def nth(month, weekday, n):
        d = dt.date(year, month, 1)
        d += dt.timedelta(days=(weekday - d.weekday()) % 7)
        return d + dt.timedelta(weeks=n - 1)

    def last(month, weekday):
        d = dt.date(year, month + 1, 1) - dt.timedelta(days=1) if month < 12 else dt.date(year, 12, 31)
        return d - dt.timedelta(days=(d.weekday() - weekday) % 7)

    fixed = [dt.date(year, 1, 1), dt.date(year, 6, 19), dt.date(year, 7, 4), dt.date(year, 11, 11), dt.date(year, 12, 25)]
    days = set(fixed)
    for d in fixed:
        if d.weekday() == 5:
            days.add(d - dt.timedelta(days=1))
        elif d.weekday() == 6:
            days.add(d + dt.timedelta(days=1))
    days.update([nth(1, 0, 3), nth(2, 0, 3), last(5, 0), nth(9, 0, 1), nth(10, 0, 2), nth(11, 3, 4)])
    return sorted(d for d in days if d.year == year)


def build(acc: Accumulator, reports: List[dict], plugins: List[dict], world: Dict[str, object],
          installed_skills: int, machine: str, holidays_name: str, notes: Optional[List[dict]] = None) -> Dict[str, object]:
    acc.finalize()  # also links sessions (core.link_sessions)
    win = acc.window
    sessions = acc.sessions
    main = [s for s in sessions if s.kind == "main"]
    subs = [s for s in sessions if s.kind == "subagent"]
    delegated = [s for s in sessions if s.depth >= 1]
    tokens_total = sum(acc.tokens.values())
    input_total = acc.tokens["cache_read"] + acc.tokens["cache_write"] + acc.tokens["input"]
    human = acc.prompts_yours   # your prompts: human prompts in depth-0 sessions
    prompt_days = [d for d, v in acc.daily.items() if v.get("prompts_yours")]
    active_days = sorted(set(acc.daily.keys()))
    harness_labels = {r["name"]: r["label"] for r in reports}
    # Known bounds. Tokens: some model turns come from logs without token
    # counts, so token sums are at least the value shown. Turns: archive-only
    # sessions count assistant replies, not every model call. Your prompts:
    # an agent's message without a relay header counts as yours (at most).
    # A ratio of a lower bound over an upper bound is a lower bound, and the
    # other way round an upper bound.
    # Sessions known only from a prompt history (no transcript) have prompts
    # but no model turns or token counts: tokens on their days, and in their
    # weeks, months and projects, are a lower bound too.
    history_days = set()
    history_projects = set()
    for s in sessions:
        if s.tier == "history":
            day, last = win.local(s.start).date(), win.local(s.end).date()
            while day <= last:
                history_days.add(day)
                day += dt.timedelta(days=1)
            history_projects.add(s.project)
    history_months = {d.month for d in history_days}
    history_weeks = {tuple(d.isocalendar()[:2]) for d in history_days}
    tok_lb = "lower" if acc.turns > acc.token_turns or history_days else None
    turns_lb = "lower" if any(s.tier == "archive" and s.turns for s in sessions) else None
    yours_ub = "upper"

    panels: Dict[str, object] = {}

    # 1. Headline ---------------------------------------------------------
    first_day = active_days[0].isoformat() if active_days else None
    top_model = max(acc.models.items(), key=lambda kv: kv[1]["turns"])[0] if acc.models else None
    top_model_tokens = max(acc.models.items(), key=lambda kv: kv[1]["tokens"])[0] if acc.models and tokens_total else None
    panels["headline"] = {
        "first_active_date": m(first_day, "earliest local date in the window with any prompt or model turn (the same activity the coverage line's harness dates use)"),
        "tokens_total": bounded(m(tokens_total, "sum of cache reads + cache writes + uncached input + visible output + thinking over every model turn whose log reports tokens; a lower bound when some turns have no token counts", "tokens"), tok_lb),
        "most_used_model": m(top_model, "model with the most model turns",
                             turns=acc.models[top_model]["turns"] if top_model else 0),
        "most_used_model_by_tokens": m(top_model_tokens, "model with the most tokens"),
        "daily_pace": bounded(m(round(human / len(prompt_days), 1) if prompt_days else None,
                        "your prompts / days with at least one of your prompts (an upper bound, as your prompts are)", "prompts per active day",
                        prompts=human, days=len(prompt_days)), yours_ub),
    }

    # 2. Totals -------------------------------------------------------------
    panels["totals"] = {
        "conversations": m(len(main), "sessions that are not provider subagents (each harness's own session or conversation)"),
        "subagents": m(len(subs), "provider subagent sessions (Claude Code subagent transcripts, Codex spawned threads, Gemini/OpenCode/DSH child sessions)"),
        "delegated_sessions": m(len(delegated), "sessions at delegation depth 1 or more (subagents plus sessions an agent or scheduler started)"),
        "model_turns": bounded(m(acc.turns, "model responses: one per assistant API call in native logs; one per assistant reply for archive-only sessions (a lower bound when such sessions exist)"), turns_lb),
        "cache_rate": m(_pct(acc.tokens["cache_read"], input_total), "cache reads / (cache reads + cache writes + uncached input)", "ratio"),
        "prompts_yours": bounded(m(human, "human prompts in sessions you talk to (delegation depth 0): not marked as another agent's or a scheduler's (relay header, subagent brief, scheduler tag, repeated opening, spawn-command match); an upper bound, since an agent's message without a relay header counts here"), yours_ub),
        "prompts_in_scheduler_sessions": m(acc.prompts_by_start["scheduler"], "person-looking prompts in sessions a scheduler started (the opening was a scheduler's, or the log says a scheduler started the session); counted apart, not as yours"),
        "prompts_in_agent_sessions": m(acc.prompts_by_start["agent"], "person-looking prompts in other sessions at depth 1 or more (provider subagents, sessions another session's agent-start command opened, sessions that open with an agent's message); counted apart, not as yours"),
        "prompts_agents": m(acc.prompts["agent"], "prompts another agent sent into a session (subagent briefs, relayed messages)"),
        "prompts_scheduled": m(acc.prompts["automation"], "session openings repeated word for word (digits ignored) in 4+ sessions: scheduled runs"),
        "spawned_openings": m(acc.spawn_started, "person-looking session openings re-labelled as an agent's because another session ran an agent-start command in that folder within 2 minutes before"),
    }

    # 3. Token mix ----------------------------------------------------------
    if tokens_total:
        classes = []
        for cls in TOKEN_CLASSES:
            classes.append({
                "key": cls, "label": TOKEN_LABELS[cls], "value": acc.tokens[cls],
                "share": _pct(acc.tokens[cls], tokens_total),
                "turns_reporting": acc.token_reported[cls],
                "how": f"sum of {TOKEN_LABELS[cls].lower()} over the {acc.token_reported[cls]:,} model turns whose log reports this class",
                **({"bound": tok_lb} if tok_lb else {}),
            })
        panels["token_mix"] = {
            "status": "ok",
            "classes": classes,
            "turns_with_tokens": m(acc.token_turns, "model turns whose log reports token usage"),
            "turns_without_tokens": m(acc.turns - acc.token_turns, "model turns from logs without token counts (archive-only sessions, Antigravity)"),
            "cache_rate": panels["totals"]["cache_rate"],
            "how": "each class summed over turns that report it; Claude Code splits thinking from output only in newer versions, Codex/OpenCode/DSH report reasoning, Gemini reports thoughts",
        }
    else:
        panels["token_mix"] = no_data("no log on this machine reports token usage")

    # 4. Daily clock --------------------------------------------------------
    hours = acc.hour_human if human else acc.hour_all
    if sum(hours):
        peak = max(range(24), key=lambda h: hours[h])
        panels["clock"] = {
            "status": "ok",
            "hours": hours,
            "peak_hour": m(peak, "hour of day (local) with the most of your prompts (human prompts in sessions you talk to)", share=_pct(hours[peak], sum(hours))),
            "basis": YOURS_BASIS if human else "all prompts",
            "tz": win.tz_name,
        }
    else:
        panels["clock"] = no_data("no prompts with times in the window")

    # 5. Months -------------------------------------------------------------
    months = []
    month_tiers = defaultdict(Counter)
    for (_h, month), tiers in acc.month_tier_turns.items():
        month_tiers[month].update(tiers)
    for i in range(1, 13):
        c = acc.month.get(i, Counter())
        months.append({"month": MONTHS[i - 1], "turns": c["turns"], "tokens": c["tokens"],
                       "prompts": c["prompts_yours"], "in_window": i <= win.last_day.month,
                       "tokens_bound": "lower" if c["turns"] > c["token_turns"] or i in history_months else None,
                       "turns_bound": turns_lb, "prompts_bound": yours_ub,
                       "tiers": {t: n for t, n in sorted(month_tiers.get(i, Counter()).items()) if n}})
    active_months = [x for x in months if x["turns"] or x["prompts"]]
    if active_months:
        peak = max(months, key=lambda x: x["turns"])
        peak_tok = max(months, key=lambda x: x["tokens"])
        panels["months"] = {
            "status": "ok",
            "series": months,
            "peak_month": m(peak["month"], "month with the most model turns", turns=peak["turns"]),
            "peak_token_month": m(peak_tok["month"] if peak_tok["tokens"] else None, "month with the most tokens", tokens=peak_tok["tokens"]),
            "how": "per local month: model turns, measured tokens and your prompts; `tiers` splits the month's model turns by the record tier of their session (native logs, session archive, counts-only stores)",
        }
    else:
        panels["months"] = no_data("no activity in the window")

    # 6. Models -------------------------------------------------------------
    if acc.models:
        rows = sorted(({"model": k, "turns": v["turns"], "tokens": v["tokens"], "token_turns": v["token_turns"],
                        "tokens_bound": "lower" if v["turns"] > v["token_turns"] else None}
                       for k, v in acc.models.items()),
                      key=lambda r: -r["turns"])
        quarters = []
        for q in range(1, 5):
            cand = [(model, c["turns"], c["tokens"]) for (qq, model), c in acc.model_quarter.items() if qq == q]
            if cand:
                best = max(cand, key=lambda t: t[1])
                quarters.append({"quarter": f"Q{q}", "model": best[0], "turns": best[1], "tokens": best[2],
                                 "models_used": len(cand)})
            else:
                quarters.append({"quarter": f"Q{q}", "model": None, "turns": 0, "tokens": 0, "models_used": 0})
        panels["models"] = {
            "status": "ok",
            "rows": rows[:12],
            "model_count": m(len(rows), "distinct model names after removing date and context-size suffixes"),
            "quarters": quarters,
            "how": "turns and tokens per model; a quarter's top model has the most turns in that quarter",
        }
    else:
        panels["models"] = no_data("no model turns in the window")

    # 7. Craft --------------------------------------------------------------
    loads = sum(c["loads"] for c in acc.skills.values())
    trig = Counter()
    for c in acc.skills.values():
        for k in ("user", "agent", "unknown"):
            trig[k] += c[k]
    longest_run = max(sessions, key=lambda s: s.max_run_yours, default=None)
    top_skills = sorted(((name, c["loads"]) for name, c in acc.skills.items()), key=lambda t: -t[1])[:6]
    panels["craft"] = {
        "status": "ok" if (installed_skills or loads or longest_run) else "no_data",
        "skills_installed": m(installed_skills, "skill folders with a SKILL.md in this machine's agent skill folders (union of names)"),
        "skills_loaded": m(len(acc.skills), "distinct skills loaded at least once in the window"),
        "skill_loads": m(loads, "Skill tool calls, /skill slash commands and SKILL.md reads; re-reads of one skill within 10 minutes count once"),
        "loads_by_you": bounded(m(trig["user"], "loads where you named the skill (slash command, $name or the skill's name in your last prompt) in a session you talk to; an upper bound, as your prompts are"), yours_ub),
        "loads_by_agent": m(trig["agent"], "loads the agent chose without you naming the skill, plus loads a prompt named in a session an agent or scheduler started"),
        "top_skills": [{"name": n, "loads": c} for n, c in top_skills],
        "longest_unattended": m(longest_run.max_run_yours if longest_run else 0,
                                "most model turns after one of your prompts and before the next prompt, in one session you talk to (steps the agent took on its own on your word); turns before a session's first prompt in the window, and runs after a scheduler's or another agent's prompt, never count", "steps",
                                harness=harness_labels.get(longest_run.harness) if longest_run and longest_run.max_run_yours else None,
                                after_any_prompt=max((x.max_unattended for x in sessions), default=0)),
    }

    # 8. Nesting ------------------------------------------------------------
    depth_rows = defaultdict(lambda: {"sessions": 0, "turns": 0})
    for s in sessions:
        d = min(s.depth, 4)
        depth_rows[d]["sessions"] += 1
        depth_rows[d]["turns"] += s.turns
    links = Counter(s.parent_link for s in sessions)
    max_depth = max((s.depth for s in sessions), default=0)
    levels = []
    names = {0: "You and the agent you talk to", 1: "Sessions an agent or scheduler started", 2: "Their workers",
             3: "Workers' subagents", 4: "Deeper"}
    for d in range(0, max(max_depth, 0) + 1 if max_depth < 4 else 5):
        row = depth_rows.get(d, {"sessions": 0, "turns": 0})
        levels.append({"depth": d, "label": names.get(d, f"Depth {d}"), "sessions": row["sessions"],
                       "turns": row["turns"], "turn_share": _pct(row["turns"], acc.turns)})
    panels["nesting"] = {
        "status": "ok" if sessions else "no_data",
        "levels": levels,
        "max_depth": m(max_depth, "deepest chain: provider subagent links plus spawn-call links (an agent's `session create`-style command shortly before a session that opens with an agent's message, in the same folder)"),
        "links": {"provider": links["provider"], "spawn_call": links["spawn-call"], "unlinked": links["unlinked"]},
        "delegated_turn_share": m(_pct(sum(s.turns for s in delegated), acc.turns), "model turns in sessions at depth >= 1 / all model turns", "ratio"),
        "how": "depth 0: sessions you talk to; +1 for each agent-to-agent hop. Sessions an agent started that match no spawn call sit at depth 1.",
    }

    # 9. Projects -----------------------------------------------------------
    projects = sorted(({"name": k, "turns": v["turns"], "tokens": v["tokens"], "prompts": v["prompts"],
                        "tokens_bound": "lower" if v["turns"] > v["token_turns"] or k in history_projects else None,
                        "sessions": v["sessions"], "days": len(acc.project_days.get(k, ()))}
                       for k, v in acc.projects.items()), key=lambda r: -r["turns"])
    week_tokens = max(acc.week.items(), key=lambda kv: kv[1]["tokens"], default=None)
    week_turns = max(acc.week.items(), key=lambda kv: kv[1]["turns"], default=None)
    longest = max(sessions, key=lambda s: s.turns, default=None)
    panels["projects"] = {
        "status": "ok" if projects else "no_data",
        "count": m(len(projects), "distinct project labels: the harness's project when the log names one, else the git repository of the session's folder, else the folder name"),
        "rows": projects[:15],
        "main_project": m(projects[0]["name"] if projects else None, "project with the most model turns"),
        "busiest_week_tokens": m(_iso_week_label(week_tokens[0]) if week_tokens and week_tokens[1]["tokens"] else None,
                                 "ISO week with the most measured tokens", tokens=week_tokens[1]["tokens"] if week_tokens else 0,
                                 tokens_bound=("lower" if week_tokens and (week_tokens[1]["turns"] > week_tokens[1]["token_turns"]
                                                                           or tuple(week_tokens[0]) in history_weeks) else None),
                                 turns=week_tokens[1]["turns"] if week_tokens else 0),
        "busiest_week_turns": m(_iso_week_label(week_turns[0]) if week_turns else None, "ISO week with the most model turns",
                                turns=week_turns[1]["turns"] if week_turns else 0,
                                tokens=week_turns[1]["tokens"] if week_turns else 0),
        "longest_session": m(longest.turns if longest else 0, "most model turns in one session", "turns",
                             project=longest.project if longest else None,
                             harness=harness_labels.get(longest.harness) if longest else None),
        "projects_note": "HappyHerd Project names are used only when a harness's log records them; otherwise the repository or folder.",
    }

    # 10. Beyond the terminal -------------------------------------------------
    panels["beyond"] = {"status": "ok" if any(p["status"] in ("ok", "partial") for p in plugins) else "no_data",
                        "plugins": plugins,
                        "reason": None if plugins else "no plugin enabled"}

    # 11. Harnesses ---------------------------------------------------------
    slot_total = sum(len(v) for v in acc.harness_slots.values())
    hrows = []
    for r in reports:
        name = r["name"]
        if r.get("feeds"):
            continue  # feeders (archive, Herd runtime) count under their harness
        h = acc.harness.get(name, Counter())
        slots = len(acc.harness_slots.get(name, ()))
        hrows.append({
            "name": name, "label": r["label"], "status": r["status"],
            "active_hours": round(slots * SLOT_SECONDS / 3600, 1),
            "time_share": _pct(slots, slot_total),
            "sessions": h["sessions_main"] + h["sessions_subagent"],
            "prompts": h["prompts_yours"], "turns": h["turns"], "tokens": h["tokens"],
            "sessions_no_prompt": h["sessions_no_prompt"],
            "days": len(acc.harness_days.get(name, ())),
            "tiers": dict(acc.harness_tiers.get(name, {})),
        })
    hrows.sort(key=lambda r: -(r["time_share"] or 0))
    panels["harnesses"] = {
        "status": "ok" if slot_total else "no_data",
        "rows": hrows,
        "how": "active time = 5-minute slots with any prompt or model turn in that harness; share = its slots / all slots (slots can overlap across harnesses); prompts = your prompts; sessions_no_prompt = sessions with model turns but no prompt in the window (many such sessions mean the harness's prompts may not be read)",
    }

    # 12. Records -----------------------------------------------------------
    daily = acc.daily

    def best_day(key):
        if not daily:
            return None, 0
        d, v = max(daily.items(), key=lambda kv: kv[1].get(key, 0))
        return d.isoformat(), v.get(key, 0)

    d_turns, v_turns = best_day("turns")
    d_tok, v_tok = best_day("tokens")
    d_prompts, v_prompts = best_day("prompts_yours")
    spans = {d: acc.day_last[d] - acc.day_first[d] for d in acc.day_first}
    long_day = max(spans.items(), key=lambda kv: kv[1], default=(None, 0))
    swarm, swarm_at = max_concurrency((s.start, s.end) for s in delegated)
    # Subagents in a day: provider subagents plus sessions another session's
    # agent-start command opened; scheduled and unlinked runs are left out.
    subs_per_day = defaultdict(Counter)
    for s in sessions:
        if s.parent_link in ("provider", "spawn-call"):
            subs_per_day[win.local(s.start).date()][s.parent_link] += 1
    most_subs = max(subs_per_day.items(), key=lambda kv: (sum(kv[1].values()), -kv[0].toordinal()),
                    default=(None, Counter()))
    chars = acc.prompt_chars
    p99 = _percentile(chars, 0.99)
    w99 = _percentile(acc.prompt_words, 0.99)
    widest = max(sessions, key=lambda s: s.end - s.start, default=None)
    panels["records"] = {
        "status": "ok" if daily else "no_data",
        "highest_usage_day": m(d_turns, "local day with the most model turns", turns=v_turns),
        "top_token_day": m(d_tok if v_tok else None, "local day with the most measured tokens", tokens=v_tok,
                           tokens_bound=("lower" if d_tok and (daily[dt.date.fromisoformat(d_tok)].get("turns", 0) > daily[dt.date.fromisoformat(d_tok)].get("token_turns", 0)
                                                               or dt.date.fromisoformat(d_tok) in history_days) else None)),
        "longest_working_day": m(long_day[0].isoformat() if long_day[0] else None,
                                 "local day with the longest span from first to last activity; day_hours is that calendar day's length (25 or 23 when the clocks change)",
                                 hours=round(long_day[1] / 3600, 1), day_hours=_day_hours(long_day[0], win.tz) if long_day[0] else None),
        "biggest_swarm": m(swarm, "most agent- or scheduler-started sessions (depth >= 1) open at the same moment",
                           on=win.local(swarm_at).date().isoformat() if swarm_at else None),
        "most_subagents_day": m(sum(most_subs[1].values()), "most subagents begun on one local day: provider subagents (the harness links them to their parent) plus sessions another session's agent-start command opened (spawn-call links); scheduled runs and unlinked agent-looking sessions are left out",
                                on=most_subs[0].isoformat() if most_subs[0] else None,
                                provider=most_subs[1]["provider"], spawn_linked=most_subs[1]["spawn-call"]),
        "widest_clock_span": m(round((widest.end - widest.start) / 3600, 1) if widest else 0,
                               "longest time from first to last message of one session", "hours",
                               harness=harness_labels.get(widest.harness) if widest else None),
        "most_prompts_day": bounded(m(v_prompts, "most of your prompts on one local day (an upper bound, as your prompts are)", on=d_prompts), yours_ub),
        "long_prompt_p99": m(int(round(p99)) if p99 is not None else None,
                             f"99th percentile of the character lengths of your measured prompts (linear interpolation): 1 in 100 of your prompts is longer. A percentile, not the longest, because the longest prompts sit at the {PASTE_CHARS:,}-character paste cutoff; prompts over it are pasted documents and left out", "characters",
                             words_p99=int(round(w99)) if w99 is not None else None,
                             longest_under_cutoff=max(chars) if chars else 0,
                             pasted_documents=acc.manners["pasted_prompts"]),
    }

    # 13. You vs the world ----------------------------------------------------
    month_turns = [x["turns"] for x in months if x["in_window"] and (x["turns"] or x["prompts"])]
    typical_month = statistics.median(month_turns) if month_turns else 0
    busiest_month = max(month_turns) if month_turns else 0
    weeks_in_window = win.days / 7.0
    week_tok_values = [c["tokens"] for c in acc.week.values()]
    avg_week_tokens = tokens_total / weeks_in_window if weeks_in_window else 0
    consistency = _pct(len(active_days), win.days)
    hands_on = _pct(human, acc.turns)
    # Trailing 30 days (for comparing with a dashboard's "last 30 days")
    last30_from = win.last_day - dt.timedelta(days=29)
    l30 = Counter()
    l30_h = Counter()
    for d, row in daily.items():
        if last30_from <= d <= win.last_day:
            l30["tokens"] += row.get("tokens", 0)
            l30["turns"] += row.get("turns", 0)
            l30["token_turns"] += row.get("token_turns", 0)
            for cls in TOKEN_CLASSES:
                l30[cls] += row.get("tok_" + cls, 0)
    for (h, d), tok in acc.harness_daily.items():
        if last30_from <= d <= win.last_day:
            l30_h[h] += tok
    last30 = bounded(m(int(l30["tokens"]), f"tokens from {last30_from.isoformat()} to {win.last_day.isoformat()} ({win.tz_name}), all five classes",
                       "tokens", turns=int(l30["turns"]), token_turns=int(l30["token_turns"]),
                       classes={cls: int(l30[cls]) for cls in TOKEN_CLASSES},
                       harnesses={harness_labels.get(h, h): int(v) for h, v in sorted(l30_h.items(), key=lambda kv: -kv[1])},
                       **{"from": last30_from.isoformat(), "to": win.last_day.isoformat()}),
                     "lower" if l30["turns"] > l30["token_turns"] else None)

    panels["world"] = {
        "status": "ok",
        "last_30_days": last30,
        "leaderboards": world,
        "your_tokens": bounded(m(tokens_total, "your measured tokens, all five classes (what tokscale also counts); with a lower-bound total, your true rank can only be higher"), tok_lb),
        "busiest_vs_typical_month": m(round(busiest_month / typical_month, 1) if typical_month else None,
                                      "turns in your busiest month / median turns over your active months", "x",
                                      busiest=busiest_month, typical=typical_month),
        "busiest_vs_average_week": m(round(max(week_tok_values) / avg_week_tokens, 1) if week_tok_values and avg_week_tokens else None,
                                     "tokens in your busiest ISO week / average tokens per week of the window", "x",
                                     busiest=max(week_tok_values) if week_tok_values else 0, average=round(avg_week_tokens)),
        "consistency": m(consistency, "days with any activity / days in the window", "ratio", active_days=len(active_days), days=win.days),
        "hands_on_intensity": bounded(m(hands_on, "your prompts / all model turns (an upper bound: your prompts are at most, turns at least)", "ratio"), yours_ub),
    }

    # 14. Manners and habits ----------------------------------------------------
    measured = acc.manners["measured_prompts"]
    rhythm = work_rhythm(acc)
    starts, finishes = rhythm["starts"], rhythm["finishes"]
    rhythm_how = (f"days split at each night's longest gap between your prompts (the gap begins between {EVENING_HOUR}:00 "
                  f"and {NOON}:00 next day, ends before {EVENING_HOUR}:00 and lasts {MIN_BREAK_HOURS}+ hours; {rhythm['no_break']} of {rhythm['nights']} "
                  "nights had no such break and are left out)")
    panels["manners"] = {
        "status": "ok" if human else "no_data",
        "basis": YOURS_BASIS,
        "thanks": bounded(m(acc.manners["thanks"], "matches of thank-you and praise words in your prompts (list in references/metrics.md)",
                    per_100=round(100 * acc.manners["thanks"] / measured, 1) if measured else None), yours_ub),
        "corrections": bounded(m(acc.manners["corrections"], "matches of course-correction phrases in your prompts",
                         per_100=round(100 * acc.manners["corrections"] / measured, 1) if measured else None), yours_ub),
        "apologies": bounded(m(acc.manners["apologies"], "matches of apology words in your prompts",
                       per_100=round(100 * acc.manners["apologies"] / measured, 1) if measured else None), yours_ub),
        "weekend": bounded(m(acc.manners["weekend_prompts"], "your prompts on Saturday or Sunday", days=len(acc.weekend_days),
                             share=_pct(acc.manners["weekend_prompts"], human)), yours_ub),
        "holidays": bounded(m(acc.manners["holiday_prompts"], f"your prompts on {holidays_name} public holidays", days=len(acc.holiday_days)), yours_ub),
        "lunch": bounded(m(acc.manners["lunch_prompts"], "your prompts between 12:00 and 12:59", days=len(acc.lunch_days)), yours_ub),
        "earliest": m(_clock(_percentile(starts, 0.10)) if starts else None,
                      "early start: 10th percentile of each day's first prompt after the night's break; " + rhythm_how,
                      typical=_clock(statistics.median(starts)) if starts else None, days=len(starts),
                      evening_before=bool(starts) and _percentile(starts, 0.10) < 0),
        "latest": m(_clock(_percentile(finishes, 0.90)) if finishes else None,
                    "late finish: 90th percentile of each evening's last prompt before the night's break; " + rhythm_how,
                    typical=_clock(statistics.median(finishes)) if finishes else None, days=len(finishes),
                    after_midnight=bool(finishes) and _percentile(finishes, 0.90) >= 0),
        "no_break_nights": m(rhythm["no_break"], f"nights whose longest gap between your prompts was under {MIN_BREAK_HOURS} hours",
                             nights=rhythm["nights"]),
        "measured_prompts": m(measured, f"your prompts whose text was measured (Grok and Antigravity give counts only; pasted documents over {PASTE_CHARS:,} characters are left out)",
                              pasted_documents=acc.manners["pasted_prompts"]),
        "late_share": m(_pct(sum(acc.hour_human[h] for h in (21, 22, 23, 0, 1, 2, 3)), human), "share of your prompts 21:00-03:59", "ratio"),
        "dawn_share": m(_pct(sum(acc.hour_human[h] for h in (5, 6, 7, 8)), human), "share of your prompts 05:00-08:59", "ratio"),
    }

    # 15. Fun facts ----------------------------------------------------------
    words = acc.prompt_len["words"]
    if words:
        pages = words / WORDS_PER_PAGE
        height_m = pages * SHEET_MM / 1000
        minutes = words / TYPING_WPM
        panels["fun"] = {
            "status": "ok",
            "words": bounded(m(words, "words in your measured prompts (Latin words plus one per CJK character; pasted documents left out)"), yours_ub),
            "pages": bounded(m(round(pages), f"words / {WORDS_PER_PAGE} words per printed page"), yours_ub),
            "stack_m": bounded(m(round(height_m, 2), f"pages x {SHEET_MM} mm per sheet", "m"), yours_ub),
            "everests": bounded(m(round(height_m / EVEREST_M, 6), f"stack height / {EVEREST_M} m (Mount Everest)"), yours_ub),
            "typing_hours": bounded(m(round(minutes / 60, 1), f"words / {TYPING_WPM} words per minute, typed nonstop", "hours"), yours_ub),
            "assumptions": {"words_per_page": WORDS_PER_PAGE, "sheet_mm": SHEET_MM, "everest_m": EVEREST_M, "typing_wpm": TYPING_WPM},
        }
    else:
        panels["fun"] = no_data("no prompt text was measured")

    # 16. Year in focus (shifts; the agent writes the notes) ---------------------
    shifts = quarter_shifts(acc, sessions, harness_labels)
    panels["focus"] = {
        "status": "ok" if notes else ("draft" if shifts else "no_data"),
        "notes": notes or [],
        "drafts": draft_notes(shifts),
        "shifts": shifts,
        "how": "notes are written from the quarter-by-quarter shifts below; each cites the numbers it rests on",
    }

    # 17. Archetype ----------------------------------------------------------
    gh = next((p for p in plugins if p["name"] == "github" and p["status"] in ("ok", "partial")), None)
    prs_merged = gh["metrics"].get("prs_merged", {}).get("value") if gh else None
    weekend_share = _pct(acc.manners["weekend_prompts"], human)
    over10 = sum(1 for r in hrows if (r["time_share"] or 0) >= 0.10)
    features = {
        "delegated_turn_share": panels["nesting"]["delegated_turn_share"]["value"],
        "prs_merged": prs_merged,
        "biggest_swarm": swarm,
        "late_share": panels["manners"]["late_share"]["value"],
        "dawn_share": panels["manners"]["dawn_share"]["value"],
        "longest_unattended": panels["craft"]["longest_unattended"]["value"],
        "busiest_vs_typical_month": panels["world"]["busiest_vs_typical_month"]["value"],
        "harnesses_over_10pct": over10,
        "skill_loads_per_active_day": round(loads / len(active_days), 2) if active_days else None,
        "distinct_skills_loaded": len(acc.skills),
        "consistency": consistency,
        "weekend_share": weekend_share,
        "hands_on_intensity": hands_on,
        "cache_rate": panels["totals"]["cache_rate"]["value"],
        "tokens_total": tokens_total,
        "thanks_per_100": panels["manners"]["thanks"]["per_100"],
    }
    panels["archetype"] = archetypes.choose(features)
    panels["archetype"]["features"] = features

    # 18-19. Poster and spotlight defaults ------------------------------------
    panels["poster"] = {"styles": ["editorial", "badge"], "default_style": "editorial"}
    panels["spotlight"] = {
        "hero_default": ["tokens_total", "prompts_yours", "model_turns", "longest_unattended"],
        "cards_default": ["archetype", "clock", "models"],
        "projects_default": named_projects(p["name"] for p in projects)[:3],
    }

    return {"panels": panels}


def quarter_shifts(acc: Accumulator, sessions: Iterable[SessionSummary], labels: Dict[str, str]) -> List[dict]:
    win = acc.window
    q = defaultdict(lambda: {"turns": 0, "delegated_turns": 0, "sessions": 0, "subagents": 0,
                             "harness_turns": Counter(), "human_prompts": 0, "archive_turns": 0})
    for s in sessions:
        quarter = (win.local(s.start).month - 1) // 3 + 1
        row = q[quarter]
        row["turns"] += s.turns
        row["sessions"] += 1
        if s.depth == 0:
            row["human_prompts"] += s.human_prompts   # your prompts
        if s.tier == "archive":
            row["archive_turns"] += s.turns
        if s.depth >= 1:
            row["delegated_turns"] += s.turns
        if s.kind == "subagent":
            row["subagents"] += 1
        row["harness_turns"][s.harness] += s.turns
    out = []
    for quarter in range(1, 5):
        if quarter not in q:
            continue
        row = q[quarter]
        lead = row["harness_turns"].most_common(1)
        tpp = round(row["turns"] / row["human_prompts"], 1) if row["human_prompts"] else None
        out.append({
            "quarter": f"Q{quarter}",
            "turns": row["turns"],
            "turns_bound": "lower" if row["archive_turns"] else None,
            "sessions": row["sessions"],
            "subagents": row["subagents"],
            "human_prompts": row["human_prompts"],
            "human_prompts_bound": "upper",
            "delegated_share": _pct(row["delegated_turns"], row["turns"]),
            # turns are at least, your prompts at most: the ratio is at least
            "turns_per_prompt": tpp,
            "turns_per_prompt_bound": "lower" if tpp is not None else None,
            "lead_harness": labels.get(lead[0][0], lead[0][0]) if lead else None,
            "lead_harness_share": _pct(lead[0][1], row["turns"]) if lead else None,
            "top_model": next((r["model"] for r in _top_models_by_quarter(acc) if r["quarter"] == quarter), None),
        })
    return out


def _top_models_by_quarter(acc: Accumulator) -> List[dict]:
    best = {}
    for (quarter, model), c in acc.model_quarter.items():
        if quarter not in best or c["turns"] > best[quarter][1]:
            best[quarter] = (model, c["turns"])
    return [{"quarter": k, "model": v[0]} for k, v in best.items()]


def draft_notes(shifts: List[dict]) -> List[dict]:
    """Rule-based starting points; the agent rewrites them from the numbers.
    Each note: a title (at most 6 words), `stat` (the big figure, as text) and
    `label` (at most 6 words) shown on the page, and `text` and `cites` shown
    only behind a tap."""
    if len(shifts) < 2:
        return []
    first, last = shifts[0], shifts[-1]
    drafts = []
    a, b = first.get("delegated_share") or 0, last.get("delegated_share") or 0
    if b - a >= 0.15:
        drafts.append({"title": "From chat windows to a fleet",
                       "stat": f"{b:.0%}", "label": f"agent-started turns in {last['quarter']}",
                       "text": f"Work started by agents grew from {a:.0%} of model turns in {first['quarter']} to {b:.0%} in {last['quarter']}.",
                       "cites": ["focus.shifts.delegated_share"]})
    if first.get("lead_harness") and last.get("lead_harness") and first["lead_harness"] != last["lead_harness"]:
        drafts.append({"title": "A change of workbench",
                       "stat": last["lead_harness"], "label": f"leads by {last['quarter']}",
                       "text": f"{first['lead_harness']} led in {first['quarter']}; {last['lead_harness']} led by {last['quarter']}.",
                       "cites": ["focus.shifts.lead_harness"]})
    ta, tb = first.get("turns_per_prompt"), last.get("turns_per_prompt")
    if ta and tb and tb >= 1.5 * ta:
        plus = "+" if last.get("turns_per_prompt_bound") == "lower" else ""
        drafts.append({"title": "Longer leashes",
                       "stat": f"{tb}{plus}", "label": f"turns per prompt in {last['quarter']}",
                       "text": f"Each of your prompts set off at least {ta} model turns in {first['quarter']} and at least {tb} in {last['quarter']}.",
                       "cites": ["focus.shifts.turns_per_prompt"]})
    if first.get("top_model") and last.get("top_model") and first["top_model"] != last["top_model"]:
        drafts.append({"title": "New engines",
                       "stat": last["top_model"], "label": f"top model by {last['quarter']}",
                       "text": f"The top model moved from {first['top_model']} to {last['top_model']}.",
                       "cites": ["models.quarters"]})
    return drafts
