"""Your time vs theirs (panel 20) on made-up rows: your hours beside agent-hours
as shares of the work (the headline), per month, and the share of active
half-hours with a prompt of yours (second).
The browser half runs when Node, Playwright and Chrome are on the machine."""

from __future__ import annotations

import copy
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILL = HERE.parent
sys.path.insert(0, str(SKILL / "scripts"))
sys.path.insert(0, str(HERE))

import validate_metrics  # noqa: E402
from agent_recap import charts, render  # noqa: E402
from test_recap import build_home, run_collect  # noqa: E402

META = {"year": 2026, "tz": "UTC", "from": "2026-01-01", "to": "2026-03-31", "harness_labels": {}}


def row(n, depth, cells):
    return {"n": n, "harness": "x", "project": "alpha", "kind": "main" if depth == 0 else "subagent", "depth": depth,
            "started_by": "you" if depth == 0 else "agent", "turns": sum(c[2] for c in cells),
            "tokens": sum(c[3] for c in cells), "prompts": sum(c[4] for c in cells),
            "your_prompts": sum(c[5] for c in cells), "cells": cells}


# cells: [day, slot, turns, tokens, prompts, your_prompts]
ROWS = [
    row(0, 0, [[0, 20, 3, 100, 1, 1],      # Jan 1 10:00: your prompt and agent turns -> yours
               [0, 21, 2, 50, 0, 0],       # Jan 1 10:30: turns, no prompt of yours -> agents alone
               [31, 10, 1, 10, 1, 1],      # Feb 1 05:00: yours
               [40, 3, 0, 5, 0, 0]]),      # no turn and no prompt: not active
    row(1, 1, [[0, 20, 5, 100, 0, 0],      # same half-hour as session 0: once for the clock, twice for agent-hours
               [0, 21, 4, 10, 0, 0],
               [0, 22, 2, 10, 1, 0],       # an agent's prompt with turns -> agents alone
               [32, 5, 0, 0, 1, 0]]),      # an agent's prompt only, no turn -> other
]


class UnloggedAgentWork(unittest.TestCase):
    """Prompt-history rows keep typed prompts but no turns: the agent work
    after them is missing, so your share is an upper bound."""

    def test_history_only_half_hours_are_flagged_and_bound_the_shares(self):
        hist = dict(row(5, 0, [[33, 8, 0, 0, 1, 1],    # Feb 3 04:00: your prompt, history only -> not logged
                               [0, 20, 0, 0, 1, 1]]),  # Jan 1 10:00: shares a half-hour with a logged session
                    tier="history")
        t = charts.time_split(copy.deepcopy(ROWS) + [hist], META)
        self.assertEqual(t["you_unlogged_hours"]["slots"], 1)
        self.assertEqual(t["you_share"]["bound"], "upper")
        self.assertEqual(t["agents_alone_share"]["bound"], "lower")
        feb = [m for m in t["months"] if m["month"] == "Feb"][0]
        jan = [m for m in t["months"] if m["month"] == "Jan"][0]
        self.assertEqual((feb["unlogged"], feb["unlogged_share"]), (1, 0.5))
        self.assertNotIn("unlogged", jan)
        # 3 yours (1 not logged) of 6 active; logged rest: 2 agents-alone per 2 yours -> 3 / (6 + 1) = 0.4286
        self.assertEqual(t["you_share_estimate"]["value"], 0.4286)
        self.assertEqual(t["you_share_estimate"]["points_high"], 7.1)
        # the work split: 3 of your half-hours (one not logged) beside 6 agent half-hours
        self.assertEqual((t["you_work_share"]["value"], t["you_work_share"]["bound"]), (0.3333, "upper"))
        self.assertEqual((t["agents_work_share"]["value"], t["agents_work_share"]["bound"]), (0.6667, "lower"))
        self.assertEqual((feb["you"], feb["agent_slots"], feb["you_work_share"]), (2, 1, 0.6667))

    def test_no_history_rows_no_bound(self):
        t = charts.time_split(copy.deepcopy(ROWS), META)
        self.assertNotIn("bound", t["you_share"])
        self.assertNotIn("you_unlogged_hours", t)
        self.assertTrue(all("unlogged" not in m for m in t["months"]))


