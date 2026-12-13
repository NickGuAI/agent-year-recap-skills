"""Coverage tiers, gap wording and month flags on a made-up accumulator."""

from __future__ import annotations

import datetime as dt
import sys
import unittest
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))

from agent_recap import coverage  # noqa: E402
from agent_recap.core import Window  # noqa: E402

WINDOW = Window(2026, "UTC", until="2026-12-11")


def ts(month: int, day: int = 15, hour: int = 12) -> float:
    return dt.datetime(2026, month, day, hour, tzinfo=dt.timezone.utc).timestamp()


def session(harness, tier, month, day=15, end_month=None, end_day=None):
    start = ts(month, day)
    end = ts(end_month or month, end_day or day, 13)
    return SimpleNamespace(harness=harness, tier=tier, start=start, end=end)


def fake_acc(sessions, month_tier_turns=None, harness=None):
    acc = SimpleNamespace(
        sessions=sessions,
        harness=harness or {},
        by_source={("codex", "local"): Counter(sessions=3, turns=10, tokens=500, token_turns=8, prompts=4)},
        token_turns=8, turns=10, repeat_openings=0, dropped_outside_window=0)
    if month_tier_turns is not None:
        acc.month_tier_turns = {k: Counter(v) for k, v in month_tier_turns.items()}
    return acc


def reports(*names):
    labels = {"codex": "Codex", "claude-code": "Claude Code", "grok": "Grok Build", "gemini-cli": "Gemini CLI"}
    return [{"name": n, "label": labels[n], "feeds": None, "status": "ok", "sessions": 1, "files": 1,
             "unreadable": 0, "first": None, "last": None, "notes": []} for n in names]


def cell(cov, name, month):
    row = next(r for r in cov["months"] if r["name"] == name)
    return row["months"][month - 1]


class MonthTiers(unittest.TestCase):
    def setUp(self):
        self.acc = fake_acc(
            [session("codex", "native", m) for m in (6, 9, 10)] + [session("codex", "archive", m) for m in (7, 8, 11)],
            {("codex", 6): {"native": 600, "archive": 400},
             ("codex", 7): {"native": 100, "archive": 900},
             ("codex", 8): {"native": 3, "archive": 97},
             ("codex", 9): {"native": 50, "archive": 50},
             ("codex", 10): {"native": 30, "archive": 30, "counts": 40},
             ("codex", 11): {"native": 3, "archive": 97}})
        self.cov = coverage.build_coverage(self.acc, reports("codex"), WINDOW, "test box", "backups on S3")

    def test_tier_by_share_of_turns(self):
        self.assertEqual(cell(self.cov, "codex", 6)["tier"], "native")          # 60% native
        self.assertEqual(cell(self.cov, "codex", 9)["tier"], "native")          # exactly half is native
        jul = cell(self.cov, "codex", 7)
        self.assertEqual((jul["tier"], jul["label"], jul["share"], jul["basis"]), ("archive", "mostly archive", 0.9, "turns"))
        oct_ = cell(self.cov, "codex", 10)                                      # largest non-native share wins
        self.assertEqual((oct_["tier"], oct_["label"]), ("counts", "counts only"))
        self.assertIsNone(cell(self.cov, "codex", 1)["tier"])

    def test_gap_wording_groups_consecutive_months(self):
        gaps = self.cov["gaps"]
        self.assertIn("Codex: Jul–Aug 90–97% archive (no token counts)", gaps)
        self.assertIn("Codex: Oct 40% counts only (no token counts)", gaps)
        self.assertIn("Codex: Nov 97% archive (no token counts)", gaps)
        self.assertFalse(any("Jun" in g or "Sep" in g for g in gaps), gaps)
        self.assertIn("Missing: Codex: Jul–Aug", self.cov["line"])
        self.assertEqual(self.cov["backup_hint"], "backups on S3")

    def test_output_keys_kept(self):
        self.assertEqual(set(self.cov), {"line", "sources", "sources_how", "harnesses", "months", "gaps",
                                         "tokens_measured_turns", "turns", "scheduled_openings",
                                         "dropped_outside_window", "backup_hint"})
        for needle in ("Machine: test box.", "Harnesses: Codex (2026-06-15 to 2026-11-15)", "Dates: 2026-01-01 to 2026-12-11 (UTC)",
                       "Tokens measured on 8 of 10 model turns"):
            self.assertIn(needle, self.cov["line"])
        self.assertEqual(self.cov["sources"][0]["turns_with_tokens"], 8)

    def test_share_never_rounds_to_all_or_nothing(self):
        line = coverage.gap_line("Codex", [{"month": 8, "tier": "archive", "share": 0.997, "basis": "turns"}])
        self.assertEqual(line, "Codex: Aug 99% archive (no token counts)")


