"""check_text_blocks.py on made-up pages in headless Chrome (skipped without Chrome)."""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import check_text_blocks as ctb  # noqa: E402

CHROME = ctb.find_chrome()
WORDS = ("alpha bravo charlie delta echo foxtrot golf hotel india juliet kilo lima mike "
         "november oscar papa quebec romeo sierra tango uniform victor whiskey xray yankee "
         "zulu amber birch cedar dune").split()


def words(n: int, start: int = 0) -> str:
    return " ".join(WORDS[(start + i) % len(WORDS)] for i in range(n))


def page(body: str, style: str = "") -> str:
    return ("<!doctype html><html><head><meta charset=\"utf-8\"><title>Fixture</title>"
            f"<style>body {{ font: 14px sans-serif; }} {style}</style></head><body>{body}</body></html>")


@unittest.skipUnless(CHROME, "no Chrome found (google-chrome, chromium or chromium-browser, or $CHROME); "
                             "the text-block tests need a headless browser")
class CheckTextBlocksTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def write(self, html: str) -> Path:
        path = Path(self.tmp.name) / "fixture.html"
        path.write_text(html, encoding="utf-8")
        return path

    def measure(self, html: str, widths=(1440,)) -> dict:
        return ctb.measure(self.write(html), list(widths), 25, CHROME)

    def test_thirty_word_paragraph_fails_with_exit_1_and_json(self) -> None:
        path = self.write(page(f"<h1>Short title</h1><p class=\"note\">{words(30)}</p>"))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = ctb.main([str(path), "--json", "--widths", "1440,390", "--chrome", CHROME])
        self.assertEqual(code, 1)
        report = json.loads(out.getvalue())
        self.assertFalse(report["pass"])
        self.assertEqual(report["limit"], 25)
        for width in ("1440", "390"):
            res = report["widths"][width]
            self.assertEqual(res["inner_width"], int(width))
            self.assertEqual(res["blocks"], 2)
            self.assertEqual(res["max"]["words"], 30)
            self.assertEqual([(o["tag"], o["cls"], o["words"]) for o in res["over"]], [("p", "note", 30)])

    def test_short_blocks_pass_with_exit_0(self) -> None:
        path = self.write(page(f"<h1>{words(3)}</h1><p>{words(25)}</p><div><span>{words(4)}</span></div>"))
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(ctb.main([str(path), "--widths", "1440", "--chrome", CHROME]), 0)

    def test_inline_markup_counts_with_its_paragraph(self) -> None:
        body = (f"<p>{words(10)} <strong>{words(10, 10)}</strong> <a href=\"#x\">{words(5, 20)}</a> "
                f"<em>{words(5, 25)}</em></p>")
        res = self.measure(page(body))["widths"]["1440"]
        self.assertEqual(res["blocks"], 1)
        self.assertEqual((res["max"]["tag"], res["max"]["words"]), ("p", 30))
        self.assertEqual(len(res["over"]), 1)

    def test_closed_details_do_not_count_but_open_ones_do(self) -> None:
        closed = self.measure(page(f"<details><summary>More</summary><p>{words(30)}</p></details>"))
        self.assertTrue(closed["pass"])
        self.assertEqual(closed["widths"]["1440"]["blocks"], 1)   # only the summary
        opened = self.measure(page(f"<details open><summary>More</summary><p>{words(30)}</p></details>"))
        self.assertFalse(opened["pass"])
        self.assertEqual(opened["widths"]["1440"]["over"][0]["words"], 30)

    def test_svg_text_counts_per_element(self) -> None:
        body = ('<svg width="1200" height="80" viewBox="0 0 1200 80">'
                f'<text x="4" y="20" font-size="12">{words(20)}</text>'
                f'<text x="4" y="50" font-size="12">{words(20, 5)}</text></svg>')
        res = self.measure(page(body))
        self.assertTrue(res["pass"])
        self.assertEqual(res["widths"]["1440"]["blocks"], 2)
        self.assertEqual((res["widths"]["1440"]["max"]["tag"], res["widths"]["1440"]["max"]["words"]), ("text", 20))
        long_text = self.measure(page('<svg width="1400" height="40" viewBox="0 0 1400 40">'
                                      f'<text x="4" y="20" font-size="11">{words(30)}</text></svg>'))
        self.assertFalse(long_text["pass"])
        self.assertEqual(long_text["widths"]["1440"]["over"][0]["tag"], "text")

    def test_block_written_by_a_script_on_load_counts(self) -> None:
        body = ("<div id=\"slot\"></div><script>window.addEventListener('load', function () {"
                "var p = document.createElement('p'); p.className = 'late';"
                f"p.textContent = '{words(30)}'; document.getElementById('slot').appendChild(p); }});</script>")
        res = self.measure(page(body))
        self.assertFalse(res["pass"])
        self.assertEqual([(o["cls"], o["words"]) for o in res["widths"]["1440"]["over"]], [("late", 30)])

    def test_block_shown_only_on_narrow_screens_fails_only_at_390(self) -> None:
        style = ".narrow { display: none; } @media (max-width: 600px) { .narrow { display: block; } }"
        res = self.measure(page(f"<h1>Title</h1><p class=\"narrow\">{words(30)}</p>", style), widths=(1440, 390))
        self.assertFalse(res["pass"])
        self.assertEqual(res["widths"]["1440"]["over"], [])
        self.assertEqual(res["widths"]["1440"]["inner_width"], 1440)
        self.assertEqual([o["cls"] for o in res["widths"]["390"]["over"]], ["narrow"])
        self.assertEqual(res["widths"]["390"]["inner_width"], 390)


class FindChromeTest(unittest.TestCase):
    def test_no_chrome_gives_exit_2(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "fixture.html"
            path.write_text(page("<p>Hello</p>"), encoding="utf-8")
            err = io.StringIO()
            with contextlib.redirect_stderr(err), unittest.mock.patch.object(ctb, "find_chrome", return_value=None):
                self.assertEqual(ctb.main([str(path)]), 2)
            self.assertIn("no Chrome found", err.getvalue())


if __name__ == "__main__":
    unittest.main()
