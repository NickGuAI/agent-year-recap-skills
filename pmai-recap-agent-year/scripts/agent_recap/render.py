"""Render the numbers file into one self-contained local HTML page.

Everything is inlined: the drawing library, its CSS and two OFL fonts (base64)
from the pmai-draw-visuals skill installed beside this one, the recap's own
CSS, the numbers (JSON) and the script. The page makes no network request when
opened, and rendering writes only the page file: it publishes nothing.
"""

from __future__ import annotations

import html
import json
import sys
from pathlib import Path
from typing import List, Optional

ASSETS = Path(__file__).resolve().parents[2] / "assets"
# The ground-zero drawing skill, installed beside this one (`uses` in SKILL.md).
VISUALS = Path(__file__).resolve().parents[3] / "pmai-draw-visuals" / "scripts"
MAX_BYTES = 5 * 1024 * 1024
REPORTED_DISPLAYS = ("separate", "merged")


def visuals():
    """The pmai_visuals module of pmai-draw-visuals, or a clear stop."""
    if not (VISUALS / "pmai_visuals.py").exists():
        raise SystemExit(f"pmai-draw-visuals is not installed beside this skill (looked in {VISUALS.parent})")
    if str(VISUALS) not in sys.path:
        sys.path.insert(0, str(VISUALS))
    import pmai_visuals  # noqa: E402
    return pmai_visuals


def merge_reported(data: dict) -> dict:
    """Merged display of reported usage (in place, on the page's private copy):
    the headline total becomes measured + reported, keeping the measured part's
    bound, and the separate parts leave the page. The numbers file on disk keeps
    every part, its source and any possible overlap."""
    head = (data.get("panels") or {}).get("headline") or {}
    both = head.pop("tokens_with_reported", None)
    head.pop("tokens_reported", None)
    if both:
        measured = head.get("tokens_total") or {}
        head["tokens_total"] = {"value": both["value"], "unit": "tokens",
                                "how": "all AI tokens of the year, every source together (the parts are in the numbers file)",
                                **({"bound": measured["bound"]} if measured.get("bound") else {})}
    data["display"] = {"reported": "merged"}
    return data


def page(data: dict, notes: Optional[List[dict]] = None, assets: Path = ASSETS,
         reported_display: str = "separate") -> str:
    """reported_display: "separate" shows usage the user reported apart from
    measured tokens; "merged" shows one total (see merge_reported)."""
    if reported_display not in REPORTED_DISPLAYS:
        raise SystemExit(f"reported display must be one of {', '.join(REPORTED_DISPLAYS)}")
    data = json.loads(json.dumps(data))  # private copy
    if reported_display == "merged":
        merge_reported(data)
    if notes is not None:
        data["panels"]["focus"]["notes"] = notes
        data["panels"]["focus"]["status"] = "ok"
    owner = data.get("owner_label") or ""
    title = f"{owner + chr(8217) + 's ' if owner else ''}{data.get('year')} agent recap"
    pv = visuals()
    payload = pv.json_for_script(data)  # valid JSON; nothing can close the script tag
    foot = (f"Recap {data['window']['from']} to {data['window']['to']} ({data.get('tz')}), "
            f"generated {data.get('generated_at')} by the agent year recap skill v{data.get('tool_version')}. "
            "Every number and how it was computed is in the numbers file next to this page.")
    template = (assets / "template.html").read_text(encoding="utf-8")
    out = (template
           .replace("__TITLE__", html.escape(title))
           .replace("__FOOTNOTE__", html.escape(foot))
           .replace("__VISUALS_CSS__", pv.styles())
           .replace("__CSS__", (assets / "recap.css").read_text(encoding="utf-8"))
           .replace("__VISUALS_JS__", pv.script())
           .replace("__JS__", (assets / "recap.js").read_text(encoding="utf-8"))
           .replace("__DATA__", payload))
    return out


def write(data: dict, path: Path, notes: Optional[List[dict]] = None,
          reported_display: str = "separate") -> Path:
    text = page(data, notes, reported_display=reported_display)
    size = len(text.encode("utf-8"))
    if size > MAX_BYTES:
        raise SystemExit(f"page would be {size} bytes, over the 5 MB limit")
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path
