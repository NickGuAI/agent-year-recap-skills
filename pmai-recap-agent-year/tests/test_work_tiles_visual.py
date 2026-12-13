"""The Work section has no number tiles: the main work is a tag on its key
row, the project count sits in the folder bars' heading, the busiest week is
a strip of weekly token bars and the longest session a ticket. Made-up
fixture; the browser half runs when node, Playwright and Chrome are on the
machine and is skipped otherwise."""

from __future__ import annotations

import json
import os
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
from test_work_visual import KEYS, browser, work_fixture  # noqa: E402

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
      const box = document.getElementById("p-projects");
      const seen = n => { const r = n.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
      // each printed number's box: the nearest panel or card; it must hold a shape
      const values = [...box.querySelectorAll(".stat-value")].map(v => {
        const holder = v.closest(".panel, .card");
        return { text: v.textContent.trim(), visible: seen(v),
                 shape: !!(holder && holder.querySelector("svg rect, .ticket, .bar-track")) };
      });
      const mainRows = [...box.querySelectorAll(".work-bars .bar-row[data-main-row]")].map(r => ({
        name: r.querySelector(".name").textContent, num: r.querySelector(".num").textContent,
        first: r === box.querySelector(".work-bars .bar-row") }));
      const where = box.querySelector(".wk-where h3");
      const busiest = box.querySelector("[data-busiest-week]");
      return { values, mainRows, whereHead: where ? where.textContent : "", whereSeen: !!where && seen(where),
               busiest: !!busiest && seen(busiest), weekBars: box.querySelectorAll(".wk-strip rect").length,
               ticket: (box.querySelector(".wk-long .ticket") || { textContent: "" }).textContent,
               oldTiles: box.querySelectorAll(".grid.g4 .panel").length,
               scroll: document.documentElement.scrollWidth - document.documentElement.clientWidth };
    });
    out[w].errors = errors;
    await p.close();
  }
  await b.close();
  console.log(JSON.stringify(out));
})();
"""


class WorkTilesVisual(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(cls.tmp.name)
        data = run_collect(build_home(root), root / "out", ["--owner-label", "Ada"])
        cls.data = work_fixture(data)
        cls.html = render.page(cls.data)
        cls.page = root / "page.html"
        cls.page.write_text(cls.html, encoding="utf-8")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_hooks_ship_in_the_page(self):
        for needle in ('markRow(key, val(Wk.main), "Main work")', '"Where the turns went: "', 'class="wk-strip"',
                       'data-busiest-week', 'class="panel wk-long"'):
            self.assertIn(needle, self.html)
        # the four tiles are gone from the Work panel
        self.assertNotIn('stat("Projects"', self.html)
        self.assertNotIn('stat("Main work"', self.html)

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
        pr = self.data["panels"]["projects"]
        count = "{:,}".format(pr["count"]["value"])
        week = pr["busiest_week_tokens"]["value"].split(" (from")[0]
        longest = "{:,} turns".format(pr["longest_session"]["value"])
        for width in (1440, 390):
            got = out[str(width)]
            self.assertEqual(got["errors"], [], width)
            self.assertEqual(got["scroll"], 0, "no sideways scroll at %d" % width)
            self.assertEqual(got["oldTiles"], 0)
            # no printed number sits in a box without a shape
            self.assertTrue(got["values"])
            for v in got["values"]:
                self.assertTrue(v["shape"], v)
            # the four numbers are visible
            texts = [v["text"] for v in got["values"] if v["visible"]]
            self.assertIn(week, texts)
            self.assertIn(longest, texts)
            self.assertTrue(got["whereSeen"])
            self.assertIn(count + " folders and repositories", got["whereHead"])
            self.assertTrue(got["busiest"], "the busiest week is marked on the strip")
            self.assertGreater(got["weekBars"], 1)
            # the "Main work" tag marks the top key row, which keeps its share
            self.assertEqual(len(got["mainRows"]), 1, got["mainRows"])
            row = got["mainRows"][0]
            self.assertTrue(row["first"])
            self.assertTrue(row["name"].startswith(KEYS[0]))
            self.assertIn("Main work", row["name"])
            self.assertRegex(row["num"], r"^\d+(\.\d)?%$")


if __name__ == "__main__":
    unittest.main()
