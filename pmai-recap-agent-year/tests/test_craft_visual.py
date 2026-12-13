"""Models, Craft and Beyond the terminal as pictures, on a made-up fixture:
the quarter strip of top models, skills as unit rows, the longest solo run as
a staircase, skill loads as the who-picked bar, and each plugin's metrics as
bars (pairs nested, a metric with no data as an empty dashed track). No number
stands alone in a tile. The browser half runs when Node, Playwright and Chrome
are on the machine."""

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
from test_recap import build_home, run_collect  # noqa: E402

MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
# Q1 to Q3 only; Q4 has no activity. Quarter totals: 300, 900, 1500, 0.
MONTH_TURNS = [100, 100, 100, 300, 300, 300, 500, 500, 500, 0, 0, 0]
MODELS = {
    "status": "ok",
    "rows": [
        {"model": "model-two", "turns": 1300, "tokens": 9_000_000, "token_turns": 1300, "tokens_bound": None},
        {"model": "model-one", "turns": 900, "tokens": 4_000_000, "token_turns": 800, "tokens_bound": "lower"},
        {"model": "model-three", "turns": 500, "tokens": 0, "token_turns": 0, "tokens_bound": None},
    ],
    "model_count": {"value": 3, "how": "made up"},
    "quarters": [
        {"quarter": "Q1", "model": "model-one", "turns": 240, "tokens": 1, "models_used": 2},
        {"quarter": "Q2", "model": "model-two", "turns": 600, "tokens": 1, "models_used": 3},
        {"quarter": "Q3", "model": "model-two", "turns": 700, "tokens": 1, "models_used": 3},
        {"quarter": "Q4", "model": None, "turns": 0, "tokens": 0, "models_used": 0},
    ],
    "how": "turns and tokens per model",
}
CRAFT = {
    "status": "ok",
    "skills_installed": {"value": 30, "how": "made-up installed count"},
    "skills_loaded": {"value": 42, "how": "made-up loaded count"},
    "skill_loads": {"value": 500, "how": "made-up loads"},
    "loads_by_you": {"value": 120, "how": "made-up named loads", "bound": "upper"},
    "loads_by_agent": {"value": 380, "how": "made-up agent loads"},
    "top_skills": [{"name": "skill-a", "loads": 200}, {"name": "skill-b", "loads": 90}],
    "longest_unattended": {"value": 230, "how": "made-up run", "unit": "steps", "harness": "Harness A", "after_any_prompt": 300},
}
BEYOND = {
    "status": "ok",
    "reason": None,
    "plugins": [
        {"name": "github", "label": "GitHub", "status": "ok", "reason": None, "monthly": [], "notes": ["Made-up note."],
         "metrics": {
             "contributions": {"label": "All contributions", "value": 900, "how": "x"},
             "commits": {"label": "Commits", "value": 600, "how": "x"},
             "commits_default_branches": {"label": "Commits on default branches", "value": 450, "how": "x"},
             "prs_opened": {"label": "Pull requests opened", "value": 80, "how": "x"},
             "prs_merged": {"label": "Pull requests merged", "value": 70, "how": "x"},
             "reviews": {"label": "Pull request reviews", "value": 12, "how": "x"},
             "repos": {"label": "Repositories with commits", "value": 7, "how": "x"},
         }},
        {"name": "google", "label": "Google Workspace", "status": "partial", "reason": "made-up partial reason", "monthly": [], "notes": [],
         "metrics": {
             "emails_sent": {"label": "Emails sent", "value": 321, "how": "x", "bound": "lower"},
             "drafts": {"label": "Drafts", "value": 9, "how": "x"},
             "docs": {"label": "Docs edited", "value": 44, "how": "x"},
             "chat": {"label": "Chat messages sent", "value": None, "how": "x"},
         }},
        {"name": "other", "label": "Other source", "status": "off", "reason": "not set up", "metrics": {}, "monthly": [], "notes": []},
    ],
}


def section_js(html: str, start: str, end: str) -> str:
    a = html.index(start)
    return html[a:html.index(end, a)]


