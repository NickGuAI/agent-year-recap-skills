#!/usr/bin/env python3
"""Measure the visible text blocks of an HTML page in headless Chrome.

    python3 check_text_blocks.py PAGE [--limit 25] [--widths 1440,390] [--chrome PATH] [--json]

The page is copied to a private temporary file with a script added before
</body>, and for each width Chrome opens a small wrapper page that holds the
copy in an iframe exactly that wide (headless Chrome will not make a window
narrower than 500 px, and media queries follow the iframe's width). After the
page's load event, two animation frames (or 100 ms each, as headless Chrome
may not draw frames) and a short wait, the script runs textBlocks(limit) from
textblocks.js (next to this file) and posts the result, with the page's
innerWidth, to the wrapper, which writes it into an attribute on its <html>.
Chrome prints that DOM (--dump-dom) and this script reads the attribute back.
innerWidth shows the width took effect.

Exit 0: no block over the limit at any width. Exit 1: a block is over the
limit (each one is printed). Exit 2: nothing measured (no Chrome, Chrome gave
no result, or the page was not the asked width).

No dependencies beyond Python 3.9 and Chrome or Chromium. Chrome is taken from
--chrome, then $CHROME, then google-chrome, chromium or chromium-browser on
PATH.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import unquote

HERE = Path(__file__).resolve().parent
TEXTBLOCKS_JS = HERE / "textblocks.js"
ATTR = "data-check-text-blocks"
CHROME_NAMES = ("google-chrome", "chromium", "chromium-browser")
SETTLE_MS = 300

RUNNER = """
<script>
%(textblocks)s
(function () {
  function run() {
    var out;
    try { out = textBlocks(%(limit)d); } catch (e) { out = {error: String(e && e.message || e)}; }
    out.inner_width = window.innerWidth;
    var text = encodeURIComponent(JSON.stringify(out));
    if (window.parent !== window) window.parent.postMessage({checkTextBlocks: text}, "*");
    else document.documentElement.setAttribute("%(attr)s", text);
  }
  // Headless Chrome under a virtual time budget does not always draw frames,
  // so each frame waits for requestAnimationFrame or 100 ms, whichever is first.
  function frame(next) {
    var done = false;
    function go() { if (!done) { done = true; next(); } }
    requestAnimationFrame(go); setTimeout(go, 100);
  }
  function settle() { frame(function () { frame(function () { setTimeout(run, %(settle)d); }); }); }
  if (document.readyState === "complete") settle(); else window.addEventListener("load", settle);
})();
</script>
"""


WRAPPER = """<!doctype html><html><head><meta charset="utf-8">
<style>html, body { margin: 0; } iframe { border: 0; display: block; }</style></head><body>
<iframe src="page.html" style="width: %(width)dpx; height: 900px"></iframe>
<script>
window.addEventListener("message", function (e) {
  if (e.data && e.data.checkTextBlocks) document.documentElement.setAttribute("%(attr)s", e.data.checkTextBlocks);
});
</script></body></html>
"""


class MeasureError(Exception):
    """The page could not be measured (exit 2)."""


def find_chrome(explicit: str | None = None) -> str | None:
    for candidate in (explicit, os.environ.get("CHROME")):
        if candidate:
            found = shutil.which(candidate) or (candidate if Path(candidate).is_file() else None)
            if found:
                return found
    for name in CHROME_NAMES:
        found = shutil.which(name)
        if found:
            return found
    return None


def instrument(html: str, page: Path, limit: int) -> str:
    """The page with a <base> pointing at its folder and the measuring script before </body>."""
    script = RUNNER % {"textblocks": TEXTBLOCKS_JS.read_text(encoding="utf-8"), "limit": limit,
                       "attr": ATTR, "settle": SETTLE_MS}
    if not re.search(r"<base\b", html, re.I):
        folder = page.resolve().parent.as_uri()
        base = '<meta charset="utf-8"><base href="%s">' % (folder if folder.endswith("/") else folder + "/")
        at = (re.search(r"<head\b[^>]*>", html, re.I) or re.search(r"<html\b[^>]*>", html, re.I)
              or re.search(r"<!doctype[^>]*>", html, re.I))
        cut = at.end() if at else 0     # never before the doctype, which would switch to quirks mode
        html = html[:cut] + base + html[cut:]
    ends = [m.start() for m in re.finditer(r"</body\s*>", html, re.I)]
    if ends:
        return html[:ends[-1]] + script + html[ends[-1]:]
    return html + script


def run_chrome(chrome: str, uri: str, width: int, profile: Path, no_sandbox: bool) -> subprocess.CompletedProcess:
    cmd = [chrome, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--no-first-run",
           "--no-default-browser-check", "--disable-extensions", "--mute-audio",
           "--run-all-compositor-stages-before-draw",
           f"--user-data-dir={profile}", f"--window-size={max(width, 500)},900",
           "--virtual-time-budget=5000", "--dump-dom", uri]
    if no_sandbox:
        cmd.insert(1, "--no-sandbox")
    return subprocess.run(cmd, capture_output=True, text=True, timeout=120, check=False)


def measure_width(chrome: str, workdir: Path, width: int) -> dict:
    wrapper = workdir / f"run-{width}.html"
    wrapper.write_text(WRAPPER % {"width": width, "attr": ATTR}, encoding="utf-8")
    no_sandbox = hasattr(os, "geteuid") and os.geteuid() == 0
    for attempt in range(2):
        proc = run_chrome(chrome, wrapper.as_uri(), width, workdir / f"profile-{width}-{attempt}", no_sandbox)
        found = re.search(ATTR + r'="([^"]*)"', proc.stdout)
        if found:
            result = json.loads(unquote(found.group(1)))
            if "error" in result:
                raise MeasureError(f"{width} px: textBlocks failed in the page: {result['error']}")
            return result
        if no_sandbox or "sandbox" not in (proc.stderr or "").lower():
            break
        no_sandbox = True   # retry once where the Chrome sandbox cannot start
    detail = (proc.stderr or "").strip().splitlines()[-1:] or ["no output"]
    raise MeasureError(f"{width} px: Chrome returned no measurement (exit {proc.returncode}): {detail[0][:200]}")


def measure(page: Path, widths: list[int], limit: int = 25, chrome: str | None = None) -> dict:
    """Measure PAGE at each width. Returns the JSON report; raises MeasureError."""
    chrome_path = find_chrome(chrome)
    if not chrome_path:
        raise MeasureError("no Chrome found: pass --chrome PATH, set $CHROME, or put google-chrome, "
                           "chromium or chromium-browser on PATH")
    html = page.read_text(encoding="utf-8", errors="surrogateescape")   # other bytes pass through
    report: dict = {"pass": True, "limit": limit, "widths": {}}
    with tempfile.TemporaryDirectory(prefix="check-text-blocks-") as tmp:
        workdir = Path(tmp)            # mkdtemp folders are 0700
        copy = workdir / "page.html"
        copy.write_text(instrument(html, page, limit), encoding="utf-8", errors="surrogateescape")
        for width in widths:
            result = measure_width(chrome_path, workdir, width)
            if result.get("inner_width") != width:
                raise MeasureError(f"{width} px: the page was {result.get('inner_width')} px wide, "
                                   "so the width did not take effect")
            report["widths"][str(width)] = {"blocks": result["blocks"], "max": result["max"],
                                            "over": result["over"], "inner_width": result["inner_width"]}
            if result["over"]:
                report["pass"] = False
    return report


def describe(item: dict | None) -> str:
    if not item:
        return "none"
    cls = "." + ".".join(item["cls"].split()) if item.get("cls") else ""
    return f'{item["words"]} words  <{item["tag"]}{cls}>  "{item["text"]}"'


def print_report(report: dict) -> None:
    for width, res in report["widths"].items():
        print(f"{width} px: {res['blocks']} blocks; largest {describe(res['max'])}")
        for item in res["over"]:
            print(f"  over {report['limit']}: {describe(item)}")
    if report["pass"]:
        print(f"pass: no visible block over {report['limit']} words")
    else:
        count = sum(len(res["over"]) for res in report["widths"].values())
        print(f"FAIL: {count} block(s) over {report['limit']} words")


def parse_widths(text: str) -> list[int]:
    try:
        widths = [int(w) for w in text.split(",") if w.strip()]
    except ValueError:
        raise argparse.ArgumentTypeError(f"widths must be numbers separated by commas, got {text!r}")
    if not widths or any(w < 100 for w in widths):
        raise argparse.ArgumentTypeError(f"widths must be at least 100 px, got {text!r}")
    return widths


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("page", help="the HTML page to measure")
    ap.add_argument("--limit", type=int, default=25, help="most words a visible block may hold (default 25)")
    ap.add_argument("--widths", type=parse_widths, default=[1440, 390], help="window widths, default 1440,390")
    ap.add_argument("--chrome", help="Chrome or Chromium binary")
    ap.add_argument("--json", action="store_true", help="print the report as JSON")
    args = ap.parse_args(argv)
    page = Path(args.page)
    if not page.is_file():
        print(f"no such page: {page}", file=sys.stderr)
        return 2
    try:
        report = measure(page, args.widths, args.limit, args.chrome)
    except (MeasureError, subprocess.TimeoutExpired) as exc:
        print(f"not measured: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(report, indent=1))
    else:
        print_report(report)
    return 0 if report["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
