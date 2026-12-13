"""The poster as pictures, on a made-up fixture: both styles lead with drawings of
the year (the work river, the day clock), hero numbers become shapes, spotlight
cards become tickets and featured work takes the river's colours. The browser
half runs when Node, Playwright and Chrome are on the machine."""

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

# the shape charts.time_split writes (made-up numbers)
TIME_SPLIT = {"status": "ok", "slot_minutes": 15, "work_hours": {"value": 1020}, "you_work_share": {"value": 0.1176, "bound": "upper"},
              "agents_work_share": {"value": 0.8824, "bound": "lower"},
              "active_hours": {"value": 300}, "you_hours": {"value": 120, "bound": "upper"}, "you_share": {"value": 0.4},
              "agents_alone_hours": {"value": 180}, "agents_alone_share": {"value": 0.6}, "other_hours": {"value": 0},
              "agent_hours": {"value": 900}, "agent_hours_per_your_hour": {"value": 7.5}, "agents_at_once": {"value": 3},
              "months": [{"month": "Jan", "ym": "2026-01", "active_slots": 600, "you": 240, "agents_alone": 360,
                          "you_share": 0.4, "agents_alone_share": 0.6, "agent_slots": 1800,
                          "you_work_share": 0.1176, "agents_work_share": 0.8824}]}


def poster_js(text: str) -> str:
    start = text.index("// ---- poster studio")
    return text[start:text.index("try { V.infoToggles(", start)]


class PosterVisual(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(cls.tmp.name)
        data = run_collect(build_home(root), root / "out", ["--owner-label", "Ada"])
        cls.page = root / "page.html"
        data["panels"].pop("time_split", None)      # a numbers file from before the time split
        cls.page.write_text(render.page(data), encoding="utf-8")
        data["panels"]["time_split"] = TIME_SPLIT
        cls.page_ts = root / "page-ts.html"
        cls.page_ts.write_text(render.page(data), encoding="utf-8")
        cls.js = poster_js((SKILL / "assets" / "recap.js").read_text(encoding="utf-8"))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_both_styles_draw_pictures(self):
        for fn in ("function editorial()", "function badge()"):
            body = self.js[self.js.index(fn):]
            body = body[:body.index("\n  }\n")]
            self.assertIn("river(", body, fn)          # the work river by month
            self.assertIn("dayClock(", body, fn)       # the day-clock ring
            self.assertIn("ticket(", body, fn)         # spotlight cards as tickets
            self.assertIn("workChips(", body, fn)      # featured work as chips
            self.assertIn("boundNote()", body, fn)     # + / ≤ note kept

    def test_river_and_chips_share_the_page_colours(self):
        self.assertIn("riverBands(SPLIT, \"turns\"", self.js)
        self.assertIn("SERIES_COLORS[ki % SERIES_COLORS.length]", self.js)

    def test_time_split_is_optional_and_guarded(self):
        self.assertIn("P.time_split", self.js)
        self.assertIn("if (TS) CARDS.push", self.js)

    @unittest.skipUnless(shutil.which("node") and os.path.exists("/usr/bin/google-chrome"), "needs node and Chrome")
    def test_in_the_browser(self):
        npm_root = subprocess.run(["npm", "root", "-g"], capture_output=True, text=True).stdout.strip()
        if not (Path(npm_root) / "playwright").exists():
            self.skipTest("needs playwright")
        script = """
const { chromium } = require("playwright");
(async () => {
  const b = await chromium.launch({ executablePath: "/usr/bin/google-chrome", args: ["--no-sandbox"] });
  const out = {};
  for (const page of process.argv.slice(2)) {
    const p = await b.newPage({ viewport: { width: 1440, height: 900 } });
    const errs = []; p.on("pageerror", e => errs.push(e.message));
    p.on("console", m => { if (m.type() === "error") errs.push(m.text()); });
    await p.goto("file://" + page); await p.waitForTimeout(600);
    const probe = () => p.evaluate(() => {
      const c = document.getElementById("poster"), x = c.getContext("2d");
      const d = x.getImageData(0, 0, c.width, c.height).data, seen = new Set();
      let h = 0;
      for (let i = 0; i < d.length; i += 4 * 211) { seen.add((d[i] << 16) | (d[i + 1] << 8) | d[i + 2]); h = (h * 31 + d[i] + d[i + 1] + d[i + 2]) | 0; }
      return { w: c.width, h: c.height, colours: seen.size, hash: h, status: document.getElementById("poster-status").textContent };
    });
    const r = { errors: errs, styles: {} };
    for (const st of ["editorial", "badge"]) {
      await p.click(`#poster-style button[data-style="${st}"]`); await p.waitForTimeout(80);
      const before = await probe();
      await p.click("#spot-hero input:not(:checked)"); await p.waitForTimeout(80);
      const hero = await probe();
      await p.click("#spot-projects input"); await p.waitForTimeout(80);
      const proj = await p.$("#spot-projects input") ? await probe() : hero;
      // every choice at once, then none
      await p.evaluate(() => { for (const [sel, n] of [["#spot-hero", 4], ["#spot-cards", 3], ["#spot-projects", 3]]) {
        const bx = [...document.querySelectorAll(sel + " input")]; bx.forEach(x => x.checked && x.click()); bx.slice(-n).forEach(x => x.click()); } });
      const max = await probe();
      await p.evaluate(() => { for (const sel of ["#spot-hero", "#spot-cards", "#spot-projects"]) document.querySelectorAll(sel + " input").forEach(x => x.checked && x.click()); });
      const min = await probe();
      r.styles[st] = { before, hero, proj, max, min };
    }
    r.agentsAlone = await p.evaluate(() => !!document.querySelector('#spot-cards input[value="time_split"]'));
    if (r.agentsAlone) { await p.click('#spot-cards input[value="time_split"]'); await p.waitForTimeout(80); r.tsStatus = (await probe()).status; }
    out[page] = r;
    await p.close();
  }
  await b.close();
  console.log(JSON.stringify(out));
})();
"""
        js = Path(self.tmp.name) / "poster.cjs"
        js.write_text(script)
        env = dict(os.environ, NODE_PATH=npm_root)
        res = subprocess.run(["node", str(js), str(self.page), str(self.page_ts)], capture_output=True, text=True, env=env, timeout=180)
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout.strip().splitlines()[-1])
        for page, r in out.items():
            self.assertEqual(r["errors"], [], page)
            for st, s in r["styles"].items():
                for name in ("before", "hero", "max", "min"):
                    self.assertEqual((s[name]["w"], s[name]["h"]), (1080, 1350), (st, name))
                    self.assertGreater(s[name]["colours"], 6, (st, name, "a picture, not a blank canvas"))
                    self.assertNotIn("Could not draw", s[name]["status"], (st, name))
                self.assertNotEqual(s["before"]["hash"], s["hero"]["hash"], (st, "a hero number changes the pixels"))
                self.assertNotEqual(s["max"]["hash"], s["min"]["hash"], st)
        self.assertFalse(out[str(self.page)]["agentsAlone"], "no time split: no such card")
        self.assertTrue(out[str(self.page_ts)]["agentsAlone"], "a time split adds the card")
        self.assertNotIn("Could not draw", out[str(self.page_ts)]["tsStatus"])


if __name__ == "__main__":
    unittest.main()
