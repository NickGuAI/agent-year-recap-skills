"""The Work panel as a picture: a river of the year's work by category, a
100-square waffle of the year's share, and the descriptions behind the info
toggle, on a made-up fixture. The browser half runs when node, Playwright and
Chrome are on the machine (as for `scripts/check_page.mjs`) and is skipped
otherwise."""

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

KEYS = ["Garden planning", "Shop checkout", "Bird survey"]
MUTED = ["Nightly digest", "Not read", "Unclear"]
DESCRIPTIONS = {
    "Garden planning": "Planning raised beds and the watering rota for the allotment.",
    "Shop checkout": "Building the checkout flow of a small made-up web shop.",
    "Bird survey": "Counting birds on weekend walks and charting the tallies.",
    "Kite repair": "Patching a torn kite and writing down the knots.",
    "Nightly digest": "A scheduled digest that summarises the day on its own.",
    "Not read": "Sessions whose contents no source holds.",
    "Unclear": "Too little text to judge the work.",
}
ACCENTS = {"#e4572e", "#1f4d3a", "#f2b632", "#151515"}   # tomato, forest, saffron, ink


def work_fixture(data: dict) -> dict:
    """Made-up categories over a made-up year, in the numbers file's shape."""
    months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    rows, split_months = {}, []
    for i, mon in enumerate(months):
        parts = {"Garden planning": [40 + 30 * (i % 4), 4000, 6],
                 "Shop checkout": [10 + 12 * i, 2000, 3],
                 "Bird survey": [60 if 3 <= i <= 8 else 5, 900, 2]}
        other, bucket = [8, 300, 1], [25 + 5 * (i % 3), 1500, 4]
        total = [sum(p[j] for p in parts.values()) + other[j] + bucket[j] for j in range(3)]
        main = max(parts, key=lambda k: parts[k][0])
        split_months.append({"month": mon, "parts": parts, "other": other, "bucket": bucket, "total": total,
                             "main": {m: {"key": main, "share": 0.4} for m in ("turns", "tokens", "prompts")},
                             "bucket_share": [bucket[j] / total[j] for j in range(3)]})
        for k, v in parts.items():
            rows[k] = rows.get(k, 0) + v[0]
    year = sum(m["total"][0] for m in split_months)
    other_turns = sum(m["other"][0] for m in split_months)
    bucket_turns = sum(m["bucket"][0] for m in split_months)

    def row(name, turns, bucket=False, routine=False):
        r = {"name": name, "description": DESCRIPTIONS[name], "turns": turns, "tokens": turns * 100, "sessions": 3,
             "your_prompts": max(1, turns // 10), "share": turns / year, "bucket": bucket}
        if routine:
            r["routine"] = True
        return r

    work_rows = [row(k, rows[k]) for k in KEYS] + [row("Kite repair", other_turns)]
    work_rows += [row("Nightly digest", bucket_turns // 2, True, True), row("Not read", bucket_turns // 4, True),
                  row("Unclear", bucket_turns - bucket_turns // 2 - bucket_turns // 4, True)]
    panels = data["panels"]
    panels["projects"]["work"] = {
        "status": "ok", "main": {"value": KEYS[0], "share": rows[KEYS[0]] / year, "how": "made up"},
        "coverage": {"read": {"turn_share": 0.7}, "inherited": {"turn_share": 0.2}, "not read": {"turn_share": 0.1}},
        "how": "each session's category of work, read by agents", "rows": work_rows}
    split = dict((panels.get("months") or {}).get("split") or {})
    split["category"] = {"status": "ok", "by": "category", "keys": KEYS, "other_label": "other",
                         "bucket_label": "self-running routines and sessions not read or unclear", "buckets": MUTED,
                         "labels": None, "measures": ["turns", "tokens", "prompts"], "how": "per month by category",
                         "months": split_months}
    panels.setdefault("months", {})["split"] = split
    return data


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
      const box = document.getElementById("p-projects");
      const river = box.querySelector("svg.work-river");
      const marks = [...box.querySelectorAll("[data-band]")].map(n => ({ band: n.getAttribute("data-band"),
        muted: n.getAttribute("data-muted"), fill: (n.getAttribute("fill") || "").toLowerCase(), tag: n.tagName }));
      const keyBars = [...box.querySelectorAll(".work-bars .bar-row")].map(r => ({ name: r.querySelector(".name").textContent,
        fill: getComputedStyle(r.querySelector(".bar-fill")).backgroundColor }));
      // the section's info toggle holds the moved notes, so read the whole section
      const walker = document.createTreeWalker(box.closest("section") || box, NodeFilter.SHOW_TEXT);
      const texts = [];
      for (let n = walker.nextNode(); n; n = walker.nextNode())
        texts.push({ text: n.textContent, inHow: !!n.parentElement.closest(".how") && !!n.parentElement.closest("details:not([open])") });
      return { orient: river && river.getAttribute("data-orient"), measure: river && river.getAttribute("data-measure"),
               bands: [...box.querySelectorAll("path.river-band")].map(n => n.getAttribute("data-band")),
               squares: box.querySelectorAll("svg.work-waffle rect").length, marks, keyBars, texts,
               scroll: document.documentElement.scrollWidth - document.documentElement.clientWidth };
    });
    if (w === 1440) {
      await p.click('#p-projects .work-top button[data-k="prompts"]');
      out.toggled = await p.evaluate(() => document.querySelector("#p-projects svg.work-river").getAttribute("data-measure"));
    }
    out[w].errors = errors;
    await p.close();
  }
  await b.close();
  console.log(JSON.stringify(out));
})();
"""


class WorkVisual(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(cls.tmp.name)
        data = run_collect(build_home(root), root / "out", ["--owner-label", "Ada"])
        cls.html = render.page(work_fixture(data))
        cls.page = root / "page.html"
        cls.page.write_text(cls.html, encoding="utf-8")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_river_hooks_and_muted_parts_ship_in_the_page(self):
        for needle in ('cls: "work-river"', '"class": "chart " + cls', '"data-orient"', '"data-band"', '"data-muted"', "river-label",
                       'cls: "work-waffle"', 'segButtons("Measure", [["turns", "Turns"], ["prompts", "Your prompts"]]'):
            self.assertIn(needle, self.html)
        # routines, Not read and Unclear are one muted band and muted squares and bars
        self.assertIn('color: BUCKET_COLOR, muted: true', self.html)
        # the descriptions sit inside a .how block, off the card
        self.assertIn('<div class="how card-skip">\' +\n        \'<dl class="work-list card-skip">', self.html)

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
        self.assertEqual(out["toggled"], "prompts")
        for width, orient in ((1440, "across"), (390, "down")):
            got = out[str(width)]
            self.assertEqual(got["errors"], [], width)
            self.assertEqual(got["orient"], orient)
            self.assertEqual(got["scroll"], 0, "no sideways scroll at %d" % width)
            self.assertEqual(got["squares"], 100)
            # one band per category in the split, other work, and the one muted band
            self.assertEqual(sorted(got["bands"]), sorted(KEYS + ["Other work", "Routines, not read, unclear"]))
            for m in got["marks"]:
                muted = m["band"] in MUTED or m["band"].startswith("Routines")
                if muted and m["tag"] != "text":   # names wear text ink; the marks are never an accent
                    self.assertNotIn(m["fill"], ACCENTS, m)
                if m["tag"] == "path" and muted:
                    self.assertEqual(m["muted"], "true", m)
            for bar in got["keyBars"]:
                if any(bar["name"].startswith(n) for n in MUTED):
                    self.assertEqual(bar["fill"], "rgb(214, 204, 186)", bar)   # the muted tone, never an accent
            # every description is only inside a .how block
            for name, text in DESCRIPTIONS.items():
                hits = [t for t in got["texts"] if text in t["text"]]
                self.assertTrue(hits, name)
                self.assertTrue(all(t["inHow"] for t in hits), name)


if __name__ == "__main__":
    unittest.main()
