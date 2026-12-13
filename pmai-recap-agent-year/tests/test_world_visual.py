"""You vs the world and Manners and habits as pictures, on made-up numbers:
peaks as bar pairs, active days and no-break nights as dot grids, hands-on
intensity as 100 model turns with yours marked, and no tile that is only a
printed number. Every number the tiles used to print is still on the page
(in a chart label, a heading or a key). The browser half runs when Node,
Playwright (global modules) and Chrome are on the machine, as for
`scripts/check_page.mjs`."""

from __future__ import annotations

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

from agent_recap import render  # noqa: E402
from test_recap import build_home, run_collect  # noqa: E402

WORLD = {
    "status": "ok",
    "last_30_days": {"value": 3_200_000_000, "unit": "tokens", "from": "2026-05-02", "to": "2026-05-31", "bound": "lower"},
    "leaderboards": {
        "tokscale": {"status": "ok", "read_at": "2026-06-01 10:00 UTC", "participants": 400, "rank": 37, "of": 401,
                     "beats_percent": 90.8, "top_total": 900_000_000_000, "caveat": "Made-up board."},
        "opencode": {"status": "ok", "read_at": "2026-06-01 10:00 UTC", "model_user_week_median": 50_000_000,
                     "caveat": "Made-up scale.", "your_average_week": 700_000_000, "ratio": 14.0},
    },
    "your_tokens": {"value": 15_000_000_000, "bound": "lower"},
    "busiest_vs_typical_month": {"value": 3.1, "unit": "x", "busiest": 31_000, "typical": 10_000,
                                 "how": "turns in the busiest month / median month"},
    "busiest_vs_average_week": {"value": 4.2, "unit": "x", "busiest": 2_940_000_000, "average": 700_000_000,
                                "how": "tokens in the busiest week / average week"},
    "consistency": {"value": 0.8, "unit": "ratio", "active_days": 120, "days": 150, "how": "active days / days"},
    "hands_on_intensity": {"value": 0.0325, "unit": "ratio", "bound": "upper", "how": "your prompts / model turns"},
}
MANNERS = {
    "status": "ok",
    "basis": "your prompts in made-up sessions",
    "thanks": {"value": 321, "per_100": 8.1, "bound": "upper"},
    "corrections": {"value": 222, "per_100": 5.6, "bound": "upper"},
    "apologies": {"value": 17, "per_100": 0.4, "bound": "upper"},
    "weekend": {"value": 1234, "days": 31, "share": 0.19, "bound": "upper"},
    "holidays": {"value": 77, "days": 4, "bound": "upper"},
    "lunch": {"value": 210, "days": 58, "bound": "upper"},
    "earliest": {"value": "06:10", "typical": "08:20", "days": 90, "evening_before": False},
    "latest": {"value": "01:15", "typical": "22:40", "days": 90, "after_midnight": True},
    "no_break_nights": {"value": 13, "nights": 97},
    "measured_prompts": {"value": 3961},
}
# what the old tiles printed, each still shown somewhere in its section
WORLD_NUMBERS = ["3.1x", "31,000", "10,000", "4.2x", "2.94B", "700M", "80%", "120 with any activity", "30 idle", "150 days",
                 "≤ 3.3%", "≤ 3.3 per 100", "3.20B+", "~3B", "May 2", "May 31"]
MANNERS_NUMBERS = ["≤ 321", "8.1", "≤ 222", "5.6", "≤ 17", "0.4", "31 days", "≤ 1,234", "19%",
                   "4 days", "≤ 77", "58 days", "≤ 210", "06:10", "08:20", "01:15", "22:40", "after midnight",
                   "13 of 97 nights", "3,961"]


def browser():
    """node, Playwright (global modules) and Chrome, or None."""
    node = shutil.which("node")
    chrome = os.environ.get("CHROME") or "/usr/bin/google-chrome"
    if not node or not Path(chrome).exists():
        return None
    try:
        root = subprocess.run(["npm", "root", "-g"], capture_output=True, text=True, timeout=30).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    if not root or not (Path(root) / "playwright").exists():
        return None
    return node, chrome, root


