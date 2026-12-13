"""Chart data built from the per-session aggregate rows (aggregate.py).

`collect` and `recap.py rechart` both call `apply()`, so a chart reads the same
numbers whether it was made from the logs or from the aggregate file.

- Day clock: 48 local half-hours; each counts conversation-days, that is
  (session, local day) pairs with a prompt or model turn in that half-hour,
  split into sessions you talk to and sessions an agent or scheduler started,
  plus your prompts in that half-hour.
- Months: one bar per month, split by project (the year's top named projects,
  "other" named projects, and the folder buckets as one muted part) or by
  harness, in model turns, measured tokens or your prompts, with each month's
  main project (never a bucket) or harness by each measure.
- Calendar: every active local day's model turns, tokens and your prompts.
- Time split: active local half-hours (any session with a prompt or model
  turn) split into yours (one of your prompts) and agents on their own (model
  turns, none of your prompts), per month, and agent-hours (each session's
  half-hours with model turns, so parallel agents add up) beside your hours.
"""

from __future__ import annotations

import datetime as dt
from collections import Counter, defaultdict
from typing import Dict, List, Optional

from zoneinfo import ZoneInfo

from .aggregate import day_of

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
MEASURES = ("turns", "tokens", "prompts")   # index 0, 1, 2 in each part
TOP_PROJECTS = 6
OTHER = "other"
# Labels for folders that are not a project: work there is real, but naming a
# month after it says nothing about what was done. They are never a month's
# main project or a default poster chip, and add up in one muted part.
BUCKETS = ("home folder", "scratch folders", "unlabeled folder", "Herd runtime")
BUCKET_LABEL = "folders without a project"


def named_projects(names) -> List[str]:
    """The names in order, without the folder buckets."""
    return [n for n in names if n not in BUCKETS]


def _m(value, how: str, **extra) -> Dict[str, object]:
    out = {"value": value, "how": how}
    out.update(extra)
    return out


def slot_label(slot: int) -> str:
    return f"{slot // 2:02d}:{30 if slot % 2 else 0:02d}"


def day_clock(rows: List[dict]) -> dict:
    you, agent, prompts = [0] * 48, [0] * 48, [0] * 48
    for r in rows:
        bucket = you if r["depth"] == 0 else agent
        for day, slot, _turns, _tokens, _p, yours in r["cells"]:
            bucket[slot] += 1          # one cell = one (session, day, half-hour)
            prompts[slot] += yours
    total = [a + b for a, b in zip(you, agent)]
    if not sum(total):
        return {"status": "no_data", "reason": "no prompt or model turn with a time in the window"}
    peak = max(range(48), key=lambda i: (total[i], -i))
    quiet = min(range(48), key=lambda i: (total[i], i))
    peak_yours = max(range(48), key=lambda i: (prompts[i], -i)) if sum(prompts) else None
    return {
        "status": "ok",
        "slots": [{"from": slot_label(i), "to": slot_label(i + 1) if i < 47 else "24:00",
                   "conversations": total[i], "you_talk_to": you[i], "agent_started": agent[i],
                   "your_prompts": prompts[i]} for i in range(48)],
        "peak_slot": _m(slot_label(peak), "local half-hour with the most conversation-days (sessions active in it, "
                        "counted once per day)", conversations=total[peak]),
        "quiet_slot": _m(slot_label(quiet), "local half-hour with the fewest conversation-days", conversations=total[quiet]),
        "peak_slot_yours": _m(slot_label(peak_yours) if peak_yours is not None else None,
                              "local half-hour with the most of your prompts",
                              prompts=prompts[peak_yours] if peak_yours is not None else 0),
        "conversation_days": _m(sum(total), "sum over the 48 half-hours of conversation-days"),
        "how": "48 local half-hours. Every session counts (conversations, subagents and agent-started runs): once "
               "in a half-hour for each day it had a prompt or model turn in that half-hour (a session active at 21:10 "
               "and 21:20 on one day counts once at 21:00; the same session again the next day counts again). "
               "you_talk_to: sessions at delegation depth 0; agent_started: subagents and sessions an agent or "
               "scheduler started; your_prompts: your prompts in that half-hour.",
    }


