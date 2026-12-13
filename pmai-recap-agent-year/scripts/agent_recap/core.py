"""Normalized records and the accumulator every adapter feeds.

An adapter turns one harness's local logs into SessionBatch objects. Each batch
holds one session's prompts, model turns, skill loads and spawn calls. The
Accumulator keeps only numbers: prompt text is measured by textsignals and then
dropped inside the adapter, and native IDs are replaced by opaque keys that are
never written out.
"""

from __future__ import annotations

import datetime as dt
import hashlib
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Tuple

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover - Python < 3.9
    raise SystemExit("agent_recap needs Python 3.9 or newer (zoneinfo)")

TOKEN_CLASSES = ("cache_read", "cache_write", "input", "output", "thinking")
TOKEN_LABELS = {
    "cache_read": "Cache reads",
    "cache_write": "Cache writes",
    "input": "Uncached input",
    "output": "Visible output",
    "thinking": "Thinking",
}
ORIGINS = ("human", "agent", "automation")
SLOT_SECONDS = 300  # active-time unit: one 5-minute slot with any event
SKILL_RELOAD_SECONDS = 600  # re-reads of one skill inside this gap are one load
CLOCK_SLOTS = 48  # day clock: half-hour slots of local time
LONG_GAP_SECONDS = 1800  # a pause this long inside one turn is reported apart (sensitivity only)
LONG_PROMPT_WORDS = 300  # typed words in prompts longer than this are reported apart (sensitivity only)


def clock_slot(local: dt.datetime) -> int:
    """Half-hour slot of the local day, 0 (00:00-00:30) to 47 (23:30-24:00)."""
    return local.hour * 2 + (1 if local.minute >= 30 else 0)


def quarter_slot(local: dt.datetime) -> int:
    """15-minute slot of the local day, 0 (00:00-00:15) to 95 (23:45-24:00)."""
    return local.hour * 4 + local.minute // 15


def opaque(*parts: object) -> str:
    """Stable one-way key for a native ID. Never written to any output."""
    joined = "\x1f".join(str(p) for p in parts)
    return hashlib.sha256(joined.encode("utf-8", "replace")).hexdigest()[:16]


def parse_ts(value) -> Optional[float]:
    """Epoch seconds from an ISO string, epoch seconds, or epoch milliseconds."""
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        v = float(value)
        if v > 1e14:  # microseconds
            return v / 1e6
        if v > 1e11:  # milliseconds
            return v / 1000.0
        return v
    text = str(value).strip()
    if not text:
        return None
    if text.isdigit():
        return parse_ts(int(text))
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    # Python 3.9 fromisoformat accepts at most 6 fractional digits.
    if "." in text:
        head, _, rest = text.partition(".")
        digits = ""
        tail = ""
        for i, ch in enumerate(rest):
            if ch.isdigit():
                digits += ch
            else:
                tail = rest[i:]
                break
        text = head + ("." + digits[:6] if digits else "") + tail
    try:
        parsed = dt.datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.timezone.utc)
    return parsed.timestamp()


class Window:
    """The recap period in the user's time zone: Jan 1 to `until` inclusive."""

    def __init__(self, year: int, tz: str, until: Optional[str] = None, now: Optional[float] = None,
                 start: Optional[str] = None):
        self.year = year
        self.tz_name = tz
        self.tz = ZoneInfo(tz)
        first = dt.date.fromisoformat(start) if start else dt.date(year, 1, 1)
        if first.year != year:
            raise ValueError("--from must fall inside the recap year")
        start = dt.datetime.combine(first, dt.time(0), tzinfo=self.tz)
        now_ts = now if now is not None else dt.datetime.now(dt.timezone.utc).timestamp()
        if until:
            last_day = dt.date.fromisoformat(until)
        else:
            today_local = dt.datetime.fromtimestamp(now_ts, self.tz).date()
            last_day = min(today_local, dt.date(year, 12, 31))
        if last_day.year != year or last_day < dt.date(year, 1, 1):
            raise ValueError("--until must fall inside the recap year")
        end = dt.datetime.combine(last_day + dt.timedelta(days=1), dt.time(0), tzinfo=self.tz)
        self.first_day = start.date()
        self.last_day = last_day
        self.start_ts = start.timestamp()
        self.end_ts = end.timestamp()
        self.days = (last_day - start.date()).days + 1

    def contains(self, ts: Optional[float]) -> bool:
        return ts is not None and self.start_ts <= ts < self.end_ts

    def local(self, ts: float) -> dt.datetime:
        return dt.datetime.fromtimestamp(ts, self.tz)


