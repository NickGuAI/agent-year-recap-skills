"""Usage the user reports from places with no logs on this machine.

Input: a JSON list, one entry per source, for example

    [{"source": "Hosted chat app", "tokens": 5000000000, "period": "2026",
      "note": "from the provider's usage page", "approx": true,
      "may_include": ["gemini-cli"]}]

- source: a short name (up to 40 characters); tokens: a positive number;
  period: what the figure covers (up to 40 characters); note: optional, up to
  160 characters; approx: true (the default) when the figure is a rounded
  estimate; may_include: adapter names whose measured tokens may already be
  inside the figure (shown beside it as a possible overlap, never subtracted).

The page keeps it apart from measured tokens: measured, reported, and a total
labelled "measured + reported". The leaderboard comparison stays on measured
tokens.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import List, Optional

FIELDS = {"source", "tokens", "period", "note", "approx", "may_include"}


def load(path: Optional[str]) -> Optional[List[dict]]:
    if not path:
        return None
    entries = json.loads(Path(path).read_text(encoding="utf-8"))
    return validate(entries)


def validate(entries) -> List[dict]:
    def bad(msg):
        raise SystemExit("--reported: " + msg)
    if not isinstance(entries, list) or not entries:
        bad("must be a non-empty JSON list of {source, tokens, period, note, approx, may_include}")
    out = []
    for i, e in enumerate(entries):
        if not isinstance(e, dict):
            bad(f"entry {i} is not an object")
        extra = set(e) - FIELDS
        if extra:
            bad(f"entry {i}: unknown field(s) {sorted(extra)}")
        src, tok, per = e.get("source"), e.get("tokens"), e.get("period")
        if not isinstance(src, str) or not src.strip() or len(src) > 40:
            bad(f"entry {i}: source must be text of 1-40 characters")
        if isinstance(tok, bool) or not isinstance(tok, (int, float)) or tok <= 0:
            bad(f"entry {i}: tokens must be a positive number")
        if not isinstance(per, str) or not per.strip() or len(per) > 40:
            bad(f"entry {i}: period must be text of 1-40 characters")
        note = e.get("note", "")
        if not isinstance(note, str) or len(note) > 160:
            bad(f"entry {i}: note must be text of at most 160 characters")
        approx = e.get("approx", True)
        if not isinstance(approx, bool):
            bad(f"entry {i}: approx must be true or false")
        inc = e.get("may_include", [])
        if not isinstance(inc, list) or not all(isinstance(x, str) for x in inc):
            bad(f"entry {i}: may_include must be a list of adapter names")
        out.append({"source": src.strip(), "tokens": int(round(tok)), "period": per.strip(), "note": note.strip(),
                    "approx": approx, "may_include": inc})
    return out


def apply(data: dict, entries: Optional[List[dict]]) -> dict:
    """Add reported usage to the headline panel (in place); None removes it."""
    head = data.setdefault("panels", {}).setdefault("headline", {})
    head.pop("tokens_reported", None)
    head.pop("tokens_with_reported", None)
    if not entries:
        return data
    measured = head.get("tokens_total") or {}
    measured_value = measured.get("value") or 0
    rows = {r["name"]: r for r in (data["panels"].get("harnesses") or {}).get("rows", [])}
    listed = []
    for e in entries:
        overlap = []
        for name in e["may_include"]:
            r = rows.get(name)
            overlap.append({"harness": name, "label": r["label"] if r else name,
                            "tokens": r["tokens"] if r else 0,
                            "how": "tokens measured from this machine's logs for that harness in the window; they may "
                                   "already be inside the reported figure, so the total may count them twice"})
        listed.append({**{k: e[k] for k in ("source", "tokens", "period", "note", "approx")}, "overlap": overlap})
    reported = sum(e["tokens"] for e in entries)
    approx = any(e["approx"] for e in entries)
    overlap_tokens = sum(o["tokens"] for e in listed for o in e["overlap"])
    head["tokens_reported"] = {
        "value": reported, "unit": "tokens", "approx": approx, "entries": listed,
        "how": "usage you reported for places with no logs on this machine (your figure, not counted from logs); "
               "shown apart from measured tokens",
    }
    parts = "; ".join(f"{e['source']} ({e['period']}): {e['tokens']:,} reported"
                      f"{', approximate' if e['approx'] else ''}" for e in listed)
    overlaps = "; ".join(f"{o['label']} tokens measured here ({o['tokens']:,}) may already be inside the {e['source']} figure"
                         for e in listed for o in e["overlap"])
    head["tokens_with_reported"] = {
        "value": measured_value + reported, "unit": "tokens", "approx": approx,
        "measured": measured_value, "measured_bound": measured.get("bound"), "reported": reported,
        "possible_overlap": overlap_tokens,
        "how": (f"measured tokens ({measured_value:,}{', a lower bound' if measured.get('bound') == 'lower' else ''}, "
                f"from this machine's logs) + usage the user reported ({parts}); "
                + (f"possible overlap, not subtracted: {overlaps}" if overlaps else "no overlap named")),
    }
    return data
