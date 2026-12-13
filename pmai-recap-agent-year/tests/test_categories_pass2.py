"""The second reading pass: prompt-history sessions read from their typed
prompts, resumed transcripts dated by their own part, a pass over sessions
still "Not read" into the categories already set, and why the rest stay
unread. Made-up fixtures only."""

from __future__ import annotations

import datetime as dt
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))
sys.path.insert(0, str(HERE))

from agent_recap import content  # noqa: E402
from agent_recap.projects import ProjectLabeler  # noqa: E402
from test_categories import epoch, row  # noqa: E402

LAB = ProjectLabeler("/nonexistent-home")
DAYS = (dt.date(2026, 1, 1), dt.date(2026, 12, 11))


def ms(text):
    return int(epoch(text) * 1000)


def write_jsonl(path: Path, lines):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8")


def user(uuid, ts, text, cwd="/w/garden"):
    return {"type": "user", "uuid": uuid, "timestamp": ts, "cwd": cwd, "message": {"content": text}}


def reply(uuid, mid, ts):
    return {"type": "assistant", "uuid": uuid, "timestamp": ts, "message": {"id": mid, "model": "m-1", "content": "ok"}}


class History(unittest.TestCase):
    def test_history_items_read_typed_prompts_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            write_jsonl(Path(tmp, "history.jsonl"), [
                {"display": "/model", "timestamp": ms("2026-02-01T09:00:00"), "project": "/w/garden", "sessionId": "h1"},
                {"display": "Plan the spring beds", "timestamp": ms("2026-02-01T09:01:00"), "project": "/w/garden",
                 "sessionId": "h1", "pastedContents": {"1": {"content": "SECRET PASTE"}}},
                {"display": "!ls", "timestamp": ms("2026-02-01T09:02:00"), "project": "/w/garden", "sessionId": "h1"},
                {"display": "Add a watering rota", "timestamp": ms("2026-02-01T09:05:00"), "project": "/w/garden",
                 "sessionId": "h1"},
                {"display": "Sketch a logo", "timestamp": ms("2026-03-04T10:00:00"), "project": "/w/shop", "sessionId": "h2"},
                {"display": "no session id", "timestamp": ms("2026-03-04T11:00:00"), "project": "/w/shop"},
            ])
            items = sorted(content.history_items([tmp], LAB, *DAYS), key=lambda i: i["start"])
        self.assertEqual([i["sid"] for i in items], ["h1", "h2"])
        h1 = items[0]
        self.assertEqual(h1["start"], epoch("2026-02-01T09:01:00"))   # the first typed prompt, not the command
        self.assertEqual(h1["digest"], "Plan the spring beds | Add a watering rota")
        self.assertEqual((h1["tier"], h1["harness"], h1["project"]), ("history", "claude-code", "garden"))
        self.assertNotIn("SECRET", json.dumps(items))

    def test_history_items_join_only_history_rows(self):
        native = dict(row(1, "2026-02-01T09:01:10", project="garden", harness="claude-code"))
        hist = dict(row(2, "2026-02-01T09:01:00", project="garden", harness="claude-code"), tier="history")
        item = {"harness": "claude-code", "project": "garden", "start": epoch("2026-02-01T09:01:20"),
                "digest": "x", "sid": "h1", "tier": "history"}
        self.assertEqual(content.join([native, hist], [item]), {2: 0})
        self.assertEqual(content.join([native], [item]), {})


class Resumed(unittest.TestCase):
    def test_a_resumed_file_starts_at_its_own_part(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp, "projects", "-w-garden")
            first = [user("u1", "2026-05-02T09:00:00Z", "Plan the spring beds"), reply("a1", "msg_1", "2026-05-02T09:00:05Z"),
                     user("u2", "2026-05-02T09:10:00Z", "Add a watering rota"), reply("a2", "msg_2", "2026-05-02T09:10:05Z")]
            write_jsonl(proj / "s1.jsonl", first)
            os.utime(proj / "s1.jsonl", (1, epoch("2026-05-02T10:00:00")))
            # the resumed session copies the whole conversation, then adds its own part a day later
            resumed = first + [user("u3", "2026-05-03T14:00:00Z", "Now order the seeds"),
                               reply("a3", "msg_3", "2026-05-03T14:00:05Z")]
            write_jsonl(proj / "s2.jsonl", resumed)
            os.utime(proj / "s2.jsonl", (1, epoch("2026-05-03T15:00:00")))
            # a copy of the first session in a backup folder adds nothing
            write_jsonl(Path(tmp, "backup", "-w-garden", "s1.jsonl"), first[:2])
            items = content.claude_items([tmp, str(Path(tmp, "backup"))], LAB, *DAYS, workers=1)
        by = {i["sid"]: i for i in items}
        self.assertEqual(set(by), {"s1", "s2"})
        self.assertEqual(by["s1"]["start"], epoch("2026-05-02T09:00:00"))
        self.assertNotIn("resumed", by["s1"])
        self.assertEqual(by["s2"]["start"], epoch("2026-05-03T14:00:00"))
        self.assertTrue(by["s2"]["resumed"])
        self.assertEqual(by["s2"]["digest"], "Now order the seeds")
        for it in items:
            self.assertNotIn("keys", it)
            self.assertNotIn("path", it)

    def test_a_file_that_only_repeats_another_has_no_item(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp, "projects", "-w-garden")
            lines = [user("u1", "2026-05-02T09:00:00Z", "Plan the spring beds"), reply("a1", "msg_1", "2026-05-02T09:00:05Z")]
            write_jsonl(proj / "s1.jsonl", lines)
            os.utime(proj / "s1.jsonl", (1, epoch("2026-05-02T10:00:00")))
            write_jsonl(proj / "s9.jsonl", lines)
            os.utime(proj / "s9.jsonl", (1, epoch("2026-05-04T10:00:00")))
            items = content.claude_items([tmp], LAB, *DAYS, workers=1)
        self.assertEqual([i["sid"] for i in items], ["s1"])


