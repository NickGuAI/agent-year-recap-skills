"""The archetype set. Each archetype has one rule over numbers in the recap.

score = how far the user's number is past the rule's threshold (1.0 = exactly
at it). The user gets the archetype with the highest score >= 1.0; ties go to
the earlier archetype in ARCHETYPES. With no qualifying rule the user is a
Steady Builder. The full table is rendered in references/archetypes.md.
"""

from __future__ import annotations

from typing import Callable, Dict, List, Optional


class Archetype:
    def __init__(self, key: str, name: str, tagline: str, rule: str, metric: str,
                 threshold: float, score: Callable[[Dict[str, Optional[float]]], Optional[float]]):
        self.key = key
        self.name = name
        self.tagline = tagline
        self.rule = rule
        self.metric = metric
        self.threshold = threshold
        self.score = score


def _ratio(key: str, threshold: float):
    def fn(f):
        v = f.get(key)
        return None if v is None else v / threshold
    return fn


def _fleet(f):
    share = f.get("delegated_turn_share")
    if share is None:
        return None
    s = share / 0.40
    prs = f.get("prs_merged")
    return min(s, prs / 50.0) if prs is not None else s


def _skillsmith(f):
    per_day = f.get("skill_loads_per_active_day")
    distinct = f.get("distinct_skills_loaded")
    if per_day is None or distinct is None:
        return None
    return min(per_day / 10.0, distinct / 40.0)


def _cache(f):
    rate, tokens = f.get("cache_rate"), f.get("tokens_total")
    if rate is None or not tokens or tokens < 1e9:
        return None
    return max(0.0, (rate - 0.90) / 0.05)


ARCHETYPES: List[Archetype] = [
    Archetype("fleet", "Agent Fleet Shipper", "You run a standing fleet: agents start agents, and the work ships.",
              "At least 40% of model turns ran in sessions an agent started, and (when GitHub is connected) 50+ pull requests merged.",
              "delegated_turn_share", 0.40, _fleet),
    Archetype("swarm", "Swarm Conductor", "Twelve agents at once is a normal afternoon.",
              "At least 12 agent- or scheduler-started sessions ran at the same moment.",
              "biggest_swarm", 12, _ratio("biggest_swarm", 12)),
    Archetype("after_hours", "After Hours", "The best ideas show up after 9 pm, and so do you.",
              "At least 30% of your prompts were sent between 21:00 and 03:59.",
              "late_share", 0.30, _ratio("late_share", 0.30)),
    Archetype("dawn", "Dawn Patrol", "First light, first prompt.",
              "At least 20% of your prompts were sent between 05:00 and 08:59.",
              "dawn_share", 0.20, _ratio("dawn_share", 0.20)),
    Archetype("marathon", "Marathon Runner", "One prompt, hundreds of steps, no hand-holding.",
              "One prompt led to at least 300 model turns before you spoke again.",
              "longest_unattended", 300, _ratio("longest_unattended", 300)),
    Archetype("sprint", "Sprint Shipper", "Quiet months, then a month that moves mountains.",
              "Your busiest month had at least 3x the turns of your typical month.",
              "busiest_vs_typical_month", 3, _ratio("busiest_vs_typical_month", 3)),
    Archetype("hopper", "Harness Hopper", "Right tool, right job, every time.",
              "At least 3 harnesses each took 10% or more of your active time.",
              "harnesses_over_10pct", 3, _ratio("harnesses_over_10pct", 3)),
    Archetype("skillsmith", "Skillsmith", "You teach your agents a trade, then let them work.",
              "On average 10+ skill loads per active day, across 40+ different skills.",
              "skill_loads_per_active_day", 10, _skillsmith),
    Archetype("metronome", "Metronome", "Show up, every day.",
              "Active on at least 85% of the days in the year so far.",
              "consistency", 0.85, _ratio("consistency", 0.85)),
    Archetype("weekend", "Weekend Warrior", "Saturdays are for shipping.",
              "At least 35% of your prompts were sent on weekends.",
              "weekend_share", 0.35, _ratio("weekend_share", 0.35)),
    Archetype("hands_on", "Hands-On Pilot", "You keep a hand on the wheel.",
              "At least 15 of your own prompts per 100 model turns.",
              "hands_on_intensity", 0.15, _ratio("hands_on_intensity", 0.15)),
    Archetype("cache", "Cache Whisperer", "Your context is warm before you ask.",
              "Cache reads were at least 95% of input tokens, over 1B+ tokens.",
              "cache_rate", 0.95, _cache),
    Archetype("polite", "Polite Pioneer", "Please and thank you, even to a model.",
              "At least 15 thank-yous per 100 prompts.",
              "thanks_per_100", 15, _ratio("thanks_per_100", 15)),
]

DEFAULT = Archetype("steady", "Steady Builder", "Consistent, curious, building.",
                    "Assigned when no other rule is met.", "none", 0, lambda f: 1.0)


def choose(features: Dict[str, Optional[float]]) -> Dict[str, object]:
    scored = []
    for arch in ARCHETYPES:
        try:
            s = arch.score(features)
        except (TypeError, ZeroDivisionError):
            s = None
        scored.append((arch, s))
    qualified = [(a, s) for a, s in scored if s is not None and s >= 1.0]
    winner, wscore = max(qualified, key=lambda t: t[1]) if qualified else (DEFAULT, 1.0)
    # max() keeps the first of equal scores, i.e. the earlier archetype.
    runner = sorted([(a, s) for a, s in qualified if a is not winner], key=lambda t: -t[1])
    return {
        "key": winner.key,
        "name": winner.name,
        "tagline": winner.tagline,
        "rule": winner.rule,
        "metric": winner.metric,
        "value": features.get(winner.metric),
        "threshold": winner.threshold,
        "score": round(wscore, 2),
        "runners_up": [{"key": a.key, "name": a.name, "score": round(s, 2)} for a, s in runner[:2]],
        "all": [
            {"key": a.key, "name": a.name, "rule": a.rule, "metric": a.metric,
             "value": features.get(a.metric), "threshold": a.threshold,
             "score": None if s is None else round(s, 2), "qualified": s is not None and s >= 1.0}
            for a, s in scored
        ],
        "how": "highest score >= 1.0 wins (score = your number / the rule's threshold); ties go to the earlier archetype",
    }
