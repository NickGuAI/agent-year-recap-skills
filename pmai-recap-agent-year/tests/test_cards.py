"""Share cards: every section of the page (but the finale, which is the poster)
gets Copy and Download, on a made-up fixture. The browser half (each card
downloads as PNG and copies to the clipboard) is `scripts/check_page.mjs`."""

from __future__ import annotations

import json
import re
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


def sections(html: str):
    main = html.split("<main>", 1)[1].split("</main>", 1)[0]
    return re.findall(r"<section\b[^>]*>(.*?)</section>", main, flags=re.S)


class ShareCards(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(cls.tmp.name)
        data = run_collect(build_home(root), root / "out", ["--owner-label", "Ada"])
        cls.html = render.page(data)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_every_section_but_the_finale_gets_a_card(self):
        found = sections(self.html)
        self.assertGreaterEqual(len(found), 17)
        finale = [s for s in found if 'id="poster"' in s]
        self.assertEqual(len(finale), 1, "the finale is the poster, with its own copy and download")
        for body in found:
            if 'id="poster"' in body:
                continue
            # the share row is appended to the section's rail
            self.assertIn('class="rail"', body)
        # a card is named after its section: the eyebrow, or the headline for the hero
        named = [s for s in found if 'id="poster"' not in s and 'class="eyebrow"' not in s]
        self.assertEqual(len(named), 1, "only the archetype section draws its eyebrow in script")
        self.assertIn('id="p-archetype"', named[0])

    def test_script_and_styles_ship_inline(self):
        self.assertIn("function shareCards(o)", self.html)          # pmai-draw-visuals, inlined
        self.assertIn('querySelectorAll(o.sections || "main > section")', self.html)
        self.assertIn("if (sec.matches(skip) || sec.querySelector(skip)) return;", self.html)
        self.assertIn('V.shareCards({ kicker: "AGENT YEAR RECAP", mark: year, pageClass: "recap-page", skip: "#poster",', self.html)
        for needle in ('data-act="copy"', 'data-act="download"', '"agent-recap-" + year + "-" + key + ".png"',
                       "new ClipboardItem", "foreignObject", "toBlob"):
            self.assertIn(needle, self.html)
        for rule in (".share {", ".share-btn {", ".card-snap .seg"):
            self.assertIn(rule, self.html)

    def test_work_card_leaves_out_the_folder_list_and_cards_fall_back(self):
        # the folder and repository list is marked and removed from the Work card
        self.assertIn('Wk ? " card-skip" : ""', self.html)
        self.assertIn('<dl class="work-list card-skip">', self.html)   # descriptions stay on the page, not the card
        self.assertIn('.share, .card-skip, script, canvas', self.html)
        # a browser that refuses the foreignObject drawing still gets a canvas-only card
        self.assertIn("function plain(sec, name)", self.html)
        self.assertIn("return full(sec, name).catch(function () { return plain(sec, name); });", self.html)

    def test_card_carries_name_and_year_but_no_network(self):
        js = (SKILL / "assets" / "recap.js").read_text(encoding="utf-8")
        call = js[js.index("V.shareCards({"):js.index('console.warn("share cards: "')]
        self.assertIn("owner", call)
        self.assertIn("year", call)
        self.assertIn("AGENT YEAR RECAP", call)
        lib = (SKILL.parent / "pmai-draw-visuals" / "assets" / "visuals.js").read_text(encoding="utf-8")
        block = lib[lib.index("function shareCards(o)"):lib.index("function infoToggles(o)")]
        for needle in ("http://", "https://", "fetch(", "XMLHttpRequest"):
            if needle == "http://":   # only the XML namespaces the SVG wrapper needs
                self.assertEqual(set(re.findall(r"http://[^\"' ]+", block)),
                                 {"http://www.w3.org/1999/xhtml", "http://www.w3.org/2000/svg"})
                continue
            self.assertNotIn(needle, block)

    def test_owner_name_reaches_the_page(self):
        data = self.html.split('<script id="recap-data" type="application/json">', 1)[1].split("</script>", 1)[0]
        self.assertEqual(json.loads(data)["owner_label"], "Ada")   # the card footer's name

    def test_page_check_covers_cards(self):
        check = (SKILL / "scripts" / "check_page.mjs").read_text(encoding="utf-8")
        for needle in ("share_cards_${width}", "iframe_share_cards", 'data-act="download"', 'data-act="copy"'):
            self.assertIn(needle, check)


if __name__ == "__main__":
    unittest.main()