def month_split(rows: List[dict], meta: dict, by: str, top: int = TOP_PROJECTS, key_of=None,
                bucket_names=None, bucket_label: str = BUCKET_LABEL) -> dict:
    """Per month, the measure split by `by` ("category", "project" or
    "harness"). Bucket names (for projects the folder BUCKETS, for categories
    "Not read" and "Unclear") are kept apart in `bucket` and are never `main`."""
    if bucket_names is None:
        bucket_names = BUCKETS if by == "project" else ()
    buckets = set(bucket_names)
    key_of = key_of or (lambda r: r[by])
    per = defaultdict(lambda: defaultdict(lambda: [0, 0, 0]))   # month -> key -> [turns, tokens, prompts]
    year = Counter()
    for r in rows:
        key = key_of(r)
        for day, _slot, turns, tokens, _p, yours in r["cells"]:
            mo = day_of(meta, day).month
            part = per[mo][key]
            part[0] += turns
            part[1] += tokens
            part[2] += yours
            year[key] += turns
    if not year and not any(per.values()):
        return {"status": "no_data", "reason": "no activity in the window"}
    ranked = [k for k, _ in sorted(year.items(), key=lambda kv: (-kv[1], kv[0])) if k not in buckets]
    keys = ranked[:top] if len(ranked) > top + 1 else ranked
    labels = meta.get("harness_labels", {}) if by == "harness" else {}
    months = []
    for mo in range(1, 13):
        parts = per.get(mo, {})
        shown = {k: list(parts[k]) for k in keys if k in parts and any(parts[k])}
        other = [sum(v[i] for k, v in parts.items() if k not in keys and k not in buckets) for i in range(3)]
        bucket = [sum(v[i] for k, v in parts.items() if k in buckets) for i in range(3)]
        total = [sum(v[i] for v in parts.values()) for i in range(3)]
        main = {}
        for i, name in enumerate(MEASURES):
            named = [k for k in parts if k not in buckets and parts[k][i]]
            if total[i] and named:
                k = max(named, key=lambda kk: (parts[kk][i], kk))
                main[name] = {"key": k, "share": round(parts[k][i] / total[i], 4)}
        entry = {"month": MONTHS[mo - 1], "parts": shown, "other": other, "total": total, "main": main}
        if buckets:
            entry["bucket"] = bucket
            entry["bucket_share"] = [round(bucket[i] / total[i], 4) if total[i] else None for i in range(3)]
        months.append(entry)
    return {
        "status": "ok", "by": by, "keys": keys, "other_label": OTHER if len(ranked) > len(keys) else None,
        **({"bucket_label": bucket_label, "buckets": list(bucket_names)} if buckets else {}),
        "labels": {k: labels.get(k, k) for k in keys} if labels else None,
        "measures": list(MEASURES), "months": months,
        "how": (f"per local month, model turns, measured tokens and your prompts by {by}; the year's top "
                f"{len(keys)} {'categories' if by == 'category' else by + 's'} by model turns keep their own colour "
                f"and the rest add up in 'other'; "
                + (f"{'folders that are not a project' if by == 'project' else bucket_label} "
                   f"({', '.join(bucket_names)}) add up in one muted part and are never "
                   f"main; " if buckets else "")
                + f"main = the {'named ' if buckets else ''}{by} with the most of that measure in the month, and its "
                  f"share of the whole month"),
    }


def calendar(rows: List[dict], meta: dict) -> dict:
    days = defaultdict(lambda: [0, 0, 0])
    for r in rows:
        for day, _slot, turns, tokens, _p, yours in r["cells"]:
            d = days[day]
            d[0] += turns
            d[1] += tokens
            d[2] += yours
    if not days:
        return {"status": "no_data", "reason": "no activity in the window"}
    out = [[day_of(meta, k).isoformat(), v[0], v[1], v[2]] for k, v in sorted(days.items())]
    return {"status": "ok", "fields": ["date", "turns", "tokens", "your_prompts"], "days": out,
            "how": "every local day with a prompt or model turn: model turns, measured tokens and your prompts"}



TYPING_WPM = 64      # the page's typing speed (fun facts)
READING_WPM = 250    # a steady reader's speed (older numbers files)
WATCHING_SECONDS = 300  # a pause before a prompt up to this long is time spent watching the agent
GLANCE_SECONDS = 60     # a longer pause, or none logged: you came back, glanced and typed


def _merged(intervals):
    """Merge (start, end, flag) intervals; a merged span keeps any flag."""
    out = []
    for a, b, f in sorted(intervals):
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
            out[-1][2] = out[-1][2] or f
        else:
            out.append([a, b, f])
    return out