@dataclass
class Tokens:
    cache_read: int = 0
    cache_write: int = 0
    input: int = 0
    output: int = 0
    thinking: int = 0
    # Classes the log reports at all; a class missing here is "not reported",
    # not zero (for example thinking tokens in older Claude Code logs).
    reported: Tuple[str, ...] = TOKEN_CLASSES

    def total(self) -> int:
        return self.cache_read + self.cache_write + self.input + self.output + self.thinking

    def as_tuple(self) -> Tuple[int, int, int, int, int]:
        return (self.cache_read, self.cache_write, self.input, self.output, self.thinking)


@dataclass
class Prompt:
    ts: float
    origin: str = "human"          # human | agent | automation
    measured: bool = True          # False: counts only (no length or words)
    chars: int = 0
    words: int = 0
    thanks: int = 0
    corrections: int = 0
    apologies: int = 0
    sig: Optional[str] = None      # one-way hash of the normalized text (repeat detection)
    pasted: bool = False           # over textsignals.PASTE_CHARS: a pasted document
    src: str = ""                  # which store it came from (per-source accounting)
    key: Optional[str] = None      # stable dedupe key across copies (parallel merge); never written out
    # why it was not typed by the person although it looks like theirs ("" = typed or no source logged):
    # scheduled, peer, system (the log's own turn origin), watcher (a comment watcher's delivery)
    source: str = ""
    opening: Optional[str] = None  # one-way key of its opening (repeated-opening rule); never written out


@dataclass
class Turn:
    ts: float
    model: Optional[str] = None
    tokens: Optional[Tokens] = None
    src: str = ""                  # which store it came from (per-source accounting)
    key: Optional[str] = None      # stable dedupe key across copies (parallel merge); never written out


@dataclass
class SkillLoad:
    ts: float
    name: str
    trigger: str = "unknown"       # user | agent | unknown
    key: Optional[str] = None      # key of the message or tool call that carried it


@dataclass
class SpawnCall:
    ts: float
    path: Optional[str] = None
    kind: str = "session"
    key: Optional[str] = None      # key of the message or tool call that carried it


@dataclass
class SessionBatch:
    harness: str
    key: str
    kind: str = "main"             # main | subagent
    parent_key: Optional[str] = None
    provider_depth: Optional[int] = None
    cwd: Optional[str] = None
    project: Optional[str] = None
    tier: str = "native"           # native | archive | counts | history | stats
    started_by: Optional[str] = None  # set when the log itself says an agent/scheduler started it
    src: str = "local"             # store the session was first found in
    prompts: List[Prompt] = field(default_factory=list)
    turns: List[Turn] = field(default_factory=list)
    skills: List[SkillLoad] = field(default_factory=list)
    spawns: List[SpawnCall] = field(default_factory=list)
    extra_ts: List[float] = field(default_factory=list)  # other events (not activity; kept for adapters)
    # Turn timing (the time split): inputs that start a model turn without
    # being a prompt (a notice, an injected message), and every model output
    # line as (time, words of visible reply text, key of its message). Words
    # only; the text is dropped in the adapter.
    starts: List[float] = field(default_factory=list)
    texts: List[Tuple[float, int, Optional[str]]] = field(default_factory=list)


@dataclass
class SessionSummary:
    harness: str
    key: str
    kind: str
    parent_key: Optional[str]
    provider_depth: Optional[int]
    cwd: Optional[str]
    project: str
    tier: str
    start: float
    end: float
    turns: int
    prompts: int
    human_prompts: int
    first_origin: str
    started_by: Optional[str]
    max_unattended: int            # most model turns after a prompt, before the next one
    tokens: int
    depth: int = 0
    parent_link: str = "none"      # provider | spawn-call | unlinked | none
    max_run_yours: int = 0         # most model turns after one of your prompts (settled by finalize)


