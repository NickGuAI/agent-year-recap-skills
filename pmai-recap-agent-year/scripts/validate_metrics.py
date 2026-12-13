#!/usr/bin/env python3
"""Check a numbers file: every panel 1-20 is present (or says no_data with a
reason), every number names its computation, and the coverage line names the
machine, the harnesses and the dates.

    python3 validate_metrics.py recap-metrics.json      # exit 1 on any problem
"""

from __future__ import annotations

import json
import sys

PANELS = ["headline", "totals", "token_mix", "clock", "months", "models", "craft", "nesting", "projects",
          "beyond", "harnesses", "records", "world", "manners", "fun", "focus", "archetype", "poster", "spotlight",
          "time_split"]


def problems(data: dict) -> list:
    out = []
    if data.get("schema") != "agent-year-recap/1":
        out.append("schema is not agent-year-recap/1")
    panels = data.get("panels") or {}
    for i, key in enumerate(PANELS, start=1):
        panel = panels.get(key)
        if panel is None:
            out.append(f"panel {i} ({key}) missing")
            continue
        if isinstance(panel, dict) and panel.get("status") == "no_data" and not panel.get("reason"):
            out.append(f"panel {i} ({key}) says no_data without a reason")
    def walk(node, path):
        if isinstance(node, dict):
            if "value" in node and "how" not in node and not path.endswith(("rows", "classes", "series")):
                out.append(f"{path}: a number without its computation ('how')")
            for k, v in node.items():
                walk(v, f"{path}.{k}")
        elif isinstance(node, list):
            for i, v in enumerate(node):
                walk(v, f"{path}[{i}]")
    for key in PANELS:
        if key not in ("beyond", "archetype"):
            walk(panels.get(key), key)
    line = (data.get("coverage") or {}).get("line", "")
    for needle in ("Machine:", "Harnesses:", "Dates:"):
        if needle not in line:
            out.append(f"coverage line lacks '{needle}'")
    return out


def main(argv=None) -> int:
    argv = argv if argv is not None else sys.argv[1:]
    if not argv:
        print(__doc__)
        return 2
    data = json.loads(open(argv[0], encoding="utf-8").read())
    found = problems(data)
    for p in found:
        print("FAIL", p)
    print("OK: 20 panels, every number traced" if not found else f"{len(found)} problem(s)")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
