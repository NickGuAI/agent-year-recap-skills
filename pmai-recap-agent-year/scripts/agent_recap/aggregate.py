"""The per-session aggregate file: one row per counted session.

Written by `collect` beside the numbers file (`recap-sessions.json.gz`), so a
later chart change re-renders with `recap.py rechart` without reading every log
again. A row holds no prompt text, paths or native IDs: a sequence number
(sessions ordered by start), the harness name, the project label (every
session's folder or repository name, also those the page does not show, so the
file is private like the numbers file), the session's kind, depth and starter,
its first and last activity
(epoch seconds), its totals, and its activity per local half-hour and per
local 15 minutes:

    cells:  [[day, slot, turns, tokens, prompts, your_prompts], ...]
    qcells: [[day, quarter, turns, prompts, your_prompts], ...]
    tcells: [[day, turn_seconds, long_pause_seconds, typed_words, reply_words,
              unmeasured_prompts, replies_not_logged, typed_words_long], ...]

`day` counts local days from the window's first day (0 = Jan 1), `slot` is the
half-hour of the local day (0 = 00:00-00:30 ... 47 = 23:30-24:00) and
`quarter` its 15 minutes (0 = 00:00-00:15 ... 95 = 23:45-24:00); the time
split uses `tcells` (turn time and your typing and reading words, per
local day) when every row has them, else `qcells`. Native IDs, paths, prompt text
and account names are never written.

After `recap.py categories apply`, each row also holds `category` (an index
into `meta.categories.categories`, the agent-written names and one-sentence
descriptions of the year's work), and `meta.categories` says how much of the
year was read, inherited or not read; `rechart` then splits the months and the
work panel by category without reading contents again.
"""

from __future__ import annotations

import datetime as dt
import gzip
import json
from pathlib import Path
from typing import Dict, List

from .core import Accumulator, scheduler_started

SCHEMA = "agent-year-recap-sessions/1"
FILE_NAME = "recap-sessions.json.gz"
CELL_FIELDS = ["day", "slot", "turns", "tokens", "prompts", "your_prompts"]
QCELL_FIELDS = ["day", "quarter", "turns", "prompts", "your_prompts"]
TCELL_FIELDS = ["day", "turn_seconds", "long_pause_seconds", "typed_words", "reply_words", "unmeasured_prompts",
                "replies_not_logged", "typed_words_long"]


def starter(s) -> str:
    if s.depth == 0:
        return "you"
    return "scheduler" if scheduler_started(s) else "agent"


def rows_from(acc: Accumulator) -> List[dict]:
    """One row per counted session (call after acc.finalize())."""
    acc.finalize()
    first = acc.window.first_day.toordinal()
    order = sorted(range(len(acc.sessions)), key=lambda i: (acc.sessions[i].start, i))
    rows = []
    for seq, i in enumerate(order):
        s = acc.sessions[i]
        cells = sorted([day - first, slot, c[0], c[1], c[2], c[3]]
                       for (day, slot), c in acc.profile.get(i, {}).items())
        qcells = sorted([day - first, q, c[0], c[1], c[2]]
                        for (day, q), c in acc.qprofile.get(i, {}).items())
        tcells = sorted([day - first, int(round(c[0])), int(round(c[1])), int(c[2]), int(c[3]), int(c[4]), int(c[5]), int(c[6])]
                        for day, c in acc.tprofile.get(i, {}).items())
        rows.append({
            "n": seq, "harness": s.harness, "project": s.project, "kind": s.kind, "tier": s.tier,
            "depth": s.depth, "started_by": starter(s), "link": s.parent_link,
            "start": int(s.start), "end": int(s.end),
            "turns": s.turns, "tokens": s.tokens, "prompts": s.prompts,
            "your_prompts": s.human_prompts if s.depth == 0 else 0,
            "cells": cells, "qcells": qcells, "tcells": tcells,
            "typed": sorted(acc.typed.get(i, [])),
            "untyped": {k: v for k, v in sorted(acc.untyped.get(i, {}).items())},
        })
    return rows


def meta_from(acc: Accumulator, labels: Dict[str, str]) -> dict:
    win = acc.window
    return {"year": win.year, "tz": win.tz_name, "from": win.first_day.isoformat(), "to": win.last_day.isoformat(),
            "harness_labels": labels}


def write(path: Path, rows: List[dict], meta: dict) -> Path:
    doc = {"schema": SCHEMA, "meta": meta, "cell_fields": CELL_FIELDS, "sessions": rows,
           **({"qcell_fields": QCELL_FIELDS} if rows and all("qcells" in r for r in rows) else {}),
           **({"tcell_fields": TCELL_FIELDS} if rows and all("tcells" in r for r in rows) else {}),
           "how": "one row per counted session (a prompt or model turn in the window): numbers, times, sequence "
                  "numbers and every session's project label (its folder or repository name, including folders "
                  "the page does not show); no prompt text, paths or native IDs. Private, like the numbers file: "
                  "keep it with it and do not share it. Cells give each session's model turns, measured tokens, "
                  "prompts and your prompts per local day and half-hour; qcells give model turns, prompts and your prompts per "
                  "local 15 minutes; tcells give, per local day, the seconds of model turns (start to last output, "
                  "with the part in pauses of 30 minutes or more), the words of your typed prompts and of the replies "
                  "to them, your prompts with no measured text or no logged reply, and the typed words in prompts over 300 words"
                  + ("; category: the session's category of work (index into meta.categories.categories, agent-written "
                     "names and descriptions read from session contents; no quotes)" if meta.get("categories") else "")}
    data = json.dumps(doc, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    with gzip.open(path, "wb", compresslevel=6) as fh:
        fh.write(data)
    return path


def read(path: Path) -> dict:
    with gzip.open(path, "rb") as fh:
        doc = json.loads(fh.read().decode("utf-8"))
    if doc.get("schema") != SCHEMA:
        raise SystemExit(f"{path}: not an aggregate file ({SCHEMA})")
    return doc


def day_of(meta: dict, offset: int) -> dt.date:
    return dt.date.fromisoformat(meta["from"]) + dt.timedelta(days=offset)