def your_time(rows: List[dict], meta: dict, avg_words: float, with_pause: bool) -> tuple:
    """Your time on the prompts you typed, measured: each prompt's typing
    time at TYPING_WPM or (with_pause) the larger of that and your pause
    before it, the gap since the session's last model output, in full when
    WATCHING_SECONDS or less, else GLANCE_SECONDS (also when no earlier output
    is logged); the pause already holds the typing. Each prompt
    is the interval ending when it was sent; overlapping intervals merge
    across sessions, so no minute counts twice. Returns total seconds,
    seconds per (year, month) of each span's start, and the seconds in spans
    holding a prompt-history prompt (agent work not logged)."""
    tz = ZoneInfo(meta.get("tz") or "UTC")
    spans = []
    for r in rows:
        hist = r.get("tier") == "history"
        for item in r.get("typed") or []:
            ts, words = item[0], item[1]
            gap = item[2] if len(item) > 2 else -1
            w = words if words >= 0 else avg_words
            length = w * 60.0 / TYPING_WPM
            if with_pause:
                # the pause already holds the typing: the larger of the two, not their sum
                length = max(length, gap if 0 <= gap <= WATCHING_SECONDS else GLANCE_SECONDS)
            spans.append((ts - length, ts, hist))
    total, unlogged = 0.0, 0.0
    per = defaultdict(float)
    for a, b, hist in _merged(spans):
        total += b - a
        d = dt.datetime.fromtimestamp(a, tz)
        per[(d.year, d.month)] += b - a
        if hist:
            unlogged += b - a
            per[("u", d.year, d.month)] += b - a
    return total, per, unlogged


def time_split_windows(rows: List[dict], meta: dict) -> dict:
    """Who did the hours: agents' turn time (as time_split_turns, in-turn
    pauses of 30 minutes or more left out) beside your measured time on the
    prompts you typed (your_time): the larger of typing and your pause before each, merged
    across sessions; typing alone is the low end."""
    agent = paused = 0.0
    per_agent = defaultdict(float)
    untyped = defaultdict(lambda: [0, 0])
    typed_n, words_sum, words_n = 0, 0, 0
    for r in rows:
        for day, secs, pause, *_ in r.get("tcells") or []:
            # a pause of 30 minutes or more inside a turn is downtime (a session stopped
            # mid-turn and resumed later), not agent work
            agent += secs - pause
            paused += pause
            d = day_of(meta, day)
            per_agent[(d.year, d.month)] += secs - pause
        for item in r.get("typed") or []:
            w = item[1]
            typed_n += 1
            if w >= 0:
                words_sum += w
                words_n += 1
        for reason, (n, w) in (r.get("untyped") or {}).items():
            untyped[reason][0] += n
            untyped[reason][1] += w
    if not agent and not typed_n:
        return {"status": "no_data", "reason": "no session has a timed model turn or a prompt you typed in the window"}
    avg = words_sum / words_n if words_n else 0.0
    lo_s, lo_per, _ = your_time(rows, meta, avg, with_pause=False)
    hi_s, hi_per, hi_unlogged = your_time(rows, meta, avg, with_pause=True)
    pauses = Counter()
    for r in rows:
        for item in r.get("typed") or []:
            gap = item[2] if len(item) > 2 else -1
            pauses["none logged" if gap < 0 else "watching" if gap <= WATCHING_SECONDS else "came back"] += 1
    agent_h, lo_h, hi_h = agent / 3600, lo_s / 3600, hi_s / 3600
    typing_h = (words_sum + avg * (typed_n - words_n)) / TYPING_WPM / 60
    first = dt.date.fromisoformat(meta["from"])
    last = dt.date.fromisoformat(meta["to"]) if meta.get("to") else first
    months, y, mo = [], first.year, first.month
    while (y, mo) <= (last.year, last.month):
        u, ul, ag, nl = hi_per.get((y, mo), 0.0) / 3600, lo_per.get((y, mo), 0.0) / 3600, \
            per_agent.get((y, mo), 0.0) / 3600, hi_per.get(("u", y, mo), 0.0) / 3600
        months.append({"month": MONTHS[mo - 1], "ym": f"{y}-{mo:02d}", "you_hours": round(u, 2), "you_hours_low": round(ul, 2),
                       "agent_hours": round(ag, 2),
                       "you_work_share": round(u / (u + ag), 4) if u + ag else None,
                       "agents_work_share": round(ag / (u + ag), 4) if u + ag else None,
                       **({"unlogged_hours": round(nl, 2), "unlogged_share": round(nl / u, 4)} if nl and u else {})})
        y, mo = (y + 1, 1) if mo == 12 else (y, mo + 1)
    left = sum(n for n, _ in untyped.values())
    reasons = {k: {"prompts": v[0], "words": v[1]} for k, v in sorted(untyped.items(), key=lambda kv: -kv[1][0])}
    turn_how = ("a model turn runs from what started it (your prompt, an agent's or a scheduler's message, or another "
                "input that starts the model) to the model's last output before the next start; the tool calls inside "
                "it count, the idle time after it does not; every session and subagent counts its own turns, so "
                "agents side by side each count")
    you_how = (f"each prompt you typed counts the larger of its typing time ({TYPING_WPM} words a minute) and your "
               "pause before it, which already holds the typing: the time since the agent's last output in that session, in full when "
               f"{WATCHING_SECONDS // 60} minutes or less (you were watching), else {GLANCE_SECONDS // 60} minute (you came back, "
               "glanced and typed), also when no earlier output is logged; each prompt is the span ending when it was "
               "sent, and overlapping spans merge across sessions, so no minute counts twice; reading is not counted")
    typed_how = ("prompts you typed: your prompts in sessions you talk to, less those sent by an agent or a schedule "
                 "(the log's scheduled, peer, system and task-notice turns, agents' notices, comment-watcher "
                 "deliveries, follow-up and reminder tags, an opening repeated 3 or more times in one session), "
                 "pasted documents, and, where the log names no source, prompts over 300 words (taken as pasted or "
                 "relayed); counts-only prompts count as typed, at the average prompt's length")
    work_lo, work_hi = agent_h + lo_h, agent_h + hi_h
    return {
        "status": "ok",
        "basis": "turns",
        "measured": True,
        "typing_wpm": TYPING_WPM,
        "watching_minutes": WATCHING_SECONDS // 60,
        "glance_minutes": GLANCE_SECONDS // 60,
        "work_hours": _m(round(work_hi, 1), "your hours (typing or pause, the larger) + agent hours"),
        "you_work_share": _m(round(hi_h / work_hi, 4) if work_hi else None,
                             "your share: your hours (typing or pause, the larger) / (your hours + agent hours)"),
        "you_work_share_low": _m(round(lo_h / work_lo, 4) if work_lo else None,
                                 "your share with typing alone: the low end"),
        "agents_work_share": _m(round(agent_h / work_hi, 4) if work_hi else None,
                                "agents' share beside your hours (typing or pause, the larger)"),
        "agents_work_share_high": _m(round(agent_h / work_lo, 4) if work_lo else None,
                                     "agents' share beside your typing alone: the high end"),
        "agent_hours": _m(round(agent_h, 1), "sum of every model turn's length, hours; " + turn_how + "; pauses of "
                          "30 minutes or more inside a turn (a session stopped mid-turn and resumed later) are left out",
                          pause_hours_left_out=round(paused / 3600, 1)),
        "you_hours": _m(round(hi_h, 1), "your hours: " + you_how),
        "you_hours_low": _m(round(lo_h, 1), f"typing alone: the prompts you typed at {TYPING_WPM} words a minute "
                            "(counts-only prompts at the average prompt), merged the same way"),
        "you_typing_hours": _m(round(typing_h, 1), f"the typing alone, summed: words of the prompts you typed / "
                               f"{TYPING_WPM} words a minute"),
        "you_pauses": _m(dict(pauses), f"prompts you typed by their pause: watching (the agent's last output "
                         f"{WATCHING_SECONDS // 60} minutes or less before), came back (longer), none logged"),
        "typed_prompts": _m(typed_n, typed_how),
        "untyped_prompts": _m(left, "your prompts left out as not typed by you, by reason (prompts and words)",
                              reasons=reasons),
        **({"you_unlogged_hours": _m(round(hi_unlogged / 3600, 1), "your hours on prompts that come only from Claude "
                                     "Code's prompt history, which keeps typed prompts but no model turns: the agents' "
                                     "turns after them are missing, so your share there is at most what is shown")}
           if hi_unlogged else {}),
        "agent_hours_per_your_hour": _m(round(agent_h / hi_h, 1) if hi_h else None, "agent hours / your hours"),
        "months": months,
        "how": (f"Agents: the length of every model turn, each session and subagent counted separately; pauses of 30 "
                "minutes or more inside a turn are left out. You: for each prompt you typed, the larger of its typing "
                f"time at {TYPING_WPM} words a minute and your pause before it, the pause in full when the agent's last output came "
                f"{WATCHING_SECONDS // 60} minutes or less before (you were watching), else {GLANCE_SECONDS // 60} minute; "
                "spans merge across sessions and reading is not counted. Typing alone is the low end. A turn runs "
                "from what started it to the model's last output before the next start; tool calls inside it count, "
                "waiting after it does not."),
    }