class Warnings(unittest.TestCase):
    def test_no_prompt_sessions(self):
        acc = fake_acc([session("codex", "native", 10)], {("codex", 10): {"native": 10}},
                       harness={"codex": Counter(sessions_no_prompt=5213), "grok": Counter(sessions_no_prompt=0),
                                "gemini-cli": Counter(sessions_no_prompt=1)})
        cov = coverage.build_coverage(acc, reports("codex", "grok", "gemini-cli"), WINDOW, "box", "")
        self.assertIn("Codex: 5,213 sessions have model turns but no prompt read", cov["gaps"])
        self.assertTrue(any(g.endswith(": 1 session has model turns but no prompt read") for g in cov["gaps"]))
        self.assertFalse(any(g.startswith("Grok") for g in cov["gaps"]))

    def test_leading_history_months_and_dates(self):
        sessions = ([session("claude-code", "history", 1, day=2), session("claude-code", "history", 2)]
                    + [session("claude-code", "native", m) for m in (5, 6)]
                    + [session("claude-code", "stats", 7)])
        acc = fake_acc(sessions, {("claude-code", 5): {"native": 40}, ("claude-code", 6): {"native": 10, "archive": 5},
                                  ("claude-code", 7): {"stats": 3}})
        reps = reports("claude-code")
        cov = coverage.build_coverage(acc, reps, WINDOW, "box", "")
        jan = cell(cov, "claude-code", 1)
        self.assertEqual((jan["tier"], jan["label"], jan["basis"]), ("history", "history only (prompt counts)", "sessions"))
        self.assertIn("Claude Code: Jan–Feb 100% history only (share of sessions; prompt counts from its prompt history; no transcripts)",
                      cov["gaps"])
        self.assertIn("Claude Code: no sessions found for Mar, Apr", cov["gaps"])
        self.assertEqual(cell(cov, "claude-code", 7)["label"], "stats only (tokens)")
        self.assertIn("Claude Code: Jul 100% stats only (daily token totals from its stats cache; no transcripts)", cov["gaps"])
        self.assertEqual(reps[0]["first"], "2026-01-02")             # first prompt or turn, prompt history included
        self.assertIn("Claude Code (2026-01-02 to 2026-07-15)", cov["line"])

    def test_without_turn_tiers_falls_back_to_sessions(self):
        acc = fake_acc([session("codex", "archive", 8), session("codex", "archive", 8), session("codex", "native", 8)])
        cov = coverage.build_coverage(acc, reports("codex"), WINDOW, "box", "")
        aug = cell(cov, "codex", 8)
        self.assertEqual((aug["tier"], aug["basis"], aug["sessions"]), ("archive", "sessions", 3))
        self.assertIn("Codex: Aug 67% archive (share of sessions; no token counts)", cov["gaps"])

    def test_string_month_keys(self):
        acc = fake_acc([session("codex", "archive", 8)], {("codex", "2026-08"): {"archive": 9, "native": 1}})
        self.assertEqual(coverage.harness_months(acc, WINDOW)["codex"][7]["tier"], "archive")


class MonthFlags(unittest.TestCase):
    def test_weighted_by_turns_over_harnesses(self):
        acc = fake_acc(
            [session("claude-code", "history", 1), session("codex", "native", 6), session("codex", "archive", 8),
             session("claude-code", "native", 8)],
            {("codex", 6): {"native": 500},
             ("codex", 8): {"archive": 970, "native": 30},
             ("claude-code", 8): {"native": 200},
             ("claude-code", 9): {"native": 900},
             ("codex", 9): {"archive": 100}})
        flags = coverage.month_flags(acc, WINDOW, {"codex": "Codex", "claude-code": "Claude Code"})
        self.assertEqual(sorted(flags), list(range(1, 13)))
        self.assertEqual(flags[6]["tier"], "native")
        self.assertEqual(flags[6]["archive_share"], 0.0)
        aug = flags[8]
        self.assertEqual((aug["tier"], aug["label"], aug["basis"]), ("archive", "mostly archive", "turns"))
        self.assertEqual(aug["archive_share"], round(970 / 1200, 4))
        self.assertEqual(aug["not_native"], ["Codex: mostly archive"])
        sep = flags[9]                                               # one harness's archive month in a native month
        self.assertEqual(sep["tier"], "native")
        self.assertEqual(sep["archive_share"], 0.1)
        self.assertEqual(sep["not_native"], ["Codex: mostly archive"])
        jan = flags[1]                                               # prompt history only: no turns, tiered by sessions
        self.assertEqual((jan["tier"], jan["basis"], jan["archive_share"]), ("history", "sessions", 0.0))
        self.assertEqual(flags[3], {"tier": None, "label": None, "share": None, "archive_share": None,
                                    "native_share": None, "basis": None, "not_native": []})


if __name__ == "__main__":
    unittest.main()