def qrow(n, depth, qcells, tier=None):
    """A row with 15-minute cells too: [day, quarter, turns, prompts, your_prompts]."""
    cells = {}
    for day, q, turns, prompts, yours in qcells:
        c = cells.setdefault((day, q // 2), [day, q // 2, 0, 0, 0, 0])
        c[2] += turns; c[3] += turns * 10; c[4] += prompts; c[5] += yours
    r = row(n, depth, sorted(cells.values()))
    r["qcells"] = qcells
    if tier:
        r["tier"] = tier
    return r


class QuarterHours(unittest.TestCase):
    """15-minute slots when every row has qcells: a prompt of yours at 10:05 and
    agents running 10:15-10:30 are one half-hour but two slots."""

    QROWS = [
        qrow(0, 0, [[0, 40, 1, 1, 1],       # Jan 1 10:00-10:15: your prompt, a turn -> yours
                    [0, 41, 3, 0, 0],       # 10:15-10:30: turns only -> agents alone (same half-hour)
                    [31, 8, 2, 1, 1]]),     # Feb 1 02:00: yours
        qrow(1, 1, [[0, 41, 4, 1, 0],       # a subagent in 10:15-10:30: agent slot, still agents alone
                    [0, 42, 2, 0, 0]]),     # 10:30-10:45: agents alone
    ]

    def test_counts_in_15_minute_slots(self):
        t = charts.time_split(copy.deepcopy(self.QROWS), META)
        self.assertEqual(t["slot_minutes"], 15)
        self.assertEqual(t["active_hours"]["slots"], 4)
        self.assertEqual(t["active_hours"]["value"], 1.0)
        self.assertEqual(t["you_hours"]["slots"], 2)            # 10:00 and Feb 1 02:00
        self.assertEqual(t["you_hours"]["value"], 0.5)
        self.assertEqual(t["agent_hours"]["slots"], 5)          # 10:00, 10:15 (x2), 10:30, Feb 1 02:00
        self.assertEqual(t["agent_hours"]["value"], 1.25)
        self.assertEqual(t["you_work_share"]["value"], round(2 / 7, 4))
        self.assertEqual(t["agents_work_share"]["value"], round(5 / 7, 4))
        self.assertEqual(t["you_share"]["value"], 0.5)          # 2 of 4 active slots
        self.assertIn("15-minute slots", t["how"])
        jan = t["months"][0]
        self.assertEqual((jan["active_slots"], jan["you"], jan["agent_slots"]), (3, 1, 4))

    def test_the_same_rows_in_half_hours(self):
        rows = copy.deepcopy(self.QROWS)
        for r in rows:
            r.pop("qcells")
        t = charts.time_split(rows, META)
        self.assertEqual(t["slot_minutes"], 30)
        self.assertEqual(t["you_hours"]["slots"], 2)            # 10:00-10:30 and Feb 1 02:00
        self.assertEqual(t["agent_hours"]["slots"], 4)          # session 0: 10:00, Feb 1; session 1: 10:00, 10:30
        self.assertEqual(t["you_share"]["value"], round(2 / 3, 4))

    def test_one_row_without_qcells_falls_back_to_half_hours(self):
        rows = copy.deepcopy(self.QROWS) + [row(9, 0, [[5, 10, 1, 1, 1, 1]])]
        self.assertEqual(charts.time_split(rows, META)["slot_minutes"], 30)

    def test_history_rows_bound_the_shares_in_quarters_too(self):
        rows = copy.deepcopy(self.QROWS) + [qrow(5, 0, [[33, 8, 0, 1, 1]], tier="history")]
        t = charts.time_split(rows, META)
        self.assertEqual(t["you_unlogged_hours"]["slots"], 1)
        self.assertEqual(t["you_unlogged_hours"]["value"], 0.25)
        self.assertEqual(t["you_share"]["bound"], "upper")


class TimeSplit(unittest.TestCase):
    def setUp(self):
        self.t = charts.time_split(copy.deepcopy(ROWS), META)

    def test_split_of_active_half_hours(self):
        t = self.t
        self.assertEqual(t["status"], "ok")
        self.assertEqual(t["active_hours"]["slots"], 5)
        self.assertEqual(t["active_hours"]["value"], 2.5)
        self.assertEqual(t["you_hours"]["slots"], 2)         # a half-hour with your prompt is yours, agents or not
        self.assertEqual(t["agents_alone_hours"]["slots"], 2)
        self.assertEqual(t["other_hours"]["slots"], 1)
        self.assertEqual(t["you_share"]["value"], 0.4)
        self.assertEqual(t["agents_alone_share"]["value"], 0.4)

    def test_work_split_is_the_headline(self):
        """A half-hour with one prompt of yours is not yours alone when agents
        ran in it: your share of the work sets your hours beside every
        agent's hours, and the clock share comes second."""
        t = self.t
        self.assertEqual(t["you_hours"]["slots"], 2)
        self.assertEqual(t["you_hours"]["bound"], "upper")       # one prompt makes the whole half-hour yours
        self.assertEqual(t["agent_hours"]["slots"], 6)
        self.assertEqual((t["work_hours"]["slots"], t["work_hours"]["value"]), (8, 4.0))
        self.assertEqual((t["you_work_share"]["value"], t["you_work_share"]["bound"]), (0.25, "upper"))
        self.assertEqual((t["agents_work_share"]["value"], t["agents_work_share"]["bound"]), (0.75, "lower"))
        self.assertNotEqual(t["you_work_share"]["value"], t["you_share"]["value"])   # 25% of the work, 40% of the clock
        self.assertIn("not your share of the work", t["you_share"]["how"])
        months = {m["ym"]: m for m in t["months"]}
        # Jan: 1 half-hour of yours beside 5 agent half-hours (sessions 0 and 1 overlap at 10:00 and 10:30)
        self.assertEqual((months["2026-01"]["you"], months["2026-01"]["agent_slots"]), (1, 5))
        self.assertEqual((months["2026-01"]["you_work_share"], months["2026-01"]["agents_work_share"]), (0.1667, 0.8333))
        self.assertEqual((months["2026-02"]["agent_slots"], months["2026-02"]["you_work_share"]), (1, 0.5))
        self.assertIsNone(months["2026-03"]["you_work_share"])
        self.assertEqual(sum(m["agent_slots"] for m in t["months"]), t["agent_hours"]["slots"])

    def test_only_other_prompts_no_work_share(self):
        t = charts.time_split([row(0, 1, [[0, 4, 0, 0, 1, 0]])], META)
        self.assertEqual(t["status"], "ok")
        self.assertIsNone(t["you_work_share"]["value"])
        self.assertEqual(t["work_hours"]["value"], 0)

    def test_parallel_agent_hours(self):
        t = self.t
        self.assertEqual(t["agent_hours"]["slots"], 6)       # (0, 20) and (0, 21) count twice
        self.assertEqual(t["agent_hours"]["value"], 3.0)
        self.assertEqual(t["agent_hours_per_your_hour"]["value"], 3.0)
        self.assertEqual(t["agents_at_once"]["value"], 1.2)

    def test_month_split(self):
        months = {m["ym"]: m for m in self.t["months"]}
        self.assertEqual(list(months), ["2026-01", "2026-02", "2026-03"])
        self.assertEqual((months["2026-01"]["active_slots"], months["2026-01"]["you"], months["2026-01"]["agents_alone"]), (3, 1, 2))
        self.assertEqual((months["2026-02"]["active_slots"], months["2026-02"]["you"], months["2026-02"]["agents_alone"]), (2, 1, 0))
        self.assertEqual(months["2026-02"]["you_share"], 0.5)
        self.assertEqual(months["2026-03"]["active_slots"], 0)
        self.assertIsNone(months["2026-03"]["you_share"])

    def test_every_number_says_how(self):
        for k, v in self.t.items():
            if isinstance(v, dict):
                self.assertIn("value", v, k)
                self.assertTrue(v.get("how"), k)
        self.assertIn("active half-hour", self.t["how"])

    def test_no_cells_is_no_data(self):
        for rows in ([], [row(0, 0, [])], [{"n": 0, "depth": 0}]):
            t = charts.time_split(rows, META)
            self.assertEqual(t["status"], "no_data")
            self.assertTrue(t["reason"])

    def test_apply_adds_the_panel(self):
        panels = {}
        charts.apply(panels, copy.deepcopy(ROWS), META)
        self.assertEqual(panels["time_split"]["status"], "ok")


class TimeSplitPage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(cls.tmp.name)
        cls.data = run_collect(build_home(root), root / "out", ["--owner-label", "Ada"])
        data = copy.deepcopy(cls.data)
        data["panels"]["time_split"] = charts.time_split(copy.deepcopy(ROWS), META)
        cls.page = root / "page.html"
        cls.page.write_text(render.page(data), encoding="utf-8")
        old = copy.deepcopy(cls.data)
        old["panels"].pop("time_split", None)
        cls.old_page = root / "old.html"
        cls.old_page.write_text(render.page(old), encoding="utf-8")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_collect_writes_15_minute_cells_that_add_up_to_the_half_hours(self):
        from agent_recap import aggregate
        doc = aggregate.read(Path(self.tmp.name) / "out" / aggregate.FILE_NAME)
        self.assertEqual(doc["qcell_fields"], ["day", "quarter", "turns", "prompts", "your_prompts"])
        rows = doc["sessions"]
        self.assertTrue(rows)
        for r in rows:
            self.assertIn("qcells", r)
            halves = {}
            for day, q, turns, prompts, yours in r["qcells"]:
                self.assertTrue(0 <= q < 96)
                h = halves.setdefault((day, q // 2), [0, 0, 0])
                h[0] += turns; h[1] += prompts; h[2] += yours
            self.assertEqual(halves, {(c[0], c[1]): [c[2], c[4], c[5]] for c in r["cells"]}, r["n"])
        self.assertEqual(charts.time_split_slots(rows, doc["meta"])["slot_minutes"], 15)
        self.assertEqual(charts.time_split(rows, doc["meta"])["basis"], "turns")   # tcells: real durations

    def test_collect_writes_it_and_validate_accepts_it(self):
        self.assertIn("time_split", self.data["panels"])
        self.assertEqual(self.data["panels"]["time_split"]["status"], "ok")
        self.assertEqual(validate_metrics.problems(self.data), [])
        self.assertIn("time_split", validate_metrics.PANELS)
        self.assertEqual(len(validate_metrics.PANELS), 20)
        broken = copy.deepcopy(self.data)
        broken["panels"].pop("time_split")
        self.assertIn("panel 20 (time_split) missing", validate_metrics.problems(broken))
        broken["panels"]["time_split"] = {"status": "ok", "you_share": {"value": 0.5}}
        self.assertTrue(any("time_split.you_share" in p for p in validate_metrics.problems(broken)))

    @unittest.skipUnless(shutil.which("node") and os.path.exists("/usr/bin/google-chrome"), "needs node and Chrome")
    def test_in_the_browser(self):
        npm_root = subprocess.run(["npm", "root", "-g"], capture_output=True, text=True).stdout.strip()
        if not (Path(npm_root) / "playwright").exists():
            self.skipTest("needs playwright")
        script = """
const { chromium } = require("playwright");
(async () => {
  const b = await chromium.launch({ executablePath: "/usr/bin/google-chrome" });
  const out = {};
  for (const [name, file] of [["new", process.argv[2]], ["old", process.argv[3]]]) for (const w of [390, 1440]) {
    const p = await b.newPage({ viewport: { width: w, height: 900 } });
    const errs = []; p.on("pageerror", e => errs.push(e.message));
    p.on("console", m => { if (m.type() === "error") errs.push(m.text()); });
    await p.goto("file://" + file); await p.waitForTimeout(600);
    out[name + w] = await p.evaluate(() => {
      const box = document.getElementById("p-time"), sec = box.closest("section");
      const vis = e => e.checkVisibility({ visibilityProperty: true }) && e.getClientRects().length > 0;
      const head = box.querySelector('svg[data-time="split"]');
      return { split: box.querySelectorAll('svg[data-time="split"] [data-time-part]').length,
               headText: head ? head.textContent : "",
               active: box.querySelectorAll('svg[data-time="active"] [data-time-active]').length,
               activeText: (box.querySelector('[data-time-second="active"]') || {}).textContent || "",
               cardRow: (box.querySelector('[data-card-row="Share of active clock hours"]') || { getAttribute: () => null }).getAttribute("data-card-value"),
               fallback: Array.from(box.querySelectorAll('[data-time-fallback] li')).map(li => li.textContent),
               months: box.querySelectorAll('svg[data-time="months"] [data-time-month]').length,
               agents: box.querySelectorAll('svg[data-time="parallel"] [data-time-unit="agents"]').length,
               yours: box.querySelectorAll('svg[data-time="parallel"] [data-time-unit="you"]').length,
               fallbackRows: box.querySelectorAll('[data-time-fallback] li').length,
               fallbackHidden: Array.from(box.querySelectorAll('[data-time-fallback]')).every(e => !vis(e)),
               howVisible: Array.from(sec.querySelectorAll(".how")).filter(vis).length,
               info: sec.querySelectorAll("details.info:not([open])").length,
               card: !!sec.querySelector('.share[data-card="your-time-vs-theirs"]'),
               nodata: !!box.querySelector(".nodata"),
               after: (sec.previousElementSibling || {}).querySelector ? !!sec.previousElementSibling.querySelector("#p-clock") : false,
               scroll: document.documentElement.scrollWidth - document.documentElement.clientWidth };
    });
    out[name + w].errors = errs;
    await p.close();
  }
  await b.close();
  console.log(JSON.stringify(out));
})();
"""
        js = Path(self.tmp.name) / "check.cjs"
        js.write_text(script)
        env = dict(os.environ, NODE_PATH=npm_root)
        res = subprocess.run(["node", str(js), str(self.page), str(self.old_page)], capture_output=True, text=True,
                             env=env, timeout=120)
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout.strip().splitlines()[-1])
        for w in ("390", "1440"):
            r = out["new" + w]
            self.assertEqual(r["errors"], [], w)
            self.assertEqual(r["split"], 2, w)          # your hours, agent-hours
            self.assertIn("\u2264 25%", r["headText"], w)  # your share of the work, at most
            self.assertIn("\u2265 75%", r["headText"], w)  # the agents', at least
            self.assertEqual(r["active"], 3, w)         # second: you, others' prompts, agents alone of the clock
            self.assertIn("Half-hours you were active", r["activeText"], w)
            self.assertIn("40%", r["activeText"], w)
            self.assertEqual(r["cardRow"], "40%", w)    # the canvas-only card keeps it
            self.assertTrue(r["fallback"][0].startswith("Jan") and "\u2264 17%" in r["fallback"][0], (w, r["fallback"]))
            self.assertEqual(r["months"], 4, w)         # Jan: you + alone; Feb: you + other; Mar: empty
            self.assertEqual(r["agents"], 3, w)         # 3 agent-hours per hour of yours
            self.assertEqual(r["yours"], 1, w)
            self.assertEqual(r["fallbackRows"], 2, w)   # the active months, for the canvas-only card
            self.assertTrue(r["fallbackHidden"], w)
            self.assertEqual(r["howVisible"], 0, w)     # the definition sits behind the closed toggle
            self.assertEqual(r["info"], 1, w)
            self.assertTrue(r["card"], w)
            self.assertTrue(r["after"], w)              # right after When you work
            self.assertFalse(r["nodata"], w)
            self.assertLessEqual(r["scroll"], 0, w)
            old = out["old" + w]
            self.assertEqual(old["errors"], [], w)
            self.assertTrue(old["nodata"], w)           # an older numbers file: no data, with the reason
            self.assertTrue(old["card"], w)


if __name__ == "__main__":
    unittest.main()
