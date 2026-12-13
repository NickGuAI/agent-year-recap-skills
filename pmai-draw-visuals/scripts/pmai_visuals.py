#!/usr/bin/env python3
"""PMAI Dopamine visuals for a self-contained HTML page.

As a module, for a skill that writes a page:

    sys.path.insert(0, "<skills>/pmai-draw-visuals/scripts")
    import pmai_visuals
    css = pmai_visuals.styles()   # @font-face rules (fonts inlined) + visuals.css
    js = pmai_visuals.script()    # visuals.js: defines window.PmaiVisuals

Put the styles in one <style> in <head> and the script in a <script> before
the page's own. Everything is inlined, so the page makes no network request.

As a command, it writes the made-up example page:

    python3 pmai_visuals.py example --out example.html
"""

from __future__ import annotations

import argparse
import base64
import html
import json
import sys
from pathlib import Path

if sys.version_info < (3, 9):
    raise SystemExit("pmai_visuals needs Python 3.9 or newer")

ASSETS = Path(__file__).resolve().parents[1] / "assets"
EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
FONTS = (
    ("Inter", "Inter-Variable-latin.woff2", "400 800"),
    ("Bricolage Grotesque", "BricolageGrotesque-Variable-latin.woff2", "500 800"),
)
MAX_BYTES = 5 * 1024 * 1024


def font_faces(assets: Path = ASSETS) -> str:
    rules = []
    for family, filename, weight in FONTS:
        path = assets / "fonts" / filename
        if not path.exists():
            continue  # the font stacks fall back to system fonts
        data = base64.b64encode(path.read_bytes()).decode("ascii")
        rules.append(
            '@font-face{font-family:"%s";src:url(data:font/woff2;base64,%s) format("woff2");'
            "font-weight:%s;font-style:normal;font-display:swap;}" % (family, data, weight)
        )
    return "\n".join(rules)


def css(assets: Path = ASSETS) -> str:
    return (assets / "visuals.css").read_text(encoding="utf-8")


def styles(assets: Path = ASSETS) -> str:
    """The fonts, then the PMAI Dopamine CSS; a page's own CSS goes after."""
    return font_faces(assets) + "\n" + css(assets)


def script(assets: Path = ASSETS) -> str:
    return (assets / "visuals.js").read_text(encoding="utf-8")


def json_for_script(data) -> str:
    """JSON safe inside <script type="application/json">: nothing can close the tag."""
    return json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")


def example_page(data: dict, examples: Path = EXAMPLES) -> str:
    template = (examples / "example.html").read_text(encoding="utf-8")
    return (template
            .replace("__TITLE__", html.escape(str(data.get("title", "Example"))))
            .replace("__STYLES__", styles())
            .replace("__VISUALS__", script())
            .replace("__PAGE_JS__", (examples / "example.js").read_text(encoding="utf-8"))
            .replace("__DATA__", json_for_script(data)))


def write(text: str, out: Path) -> Path:
    size = len(text.encode("utf-8"))
    if size > MAX_BYTES:
        raise SystemExit(f"page would be {size} bytes, over the 5 MB limit")
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    ex = sub.add_parser("example", help="write the made-up example page")
    ex.add_argument("--data", type=Path, default=EXAMPLES / "example-data.json")
    ex.add_argument("--out", type=Path, required=True)
    args = ap.parse_args(argv)
    if args.cmd == "example":
        data = json.loads(args.data.read_text(encoding="utf-8"))
        print(write(example_page(data), args.out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