def time_split_turns(rows: List[dict], meta: dict) -> dict:
    """Who did the hours, by real durations: agents' time is the length of
    every model turn (from what started it to its last output; tool calls
    inside count, idle time after does not), each session and subagent
    counted separately. Your time is typing your prompts at TYPING_WPM plus
    reading the replies to them at READING_WPM. Both as shares of their sum,
    per local month too."""
    per = defaultdict(lambda: [0.0, 0.0, 0.0, 0.0])  # (year, month) -> [agent s, typing s, reading s, unlogged s]
    tot = Counter()
    yours = unmeasured = nolog = 0
    for r in rows:
        logged = r.get("tier") != "history"
        yours += r.get("your_prompts") or 0
        for day, secs, pause, typed, read, unm, nl, *rest in r.get("tcells") or []:
            tot["agent"] += secs
            tot["pause"] += pause
            tot["typed"] += typed
            tot["read"] += read
            tot["typed_long"] += rest[0] if rest else 0
            unmeasured += unm
            nolog += nl
            d = day_of(meta, day)
            m = per[(d.year, d.month)]
            m[0] += secs
            m[1] += typed * 60.0 / TYPING_WPM
            m[2] += read * 60.0 / READING_WPM
            if not logged:
                m[3] += typed * 60.0 / TYPING_WPM + read * 60.0 / READING_WPM
            key = d.isoformat()[:7] + ("" if logged else "h")
            tot["unm_" + key] += unm
            tot["nl_" + key] += nl
    if not tot["agent"] and not tot["typed"]:
        return {"status": "no_data", "reason": "no session has a timed model turn or a prompt of yours in the window"}
    # prompts with no measured text (counts-only logs) get the average typed
    # prompt; prompts whose session logs no reply text get the average reply
    avg_typed = tot["typed"] / (yours - unmeasured) if yours > unmeasured else 0.0
    avg_read = tot["read"] / (yours - nolog) if yours > nolog else 0.0
    for (y, mo), m in per.items():
        for key in (f"{y}-{mo:02d}", f"{y}-{mo:02d}h"):
            typing = tot["unm_" + key] * avg_typed * 60.0 / TYPING_WPM
            reading = tot["nl_" + key] * avg_read * 60.0 / READING_WPM
            m[1] += typing
            m[2] += reading
            if key.endswith("h"):
                m[3] += typing + reading
    typing_h = sum(m[1] for m in per.values()) / 3600
    reading_h = sum(m[2] for m in per.values()) / 3600
    agent_h = tot["agent"] / 3600
    you_h = typing_h + reading_h
    work_h = you_h + agent_h
    unlogged_h = sum(m[3] for m in per.values()) / 3600
    first = dt.date.fromisoformat(meta["from"])
    last = dt.date.fromisoformat(meta["to"]) if meta.get("to") else max(
        (dt.date(y, mo, 1) for y, mo in per), default=first)
    months, y, mo = [], first.year, first.month
    while (y, mo) <= (last.year, last.month):
        a, t, rd, nl = per.get((y, mo), [0.0, 0.0, 0.0, 0.0])
        u = (t + rd) / 3600
        ag = a / 3600
        months.append({"month": MONTHS[mo - 1], "ym": f"{y}-{mo:02d}", "you_hours": round(u, 2), "agent_hours": round(ag, 2),
                       "you_work_share": round(u / (u + ag), 4) if u + ag else None,
                       "agents_work_share": round(ag / (u + ag), 4) if u + ag else None,
                       **({"unlogged_hours": round(nl / 3600, 2), "unlogged_share": round(nl / 3600 / u, 4)} if nl and u else {})})
        y, mo = (y + 1, 1) if mo == 12 else (y, mo + 1)
    turn_how = ("a model turn runs from what started it (your prompt, an agent's or a scheduler's message, or another "
                "input that starts the model) to the model's last output before the next start; the tool calls inside "
                "it count, the idle time after it does not; every session and subagent counts its own turns, so "
                "agents side by side each count")
    upper = ("every word of your prompts (up to 20,000 characters each) counts as typed, and every word of visible "
             "reply text after them as read, so this is at most your time")
    return {
        "status": "ok",
        "basis": "turns",
        "typing_wpm": TYPING_WPM,
        "reading_wpm": READING_WPM,
        "work_hours": _m(round(work_h, 1), "your hours + agent hours"),
        "you_work_share": _m(round(you_h / work_h, 4) if work_h else None,
                             "your share: your hours / (your hours + agent hours); " + upper, bound="upper"),
        "agents_work_share": _m(round(agent_h / work_h, 4) if work_h else None,
                                "agents' share: agent hours / (your hours + agent hours); at least this, as your "
                                "hours are counted generously", bound="lower"),
        "agent_hours": _m(round(agent_h, 1), "sum of every model turn's length, hours; " + turn_how,
                          pause_hours=round(tot["pause"] / 3600, 1)),
        "you_hours": _m(round(you_h, 1), f"typing your prompts at {TYPING_WPM} words a minute plus reading the replies "
                        f"to them at {READING_WPM} words a minute; " + upper, bound="upper"),
        "you_typing_hours": _m(round(typing_h, 1), f"words of your prompts / {TYPING_WPM} words a minute (pasted "
                               "documents over 20,000 characters left out); prompts with counts only get the average "
                               "prompt", bound="upper", long_prompt_hours=round(tot["typed_long"] / TYPING_WPM / 60, 1),
                               imputed_prompts=unmeasured),
        "you_reading_hours": _m(round(reading_h, 1), f"words of visible reply text after each of your prompts, before "
                                f"the next one, / {READING_WPM} words a minute; prompts whose log keeps no reply text "
                                "get the average reply", bound="upper", imputed_prompts=nolog),
        **({"you_unlogged_hours": _m(round(unlogged_h, 1), "your hours on prompts that come only from Claude Code's "
                                     "prompt history, which keeps typed prompts but no model turns: the agents' "
                                     "turns after them are missing, so your share there is at most what is shown")}
           if unlogged_h else {}),
        "agent_hours_per_your_hour": _m(round(agent_h / you_h, 1) if you_h else None, "agent hours / your hours"),
        "months": months,
        "how": (f"Agents: the length of every model turn, each session and subagent counted separately. You: typing "
                f"your prompts at {TYPING_WPM} words a minute plus reading the replies to them at {READING_WPM} words "
                "a minute. Shares are of the two together, per local calendar month too. A turn runs from what "
                "started it to the model's last output before the next start; tool calls inside it count, waiting "
                "after it does not. Every word of your prompts counts as typed and every word of reply text as "
                "read, so your share is at most the figure shown."),
    }