class CraftVisual(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(cls.tmp.name)
        data = run_collect(build_home(root), root / "out", ["--owner-label", "Ada"])
        P = data["panels"]
        P["months"] = dict(P.get("months") or {}, status="ok",
                           series=[{"month": m, "turns": t, "tokens": 0, "token_turns": 0, "prompts_all": 0, "prompts_yours": 0}
                                   for m, t in zip(MON, MONTH_TURNS)])
        P["models"], P["craft"], P["beyond"] = MODELS, CRAFT, BEYOND
        cls.page = root / "page.html"
        cls.html = render.page(data)
        cls.page.write_text(cls.html, encoding="utf-8")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_no_tile_only_numbers_in_the_code(self):
        for start, end in (("// 6. Models", "// 7. Craft"), ("// 7. Craft", "// 8. Nesting"),
                           ("// 10. Beyond the terminal", "// 11. Harnesses")):
            js = section_js(self.html, start, end)
            self.assertNotIn("stat(", js, start)
            self.assertNotIn('class="grid g4"', js, start)
            self.assertNotIn('class="kv"' if "Beyond" in start else "\x00", js, start)

    def test_visual_hooks_are_in_the_code(self):
        js = section_js(self.html, "// 6. Models", "// 8. Nesting") + section_js(self.html, "// 10. Beyond the terminal", "// 11. Harnesses")
        for hook in ("data-model-q", "data-model-lead", "data-model-rest", "data-craft-units", '"data-craft": "ladder"',
                     "data-craft-step", "data-craft-split", "data-beyond-metric", "data-beyond-inner"):
            self.assertIn(hook, js)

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
      const vis = e => e.checkVisibility({ visibilityProperty: true }) && e.getClientRects().length > 0;
      const text = id => Array.from(document.getElementById(id).querySelectorAll("*")).filter(e => !e.closest(".how, details.info") && vis(e))
        .map(e => Array.from(e.childNodes).filter(n => n.nodeType === 3).map(n => n.nodeValue).join("")).join(" ");
      const M = document.getElementById("p-models"), Cr = document.getElementById("p-craft"), B = document.getElementById("p-beyond");
      // A number may only show beside a shape: every visible big value sits in a card that draws one.
      const lone = [M, Cr, B].flatMap(box => Array.from(box.querySelectorAll(".stat-value")).filter(vis)
        .filter(v => !(v.closest(".card") || v).querySelector("svg, .cv-dots i, [data-craft-split], .bar-track")).map(v => v.textContent));
      const width = e => e ? e.getBoundingClientRect().width : 0;
      const leads = Array.from(M.querySelectorAll("[data-model-lead]"));
      return {
        quarters: M.querySelectorAll("[data-model-q]").length,
        leads: leads.length, rests: M.querySelectorAll("[data-model-rest]").length,
        leadColors: new Set(leads.map(e => e.style.backgroundColor)).size,
        newChips: M.querySelectorAll(".mq-new").length,
        q1VsQ3: width(M.querySelector('[data-model-q="Q1"] .mq-track').parentNode.querySelector("[data-model-rest]")) <
                width(M.querySelector('[data-model-q="Q3"] [data-model-rest]')),
        haveDots: Cr.querySelectorAll('[data-craft-units="have"] .cv-dots i').length,
        usedDots: Cr.querySelectorAll('[data-craft-units="used"] .cv-dots i').length,
        steps: Cr.querySelectorAll('svg[data-craft="ladder"] [data-craft-step]').length,
        split: Cr.querySelectorAll("[data-craft-split] > div").length,
        topBars: Cr.querySelectorAll(".bar-row").length,
        rows: B.querySelectorAll('[data-beyond-plugin="github"] [data-beyond-metric]').length,
        inner: B.querySelectorAll("[data-beyond-inner]").length,
        none: Array.from(B.querySelectorAll(".bv-none")).map(e => e.getAttribute("data-beyond-metric")),
        noneDashed: Array.from(B.querySelectorAll(".bv-none .bv-track")).every(e => getComputedStyle(e).borderTopStyle === "dashed"),
        badges: Array.from(B.querySelectorAll(".bv-card .section-head .tag")).map(e => e.textContent),
        lone: lone,
        models: text("p-models"), craft: text("p-craft"), beyond: text("p-beyond"),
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
            self.assertLessEqual(r["scroll"], 0, w)
            self.assertEqual(r["lone"], [], w)
            # Models: four quarters, three with a leader, one colour per leading model, a "new" where it changed.
            self.assertEqual(r["quarters"], 4, w)
            self.assertEqual(r["leads"], 3, w)
            self.assertEqual(r["rests"], 3, w)
            self.assertEqual(r["leadColors"], 2, w)
            self.assertEqual(r["newChips"], 1, w)
            self.assertTrue(r["q1VsQ3"], w)
            for t in ("240 turns", "80%", "2 models", "700 turns", "47%", "no activity", "model-one", "model-two"):
                self.assertIn(t, r["models"], w)
            # Craft: one dot per skill, a stair per step, the who-picked bar, the top-skill bars.
            self.assertEqual(r["haveDots"], 30, w)
            self.assertEqual(r["usedDots"], 42, w)
            self.assertEqual(r["steps"], 46, w)          # 230 steps, 5 per stair
            self.assertEqual(r["split"], 2, w)
            self.assertEqual(r["topBars"], 2, w)
            for t in ("30", "42", "500", "230 steps", "Harness A", "≤ 120", "380"):
                self.assertIn(t, r["craft"], w)
            # Beyond: pairs fold into one bar each; no-data stays visible as a dashed track.
            self.assertEqual(r["rows"], 5, w)
            self.assertEqual(r["inner"], 2, w)
            self.assertEqual(r["none"], ["chat"], w)
            self.assertTrue(r["noneDashed"], w)
            self.assertEqual(r["badges"], ["read", "partly read", "off"], w)
            for t in ("600 · 450", "80 · 70", "321+", "no data", "12", "7"):
                self.assertIn(t, r["beyond"], w)


if __name__ == "__main__":
    unittest.main()
