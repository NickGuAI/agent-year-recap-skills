"""Visual rules: no text block on the page, method notes behind one info
toggle per section, never on a share card. On a made-up fixture.

The browser half runs the text-block checker CLI
(`pmai-check-text-blocks/scripts/check_text_blocks.py`) on the rendered page
at 1440 and 390 px; it is skipped when the checker or Chrome is missing.
`scripts/check_page.mjs` runs the same measure and checks the toggles."""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILL = HERE.parent
sys.path.insert(0, str(SKILL / "scripts"))
sys.path.insert(0, str(HERE))

from agent_recap import render  # noqa: E402
from test_recap import build_home, run_collect  # noqa: E402

LIMIT = 25
# the skills this one uses are installed beside it
CHECKER = SKILL.parent / "pmai-check-text-blocks" / "scripts" / "check_text_blocks.py"
NOTES = [{"title": "More agents", "text": "Agent-started turns grew each quarter.", "cites": ["focus.shifts.delegated_share"]},
         {"title": "Longer runs", "text": "Each prompt set off more model turns.", "cites": ["focus.shifts.turns_per_prompt"]},
         {"title": "One lead harness", "text": "One harness led every quarter.", "cites": ["focus.shifts.lead_harness"]}]

INLINE = {"a", "abbr", "b", "code", "em", "i", "small", "span", "strong", "sub", "sup", "u", "br"}
HIDDEN = {"script", "style", "title", "details", "canvas", "template", "noscript"}
VOID = {"br", "img", "input", "meta", "link", "hr", "source", "wbr"}