PROBE = r"""
const { chromium } = require("playwright");
(async () => {
  const [page_, chrome] = process.argv.slice(2);
  const b = await chromium.launch({ executablePath: chrome });
  const out = {};
  for (const w of [1440, 390]) {
    const p = await b.newPage({ viewport: { width: w, height: 900 } });
    const errors = [];
    p.on("pageerror", e => errors.push(e.message));
    p.on("console", m => { if (m.type() === "error") errors.push(m.text()); });
    await p.goto("file://" + page_);
    await p.waitForTimeout(600);
    out[w] = await p.evaluate(() => {
      const vis = e => e.checkVisibility({ visibilityProperty: true }) && e.getClientRects().length > 0;
      function probe(id) {
        const box = document.getElementById(id);
        const grids = {};
        box.querySelectorAll("svg[data-grid]").forEach((g, i) => {
          grids[i] = { kind: g.getAttribute("data-grid"), all: g.querySelectorAll("[data-on]").length,
                       on: g.querySelectorAll('[data-on="1"]').length, part: (g.querySelector("[data-part]") || { getAttribute: () => null }).getAttribute("data-part"),
                       width: g.getBoundingClientRect().width };
        });
        const text = Array.from(box.querySelectorAll("*")).filter(e => !e.closest(".how") && vis(e))
          .map(e => Array.from(e.childNodes).filter(n => n.nodeType === 3).map(n => n.nodeValue).join("")).join(" | ");
        return { panels: box.querySelectorAll(".panel").length, stats: box.querySelectorAll(".stat-value").length,
                 shapes: Array.from(box.querySelectorAll("[data-world-shape], [data-manners-shape]")).map(n => n.getAttribute("data-world-shape") || n.getAttribute("data-manners-shape")),
                 bars: box.querySelectorAll(".bar-row").length, grids, text,
                 cardRows: Array.from(box.querySelectorAll("[data-card-row]")).map(n => n.getAttribute("data-card-row") + "=" + n.getAttribute("data-card-value")) };
      }
      return { world: probe("p-world"), manners: probe("p-manners"),
               scroll: document.documentElement.scrollWidth - document.documentElement.clientWidth };
    });
    out[w].errors = errors;
    await p.close();
  }
  await b.close();
  console.log(JSON.stringify(out));
})();
"""


class WorldVisual(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(cls.tmp.name)
        data = run_collect(build_home(root), root / "out", ["--owner-label", "Ada"])
        data["panels"]["world"] = WORLD
        data["panels"]["manners"] = MANNERS
        cls.page = root / "page.html"
        cls.html = render.page(data)
        cls.page.write_text(cls.html, encoding="utf-8")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def section_js(self, start, end):
        a = self.html.index(start)
        return self.html[a:self.html.index(end, a)]

    def test_no_number_tiles_in_the_code(self):
        world = self.section_js("// 13. World", "// 14. Manners")
        manners = self.section_js("// 14. Manners", "// 15. Fun facts")
        for js in (world, manners):
            self.assertNotIn("stat(", js)            # no stat tile: every number sits on a shape
        for hook in ('data-world-shape="month"', 'data-world-shape="week"', 'data-world-shape="last30"',
                     'data-world-shape="consistency"', 'data-world-shape="hands-on"', 'dotGrid("square"'):
            self.assertIn(hook, world)
        for hook in ('data-manners-shape="nights"', 'data-manners-shape="per100"', 'data-manners-shape="offdays"', "data-card-row"):
            self.assertIn(hook, manners)

    def test_in_a_browser(self):
        env = browser()
        if not env:
            self.skipTest("node, Playwright or Chrome not found")
        node, chrome, root = env
        script = Path(self.tmp.name) / "probe.cjs"
        script.write_text(PROBE, encoding="utf-8")
        run = subprocess.run([node, str(script), str(self.page), chrome], capture_output=True, text=True, timeout=180,
                             env=dict(os.environ, NODE_PATH=root))
        self.assertEqual(run.returncode, 0, run.stderr[-2000:])
        out = json.loads(run.stdout)
        for width in ("1440", "390"):
            got = out[width]
            self.assertEqual(got["errors"], [], width)
            self.assertEqual(got["scroll"], 0, "no sideways scroll at " + width)
            w, m = got["world"], got["manners"]
            # no tile-only numbers: no .panel tiles; the two board cards keep their headline figure
            self.assertEqual(w["panels"], 0, width)
            self.assertEqual(w["stats"], 2, width)
            self.assertEqual(m["panels"], 0, width)
            self.assertEqual(m["stats"], 0, width)
            self.assertEqual(w["shapes"], ["month", "week", "last30", "consistency", "hands-on"])
            self.assertEqual(m["shapes"], ["nights", "per100", "offdays"])
            # board bars (2) + three pairs of peaks; three rates + three kinds of off day
            self.assertEqual(w["bars"], 2 + 6, width)
            self.assertEqual(m["bars"], 6, width)
            grids = list(w["grids"].values())
            self.assertEqual([(g["kind"], g["all"], g["on"]) for g in grids], [("dot", 150, 120), ("square", 100, 3)])
            self.assertEqual(grids[1]["part"], "0.25")          # 3.25 of 100: three marks and a quarter
            nights = list(m["grids"].values())
            self.assertEqual([(g["kind"], g["all"], g["on"]) for g in nights], [("dot", 97, 13)])
            for g in grids + nights:
                self.assertGreater(g["width"], 200, width)       # readable on a phone
            for n in WORLD_NUMBERS:
                self.assertIn(n, w["text"], (width, n))
            for n in MANNERS_NUMBERS:
                self.assertIn(n, m["text"], (width, n))
            # the canvas-only card reads the working day's times from the strip's key
            self.assertIn("Early start=06:10", m["cardRows"])
            self.assertIn("Late finish=01:15 (after midnight)", m["cardRows"])
            self.assertEqual(w["cardRows"], ["tokscale.ai rank=#37 or better of 401", "Your week vs a typical OpenCode week=14x+",
                                             "Days with any activity=120 of 150", "Your prompts per 100 model turns=\u2264 3.3"])


if __name__ == "__main__":
    unittest.main()
