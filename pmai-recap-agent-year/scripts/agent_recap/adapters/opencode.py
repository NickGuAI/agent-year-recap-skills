"""OpenCode: <data dir>/opencode/opencode.db (and legacy storage/ JSON).

Sessions come from the session table (parent_id marks subagent sessions).
Each assistant message is one model turn with tokens {input, output,
reasoning, cache {read, write}}; user messages are prompts. Prompt text lives
in the part table; it is measured and dropped.
"""

from __future__ import annotations

import glob
import json
import os
import sqlite3
from collections import defaultdict
from typing import Dict, List

from ..core import Accumulator, Prompt, SessionBatch, Tokens, Turn, opaque
from ..textsignals import measure
from .base import Adapter, normalize_model


class OpenCodeAdapter(Adapter):
    name = "opencode"
    label = "OpenCode"
    provides = ["sessions", "prompts", "model turns", "tokens (all five classes)", "subagents"]
    missing = ["skill loads", "spawn calls"]

    def default_roots(self):
        xdg = os.environ.get("XDG_DATA_HOME") or os.path.join(self.ctx.home, ".local", "share")
        return [os.path.join(xdg, "opencode")]

    def collect(self, acc: Accumulator):
        report = self.new_report()
        for root in self.roots():
            db = os.path.join(root, "opencode.db")
            if os.path.exists(db):
                report.files += 1
                try:
                    for batch in self._read_db(db):
                        before = len(acc.sessions)
                        acc.add(batch)
                        if len(acc.sessions) > before:
                            report.sessions += 1
                            s = acc.sessions[-1]
                            report.saw(s.start)
                            report.saw(s.end)
                except sqlite3.Error:
                    report.unreadable += 1
            legacy = glob.glob(os.path.join(root, "storage", "session", "*", "*.json"))
            if legacy:
                report.notes.append(f"{len(legacy)} legacy JSON sessions not read (pre-database format)")
        report.status = "ok" if report.sessions else "not_found"
        report.tiers = {"native": report.sessions}
        return report

    def _read_db(self, db: str):
        con = sqlite3.connect("file:" + db + "?mode=ro", uri=True)
        try:
            sessions = con.execute("select id, parent_id, directory from session").fetchall()
            texts: Dict[str, List[str]] = defaultdict(list)
            for message_id, data in con.execute("select message_id, data from part"):
                try:
                    part = json.loads(data)
                except ValueError:
                    continue
                if part.get("type") == "text" and isinstance(part.get("text"), str) and not part.get("synthetic"):
                    texts[message_id].append(part["text"])
            messages = defaultdict(list)
            for mid, sid, created, data in con.execute("select id, session_id, time_created, data from message"):
                try:
                    messages[sid].append((created, mid, json.loads(data)))
                except ValueError:
                    continue
        finally:
            con.close()
        for sid, parent, directory in sessions:
            batch = SessionBatch(self.name, opaque(self.name, sid))
            if parent:
                batch.kind = "subagent"
                batch.parent_key = opaque(self.name, parent)
            batch.cwd = directory
            batch.project = self.ctx.labeler.label(directory)
            for created, mid, msg in sorted(messages.get(sid, []), key=lambda m: m[0] or 0):
                ts = (msg.get("time") or {}).get("created") or created
                if not ts:
                    continue
                ts = ts / 1000.0 if ts > 1e11 else float(ts)
                if msg.get("role") == "user":
                    text = "\n".join(texts.get(mid, []))
                    if text:
                        origin = self.ctx.origin.classify(text, batch.kind == "subagent")
                        if origin:
                            batch.prompts.append(measure(ts, text, origin))
                    else:
                        batch.prompts.append(Prompt(ts=ts, measured=False,
                                                    origin="agent" if batch.kind == "subagent" else "human"))
                elif msg.get("role") == "assistant":
                    tok = msg.get("tokens") or {}
                    cache = tok.get("cache") or {}
                    tokens = Tokens(
                        cache_read=int(cache.get("read") or 0),
                        cache_write=int(cache.get("write") or 0),
                        input=int(tok.get("input") or 0),
                        output=int(tok.get("output") or 0),
                        thinking=int(tok.get("reasoning") or 0),
                    ) if tok else None
                    batch.turns.append(Turn(ts=ts, model=normalize_model(msg.get("modelID")), tokens=tokens))
            yield batch
