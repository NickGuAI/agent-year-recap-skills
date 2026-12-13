"""Antigravity CLI (agy): <gemini home>/antigravity-cli/conversations/*.db.

Each conversation is a SQLite file of protobuf steps. Without a published
schema this adapter reads only what is unambiguous: a step's creation time
(field 1.1 of its metadata), user-input steps (type 14) as prompts, and
model-generation steps (type 15, one per gen_metadata row) as model turns,
with the model name from gen_metadata field 1.19. Prompt text is not decoded,
so prompts are counts only, and token fields are not read.
"""

from __future__ import annotations

import glob
import os
import sqlite3
from collections import Counter
from typing import Iterator, List, Optional, Tuple

from ..core import Accumulator, Prompt, SessionBatch, Turn, opaque
from .base import Adapter, normalize_model

USER_STEP = 14
MODEL_STEP = 15


class AgyAdapter(Adapter):
    name = "agy"
    label = "Antigravity (agy)"
    provides = ["sessions", "prompts (counts only)", "model turns", "models"]
    missing = ["tokens (protobuf fields without a published schema)", "prompt text measures", "skill loads", "subagents"]

    def default_roots(self):
        return [os.path.join(self.ctx.home, ".gemini", "antigravity-cli")]

    def collect(self, acc: Accumulator):
        report = self.new_report()
        files: List[str] = []
        for root in self.roots():
            files += glob.glob(os.path.join(root, "conversations", "*.db"))
        if not files:
            report.notes.append("no Antigravity conversations found")
            return report
        for path in sorted(files):
            report.files += 1
            try:
                batch = self._read(path)
            except (sqlite3.Error, OSError, ValueError):
                report.unreadable += 1
                continue
            if batch is None:
                continue
            before = len(acc.sessions)
            acc.add(batch)
            if len(acc.sessions) > before:
                report.sessions += 1
                s = acc.sessions[-1]
                report.saw(s.start)
                report.saw(s.end)
        report.status = "counts_only" if report.sessions else "not_found"
        report.tiers = {"counts": report.sessions}
        return report

    def _read(self, path: str) -> Optional[SessionBatch]:
        con = sqlite3.connect("file:" + path + "?mode=ro", uri=True)
        try:
            steps = con.execute("select step_type, metadata from steps order by idx").fetchall()
            gens = con.execute("select data from gen_metadata order by idx").fetchall()
            blob = con.execute("select data from trajectory_metadata_blob limit 1").fetchone()
        finally:
            con.close()
        models = Counter()
        for (data,) in gens:
            name = _first_string(data or b"", (1, 19))
            if name:
                models[normalize_model(name)] += 1
        model = models.most_common(1)[0][0] if models else None
        batch = SessionBatch(self.name, opaque(self.name, os.path.basename(path)), tier="counts")
        cwd = _first_path(blob[0]) if blob and blob[0] else None
        batch.cwd = cwd
        batch.project = self.ctx.labeler.label(cwd) if cwd else "unlabeled folder"
        for step_type, meta in steps:
            ts = _first_varint(meta or b"", (1, 1))
            if ts is None:
                continue
            ts = float(ts)
            if step_type == USER_STEP:
                batch.prompts.append(Prompt(ts=ts, origin="human", measured=False))
            elif step_type == MODEL_STEP:
                batch.turns.append(Turn(ts=ts, model=model, tokens=None))
            else:
                batch.extra_ts.append(ts)
        return batch


# -- minimal protobuf wire reader -------------------------------------------

def _varint(buf: bytes, i: int) -> Tuple[int, int]:
    result = shift = 0
    while True:
        byte = buf[i]
        i += 1
        result |= (byte & 0x7F) << shift
        shift += 7
        if byte < 0x80:
            return result, i


def _fields(buf: bytes) -> Iterator[Tuple[int, int, object]]:
    i = 0
    n = len(buf)
    while i < n:
        key, i = _varint(buf, i)
        field, wire = key >> 3, key & 7
        if field == 0:
            return
        if wire == 0:
            value, i = _varint(buf, i)
            yield field, wire, value
        elif wire == 1:
            yield field, wire, buf[i:i + 8]
            i += 8
        elif wire == 5:
            yield field, wire, buf[i:i + 4]
            i += 4
        elif wire == 2:
            length, i = _varint(buf, i)
            yield field, wire, buf[i:i + length]
            i += length
        else:
            return


def _walk(buf: bytes, path: Tuple[int, ...]):
    try:
        for field, wire, value in _fields(buf):
            if field != path[0]:
                continue
            if len(path) == 1:
                yield wire, value
            elif wire == 2:
                yield from _walk(value, path[1:])
    except (IndexError, ValueError):
        return


def _first_varint(buf: bytes, path: Tuple[int, ...]) -> Optional[int]:
    for wire, value in _walk(buf, path):
        if wire == 0:
            return value
    return None


def _first_string(buf: bytes, path: Tuple[int, ...]) -> Optional[str]:
    for wire, value in _walk(buf, path):
        if wire == 2:
            try:
                return value.decode("utf-8")
            except UnicodeDecodeError:
                return None
    return None


def _first_path(buf: bytes, depth: int = 0) -> Optional[str]:
    """First absolute folder path stored anywhere in a protobuf blob."""
    if depth > 5:
        return None
    try:
        for _field, wire, value in _fields(buf):
            if wire != 2:
                continue
            try:
                text = value.decode("utf-8")
            except UnicodeDecodeError:
                text = None
            if text and text.startswith("/") and text.count("/") >= 2 and "\n" not in text and len(text) < 300:
                return text[7:] if text.startswith("file://") else text
            if text and text.startswith("file:///"):
                return text[7:]
            found = _first_path(value, depth + 1)
            if found:
                return found
    except (IndexError, ValueError):
        return None
    return None
