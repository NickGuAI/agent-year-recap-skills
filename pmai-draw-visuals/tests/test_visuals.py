"""pmai-draw-visuals: the library, the example page and, with a browser, the page check."""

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

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))

import pmai_visuals  # noqa: E402

API = ("colors", "series", "val", "int", "big", "bnd", "pct", "day", "hour", "esc", "el", "how", "nodata", "safe", "stat",
       "bars", "segButtons", "wireSeg", "onWidth", "watchWidth", "svgEl", "tip", "svgText", "hatchLines", "svgBars", "annular",
       "ring", "dial", "river", "waffle", "dotGrid", "gridKey", "calendar", "canvasKit", "shareCards", "infoToggles")


def node_eval(expr: str) -> object:
    """Load visuals.js in Node with a stub window and return JSON of expr."""
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("node not found")
    js = pmai_visuals.script()
    prog = ("const window = {addEventListener() {}}; const document = {};\n" + js +
            "\nconst V = window.PmaiVisuals;\nprocess.stdout.write(JSON.stringify(" + expr + "));")
    out = subprocess.run([node, "-e", prog], capture_output=True, text=True, timeout=60)
    if out.returncode:
        raise AssertionError(out.stderr[-800:])
    return json.loads(out.stdout)


class Library(unittest.TestCase):
    def test_exports_the_whole_api(self):
        keys = node_eval("Object.keys(V)")
        for name in API:
            self.assertIn(name, keys)

    def test_formats_numbers_with_their_bounds(self):
        got = node_eval('[V.big(123456789012), V.bnd({bound: "lower"}, "12.3B"), V.bnd({bound: "upper"}, "4.5K"), '
                        'V.pct(0.625, 0), V.int(1234567), V.day("2026-07-18").label, V.hour(7), V.esc("<a>")]')
        self.assertEqual(got, ["123B", "12.3B+", "≤ 4.5K", "63%", "1,234,567", "Jul 18", "07:00", "&lt;a&gt;"])

    def test_dot_grid_and_key_are_plain_svg_and_html(self):
        grid, key = node_eval('[V.dotGrid("square", 100, 3.5, 20, ["#E4572E", "#7FB89A", "#1F4D3A"], ["on", "off"]), '
                              'V.gridKey([["#E4572E", "Rain", true]], ["Rainy days", "11 of 30"])]')
        self.assertEqual(grid.count("data-on=\"1\""), 3)
        self.assertIn('data-part="0.50"', grid)              # the fraction drawn as part of a square
        self.assertIn('data-grid="square"', grid)
        self.assertIn('data-card-row="Rainy days"', key)     # what the canvas-only card prints

    def test_bars_put_the_lead_first(self):
        html = node_eval('V.bars([{name: "Green", value: 3, label: "3"}, {name: "Black", value: 1, label: "1"}])')
        self.assertEqual(html.count('class="bar-row"'), 2)
        self.assertIn('bar-fill lead" style="width:100%"', html)
        self.assertIn('style="width:33%"', html)

    def test_no_network_and_no_owner_in_the_library(self):
        js = pmai_visuals.script()
        self.assertEqual(set(re.findall(r"https?://[^\"' ]+", js)), {"http://www.w3.org/1999/xhtml", "http://www.w3.org/2000/svg"})
        for needle in ("fetch(", "XMLHttpRequest", "sendBeacon", "WebSocket", "import("):
            self.assertNotIn(needle, js)
        for name in ("recap", "AGENT YEAR", "owner", "DATA."):
            self.assertNotIn(name, js)

    def test_styles_inline_both_fonts_then_the_css(self):
        css = pmai_visuals.styles()
        self.assertEqual(css.count("@font-face"), 2)
        self.assertLess(css.index("@font-face"), css.index("--dopa-cream"))
        for rule in (".share {", "details.info > summary", ".bar-row {", ".card {", "[data-band=\"forest\"]"):
            self.assertIn(rule, css)
        self.assertNotIn("http", css.split("--dopa-cream")[1])


