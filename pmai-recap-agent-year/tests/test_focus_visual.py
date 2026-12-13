"""Year in focus as a picture, on a made-up fixture: the quarter chart, the
four from-to tiles and the notes as moments (title, big figure, label), with a
note's sentence and cites only behind a tap (inside a `.how`). The browser half
runs when Node, Playwright and Chrome are on the machine."""

from __future__ import annotations

import json
import os
import re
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
from agent_recap.metrics import draft_notes  # noqa: E402
from test_recap import build_home, run_collect  # noqa: E402

SHIFTS = [
    {"quarter": "Q1", "turns": 1200, "turns_bound": None, "sessions": 40, "subagents": 3, "human_prompts": 300,
     "human_prompts_bound": None, "delegated_share": 0.12, "turns_per_prompt": 4.0, "turns_per_prompt_bound": None,
     "lead_harness": "Harness A", "lead_harness_share": 0.9, "top_model": "model-one"},
    {"quarter": "Q2", "turns": 5400, "turns_bound": "lower", "sessions": 90, "subagents": 40, "human_prompts": 420,
     "human_prompts_bound": "upper", "delegated_share": 0.35, "turns_per_prompt": 12.9, "turns_per_prompt_bound": "lower",
     "lead_harness": "Harness A", "lead_harness_share": 0.6, "top_model": "model-two"},
    {"quarter": "Q3", "turns": 9100, "turns_bound": "lower", "sessions": 150, "subagents": 210, "human_prompts": 500,
     "human_prompts_bound": "upper", "delegated_share": 0.52, "turns_per_prompt": 18.2, "turns_per_prompt_bound": "lower",
     "lead_harness": "Harness B", "lead_harness_share": 0.55, "top_model": "model-two"},
    {"quarter": "Q4", "turns": 15000, "turns_bound": "lower", "sessions": 220, "subagents": 380, "human_prompts": 610,
     "human_prompts_bound": "upper", "delegated_share": 0.61, "turns_per_prompt": 24.6, "turns_per_prompt_bound": "lower",
     "lead_harness": "Harness B", "lead_harness_share": 0.7, "top_model": "model-three"},
]
NOTES = [
    {"title": "A fleet by autumn", "stat": "61%", "label": "agent-started turns in Q4",
     "text": "Agent-started work went from 12% of model turns in Q1 to 61% in Q4, and the sentence is long on purpose.",
     "cites": ["focus.shifts.delegated_share"]},
    {"title": "Title only, no figure",
     "text": "A note without a stat or a label shows its title alone; this sentence stays behind the tap.",
     "cites": ["focus.shifts.turns"]},
]
WORDS6 = re.compile(r"^\S+(\s+\S+){0,5}$")


def focus_js(html: str) -> str:
    start = html.index("// 16. Year in focus")
    return html[start:html.index("// 17. Archetype", start)]


class FocusVisual(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(cls.tmp.name)
        data = run_collect(build_home(root), root / "out", ["--owner-label", "Ada"])
        data["panels"]["focus"]["shifts"] = SHIFTS
        data["panels"]["focus"]["drafts"] = draft_notes(SHIFTS)
        cls.page = root / "page.html"
        cls.html = render.page(data, notes=NOTES)
        cls.page.write_text(cls.html, encoding="utf-8")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_drafts_carry_stat_and_label(self):
        drafts = draft_notes(SHIFTS)
        self.assertEqual(len(drafts), 4)
        for d in drafts:
            self.assertTrue(d["stat"] and d["label"], d)
            self.assertRegex(d["title"], WORDS6)
            self.assertRegex(d["label"], WORDS6)
            self.assertIn(d["stat"].rstrip("+"), d["text"], "a draft's figure comes from its own sentence")
        leash = [d for d in drafts if d["title"] == "Longer leashes"][0]
        self.assertEqual(leash["stat"], "24.6+")

    def test_notes_keep_stat_and_label_in_the_page_data(self):
        raw = re.search(r'<script id="recap-data" type="application/json">(.*?)</script>', self.html, re.S).group(1)
        notes = json.loads(raw)["panels"]["focus"]["notes"]
        self.assertEqual(notes[0]["stat"], "61%")
        self.assertEqual(notes[0]["label"], "agent-started turns in Q4")

    def test_visual_hooks_are_in_the_focus_code(self):
        js = focus_js(self.html)
        for hook in ('"data-focus": "quarters"', "data-focus-tile", "data-focus-moment", "data-focus-spark",
                     "data-focus-bar", "data-focus-ratio", "data-focus-chip"):
            self.assertIn(hook, js)

    def test_note_text_only_goes_through_how(self):
        js = focus_js(self.html)
        uses = re.findall(r".{0,5}n\.text.{0,1}", js)
        self.assertTrue(uses)
        for u in uses:
            self.assertIn("how(n.text)", u)
        self.assertIn('how("From: " + n.cites.join(", "))', js)
        self.assertNotIn('class="cites"', js)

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
      const box = document.getElementById("p-focus");
      const vis = e => e.checkVisibility({ visibilityProperty: true }) && e.getClientRects().length > 0;
      const visibleText = Array.from(box.querySelectorAll("*")).filter(e => !e.closest(".how") && vis(e))
        .map(e => Array.from(e.childNodes).filter(n => n.nodeType === 3).map(n => n.nodeValue).join("")).join(" ");
      return { quarters: box.querySelectorAll('svg[data-focus="quarters"] [data-focus-bar]').length,
               ratios: box.querySelectorAll("[data-focus-ratio]").length,
               tiles: box.querySelectorAll("[data-focus-tile] svg[data-focus-spark]").length,
               moments: box.querySelectorAll("details.moment:not([open])").length,
               stat: (box.querySelector(".moment .stat-value") || {}).textContent,
               howHidden: Array.from(box.querySelectorAll(".moment .how")).every(e => !vis(e) || !e.checkVisibility()),
               visibleText: visibleText,
               scroll: document.documentElement.scrollWidth - document.documentElement.clientWidth };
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
            self.assertEqual(r["quarters"], 8, w)        # agent + you segment per quarter
            self.assertEqual(r["ratios"], 3, w)
            self.assertEqual(r["tiles"], 4, w)
            self.assertEqual(r["moments"], 2, w)
            self.assertEqual(r["stat"], "61%")
            self.assertTrue(r["howHidden"], w)
            self.assertLessEqual(r["scroll"], 0, w)
            self.assertIn("Title only, no figure", r["visibleText"])
            for n in NOTES:
                self.assertNotIn(n["text"][:30], r["visibleText"], w)


if __name__ == "__main__":
    unittest.main()
