"""privacy_scan.py on made-up files."""

from __future__ import annotations

import contextlib
import gzip
import io
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import privacy_scan  # noqa: E402


class PrivacyScanTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def run_scan(self, *args: str) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = privacy_scan.main(list(args))
        return code, out.getvalue()

    def test_clean_file_exits_0(self) -> None:
        page = self.dir / "page.html"
        page.write_text('<p>Tokens: 1,200,000. Top project: demo-app.</p>'
                        '<style>@font-face{src:url(data:font/woff2;base64,AAAAdeadbeefdeadbeefdeadbeef==)}</style>',
                        encoding="utf-8")
        self.assertEqual(self.run_scan(str(page)), (0, "page.html: clean\n"))

    def test_each_rule_is_found_and_masked(self) -> None:
        secrets = {
            "absolute path": "/home/ada/projects",
            "home shorthand": "~/notes",
            "email address": "ada@example.org",
            "uuid": "123e4567-e89b-42d3-a456-426614174000",
            "long hex id": "0123456789abcdef0123",
            "secret-shaped token": "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2",
        }
        data = self.dir / "metrics.json"
        data.write_text("\n".join(f'"{k}": "{v}"' for k, v in secrets.items()), encoding="utf-8")
        code, out = self.run_scan(str(data))
        self.assertEqual(code, 1)
        for rule, value in secrets.items():
            self.assertIn(f"metrics.json: {rule}: ", out)
            self.assertNotIn(value, out)

    def test_forbidden_strings_and_gzip(self) -> None:
        forbid = self.dir / "forbid.txt"
        forbid.write_text("Ada Lovelace\n\nNorth School\n", encoding="utf-8")
        sessions = self.dir / "sessions.json.gz"
        with gzip.open(sessions, "wt", encoding="utf-8") as fh:
            fh.write('[{"label": "north school robotics"}]')
        code, out = self.run_scan(str(sessions), "--forbid-file", str(forbid))
        self.assertEqual(code, 1)
        self.assertIn("sessions.json.gz: private string: Nort…12 chars", out)
        self.assertNotIn("Ada", out)

    def test_allow_skips_an_expected_finding(self) -> None:
        page = self.dir / "page.html"
        page.write_text("<p>Contact: hello@example.org</p>", encoding="utf-8")
        self.assertEqual(self.run_scan(str(page))[0], 1)
        self.assertEqual(self.run_scan(str(page), "--allow", r"^hello@example\.org$")[0], 0)


if __name__ == "__main__":
    unittest.main()