def time_split(rows: List[dict], meta: dict) -> dict:
    """Who did the hours: agents' turn time beside your measured time on the
    prompts you typed when every row has `tcells` and `typed`
    (time_split_windows); turn time beside typing and reading when rows have
    only `tcells` (time_split_turns); else the clock-slot count below."""
    if rows and all("tcells" in r and "typed" in r for r in rows):
        return time_split_windows(rows, meta)
    if rows and all("tcells" in r for r in rows):
        return time_split_turns(rows, meta)
    return time_split_slots(rows, meta)


def time_split_slots(rows: List[dict], meta: dict) -> dict:
    """Who did the hours: your time (clock slots with one of your prompts)
    beside agent-hours (every session's slots with model turns), as shares of
    their sum, per month too. Second: the share of active clock slots with a
    prompt of yours ("time you were active"). Slots are 15 minutes when every
    row has `qcells`, else the half-hour `cells`."""
    quarter = bool(rows) and all("qcells" in r for r in rows)
    minutes = 15 if quarter else 30
    per_hour = 60 // minutes
    unit = "15-minute slot" if quarter else "half-hour"
    units = "15-minute slots" if quarter else "half-hours"
    clock = {}           # (day, slot) -> [your prompt, model turn, a logged session]
    agent_cells = 0      # (session, day, slot) with model turns
    agent_days = defaultdict(int)   # day -> sessions' slots with model turns
    for r in rows:
        # prompt-history rows keep only typed prompts: the agent work after
        # them was never logged, so a slot resting only on them hides it
        logged = r.get("tier") != "history"
        if quarter:
            cells = [(c[0], c[1], c[2], c[3], c[4]) for c in r.get("qcells") or []]
        else:
            cells = [(c[0], c[1], c[2], c[4], c[5]) for c in r.get("cells") or []]
        for day, slot, turns, prompts, yours in cells:
            if not (turns or prompts or yours):
                continue
            c = clock.setdefault((day, slot), [False, False, False])
            c[0] = c[0] or yours > 0
            c[1] = c[1] or turns > 0
            c[2] = c[2] or logged
            if turns:
                agent_cells += 1
                agent_days[day] += 1
    if not clock:
        return {"status": "no_data", "reason": "no session has a prompt or model turn with a local time in the window"}
    active = len(clock)
    you = sum(1 for c in clock.values() if c[0])
    alone = sum(1 for c in clock.values() if c[1] and not c[0])
    other = active - you - alone
    unlogged = sum(1 for c in clock.values() if c[0] and not c[2])
    per = defaultdict(lambda: [0, 0, 0, 0, 0])   # (year, month) -> [active, you, agents alone, you with agent work not logged, agent slots]
    for (day, _slot), c in clock.items():
        d = day_of(meta, day)
        m = per[(d.year, d.month)]
        m[0] += 1
        m[1] += 1 if c[0] else 0
        m[2] += 1 if c[1] and not c[0] else 0
        m[3] += 1 if c[0] and not c[2] else 0
    for day, n in agent_days.items():
        d = day_of(meta, day)
        per[(d.year, d.month)][4] += n
    first = dt.date.fromisoformat(meta["from"])
    last = dt.date.fromisoformat(meta["to"]) if meta.get("to") else day_of(meta, max(k[0] for k in clock))
    months, y, mo = [], first.year, first.month
    while (y, mo) <= (last.year, last.month):
        a, u, g, nl, ag = per.get((y, mo), [0, 0, 0, 0, 0])
        months.append({"month": MONTHS[mo - 1], "ym": f"{y}-{mo:02d}", "active_slots": a, "you": u,
                       "agents_alone": g, "you_share": round(u / a, 4) if a else None,
                       "agents_alone_share": round(g / a, 4) if a else None,
                       "agent_slots": ag, "you_work_share": round(u / (u + ag), 4) if u + ag else None,
                       "agents_work_share": round(ag / (u + ag), 4) if u + ag else None,
                       **({"unlogged": nl, "unlogged_share": round(nl / u, 4)} if nl else {})})
        y, mo = (y + 1, 1) if mo == 12 else (y, mo + 1)
    agent_hours = agent_cells / per_hour
    work = you + agent_cells     # your slots + agents' slots
    # Agent work after prompt-history-only prompts is missing, so your share
    # is an upper bound and agents' a lower one. Estimate: give those slots
    # the agents-alone time the logged rest of the year has per slot of yours.
    ratio = alone / (you - unlogged) if you > unlogged else 0.0
    est = round(you / (active + unlogged * ratio), 4) if unlogged else None
    hrs = f"hours = {units} / {per_hour}"
    unlogged_how = (f"{units} whose prompts come only from Claude Code's prompt history, which keeps typed prompts "
                    "but no model turns, so the agent work after them was not logged; they count as yours, and the "
                    "agents' hours after them are missing, so your shares are at most the figures shown and the "
                    "agents' at least")
    active_how = (f"an active {unit} is a local (day, {unit}) in which any session had a model turn or a "
                  "prompt; counted once however many sessions ran in it")
    return {
        "status": "ok",
        "slot_minutes": minutes,
        "work_hours": _m(work / per_hour, "your hours + agent-hours", slots=work),
        "you_work_share": _m(round(you / work, 4) if work else None,
                             "your share of the work: your hours / (your hours + agent-hours); one prompt makes a "
                             f"whole {unit} yours, so this is at most the figure shown", bound="upper"),
        "agents_work_share": _m(round(agent_cells / work, 4) if work else None,
                                "agents' share of the work: agent-hours / (your hours + agent-hours); at least the "
                                "figure shown, as your hours are counted generously", bound="lower"),
        "active_hours": _m(active / per_hour, f"{active_how}; {hrs}", slots=active),
        "you_hours": _m(you / per_hour, f"{units} with at least one of your prompts (in any session), even when "
                        f"agents also ran; {hrs}; one prompt counts the whole {unit}, so at most this",
                        slots=you, bound="upper"),
        "you_share": _m(round(you / active, 4), f"time you were active: your {units} / active clock {units}; "
                        "not your share of the work, since agents ran in many of them too",
                        **({"bound": "upper"} if unlogged else {})),
        **({"you_unlogged_hours": _m(unlogged / per_hour, unlogged_how, slots=unlogged),
            "you_share_estimate": _m(est, f"your active share if those {units} were followed by the agents-alone time "
                                     f"the logged rest of the year has per {unit} of yours (%.2f)" % ratio,
                                     points_high=round(100 * (you / active - est), 1))} if unlogged else {}),
        "agents_alone_hours": _m(alone / per_hour, f"active {units} with model turns and none of your prompts; {hrs}",
                                 slots=alone),
        "agents_alone_share": _m(round(alone / active, 4), f"agents-on-their-own {units} / active {units}",
                                 **({"bound": "lower"} if unlogged else {})),
        "other_hours": _m(other / per_hour, f"active {units} with only a prompt that is not yours (an agent's or a "
                          f"scheduler's) and no model turn; {hrs}", slots=other),
        "agent_hours": _m(agent_hours, f"sum over sessions of the {units} in which that session had model turns, "
                          f"divided by {per_hour}; agents run in parallel, so this exceeds the clock", slots=agent_cells),
        "agent_hours_per_your_hour": _m(round(agent_cells / you, 2) if you else None, "agent-hours / your hours"),
        "agents_at_once": _m(round(agent_cells / active, 2), f"agent-hours / active hours: sessions with model "
                             f"turns in an average active {unit}"),
        "months": months,
        "how": f"Time is counted in local {units}. Share of the work: your hours beside agent-hours. Your hours are "
               f"the {units} with at least one of your prompts, so at most that. Agent-hours add every session's "
               f"{units} with model turns, so agents running side by side each count. Months split the same way per "
               f"local calendar month. Time you were active: of the clock {units} when anything ran, the share with a "
               "prompt of yours; agents often ran in them too, so it is not your share of the work. " +
               active_how[0].upper() + active_how[1:] + f"; {hrs}.",
    }

