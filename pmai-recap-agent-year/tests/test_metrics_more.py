"""Metric definitions on made-up batches fed straight into an Accumulator."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))

from agent_recap import metrics  # noqa: E402
from agent_recap.core import (YOURS_BASIS, Accumulator, Prompt, SessionBatch, SkillLoad, SpawnCall,  # noqa: E402
                              Tokens, Turn, Window, parse_ts)

REPORTS = [{"name": "alpha", "label": "Alpha", "status": "ok"},
           {"name": "beta", "label": "Beta", "status": "ok"}]


def T(iso: str) -> float:
    return parse_ts(iso + "Z")


def P(iso, origin="human", chars=10, words=2, thanks=0, sig=None, measured=True, pasted=False):
    return Prompt(ts=T(iso), origin=origin, measured=measured, chars=chars, words=words, thanks=thanks,
                  sig=sig, pasted=pasted)


def turns(iso, n, step=1):
    start = T(iso)
    return [Turn(ts=start + i * step, model="m", tokens=Tokens(1, 0, 0, 0, 0)) for i in range(1, n + 1)]


def batch(harness, key, prompts=(), turn_list=(), **kw):
    b = SessionBatch(harness, key, **kw)
    b.prompts = list(prompts)
    b.turns = list(turn_list)
    return b


def new_acc():
    return Accumulator(Window(2026, "UTC", "2026-12-11"))


def build(acc):
    return metrics.build(acc, REPORTS, [], {}, 0, "test box", "US")["panels"]


class UnattendedRuns(unittest.TestCase):
    def test_no_run_before_the_first_prompt(self):
        acc = new_acc()
        # 10 turns before the first prompt, then 3 after it
        acc.add(batch("alpha", "s1", [P("2026-06-01T10:00:00")],
                      turns("2026-06-01T09:00:00", 10) + turns("2026-06-01T10:00:00", 3)))
        # a session with 50 turns and no prompt at all
        acc.add(batch("alpha", "s2", (), turns("2026-06-02T09:00:00", 50)))
        # its only prompt falls before the window: no prompt in the window
        acc.add(batch("beta", "s3", [P("2025-12-31T23:00:00")], turns("2026-01-01T00:00:00", 40)))
        P_ = build(acc)
        by_key = {s.key: s.max_unattended for s in acc.sessions}
        self.assertEqual(by_key, {"s1": 3, "s2": 0, "s3": 0})
        self.assertEqual(P_["craft"]["longest_unattended"]["value"], 3)

    def test_only_runs_after_your_prompts(self):
        acc = new_acc()
        # a session you talk to: your prompt, 4 turns, then a relayed agent
        # message and 30 turns, then your prompt again and 6 turns
        acc.add(batch("alpha", "you", [P("2026-06-01T10:00:00"), P("2026-06-01T11:00:00", origin="agent"),
                                       P("2026-06-01T12:00:00")],
                      turns("2026-06-01T10:00:00", 4) + turns("2026-06-01T11:00:00", 30)
                      + turns("2026-06-01T12:00:00", 6)))
        # four scheduled runs (same opening) of 50 turns: a scheduler's prompt
        for i in range(4):
            acc.add(batch("beta", f"cron-{i}", [P(f"2026-06-0{i + 2}T03:00:00", sig="same")],
                          turns(f"2026-06-0{i + 2}T03:00:00", 50)))
        # a provider subagent working 80 turns on its brief
        acc.add(batch("alpha", "sub", [P("2026-06-01T10:01:00", origin="agent")],
                      turns("2026-06-01T10:01:00", 80), kind="subagent", parent_key="you"))
        L = build(acc)["craft"]["longest_unattended"]
        self.assertEqual(L["value"], 6)                  # not 30 (agent message), 50 (scheduler) or 80 (subagent)
        self.assertEqual(L["after_any_prompt"], 80)
        self.assertEqual(L["harness"], "Alpha")
        runs = {s.key: (s.max_unattended, s.max_run_yours) for s in acc.sessions}
        self.assertEqual(runs["you"], (30, 6))
        self.assertEqual(runs["cron-0"], (50, 0))
        self.assertEqual(runs["sub"], (80, 0))

    def test_turn_at_a_prompts_time_follows_it(self):
        acc = new_acc()
        t0 = T("2026-06-01T10:00:00")
        b = batch("alpha", "s", [P("2026-06-01T10:00:00"), P("2026-06-01T10:00:05")],
                  [Turn(ts=t0, model="m"), Turn(ts=t0 + 1, model="m"), Turn(ts=t0 + 5, model="m"),
                   Turn(ts=t0 + 6, model="m"), Turn(ts=t0 + 7, model="m")])
        acc.add(b)
        build(acc)
        self.assertEqual((acc.sessions[0].max_unattended, acc.sessions[0].max_run_yours), (3, 3))

    def test_sessions_no_prompt(self):
        acc = new_acc()
        acc.add(batch("alpha", "a1", [P("2026-06-01T10:00:00")], turns("2026-06-01T10:00:00", 2)))
        acc.add(batch("alpha", "a2", (), turns("2026-06-01T11:00:00", 5)))
        acc.add(batch("alpha", "a3", [P("2026-06-01T12:00:00")], ()))           # prompt, no turns: not counted
        acc.add(batch("beta", "b1", [P("2025-12-30T10:00:00")], turns("2026-02-01T10:00:00", 1)))
        acc.add(batch("beta", "b2", (), turns("2026-02-02T10:00:00", 1)))
        self.assertEqual(acc.harness["alpha"]["sessions_no_prompt"], 1)
        self.assertEqual(acc.harness["beta"]["sessions_no_prompt"], 2)
        rows = {r["name"]: r for r in build(acc)["harnesses"]["rows"]}
        self.assertEqual(rows["alpha"]["sessions_no_prompt"], 1)
        self.assertEqual(rows["beta"]["sessions_no_prompt"], 2)


class YourPromptsBasis(unittest.TestCase):
    """Your prompts are human prompts in depth-0 sessions; the rest is counted apart."""

    @classmethod
    def setUpClass(cls):
        acc = new_acc()
        # A session you talk to: two prompts at 10:00 and 10:30, one skill you named,
        # and an agent-start command at 10:31 for folder /w/b.
        you = batch("alpha", "you-1", [P("2026-06-02T10:00:00", thanks=1, chars=50),
                                       P("2026-06-02T10:30:00", chars=60)],
                    turns("2026-06-02T10:00:00", 4), cwd="/w/a")
        you.skills = [SkillLoad(ts=T("2026-06-02T10:00:02"), name="helper", trigger="user")]
        you.spawns = [SpawnCall(ts=T("2026-06-02T10:31:00"), path="/w/b")]
        acc.add(you)
        # Four scheduled runs with the same opening at 03:00; one has a
        # person-looking follow-up at 04:00 (kind words, long text) and names a skill.
        for i in range(4):
            b = batch("alpha", f"sched-{i}", [P(f"2026-06-0{i + 3}T03:00:00", sig="same-opening", chars=80)],
                      turns(f"2026-06-0{i + 3}T03:00:00", 2), cwd="/w/s")
            if i == 0:
                b.prompts.append(P("2026-06-03T04:00:00", thanks=2, chars=9000, words=1500))
                b.skills = [SkillLoad(ts=T("2026-06-03T04:00:05"), name="helper", trigger="user")]
            acc.add(b)
        # The log says a scheduler started this one.
        acc.add(batch("alpha", "cron-1", [P("2026-06-10T05:00:00", thanks=1)], turns("2026-06-10T05:00:00", 1),
                      started_by="automation"))
        # A worker the depth-0 session opened (person-looking opening, then a follow-up).
        acc.add(batch("alpha", "worker", [P("2026-06-02T10:31:30"), P("2026-06-02T10:40:00", thanks=3)],
                      turns("2026-06-02T10:31:30", 2), cwd="/w/b"))
        # A provider subagent: the agent's brief, and a made-up human-origin message.
        acc.add(batch("alpha", "sub-1", [P("2026-06-02T10:35:00", origin="agent"), P("2026-06-02T10:36:00")],
                      turns("2026-06-02T10:35:00", 2), kind="subagent", parent_key="you-1"))
        cls.acc = acc
        cls.P = build(acc)

    def test_split_by_session_origin(self):
        T_ = self.P["totals"]
        self.assertEqual(T_["prompts_yours"]["value"], 2)
        self.assertEqual(T_["prompts_yours"]["bound"], "upper")
        self.assertEqual(T_["prompts_in_scheduler_sessions"]["value"], 2)   # sched-0 follow-up, cron-1
        self.assertEqual(T_["prompts_in_agent_sessions"]["value"], 2)       # worker follow-up, sub-1 message
        self.assertEqual(T_["prompts_scheduled"]["value"], 4)
        self.assertEqual(T_["spawned_openings"]["value"], 1)
        for key in ("prompts_yours", "prompts_in_scheduler_sessions", "prompts_in_agent_sessions"):
            self.assertTrue(T_[key]["how"])
        acc = self.acc
        self.assertEqual(acc.prompts["human"], 2 + 2 + 2)
        self.assertEqual(acc.pending, [])                                   # compact records dropped

    def test_clock_and_manners_use_only_your_prompts(self):
        C, M = self.P["clock"], self.P["manners"]
        self.assertEqual(C["basis"], YOURS_BASIS)
        self.assertEqual(M["basis"], YOURS_BASIS)
        self.assertEqual(YOURS_BASIS, "your prompts in sessions you talk to")
        self.assertEqual(C["hours"][10], 2)
        self.assertEqual(sum(C["hours"]), 2)                                # 03:00, 04:00, 05:00 left out
        self.assertEqual(M["thanks"]["value"], 1)
        self.assertEqual(M["measured_prompts"]["value"], 2)
        self.assertEqual(sorted(self.acc.human_ts), [T("2026-06-02T10:00:00"), T("2026-06-02T10:30:00")])

    def test_counts_built_on_your_prompts(self):
        P_ = self.P
        jun = P_["months"]["series"][5]
        self.assertEqual(jun["prompts"], 2)
        self.assertEqual(P_["headline"]["daily_pace"]["prompts"], 2)
        self.assertEqual(P_["records"]["most_prompts_day"]["value"], 2)
        self.assertEqual(P_["records"]["most_prompts_day"]["on"], "2026-06-02")
        self.assertEqual(P_["records"]["long_prompt_p99"]["longest_under_cutoff"], 60)   # 9,000 in a scheduled run left out
        self.assertEqual(P_["fun"]["words"]["value"], 4)
        rows = {r["name"]: r for r in P_["harnesses"]["rows"]}
        self.assertEqual(rows["alpha"]["prompts"], 2)

    def test_skill_named_outside_your_sessions_is_not_yours(self):
        C = self.P["craft"]
        self.assertEqual(C["skill_loads"]["value"], 2)
        self.assertEqual(C["loads_by_you"]["value"], 1)
        self.assertEqual(C["loads_by_agent"]["value"], 1)


class SubagentsInADay(unittest.TestCase):
    def test_provider_and_spawn_linked_only(self):
        acc = new_acc()
        parent = batch("alpha", "p", [P("2026-07-01T09:00:00")], turns("2026-07-01T09:00:00", 2), cwd="/w/a")
        parent.spawns = [SpawnCall(ts=T("2026-07-01T09:31:00"), path="/w/c")]
        acc.add(parent)
        for i, minute in enumerate((10, 20)):
            acc.add(batch("alpha", f"sub-{i}", [P(f"2026-07-01T09:{minute}:00", origin="agent")],
                          turns(f"2026-07-01T09:{minute}:00", 1), kind="subagent", parent_key="p"))
        acc.add(batch("alpha", "orphan", [P("2026-07-01T09:40:00", origin="agent")],
                      turns("2026-07-01T09:40:00", 1), kind="subagent", parent_key="gone"))
        acc.add(batch("alpha", "spawned", [P("2026-07-01T09:31:30")], turns("2026-07-01T09:31:30", 1), cwd="/w/c"))
        # Five scheduled runs the next day: depth 1, but not subagents
        for i in range(5):
            acc.add(batch("beta", f"run-{i}", [P(f"2026-07-02T0{i}:00:00", sig="nightly", chars=80)],
                          turns(f"2026-07-02T0{i}:00:00", 1)))
        R = build(acc)["records"]["most_subagents_day"]
        self.assertEqual((R["value"], R["on"], R["provider"], R["spawn_linked"]), (3, "2026-07-01", 2, 1))
        self.assertIn("provider subagents", R["how"])
        self.assertIn("spawn-call", R["how"])


class PromptLengthPercentile(unittest.TestCase):
    def test_p99_of_your_measured_prompts(self):
        acc = new_acc()
        base = T("2026-08-01T08:00:00")
        prompts = [Prompt(ts=base + 60 * i, chars=i, words=2 * i) for i in range(1, 101)]
        prompts.append(Prompt(ts=base + 60 * 200, measured=False, pasted=True, chars=30000))
        acc.add(batch("alpha", "you", prompts, turns("2026-08-01T08:00:00", 3)))
        # long prompt in a session a scheduler started: not yours
        acc.add(batch("alpha", "sched", [P("2026-08-02T08:00:00", chars=15000)], turns("2026-08-02T08:00:00", 1),
                      started_by="automation"))
        R = build(acc)["records"]
        self.assertNotIn("longest_prompt", R)
        L = R["long_prompt_p99"]
        self.assertEqual(L["value"], 99)                # (100 - 1) x 0.99 = 98.01 -> 99.01 -> 99
        self.assertEqual(L["unit"], "characters")
        self.assertEqual(L["words_p99"], 198)
        self.assertEqual(L["longest_under_cutoff"], 100)
        self.assertEqual(L["pasted_documents"], 1)
        self.assertIn("1 in 100", L["how"])

    def test_no_measured_prompts(self):
        acc = new_acc()
        acc.add(batch("alpha", "x", (), turns("2026-08-01T08:00:00", 3)))
        L = build(acc)["records"]["long_prompt_p99"]
        self.assertIsNone(L["value"])
        self.assertEqual(L["longest_under_cutoff"], 0)


class BoundsAndTiers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        acc = new_acc()
        q1 = batch("alpha", "q1", [P("2026-02-01T10:00:00")], turns("2026-02-01T10:00:00", 4))
        q1.skills = [SkillLoad(ts=T("2026-02-01T10:00:02"), name="helper", trigger="user")]
        acc.add(q1)
        acc.add(batch("alpha", "q4", [P("2026-11-01T10:00:00")], turns("2026-11-01T10:00:00", 12)))
        # March: alpha native 3 turns, alpha archive 2, beta native 1
        acc.add(batch("alpha", "m-n", [P("2026-03-05T10:00:00")], turns("2026-03-05T10:00:00", 3)))
        acc.add(batch("alpha", "m-a", [P("2026-03-06T10:00:00")],
                      [Turn(ts=T("2026-03-06T10:00:0%d" % i)) for i in (1, 2)], tier="archive"))
        acc.add(batch("beta", "m-b", [P("2026-03-07T10:00:00")], turns("2026-03-07T10:00:00", 1)))
        cls.acc = acc
        cls.P = build(acc)

    def test_bound_marks(self):
        P_ = self.P
        self.assertEqual(P_["craft"]["loads_by_you"]["value"], 1)
        self.assertEqual(P_["craft"]["loads_by_you"]["bound"], "upper")
        shifts = {s["quarter"]: s for s in P_["focus"]["shifts"]}
        self.assertEqual(shifts["Q1"]["turns_per_prompt"], round(10 / 4, 1))
        for s in shifts.values():
            self.assertEqual(s["turns_per_prompt_bound"], "lower")
            self.assertEqual(s["human_prompts_bound"], "upper")
        self.assertEqual(shifts["Q1"]["turns_bound"], "lower")              # holds an archive session
        self.assertIsNone(shifts["Q4"]["turns_bound"])
        leash = [d for d in P_["focus"]["drafts"] if d["title"] == "Longer leashes"]
        self.assertTrue(leash and "at least" in leash[0]["text"])

    def test_month_tier_turns(self):
        acc = self.acc
        self.assertEqual(dict(acc.month_tier_turns[("alpha", 3)]), {"native": 3, "archive": 2})
        self.assertEqual(dict(acc.month_tier_turns[("beta", 3)]), {"native": 1})
        series = self.P["months"]["series"]
        self.assertEqual(series[2]["tiers"], {"archive": 2, "native": 4})
        self.assertEqual(series[1]["tiers"], {"native": 4})
        self.assertEqual(series[0]["tiers"], {})


class HistoryOnlyTokens(unittest.TestCase):
    def test_history_sessions_make_tokens_a_lower_bound(self):
        acc = new_acc()
        # every model turn reports tokens: on their own, no bound
        acc.add(batch("alpha", "a1", [P("2026-03-02T10:00:00")], turns("2026-03-02T10:00:00", 3), project="demo"))
        acc.add(batch("alpha", "a2", [P("2026-05-02T10:00:00")], turns("2026-05-02T10:00:00", 2), project="other"))
        clean = build(acc)
        self.assertIsNone(clean["headline"]["tokens_total"].get("bound"))
        # a session known only from a prompt history (no turns, no tokens) in March
        acc2 = new_acc()
        acc2.add(batch("alpha", "a1", [P("2026-03-02T10:00:00")], turns("2026-03-02T10:00:00", 3), project="demo"))
        acc2.add(batch("alpha", "a2", [P("2026-05-02T10:00:00")], turns("2026-05-02T10:00:00", 2), project="other"))
        acc2.add(batch("beta", "h1", [P("2026-03-02T09:00:00"), P("2026-03-02T09:30:00")], (), tier="history",
                       project="demo"))
        P_ = build(acc2)
        self.assertEqual(P_["headline"]["tokens_total"]["bound"], "lower")
        series = P_["months"]["series"]
        self.assertEqual(series[2]["tokens_bound"], "lower")       # March holds the history session
        self.assertIsNone(series[4]["tokens_bound"])               # May does not
        self.assertEqual(P_["records"]["top_token_day"]["value"], "2026-03-02")
        self.assertEqual(P_["records"]["top_token_day"]["tokens_bound"], "lower")
        self.assertEqual(P_["projects"]["busiest_week_tokens"]["tokens_bound"], "lower")
        rows = {r["name"]: r for r in P_["projects"]["rows"]}
        self.assertEqual(rows["demo"]["tokens_bound"], "lower")
        self.assertIsNone(rows["other"]["tokens_bound"])


if __name__ == "__main__":
    unittest.main()