CATS = [{"name": "Garden planning", "description": "Beds, seeds and watering."},
        {"name": "Shop work", "description": "A small online shop."},
        {"name": "Unclear", "description": "too little text"},
        {"name": "Not read", "description": "no contents"}]


def kept_block(rows):
    nr = 3
    return {"categories": CATS, "not_read": nr,
            "coverage": {"read": {"sessions": sum(1 for r in rows if r["category"] != nr), "turns": sum(r["turns"] for r in rows if r["category"] != nr)},
                         "inherited": {"sessions": 0, "turns": 0},
                         "not read": {"sessions": sum(1 for r in rows if r["category"] == nr), "turns": sum(r["turns"] for r in rows if r["category"] == nr)}}}


class SecondPass(unittest.TestCase):
    def test_fixed_slices_list_the_categories_and_write_the_merge(self):
        units = [{"id": "u1", "text": "Order seeds", "project": "garden", "rows": [3], "turns": 5}]
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp, "pass2")
            content.write_slices(units, out, 4, fixed=CATS)
            brief = (out / "slice-01.BRIEF.md").read_text(encoding="utf-8")
            merge = json.loads((out / "merge.json").read_text(encoding="utf-8"))
            self.assertFalse((out / "MERGE.md").exists())
        self.assertIn("- A: Garden planning: Beds, seeds and watering.", brief)
        self.assertIn('"C" (Unclear)', brief)
        self.assertNotIn("Not read", brief)
        self.assertTrue(merge["fixed"])
        self.assertEqual(merge["map"]["01:B"], "Shop work")
        self.assertNotIn("Not read", [c["name"] for c in merge["categories"]])

    def test_apply_keeps_earlier_categories_and_reads_only_not_read_rows(self):
        rows = [row(1, "2026-05-02T09:00:00", category=0), row(2, "2026-05-03T09:00:00", category=3),
                row(3, "2026-05-03T09:05:00", depth=1, kind="subagent", turns=4, category=3),
                row(4, "2026-06-01T09:00:00", category=3)]
        keep = kept_block(rows)
        # the pass read row 2 as shop work and (wrongly) also row 1, which keeps its earlier category
        block = content.apply_categories(rows, {"u1": [2, 1]}, {"u1": "Shop work"}, CATS, keep=keep)
        cats = {r["n"]: r["category"] for r in rows}
        self.assertEqual(cats, {1: 0, 2: 1, 3: 1, 4: 3})    # row 3 inherits from the newly read row 2
        cov = block["coverage"]
        self.assertEqual((cov["read"]["sessions"], cov["inherited"]["sessions"], cov["not read"]["sessions"]), (2, 1, 1))
        self.assertEqual(cov["not read"]["your_prompts"], 1)
        self.assertEqual(block["passes"][-1]["read"], 1)
        self.assertEqual(block["not_read"], 3)
        self.assertEqual([c["name"] for c in block["categories"]], [c["name"] for c in CATS])

    def test_not_read_reasons(self):
        rows = [dict(row(1, "2026-02-01T09:00:00", turns=0), tier="history", category=3),
                dict(row(2, "2026-06-01T09:00:00", turns=3), tier="counts", category=3),
                dict(row(3, "2026-06-02T09:00:00", depth=1, turns=7), category=3),
                dict(row(4, "2026-06-03T09:00:00", turns=9), category=3),
                dict(row(5, "2026-06-04T09:00:00", turns=81), category=0)]
        out = content.not_read_reasons(rows, 3)
        got = {r["key"]: (r["sessions"], r["turns"], r["your_prompts"]) for r in out["reasons"]}
        self.assertEqual(got, {"history": (1, 0, 1), "counts": (1, 3, 1), "agent": (1, 7, 0), "missing": (1, 9, 1)})
        self.assertEqual(out["turn_share"], 0.19)
        self.assertEqual(out["your_prompt_share"], 0.75)
        self.assertEqual([r["key"] for r in out["reasons"]], ["counts", "history", "agent", "missing"])


if __name__ == "__main__":
    unittest.main()