class Blocks(HTMLParser):
    """Words per block in static HTML, the way textblocks.js groups them:
    inline tags add to their block; closed <details> (all of the template's),
    canvas fallback content and scripts are not shown."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack, self.hidden, self.counts, self.seen = [], 0, {}, 0

    def handle_starttag(self, tag, attrs):
        if tag in VOID:
            return
        if tag in HIDDEN:
            self.hidden += 1
        self.seen += 1
        self.stack.append((tag, self.seen))

    def handle_endtag(self, tag):
        while self.stack:
            t, _ = self.stack.pop()
            if t in HIDDEN:
                self.hidden -= 1
            if t == tag:
                break

    def handle_data(self, data):
        if self.hidden or not data.strip():
            return
        box = next(((t, i) for t, i in reversed(self.stack) if t not in INLINE), ("body", -1))
        words = [w for w in data.split() if re.search(r"\w", w)]
        if words:
            text, n = self.counts.get(box, ("", 0))
            self.counts[box] = ((text + " " + data.strip()).strip(), n + len(words))


class VisualRules(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(cls.tmp.name)
        data = run_collect(build_home(root), root / "out", ["--owner-label", "Ada"])
        cls.page = root / "out" / "recap-2026.html"
        render.write(data, cls.page, notes=NOTES)
        cls.html = cls.page.read_text(encoding="utf-8")
        # the page's two scripts: pmai-draw-visuals, then the recap's own
        cls.js = ((SKILL.parent / "pmai-draw-visuals" / "assets" / "visuals.js").read_text(encoding="utf-8") + "\n" +
                  (SKILL / "assets" / "recap.js").read_text(encoding="utf-8"))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_no_text_block_in_the_browser(self):
        if not CHECKER.exists():
            self.skipTest(f"text-block checker not installed at {CHECKER}")
        res = subprocess.run([sys.executable, str(CHECKER), str(self.page), "--limit", str(LIMIT), "--widths", "1440,390", "--json"],
                             capture_output=True, text=True, timeout=600)
        if res.returncode == 2:
            self.skipTest("text-block checker found no browser: " + (res.stderr or res.stdout).strip()[:200])
        self.assertIn(res.returncode, (0, 1), res.stderr[-500:])
        report = json.loads(res.stdout)
        self.assertEqual(report["limit"], LIMIT)
        self.assertEqual(set(report["widths"]), {"1440", "390"})
        over = {w: [f'{o["words"]} words, {o["tag"]}.{o["cls"]}: {o["text"]}' for o in r["over"]] for w, r in report["widths"].items()}
        self.assertTrue(report["pass"] and res.returncode == 0, f"visible blocks over {LIMIT} words: {over}")
        for w, r in report["widths"].items():
            self.assertGreater(r["blocks"], 0, w)

    def test_template_has_no_visible_paragraph_over_the_limit(self):
        template = (SKILL / "assets" / "template.html").read_text(encoding="utf-8")
        body = template.split("<body>", 1)[1]
        parser = Blocks()
        parser.feed(body)
        over = [(n, t) for t, n in parser.counts.values() if n > LIMIT]
        self.assertEqual(over, [])
        # the generated footnote (about 30 words) sits behind the footer's toggle
        foot = template.split("<footer", 1)[1]
        self.assertLess(foot.index("<details"), foot.index("__FOOTNOTE__"))
        # the poster's description is the canvas's accessible name, not a paragraph
        self.assertRegex(template, r'<canvas id="poster"[^>]*aria-labelledby="poster-alt"[^>]*><p id="poster-alt"></p></canvas>')
        self.assertNotRegex(template, r'class="how"')

    def test_info_toggle_is_closed_and_card_skip(self):
        for needle in ('box.className = "info card-skip";', "function infoToggles(o)", 'try { V.infoToggles({ skip: "#poster" }); }',
                       "new MutationObserver(gather)", '!n.closest("details, .info-note")'):
            self.assertIn(needle, self.js)
        self.assertNotRegex(self.js, r"<details[^>]*\bopen\b")
        # the toggles are placed before the share cards are wired, and cards drop card-skip
        self.assertLess(self.js.index("try { V.infoToggles("), self.js.index("V.shareCards({"))
        self.assertIn(".share, .card-skip, script, canvas", self.js)
        self.assertIn("n.closest(\".share, .card-skip\")", self.js)   # the canvas-only card too
        self.assertIn("details.info > summary", self.html)   # styles ship inline

    def test_long_no_data_reasons_go_behind_the_tap(self):
        self.assertIn('how("No data: " + reason)', self.js)
        self.assertIn('class="info-slot"', self.js)        # the archetype's toggle slot
        self.assertNotIn('<p style="margin-top:1.25rem;max-width:44rem">Rule: ', self.js)

    def test_page_follows_the_drawing_principles(self):
        # pmai-draw-visuals' perception checks (Gestalt grouping, hierarchy, encoding) on a recap page from made-up logs
        import os
        import shutil
        check = SKILL.parent / "pmai-draw-visuals" / "scripts" / "check_visuals.mjs"
        node = shutil.which("node")
        chrome = os.environ.get("CHROME") or shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
        if not node or not chrome:
            self.skipTest("node or Chrome not found")
        root = subprocess.run(["npm", "root", "-g"], capture_output=True, text=True).stdout.strip() if shutil.which("npm") else ""
        out = subprocess.run([node, str(check), str(self.page), str(Path(self.tmp.name) / "visuals"), "--chrome", chrome, "--skip", "#poster"],
                             capture_output=True, text=True, timeout=600, env=dict(os.environ, NODE_PATH=root))
        if out.returncode == 2:
            self.skipTest("Playwright not installed: " + out.stderr.strip()[:200])
        report = json.loads(out.stdout)
        failed = {k: v["detail"] for k, v in report["checks"].items() if not v["pass"]}
        self.assertEqual(failed, {})

    def test_page_check_runs_the_text_block_check(self):
        check = (SKILL / "scripts" / "check_page.mjs").read_text(encoding="utf-8")
        for needle in ('"../../pmai-check-text-blocks/scripts/textblocks.js"', "const WORD_LIMIT = 25;", "textBlocks(${WORD_LIMIT})",
                       "text_blocks_${width}", "info_toggles_${width}", "info_toggle_keyboard_${width}", "for (const width of [1440, 390])"):
            self.assertIn(needle, check)
        self.assertTrue((SKILL.parent / "pmai-check-text-blocks" / "scripts" / "textblocks.js").exists())


if __name__ == "__main__":
    unittest.main()