# Compact prompt record kept until finalize(): plain tuples, not dataclasses.
# (ts, origin, measured, chars, words, thanks, corrections, apologies, pasted)
# P_REPLY: words of visible reply text after the prompt, before the next one (-1: the session logs no reply text)
# P_SOURCE: Prompt.source
# P_OPEN: Prompt.opening
# P_GAP: seconds since the session's last model output before the prompt (-1: none in the window)
P_TS, P_ORIGIN, P_MEASURED, P_CHARS, P_WORDS, P_THANKS, P_CORR, P_APOL, P_PASTED, P_RUN, P_REPLY, P_SOURCE, P_OPEN, P_GAP = range(14)
YOURS_BASIS = "your prompts in sessions you talk to"


def scheduler_started(s: "SessionSummary") -> bool:
    return s.first_origin == "automation" or s.started_by == "automation"


class Accumulator:
    """Aggregates batches inside the window. Holds numbers only."""

    def __init__(self, window: Window, holidays: Iterable[dt.date] = ()):
        self.window = window
        self.holidays = set(holidays)
        self.sessions: List[SessionSummary] = []
        self.spawns: List[Tuple[float, str, Optional[str]]] = []  # (ts, session key, path)
        self.seen_sessions: set = set()
        self.dropped_outside_window = 0
        # totals
        self.tokens = Counter()                    # class -> tokens
        self.token_reported = Counter()            # class -> turns that report it
        self.turns = 0
        self.token_turns = 0
        self.prompts = Counter()                   # origin -> prompts (filled by finalize)
        self.prompts_yours = 0                     # human prompts in depth-0 sessions (filled by finalize)
        self.prompts_by_start = Counter()          # scheduler | agent -> human-looking prompts in sessions they started
        # buckets
        self.daily: Dict[dt.date, Dict[str, float]] = defaultdict(lambda: defaultdict(float))
        self.day_first: Dict[dt.date, float] = {}
        self.day_last: Dict[dt.date, float] = {}
        self.hour_human = [0] * 24
        self.hour_all = [0] * 24
        # Per-session time profile (session index -> (local date ordinal, half-hour
        # slot) -> [model turns, tokens, prompts, your prompts]). Numbers only; the
        # aggregate file and the day clock and month charts are built from it.
        self.profile: Dict[int, Dict[Tuple[int, int], List[int]]] = {}
        # the same per 15-minute slot, for the time split: [model turns, prompts, your prompts]
        self.qprofile: Dict[int, Dict[Tuple[int, int], List[int]]] = {}
        # Turn time per session and local day (the time split): [agent seconds in
        # turns, of which in pauses over LONG_GAP_SECONDS, words of your typed
        # prompts, words of replies to them, your prompts with no measured text
        # (not pasted), your prompts whose session logs no reply text, words of
        # your typed prompts over LONG_PROMPT_WORDS (part of the typed words)]
        self.tprofile: Dict[int, Dict[int, List[float]]] = {}
        # Your typed prompts per session: [epoch seconds, words (-1: counts only), seconds since the
        # session's last model output (-1: none)];
        # and the prompts of yours left out as not typed, per reason: [prompts, words]
        self.typed: Dict[int, List[List[int]]] = {}
        self.untyped: Dict[int, Dict[str, List[int]]] = {}
        self.human_ts: List[float] = []            # your prompts' times (work rhythm)
        self.month = defaultdict(Counter)          # 1..12 -> metric -> value
        self.week = defaultdict(Counter)           # (iso year, week) -> metric -> value
        self.weekday_prompts = [0] * 7
        self.models = defaultdict(Counter)         # model -> turns/tokens/classes
        self.model_quarter = defaultdict(Counter)  # (quarter, model) -> turns/tokens
        self.harness = defaultdict(Counter)
        self.harness_slots = defaultdict(set)
        self.harness_days = defaultdict(set)
        self.harness_tiers = defaultdict(Counter)
        self.month_tier_turns = defaultdict(Counter)  # (harness, local month 1-12) -> session tier -> model turns
        self.harness_range: Dict[str, List[float]] = {}
        self.harness_daily = Counter()             # (harness, local date) -> tokens
        self.harness_token_days = defaultdict(set)  # harness -> local dates with token turns
        self.by_source = defaultdict(Counter)      # (harness, source label) -> sessions/turns/tokens/prompts
        self.projects = defaultdict(Counter)
        self.project_days = defaultdict(set)
        self.skills = defaultdict(Counter)         # skill -> trigger counts
        self.manners = Counter()
        self.prompt_len = Counter()
        self.prompt_chars: List[int] = []          # your measured prompts' lengths (memory only)
        self.prompt_words: List[int] = []
        self.weekend_days = set()
        self.holiday_days = set()
        self.lunch_days = set()
        # Per-session records settled by finalize(), once each session's
        # opening, delegation depth and starter are known:
        # (session index, project, harness, prompt tuples by time, skills a prompt named)
        self.pending: List[Tuple[int, str, str, tuple, tuple]] = []
        self.pending_first: List[Tuple[int, str]] = []   # (session index, opening signature)
        self.finalized = False
        self.scheduled_sessions = 0
        self.repeat_openings = 0
        self.spawn_started = 0

    # -- feeding ---------------------------------------------------------
    def has_session(self, harness: str, key: str) -> bool:
        return (harness, key) in self.seen_sessions

    def add(self, batch: SessionBatch) -> None:
        if (batch.harness, batch.key) in self.seen_sessions:
            return
        win = self.window
        prompts = [p for p in batch.prompts if win.contains(p.ts)]
        turns = [t for t in batch.turns if win.contains(t.ts)]
        skills = [s for s in batch.skills if win.contains(s.ts)]
        spawns = [s for s in batch.spawns if win.contains(s.ts)]
        outside = (len(batch.prompts) - len(prompts)) + (len(batch.turns) - len(turns))
        self.dropped_outside_window += outside
        # Activity is a prompt or a model turn, everywhere: a session's start,
        # end, days and active time come only from these, and a session with
        # neither in the window (opened, never used) is not counted.
        stamps = [p.ts for p in prompts] + [t.ts for t in turns]
        if not stamps:
            return
        self.seen_sessions.add((batch.harness, batch.key))
        project = batch.project or "unlabeled folder"
        h = batch.harness

        # prompts wait for finalize(): it can re-label the opening (repeated
        # opening, spawn call) and only then knows the session's depth.
        index = len(self.sessions)
        prof: Dict[Tuple[int, int], List[int]] = {}
        self.profile[index] = prof
        qprof: Dict[Tuple[int, int], List[int]] = {}
        self.qprofile[index] = qprof
        for p in prompts:
            self.by_source[(h, p.src or batch.src)]["prompts"] += 1
            local = win.local(p.ts)
            prof.setdefault((local.toordinal(), clock_slot(local)), [0, 0, 0, 0])[2] += 1
            qprof.setdefault((local.toordinal(), quarter_slot(local)), [0, 0, 0])[1] += 1
        self.by_source[(h, batch.src)]["sessions"] += 1
        ordered = sorted(prompts, key=lambda p: p.ts)
        if ordered and ordered[0].sig:
            self.pending_first.append((index, ordered[0].sig))
        # unattended runs: the model turns after each prompt, before the next
        # one (a turn at a prompt's own time follows it). Turns before the
        # session's first prompt in the window, or in a session with none,
        # belong to no run. finalize() keeps the runs after your prompts.
        turn_ts = sorted(t.ts for t in turns)
        runs = [(bisect_left(turn_ts, ordered[i + 1].ts) if i + 1 < len(ordered) else len(turn_ts))
                - bisect_left(turn_ts, p.ts) for i, p in enumerate(ordered)]
        texts = sorted((x[0], x[1]) for x in batch.texts if win.contains(x[0]))
        replies = reply_words(ordered, texts) if texts else [-1] * len(ordered)
        acts = sorted(turn_ts + [x[0] for x in texts])
        # the pause before each prompt: since the session's last model output line
        gaps = []
        for p in ordered:
            i = bisect_left(acts, p.ts) - 1
            gaps.append(p.ts - acts[i] if i >= 0 else -1.0)
        records = tuple((p.ts, p.origin, p.measured, p.chars, p.words, p.thanks, p.corrections, p.apologies, p.pasted,
                         run, reply, p.source, p.opening, gap) for p, run, reply, gap in zip(ordered, runs, replies, gaps))
        tprof: Dict[int, List[float]] = {}
        self.tprofile[index] = tprof
        triggers = sorted(set([p.ts for p in prompts] + [s for s in batch.starts if win.contains(s)]))
        for start, secs, pause in turn_spans(triggers, acts):
            c = tprof.setdefault(win.local(start).toordinal(), [0.0, 0.0, 0, 0, 0, 0, 0])
            c[0] += secs
            c[1] += pause

        # model turns
        session_tokens = 0
        has_tokens = False
        for t in turns:
            self.turns += 1
            src = self.by_source[(h, t.src or batch.src)]
            src["turns"] += 1
            if t.tokens is not None:
                src["tokens"] += t.tokens.total()
                src["token_turns"] += 1
            local = win.local(t.ts)
            d = local.date()
            q = (local.month - 1) // 3 + 1
            iso = local.isocalendar()
            wk = (iso[0], iso[1])
            model = t.model or "model not logged"
            cell = prof.setdefault((d.toordinal(), clock_slot(local)), [0, 0, 0, 0])
            cell[0] += 1
            qprof.setdefault((d.toordinal(), quarter_slot(local)), [0, 0, 0])[0] += 1
            if t.tokens is not None:
                cell[1] += t.tokens.total()
            self.daily[d]["turns"] += 1
            self.month[local.month]["turns"] += 1
            self.month_tier_turns[(h, local.month)][batch.tier] += 1
            self.week[wk]["turns"] += 1
            self.models[model]["turns"] += 1
            self.model_quarter[(q, model)]["turns"] += 1
            self.harness[h]["turns"] += 1
            self.projects[project]["turns"] += 1
            if t.tokens is None:
                continue
            has_tokens = True
            self.token_turns += 1
            self.harness[h]["token_turns"] += 1
            self.models[model]["token_turns"] += 1
            tot = t.tokens.total()
            session_tokens += tot
            for cls, val in zip(TOKEN_CLASSES, t.tokens.as_tuple()):
                self.tokens[cls] += val
                self.models[model][cls] += val
            for cls in t.tokens.reported:
                self.token_reported[cls] += 1
            self.daily[d]["tokens"] += tot
            self.daily[d]["token_turns"] += 1
            for cls, val in zip(TOKEN_CLASSES, t.tokens.as_tuple()):
                self.daily[d]["tok_" + cls] += val
            self.harness_daily[(h, d)] += tot
            self.harness_token_days[h].add(d)
            self.month[local.month]["tokens"] += tot
            self.month[local.month]["token_turns"] += 1
            self.week[wk]["tokens"] += tot
            self.week[wk]["token_turns"] += 1
            self.projects[project]["token_turns"] += 1
            self.models[model]["tokens"] += tot
            self.model_quarter[(q, model)]["tokens"] += tot
            self.harness[h]["tokens"] += tot
            self.projects[project]["tokens"] += tot

        # skills: chunked re-reads of one skill within 10 minutes are one load.
        # A load a prompt named is yours only in a session you talk to, which
        # finalize() knows; it waits until then.
        last_load: Dict[str, float] = {}
        named = []
        for s in sorted(skills, key=lambda k: k.ts):
            prev = last_load.get(s.name)
            last_load[s.name] = s.ts
            if prev is not None and s.ts - prev < SKILL_RELOAD_SECONDS:
                continue
            self.skills[s.name]["loads"] += 1
            if s.trigger == "user":
                named.append(s.name)
            else:
                self.skills[s.name][s.trigger] += 1
        if records or named:
            self.pending.append((index, project, h, records, tuple(named)))

        for s in spawns:
            self.spawns.append((s.ts, batch.key, s.path))

        # activity spans, active time, harness/project days
        for ts in stamps:
            local = win.local(ts)
            d = local.date()
            if d not in self.day_first or ts < self.day_first[d]:
                self.day_first[d] = ts
            if d not in self.day_last or ts > self.day_last[d]:
                self.day_last[d] = ts
            self.harness_slots[h].add(int(ts // SLOT_SECONDS))
            self.harness_days[h].add(d)
            self.project_days[project].add(d)
        rng = self.harness_range.setdefault(h, [min(stamps), max(stamps)])
        rng[0] = min(rng[0], min(stamps))
        rng[1] = max(rng[1], max(stamps))
        self.harness[h]["sessions_" + batch.kind] += 1
        if turns and not prompts:
            self.harness[h]["sessions_no_prompt"] += 1
        self.harness_tiers[h][batch.tier] += 1
        self.projects[project]["sessions"] += 1

        best = max(runs, default=0)   # longest run after any prompt in this session
        first_origin = ordered[0].origin if ordered else "none"
        self.sessions.append(
            SessionSummary(
                harness=h,
                key=batch.key,
                kind=batch.kind,
                parent_key=batch.parent_key,
                provider_depth=batch.provider_depth,
                cwd=batch.cwd,
                project=project,
                tier=batch.tier,
                start=min(stamps),
                end=max(stamps),
                turns=len(turns),
                prompts=len(prompts),
                human_prompts=0,           # settled by finalize()
                first_origin=first_origin,
                started_by=batch.started_by,
                max_unattended=best,
                tokens=session_tokens,
            )
        )
        if has_tokens:
            self.harness[h]["sessions_with_tokens"] += 1

    def _count_prompt(self, p: tuple, origin: str, project: str, h: str, yours: bool,
                      index: Optional[int] = None) -> None:
        win = self.window
        self.prompts[origin] += 1
        self.harness[h]["prompts_" + origin] += 1
        self.projects[project]["prompts"] += 1
        local = win.local(p[P_TS])
        d = local.date()
        day = self.daily[d]
        day["prompts_all"] += 1
        self.hour_all[local.hour] += 1
        self.month[local.month]["prompts_all"] += 1
        if origin != "human" or not yours:
            return
        # your prompts: everything below uses only these
        self.prompts_yours += 1
        self.harness[h]["prompts_yours"] += 1
        day["prompts_yours"] += 1
        self.hour_human[local.hour] += 1
        self.month[local.month]["prompts_yours"] += 1
        self.weekday_prompts[local.weekday()] += 1
        self.human_ts.append(p[P_TS])
        if index is not None and index in self.tprofile:
            reason = typed_reason(p)
            if reason:
                u = self.untyped.setdefault(index, {}).setdefault(reason, [0, 0])
                u[0] += 1
                u[1] += p[P_WORDS] if p[P_MEASURED] else 0
            else:
                self.typed.setdefault(index, []).append([int(round(p[P_TS])), p[P_WORDS] if p[P_MEASURED] else -1,
                                                         int(round(p[P_GAP])) if p[P_GAP] >= 0 else -1])
            t = self.tprofile[index].setdefault(d.toordinal(), [0.0, 0.0, 0, 0, 0, 0, 0])
            if p[P_MEASURED]:
                t[2] += p[P_WORDS]
                if p[P_WORDS] > LONG_PROMPT_WORDS:
                    t[6] += p[P_WORDS]
            elif not p[P_PASTED]:
                t[4] += 1
            if p[P_REPLY] >= 0:
                t[3] += p[P_REPLY]
            else:
                t[5] += 1
        if index is not None and index in self.profile:
            cell = self.profile[index].get((d.toordinal(), clock_slot(local)))
            if cell is not None:
                cell[3] += 1
            qcell = self.qprofile.get(index, {}).get((d.toordinal(), quarter_slot(local)))
            if qcell is not None:
                qcell[2] += 1
        if local.weekday() >= 5:
            self.manners["weekend_prompts"] += 1
            self.weekend_days.add(d)
        if d in self.holidays:
            self.manners["holiday_prompts"] += 1
            self.holiday_days.add(d)
        if local.hour == 12:
            self.manners["lunch_prompts"] += 1
            self.lunch_days.add(d)
        if p[P_MEASURED]:
            self.manners["thanks"] += p[P_THANKS]
            self.manners["corrections"] += p[P_CORR]
            self.manners["apologies"] += p[P_APOL]
            self.manners["measured_prompts"] += 1
            self.prompt_len["chars"] += p[P_CHARS]
            self.prompt_len["words"] += p[P_WORDS]
            self.prompt_len["count"] += 1
            self.prompt_chars.append(p[P_CHARS])
            self.prompt_words.append(p[P_WORDS])
        elif p[P_PASTED]:
            self.manners["pasted_prompts"] += 1
        else:
            self.manners["unmeasured_prompts"] += 1

    def finalize(self, repeat_threshold: int = 4) -> None:
        """Settle who wrote each session's opening, link sessions, then count
        every prompt once its session's depth and starter are known.

        1. An opening repeated word for word (digits ignored) in >= threshold
           sessions is a scheduler's, not a person's.
        2. Delegation links: a session that opens right after another session
           ran an agent-start command in its folder was started by that agent.
        3. Your prompts are human prompts in depth-0 sessions (sessions you
           talk to). Human-looking prompts in sessions a scheduler started, and
           in sessions an agent started, are counted apart.
        """
        if self.finalized:
            return
        self.finalized = True
        sessions = self.sessions
        counts = Counter(sig for index, sig in self.pending_first if sessions[index].first_origin == "human")
        self.repeat_openings = sum(1 for c in counts.values() if c >= repeat_threshold)
        for index, sig in self.pending_first:
            s = sessions[index]
            if s.first_origin == "human" and counts[sig] >= repeat_threshold:
                s.first_origin = "automation"
                self.scheduled_sessions += 1
        link_sessions(self)
        for s in sessions:
            if s.first_origin == "human" and s.parent_link == "spawn-call":
                s.first_origin = "agent"
                self.spawn_started += 1
        for index, project, h, records, named in self.pending:
            s = sessions[index]
            yours = s.depth == 0
            started = None if yours else ("scheduler" if scheduler_started(s) else "agent")
            human = 0
            from .textsignals import REPEAT_OPENING
            opens = Counter(p[P_OPEN] for p in records if p[P_OPEN])
            for i, p in enumerate(records):
                if not p[P_SOURCE] and p[P_OPEN] and opens[p[P_OPEN]] >= REPEAT_OPENING:
                    p = p[:P_SOURCE] + ("repeated",) + p[P_SOURCE + 1:]   # a scheduled or cron prompt
                origin = s.first_origin if i == 0 else p[P_ORIGIN]
                self._count_prompt(p, origin, project, h, yours, index)
                if origin == "human":
                    human += 1
                    if started:
                        self.prompts_by_start[started] += 1
                    else:
                        s.max_run_yours = max(s.max_run_yours, p[P_RUN])
            s.human_prompts = human
            for name in named:
                # a skill a prompt named is your pick only in a session you talk to
                self.skills[name]["user" if yours else "agent"] += 1
        self.pending = []
        self.pending_first = []


# -- turn timing ---------------------------------------------------------

def typed_reason(p: tuple) -> str:
    """Why one of your prompts is left out of your typing time ("" = typed):
    the log names another source (scheduled, peer, system, watcher), it is a
    pasted document, or, with no source in the log, it is longer than
    TYPED_MAX_WORDS (taken as pasted or relayed). Counts-only prompts count as
    typed."""
    from .textsignals import TYPED_MAX_WORDS
    if p[P_SOURCE]:
        return p[P_SOURCE]
    if p[P_PASTED]:
        return "pasted"
    if p[P_MEASURED] and p[P_WORDS] > TYPED_MAX_WORDS:
        return "over %d words" % TYPED_MAX_WORDS
    return ""


def turn_spans(triggers: List[float], acts: List[float]) -> List[Tuple[float, float, float]]:
    """Model turns as the log times them: each turn runs from what started
    it (a prompt, or another input that starts the model) to the last model
    output before the next start; tool calls inside it count, the idle time
    after it does not. Output before the first start runs from its first line.
    Returns (start, seconds, seconds in pauses of LONG_GAP_SECONDS or more).
    Both lists sorted; output at a start's own time belongs to that turn."""
    out: List[Tuple[float, float, float]] = []
    opened = False
    run = -1
    start = last = pause = 0.0
    for a in acts:
        k = bisect_right(triggers, a) - 1
        if not opened or k != run:
            if opened:
                out.append((start, last - start, pause))
            opened, run = True, k
            start = triggers[k] if k >= 0 else a
            last, pause = start, 0.0
        if a - last >= LONG_GAP_SECONDS:
            pause += a - last
        last = max(last, a)
    if opened:
        out.append((start, last - start, pause))
    return out


def reply_words(ordered_prompts, texts: List[Tuple[float, int]]) -> List[int]:
    """Words of reply text after each prompt, before the next prompt."""
    times = [t for t, _ in texts]
    cum = [0]
    for _, w in texts:
        cum.append(cum[-1] + w)
    out = []
    for i, p in enumerate(ordered_prompts):
        lo = bisect_left(times, p.ts)
        hi = bisect_left(times, ordered_prompts[i + 1].ts) if i + 1 < len(ordered_prompts) else len(times)
        out.append(cum[max(hi, lo)] - cum[lo])
    return out


# -- delegation links ----------------------------------------------------

SPAWN_WINDOW_BEFORE = 15 * 60       # an agent-looking opening may start minutes after the command
SPAWN_WINDOW_TIGHT = 2 * 60          # a person-looking opening must follow the command closely
SPAWN_WINDOW_AFTER = 5


def link_sessions(acc: Accumulator) -> None:
    """Give every session a delegation depth.

    Depth 0: a session a person talks to. Provider subagents sit one level
    under their parent session. Any other session is linked to the closest
    earlier spawn call (a command such as `happyherd session create`,
    `codex exec` or `claude -p` run by another session) in the same folder:
    within 15 minutes when its opening came from an agent or scheduler, within
    2 minutes otherwise. Agent- or scheduler-started sessions that match no
    spawn call sit at depth 1.
    """
    by_key: Dict[str, SessionSummary] = {s.key: s for s in acc.sessions}
    spawns = []
    for ts, key, path in acc.spawns:
        parent = by_key.get(key)
        spawns.append((ts, key, path or (parent.cwd if parent else None)))
    spawns.sort(key=lambda t: t[0])
    parent_of: Dict[str, Optional[str]] = {}
    for s in acc.sessions:
        if s.kind == "subagent":
            parent_of[s.key] = s.parent_key
            s.parent_link = "provider" if s.parent_key in by_key else "unlinked"
            continue
        agentish = s.first_origin in ("agent", "automation") or s.started_by in ("agent", "automation")
        before = SPAWN_WINDOW_BEFORE if agentish else SPAWN_WINDOW_TIGHT
        best = None
        for ts, key, path in spawns:
            if ts > s.start + SPAWN_WINDOW_AFTER:
                break
            if ts < s.start - before or key == s.key:
                continue
            if not agentish and not (path and s.cwd):
                continue  # a person-looking session needs a folder match
            if path and s.cwd and _norm(path) != _norm(s.cwd):
                continue
            best = key  # spawns are sorted: keep the latest qualifying call
        parent_of[s.key] = best
        if best:
            s.parent_link = "spawn-call"
        else:
            s.parent_link = "unlinked" if agentish else "none"

    memo: Dict[str, int] = {}

    def depth(key: str, trail: Tuple[str, ...] = ()) -> int:
        if key in memo:
            return memo[key]
        s = by_key.get(key)
        parent = parent_of.get(key)
        if s is None:
            return 0
        if key in trail:
            return 1
        if parent is None or parent not in by_key:
            value = 0 if s.parent_link == "none" else 1
        else:
            value = depth(parent, trail + (key,)) + 1
        memo[key] = value
        return value

    for s in acc.sessions:
        s.depth = depth(s.key)


def _norm(path: str) -> str:
    return path.rstrip("/") or "/"


def max_concurrency(intervals: Iterable[Tuple[float, float]]) -> Tuple[int, Optional[float]]:
    """Most intervals open at one moment, and when that first happened."""
    points = []
    for start, end in intervals:
        points.append((start, 1))
        points.append((max(end, start) + 1e-6, -1))
    points.sort()
    cur = best = 0
    when = None
    for ts, delta in points:
        cur += delta
        if cur > best:
            best = cur
            when = ts
    return best, when