WORK_BUCKETS = ("Not read", "Unclear")
WORK_BUCKET_LABEL = "sessions not read or unclear"
ROUTINE_BUCKET_LABEL = "self-running routines and sessions not read or unclear"
TOP_WORK = 8


def category_names(meta: dict) -> Optional[List[str]]:
    block = meta.get("categories")
    if not isinstance(block, dict) or not block.get("categories"):
        return None
    return [c["name"] for c in block["categories"]]


def routine_names(meta: dict) -> List[str]:
    """Categories the merge flagged as self-running routines (scheduled
    reports and their helper runs): muted like Not read and Unclear."""
    block = meta.get("categories") or {}
    return [c["name"] for c in block.get("categories") or [] if c.get("routine")]


def work_buckets(meta: dict) -> tuple:
    return tuple(routine_names(meta)) + WORK_BUCKETS


def work(rows: List[dict], meta: dict) -> dict:
    """The year's categories of work (read from session contents): turns,
    tokens, sessions and your prompts per category, largest first."""
    block = meta["categories"]
    names = category_names(meta)
    desc = {c["name"]: c.get("description", "") for c in block["categories"]}
    tot = defaultdict(lambda: [0, 0, 0, 0])
    for r in rows:
        t = tot[names[r["category"]]]
        t[0] += r["turns"]
        t[1] += r["tokens"]
        t[2] += 1
        t[3] += r.get("your_prompts", 0)
    turns = sum(v[0] for v in tot.values()) or 1
    muted = work_buckets(meta)
    routine = set(routine_names(meta))
    order = sorted(tot, key=lambda k: (k in muted, -tot[k][0], k))
    out_rows = [{"name": k, "description": desc.get(k, ""), "turns": tot[k][0], "tokens": tot[k][1],
                 "sessions": tot[k][2], "your_prompts": tot[k][3], "share": round(tot[k][0] / turns, 4),
                 "bucket": k in muted, **({"routine": True} if k in routine else {})} for k in order]
    named = [r for r in out_rows if not r["bucket"]]
    return {
        "status": "ok" if named else "no_data",
        **({} if named else {"reason": "no session was given a category"}),
        "rows": out_rows,
        "main": _m(named[0]["name"] if named else None, "category of work with the most model turns ("
                   + ", ".join(muted) + " left out" + ("; self-running routines are flagged by the merge" if routine else "")
                   + ")", share=named[0]["share"] if named else None),
        "coverage": block.get("coverage"),
        **({"not_read": block["not_read_by_reason"]} if block.get("not_read_by_reason") else {}),
        "how": block.get("how", "") + "; shares are of the year's model turns",
    }


