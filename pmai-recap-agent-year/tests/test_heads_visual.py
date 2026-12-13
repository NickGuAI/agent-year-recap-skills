"""Headline, Totals and Fun facts as pictures, on a made-up fixture: each
figure sits beside a shape (the year strip with the first day flagged, the
model share bar, the pace dots and days meter; the session bars, the model
turns by month, the cache ring; the page stack beside Everest, the 24-hour day
blocks), no number is left as a tile with only a caption, and bound marks stay
on bound numbers. The browser half runs when Node, Playwright and Chrome are on
the machine."""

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

FUN = {"status": "ok", "words": {"value": 420000, "how": "made up", "bound": "lower"},
       "pages": {"value": 840, "how": "made up", "bound": "lower"},
       "stack_m": {"value": 0.08, "how": "made up", "unit": "m", "bound": "lower"},
       "everests": {"value": 0.000009, "how": "made up", "bound": "lower"},
       "typing_hours": {"value": 175.0, "how": "made up", "unit": "hours", "bound": "lower"},
       "assumptions": {"words_per_page": 500, "sheet_mm": 0.1, "everest_m": 8849, "typing_wpm": 40}}


def section_js(html: str, start: str, end: str) -> str:
    a = html.index(start)
    return html[a:html.index(end, a)]


class HeadsVisual(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(cls.tmp.name)
        data = run_collect(build_home(root), root / "out", ["--owner-label", "Ada"])
        P = data["panels"]
        P["fun"] = FUN
        P["headline"]["tokens_total"].update({"value": 51234567, "bound": "lower"})
        P["headline"]["daily_pace"].update({"value": 23.5, "days": 40, "bound": "upper"})
        P["totals"]["model_turns"].update({"value": 98765, "bound": "lower"})
        cls.page = root / "page.html"
        cls.html = render.page(data)
        cls.page.write_text(cls.html, encoding="utf-8")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_tiles_are_gone_from_the_three_sections(self):
        head = section_js(self.html, "// 1. Headline as a picture", "// 2. Totals")
        totals = section_js(self.html, "// The whole year as shapes", "// 3. Token mix")
        fun = section_js(self.html, "// By the pound as pictures", "// 16. Year in focus")
        for js in (head, totals, fun):
            self.assertNotIn('stat("', js)
        for hook in ('"data-heads": "strip"', '"data-heads": "model-share"', "pace-dots", '"days"', "data-heads-flag"):
            self.assertIn(hook, head)
        for hook in ('"data-heads": "turn-months"', '"data-heads": "cache-ring"', "promptSplit()", "bars(rows)"):
            self.assertIn(hook, totals)
        for hook in ('"data-heads": "page-stack"', '"data-heads": "typing-days"', "data-heads-everest"):
            self.assertIn(hook, fun)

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
  for (const w of [390, 1440]) {
    const p = await b.newPage({ viewport: { width: w, height: 900 } });
    const errs = []; p.on("pageerror", e => errs.push(e.message));
    p.on("console", m => { if (m.type() === "error") errs.push(m.text()); });
    await p.goto("file://" + process.argv[2]); await p.waitForTimeout(600);
    out[w] = await p.evaluate(() => {
      const r = {};
      for (const id of ["p-headline", "p-totals", "p-fun"]) {
        const box = document.getElementById(id);
        const values = Array.from(box.querySelectorAll(".stat-value"));
        r[id] = {
          shapes: Array.from(box.querySelectorAll("svg[data-heads], .hx-meter[data-heads]")).map(s => s.getAttribute("data-heads")),
          // a number is a tile when nothing drawn sits with it in its figure
          tiles: values.filter(v => { const f = v.closest("[data-heads]"); return !f || !f.querySelector("svg, .hx-meter, .bar-row"); }).map(v => v.textContent),
          values: values.map(v => v.textContent),
          plain: Array.from(box.querySelectorAll(".panel")).filter(n => n.querySelector(".stat-label") && n.querySelector(".stat-value")).length,
          bars: box.querySelectorAll(".bar-row").length,
          text: box.innerText,
          wide: Array.from(box.querySelectorAll("svg")).filter(s => s.getBoundingClientRect().right > document.documentElement.clientWidth + 0.5).length
        };
      }
      r.weeks = document.querySelectorAll("#p-headline [data-heads-week]").length;
      r.flag = !!document.querySelector("#p-headline [data-heads-flag]");
      r.flagLabel = (document.querySelector("#p-headline .hx-flag .stat-value") || {}).textContent;
      r.days = document.querySelectorAll("#p-fun [data-heads-day]").length;
      r.scroll = document.documentElement.scrollWidth - document.documentElement.clientWidth;
      return r;
    });
    out[w].errors = errs;
    await p.close();
  }
  await b.close();
  console.log(JSON.stringify(out));
})();
"""
        js = Path(self.tmp.name) / "check.cjs"
        js.write_text(script)
        env = dict(os.environ, NODE_PATH=npm_root)
        res = subprocess.run(["node", str(js), str(self.page)], capture_output=True, text=True, env=env, timeout=120)
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout.strip().splitlines()[-1])
        for w, r in out.items():
            self.assertEqual(r["errors"], [], w)
            self.assertLessEqual(r["scroll"], 0, w)
            head, tot, fun = r["p-headline"], r["p-totals"], r["p-fun"]
            for name, sec in (("headline", head), ("totals", tot), ("fun", fun)):
                self.assertEqual(sec["tiles"], [], (w, name))
                self.assertEqual(sec["wide"], 0, (w, name))
            self.assertTrue({"strip", "model-share", "pace-dots", "days"} <= set(head["shapes"]), (w, head["shapes"]))
            self.assertTrue({"turn-months", "cache-ring"} <= set(tot["shapes"]), (w, tot["shapes"]))
            self.assertTrue({"page-stack", "typing-days"} <= set(fun["shapes"]), (w, fun["shapes"]))
            self.assertGreater(r["weeks"], 0, w)
            self.assertTrue(r["flag"], w)
            self.assertEqual(r["flagLabel"], "Feb 10, 2026")
            self.assertEqual(r["days"], 8, w)   # 175 hours: 7 whole days and a part-day
            # every number the tiles showed is still there, bound marks kept
            self.assertIn("51.2M+", head["values"])
            self.assertIn("≤ 23.5", head["values"])
            self.assertIn("claude-test-1", head["values"])
            self.assertIn("40", head["text"])
            self.assertIn("98.8K+", tot["values"])
            self.assertIn("98,765", tot["text"])
            self.assertIn("86.3%", tot["values"])
            for n in ("13", "2", "7"):
                self.assertIn(n, tot["text"])
            self.assertEqual(tot["bars"], 3, w)
            self.assertIn("840+ pages", fun["values"])
            self.assertIn("175+ hours", fun["values"])
            self.assertIn("7.3+", fun["text"])
            self.assertIn("% of Everest", fun["text"])
            # the canvas-only card reads label + value pairs and bars
            self.assertEqual(head["plain"], 4, w)
            self.assertEqual(tot["plain"], 2, w)
            self.assertEqual(fun["plain"], 2, w)


if __name__ == "__main__":
    unittest.main()
