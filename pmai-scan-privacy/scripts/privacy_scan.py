#!/usr/bin/env python3
"""Scan files for things a recap must never contain: absolute paths, email
addresses, long hex or UUID identifiers, secret-shaped tokens, and any
caller-supplied private strings (for example the user's name or home folder).
A `.gz` file (the per-session aggregate file) is scanned after decompression.

    python3 privacy_scan.py FILE [FILE ...] [--forbid-file strings.txt] [--allow REGEX ...]

The page's embedded fonts (base64) are skipped. Exit 1 when anything is found;
findings print as file, rule and a masked excerpt, never the full match.
"""

from __future__ import annotations

import argparse
import gzip
import re
import sys
from pathlib import Path

RULES = {
    "absolute path": re.compile(r"(?<![\w.:/-])(?:/home/|/Users/|/root/|/mnt/|/var/|/tmp/|/private/|[A-Z]:\\\\Users\\\\)[\w.-]+"),
    "home shorthand": re.compile(r"(?<![\w/])~/[\w.-]+"),
    "email address": re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}"),
    "uuid": re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"),
    "long hex id": re.compile(r"\b[0-9a-f]{16,}\b"),
    "secret-shaped token": re.compile(r"\b(?:sk-[A-Za-z0-9_-]{16,}|ghp_[A-Za-z0-9]{20,}|gho_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|"
                                      r"AKIA[0-9A-Z]{16}|xox[abpr]-[A-Za-z0-9-]{10,}|AIza[0-9A-Za-z_-]{30,}|ya29\.[0-9A-Za-z_-]{20,})"),
    "private key": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
}
_FONT_RE = re.compile(r"data:font/woff2;base64,[A-Za-z0-9+/=]+")


def mask(text: str) -> str:
    return text[:4] + "…" + str(len(text)) + " chars" if len(text) > 6 else "…"


def scan(path: Path, forbid, allow):
    raw = gzip.open(path).read() if path.suffix == ".gz" else path.read_bytes()   # the aggregate file is gzip
    text = _FONT_RE.sub("data:font/woff2;base64,<font>", raw.decode("utf-8", errors="replace"))
    found = []
    for name, rx in RULES.items():
        for m in rx.finditer(text):
            hit = m.group(0)
            if any(a.search(hit) for a in allow):
                continue
            found.append((name, mask(hit)))
    lower = text.lower()
    for s in forbid:
        if s and s.lower() in lower:
            found.append(("private string", mask(s)))
    return found


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="+")
    ap.add_argument("--forbid-file", help="file with one private string per line (kept out of output)")
    ap.add_argument("--allow", action="append", default=[], help="regex for a finding that is expected")
    args = ap.parse_args(argv)
    forbid = []
    if args.forbid_file:
        forbid = [ln.strip() for ln in Path(args.forbid_file).read_text(encoding="utf-8").splitlines() if ln.strip()]
    allow = [re.compile(a) for a in args.allow]
    total = 0
    for f in args.files:
        hits = scan(Path(f), forbid, allow)
        total += len(hits)
        for rule, excerpt in hits[:50]:
            print(f"{Path(f).name}: {rule}: {excerpt}")
        print(f"{Path(f).name}: {'clean' if not hits else str(len(hits)) + ' finding(s)'}")
    return 1 if total else 0


if __name__ == "__main__":
    sys.exit(main())