def apply(panels: dict, rows: List[dict], meta: dict) -> dict:
    """Add the aggregate-built charts to a numbers file's panels (in place).
    With categories in the aggregate file, the month bars, the work panel and
    the poster's default chips use them; folder and repository names stay as
    secondary detail."""
    clock = panels.setdefault("clock", {"status": "no_data", "reason": "no prompts with times in the window"})
    clock["day"] = day_clock(rows)
    if clock.get("status") != "ok" and clock["day"]["status"] == "ok":
        clock["status"] = "ok"
        clock.pop("reason", None)
    months = panels.setdefault("months", {"status": "no_data", "reason": "no activity in the window"})
    months["split"] = {"project": month_split(rows, meta, "project"),
                       "harness": month_split(rows, meta, "harness", top=8)}
    names = category_names(meta)
    if names and all("category" in r for r in rows):
        months["split"] = {"category": month_split(rows, meta, "category", top=TOP_WORK,
                                                   key_of=lambda r: names[r["category"]],
                                                   bucket_names=work_buckets(meta),
                                                   bucket_label=ROUTINE_BUCKET_LABEL if routine_names(meta)
                                                   else WORK_BUCKET_LABEL),
                           **months["split"]}
    panels["time_split"] = time_split(rows, meta)
    records = panels.setdefault("records", {"status": "no_data", "reason": "no activity in the window"})
    records["calendar"] = calendar(rows, meta)
    projects = panels.get("projects") or {}
    work_block = work(rows, meta) if names and all("category" in r for r in rows) else None
    if work_block is not None and isinstance(panels.get("projects"), dict):
        projects["work"] = work_block
    elif isinstance(panels.get("projects"), dict):
        projects.pop("work", None)
    names = [r["name"] for r in (projects.get("rows") or [])]
    spot = panels.get("spotlight")
    if isinstance(spot, dict):   # default poster chips: categories of work, else named projects only
        if work_block and work_block["status"] == "ok":
            spot["chips_from"] = "work"
            spot["projects_default"] = [r["name"] for r in work_block["rows"] if not r["bucket"]][:3]
        else:
            spot.pop("chips_from", None)
            spot["projects_default"] = named_projects(names)[:3]
    if isinstance(projects.get("main_project"), dict):   # the year's main project: named projects only
        named = named_projects(names)
        projects["main_project"] = {"value": named[0] if named else None,
                                    "how": "named project with the most model turns; folders that are not a project ("
                                           + ", ".join(BUCKETS) + ") are left out"}
    longest = projects.get("longest_session")
    if isinstance(longest, dict) and longest.get("project") in BUCKETS:
        longest["project"] = None   # a folder bucket names no work: the harness alone is shown
    return panels