class Example(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.page = Path(cls.tmp.name) / "example.html"
        out = subprocess.run([sys.executable, str(SKILL / "scripts" / "pmai_visuals.py"), "example", "--out", str(cls.page)],
                             capture_output=True, text=True, timeout=60)
        assert out.returncode == 0, out.stderr
        cls.html = cls.page.read_text(encoding="utf-8")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_page_is_self_contained(self):
        self.assertLess(len(self.html.encode("utf-8")), pmai_visuals.MAX_BYTES)
        self.assertEqual(set(re.findall(r"https?://[^\"' )]+", self.html)), {"http://www.w3.org/1999/xhtml", "http://www.w3.org/2000/svg"})
        self.assertNotRegex(self.html, r"<(link|img|iframe)\b")
        self.assertLess(self.html.index("root.PmaiVisuals = {"), self.html.index("var V = window.PmaiVisuals"))
        for token in ("__STYLES__", "__VISUALS__", "__PAGE_JS__", "__DATA__", "__TITLE__"):
            self.assertNotIn(token, self.html)

    def test_example_data_is_made_up(self):
        data = json.loads((SKILL / "examples" / "example-data.json").read_text(encoding="utf-8"))
        self.assertEqual(data["title"], "Tea shop year")
        self.assertNotRegex(json.dumps(data), r"@|/home/|/Users/|~/")

    def test_json_cannot_close_its_script(self):
        self.assertEqual(json.loads(pmai_visuals.json_for_script({"x": "</script>"})), {"x": "</script>"})
        self.assertNotIn("</script>", pmai_visuals.json_for_script({"x": "</script>"}))

    def page_check(self, page: Path, shots: Path) -> dict:
        node, chrome = shutil.which("node"), os.environ.get("CHROME") or shutil.which("google-chrome") or shutil.which("chromium") \
            or shutil.which("chromium-browser")
        if not node or not chrome:
            self.skipTest("node or Chrome not found")
        root = subprocess.run(["npm", "root", "-g"], capture_output=True, text=True).stdout.strip() if shutil.which("npm") else ""
        env = dict(os.environ, NODE_PATH=root)
        out = subprocess.run([node, str(SKILL / "scripts" / "check_visuals.mjs"), str(page), str(shots), "--chrome", chrome],
                             capture_output=True, text=True, timeout=600, env=env)
        if out.returncode == 2:
            self.skipTest("Playwright not installed: " + out.stderr.strip()[:200])
        return json.loads(out.stdout)

    def test_page_check_in_a_browser(self):
        shots = Path(self.tmp.name) / "shots"
        report = self.page_check(self.page, shots)
        failed = {k: v["detail"] for k, v in report["checks"].items() if not v["pass"]}
        self.assertEqual(failed, {})
        for name in ("common_region", "number_beside_shape", "one_colour_per_category", "one_focal_figure", "peers_alike", "hierarchy",
                     "palette_only", "hues_per_chart", "marks_labelled", "words_per_block", "chunks_per_section", "charts_fit_their_box", "no_motion"):
            self.assertIn(f"{name}_1440", report["checks"])
            self.assertIn(f"{name}_390", report["checks"])
        for width in ("1440", "390"):
            self.assertTrue((shots / f"page-{width}.png").exists())
        self.assertTrue(list(shots.glob("card-*-390-fallback.png")))

    def test_principle_checks_catch_a_badly_drawn_page(self):
        # one category in two colours, two equal main figures, a chart outside any card,
        # an off-palette colour, a 30-word paragraph in view and two section headings
        body = ('<div class="pv-page"><main><section><div class="rail"><div class="section-head"><div><span class="eyebrow">Bad</span>'
                '<h2>Badly drawn</h2><h2>Twice</h2></div></div>'
                '<div class="grid g2"><div class="card">' + "<div class='stat-value'>10</div><div class='bars-a'></div></div>"
                '<div class="card"><div class="stat-value">20</div><div class="bars-b"></div></div></div>'
                '<div class="loose"></div><p>' + " ".join(["word"] * 30) + '</p></div></section></main></div>')
        js = ("var V = window.PmaiVisuals;"
              "document.querySelector('.bars-a').appendChild(V.waffle([{name: 'Green', value: 3, color: '#E4572E'}], 200));"
              "document.querySelector('.bars-b').appendChild(V.waffle([{name: 'Green', value: 3, color: '#1F4D3A'}], 200));"
              "var s = V.svgBars([1, 2, 3], ['a', 'b', 'c'], {aria: 'loose'}); s.querySelector('rect').setAttribute('fill', '#00FF00');"
              "document.querySelector('.loose').appendChild(s); V.infoToggles(); V.shareCards();")
        page = Path(self.tmp.name) / "bad.html"
        page.write_text("<!doctype html><html><head><meta charset='utf-8'><style>" + pmai_visuals.styles() + "</style></head><body>" + body +
                        "<script>" + pmai_visuals.script() + "</script><script>" + js + "</script></body></html>", encoding="utf-8")
        report = self.page_check(page, Path(self.tmp.name) / "bad-shots")
        failed = {k for k, v in report["checks"].items() if not v["pass"]}
        for name in ("one_colour_per_category", "one_focal_figure", "common_region", "palette_only", "words_per_block", "hierarchy"):
            self.assertIn(f"{name}_1440", failed)
        self.assertFalse(report["pass"])


if __name__ == "__main__":
    unittest.main()
