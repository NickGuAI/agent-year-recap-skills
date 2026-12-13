"""Work categories read from session contents: digests, the join to aggregate
rows, slices, the merge of the agents' categories, the aggregate file's
category columns and the charts that use them. Made-up fixtures only."""

from __future__ import annotations

import contextlib
import datetime as dt
import gzip
import io
import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))
sys.path.insert(0, str(HERE))

import recap  # noqa: E402
from agent_recap import aggregate, charts, content  # noqa: E402
from agent_recap.projects import ProjectLabeler  # noqa: E402
from test_charts import batch, build  # noqa: E402

UTC = dt.timezone.utc


def epoch(text):
    return dt.datetime.fromisoformat(text).replace(tzinfo=UTC).timestamp()


def row(n, start, project="alpha", harness="x", depth=0, kind="main", turns=10, end=None, category=None):
    r = {"n": n, "harness": harness, "project": project, "kind": kind, "tier": "native", "depth": depth,
         "started_by": "you" if depth == 0 else "agent", "link": "none", "start": int(epoch(start)),
         "end": int(epoch(end or start)) + 600, "turns": turns, "tokens": turns * 100, "prompts": 1,
         "your_prompts": 1 if depth == 0 else 0, "cells": []}
    if category is not None:
        r["category"] = category
    return r


class Scrub(unittest.TestCase):
    def test_removes_addresses_links_paths_and_ids(self):
        text = content.scrub("Mail ada@example.org about https://example.org/x in /home/ada/notes/plan.md, "
                             "run 0123456789abcdef0123 and 12345678-1234-1234-1234-123456789abc\n  now")
        for bad in ("ada@example.org", "https://", "/home/ada", "0123456789abcdef0123", "12345678-1234"):
            self.assertNotIn(bad, text)
        self.assertIn("[email]", text)
        self.assertIn("[link]", text)
        self.assertIn("[path]", text)
        self.assertIn("[id]", text)
        self.assertNotIn("\n", text)
        self.assertEqual(content.scrub("thread doco.Ab3dEfGhIjKlMnOpQrStUv and session cmab12cd34ef56gh78ij90kl"),
                         "thread [id] and session [id]")

    def test_clean_drops_runtime_context_and_boilerplate(self):
        self.assertEqual(content.clean("<ctx-block>\nRules for the agent\n</ctx-block>\n\nPlan the garden beds"),
                         "Plan the garden beds")
        self.assertEqual(content.clean("Commander runtime started. Acknowledge readiness and await instructions."), "")
        self.assertEqual(content.clean("Warmup"), "")
        self.assertEqual(content.clean("<unclosed> context only"), "")
        self.assertEqual(content.clean("Base directory for this skill: x"), "")

    def test_digest_keeps_title_and_distinct_prompts(self):
        d = content.digest("Fix the login page", ["Fix the login page", "Also add a test for the redirect"])
        self.assertEqual(d, "Fix the login page | Also add a test for the redirect")
        self.assertLessEqual(len(content.digest("t", ["x" * 5000] * 3)), content.DIGEST_CHARS)


class Readers(unittest.TestCase):
    def test_archive_items(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "codex"))
            md = ("---\nsource: codex\nsession_id: \"s-1\"\ntitle: \"Plan the garden\"\ndate: \"2026-05-02\"\n"
                  "message_count: 4\nproject_directory: \"/w/garden\"\n---\n\n# Plan the garden\n\n"
                  "## User [09:15]\n\nDraw a planting plan for spring\n\n## Assistant [09:16]\n\nHere it is.\n")
            Path(tmp, "codex", "a.md").write_text(md, encoding="utf-8")
            Path(tmp, "codex", "b.md").write_text(md.replace("message_count: 4", "message_count: 2"), encoding="utf-8")
            items = content.archive_items(tmp, UTC, ProjectLabeler("/nonexistent-home"),
                                          dt.date(2026, 1, 1), dt.date(2026, 12, 11), workers=1)
        self.assertEqual(len(items), 1)   # one per session id, the longer file
        it = items[0]
        self.assertEqual((it["harness"], it["project"], it["count"]), ("codex", "garden", 4))
        self.assertEqual(it["start"], epoch("2026-05-02T09:15:00"))
        self.assertEqual(it["digest"], "Plan the garden | Draw a planting plan for spring")

    def test_claude_items_skip_injected_text_and_keep_command_args(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp, "projects", "-w-shop")
            proj.mkdir(parents=True)
            lines = [
                {"type": "user", "timestamp": "2026-04-03T10:00:00Z", "cwd": "/w/shop", "sessionId": "c1",
                 "message": {"content": "<command-name>/review</command-name><command-args>the cart page</command-args>"}},
                {"type": "assistant", "timestamp": "2026-04-03T10:00:05Z", "message": {"content": "ok"}},
                {"type": "user", "timestamp": "2026-04-03T10:01:00Z", "isMeta": True, "message": {"content": "meta"}},
                {"type": "user", "timestamp": "2026-04-03T10:02:00Z",
                 "message": {"content": [{"type": "tool_result", "content": "x"}]}},
                {"type": "user", "timestamp": "2026-04-03T10:03:00Z",
                 "message": {"content": "Base directory for this skill: somewhere"}},
                {"type": "user", "timestamp": "2026-04-03T10:04:00Z", "message": {"content": "Now speed up checkout"}},
            ]
            (proj / "c1.jsonl").write_text("\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8")
            items = content.claude_items([tmp], ProjectLabeler("/nonexistent-home"),
                                         dt.date(2026, 1, 1), dt.date(2026, 12, 11), workers=1)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["start"], epoch("2026-04-03T10:00:00"))
        self.assertEqual(items[0]["digest"], "the cart page | Now speed up checkout")

    def test_combine_prefers_the_first_source(self):
        a = [{"harness": "claude-code", "sid": "s", "digest": "native"}]
        b = [{"harness": "claude-code", "sid": "s", "digest": "archive"}, {"harness": "codex", "sid": "s", "digest": "c"}]
        self.assertEqual([i["digest"] for i in content.combine(a, b)], ["native", "c"])


class JoinAndSlices(unittest.TestCase):
    def setUp(self):
        self.rows = [
            row(0, "2026-03-01T10:00:30", project="alpha"),
            row(1, "2026-03-01T10:01:00", project="beta"),
            row(2, "2026-03-01T12:00:00", project="alpha"),
            row(3, "2026-03-02T08:00:00", project="gamma", harness="y"),
        ]
        self.items = [
            {"harness": "x", "project": "beta", "start": epoch("2026-03-01T10:00:00"), "digest": "Write the beta docs"},
            {"harness": "x", "project": "alpha", "start": epoch("2026-03-01T10:00:00"), "digest": "Fix alpha tests"},
            # folder renamed since: joins the only row in time on its harness
            {"harness": "y", "project": "gamma-old", "start": epoch("2026-03-02T08:01:00"), "digest": "Daily report 2026-03-02"},
            {"harness": "x", "project": "alpha", "start": epoch("2026-03-05T08:00:00"), "digest": "no row then"},
        ]

    def test_join_prefers_same_project_then_nearest(self):
        j = content.join(self.rows, self.items)
        self.assertEqual(j, {1: 0, 0: 1, 3: 2})

    def test_units_dedupe_identical_digests(self):
        rows = self.rows + [row(4, "2026-03-03T08:00:00", project="gamma", harness="y")]
        items = self.items + [{"harness": "y", "project": "gamma", "start": epoch("2026-03-03T08:00:00"),
                               "digest": "Daily report 2026-03-03"}]
        units = content.units_from(rows, items, content.join(rows, items))
        daily = [u for u in units if u["text"].startswith("Daily report")]
        self.assertEqual(len(daily), 1)
        self.assertEqual(sorted(daily[0]["rows"]), [3, 4])
        self.assertEqual(len(units), 3)

    def test_empty_digests_are_unclear_and_never_sliced(self):
        items = self.items + [{"harness": "x", "project": "alpha", "start": epoch("2026-03-01T12:00:10"), "digest": ""}]
        units = content.units_from(self.rows, items, content.join(self.rows, items))
        empty = [u for u in units if u["id"] == content.EMPTY_UNIT]
        self.assertEqual(empty[0]["rows"], [2])
        self.assertNotIn(content.EMPTY_UNIT, [u["id"] for part in content.slice_units(units, 2) for u in part])
        meta = content.apply_categories(self.rows, {u["id"]: u["rows"] for u in units},
                                        {"u1": "Docs", content.EMPTY_UNIT: content.UNCLEAR}, [{"name": "Docs", "description": "d"}])
        self.assertEqual([c["name"] for c in meta["categories"]], ["Docs", content.UNCLEAR, content.NOT_READ])
        self.assertEqual(self.rows[2]["category"], 1)

    def test_slices_are_private_and_cover_every_unit_once(self):
        units = [{"id": f"u{i}", "text": f"work {i}", "project": "p", "rows": [i], "turns": 1} for i in range(1, 11)]
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp, "digest")
            paths = content.write_slices(units, out, 3)
            self.assertEqual(stat.S_IMODE(out.stat().st_mode), 0o700)
            self.assertEqual(len(paths), 3)
            seen = []
            for p in paths:
                self.assertEqual(stat.S_IMODE(p.stat().st_mode), 0o600)
                seen += [json.loads(line)["id"] for line in p.read_text(encoding="utf-8").splitlines()]
                self.assertTrue(Path(str(p).replace(".jsonl", ".BRIEF.md")).exists())
            self.assertEqual(sorted(seen), sorted(u["id"] for u in units))
            self.assertTrue((out / "MERGE.md").exists())
            self.assertEqual(json.loads((out / "units.json").read_text())["u3"], [3])

    def test_more_slices_than_units(self):
        self.assertEqual(len(content.slice_units([{"id": "u1", "rows": [0]}], 8)), 1)


class MergeAndApply(unittest.TestCase):
    def test_merge_maps_slice_codes_to_final_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d / "slice-01.out.json").write_text(json.dumps({"categories": [{"code": "A", "name": "Docs"}],
                                                             "assign": {"u1": "A", "u2": "Z"}}))
            (d / "slice-02.out.json").write_text(json.dumps({"categories": [{"code": "A", "name": "Writing docs"},
                                                                            {"code": "B", "name": "Tests"}],
                                                             "assign": {"u3": "A", "u4": "B"}}))
            merge = {"categories": [{"name": "Documentation", "description": "d"}, {"name": "Testing", "description": "t"}],
                     "map": {"01:A": "Documentation", "02:A": "Documentation", "02:B": "Testing"}}
            got = content.merge_assignments(d, merge)
        self.assertEqual(got, {"u1": "Documentation", "u3": "Documentation", "u4": "Testing",   # u2: unknown code
                               content.EMPTY_UNIT: content.UNCLEAR})

    def test_unassigned_lists_ids_an_agent_left_out(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            units = [{"id": f"u{i}", "text": "t", "project": "p", "rows": [i], "turns": 1} for i in range(1, 5)]
            content.write_slices(units, d, 2)   # slice-01: u1, u3; slice-02: u2, u4
            (d / "slice-01.out.json").write_text(json.dumps({"categories": [{"code": "A", "name": "X"}],
                                                             "assign": {"u1": "A", "u3": "Q"}}))
            self.assertEqual(content.unassigned(d), {"01": ["u3"], "02": ["u2", "u4"]})

    def test_apply_reads_inherits_and_marks_not_read(self):
        rows = [
            row(0, "2026-06-01T10:00:00", end="2026-06-01T11:00:00", turns=50),                 # read: Docs
            row(1, "2026-06-01T10:20:00", depth=1, kind="subagent", turns=30),                  # inside 0: inherits
            row(2, "2026-06-01T10:30:00", project="beta", depth=1, kind="subagent", turns=5),   # other folder: not read
            row(3, "2026-06-02T09:00:00", turns=15),                                            # main, no digest: not read
        ]
        meta = content.apply_categories(rows, {"u1": [0]}, {"u1": "Docs"}, [{"name": "Docs", "description": "d"}])
        names = [c["name"] for c in meta["categories"]]
        self.assertEqual(names, ["Docs", content.NOT_READ])
        self.assertEqual([r["category"] for r in rows], [0, 0, 1, 1])
        cov = meta["coverage"]
        self.assertEqual((cov["read"]["turns"], cov["inherited"]["turns"], cov["not read"]["turns"]), (50, 30, 20))
        self.assertEqual(cov["read"]["turn_share"], 0.5)


class Charts(unittest.TestCase):
    def setUp(self):
        _acc, self.rows, self.meta = build([
            batch("a", "alpha", prompts=["2026-02-01T10:00:00Z"], turns=["2026-02-01T10:01:00Z"] * 3),
            batch("b", "beta", prompts=["2026-02-02T10:00:00Z"], turns=["2026-02-02T10:01:00Z"] * 5),
            batch("c", "home folder", prompts=["2026-03-01T10:00:00Z"], turns=["2026-03-01T10:01:00Z"] * 9),
        ])
        cats = {"alpha": 0, "beta": 1, "home folder": 2}
        for r in self.rows:
            r["category"] = cats[r["project"]]
        self.meta["categories"] = {"categories": [{"name": "Garden planning", "description": "g"},
                                                  {"name": "Shop checkout", "description": "s"},
                                                  {"name": content.NOT_READ, "description": "n"}],
                                   "coverage": {"read": {"turn_share": 0.5}}, "how": "read by agents"}

    def panels(self):
        return {"projects": {"status": "ok", "rows": [{"name": "home folder"}, {"name": "beta"}, {"name": "alpha"}],
                             "main_project": {"value": "home folder", "how": ""}},
                "spotlight": {"projects_default": ["home folder"]}}

    def test_months_split_by_category_with_not_read_muted(self):
        panels = self.panels()
        charts.apply(panels, self.rows, self.meta)
        split = panels["months"]["split"]
        self.assertEqual(list(split)[0], "category")           # first: the page's default
        cat = split["category"]
        self.assertEqual(cat["keys"], ["Shop checkout", "Garden planning"])
        feb, mar = cat["months"][1], cat["months"][2]
        self.assertEqual(feb["main"]["turns"]["key"], "Shop checkout")
        self.assertEqual(mar["main"], {})                      # only "Not read": never main
        self.assertEqual(mar["bucket"][0], 9)
        self.assertIn("project", split)                        # folders stay as secondary detail
        self.assertIn("harness", split)

    def test_work_panel_main_and_poster_chips(self):
        panels = self.panels()
        charts.apply(panels, self.rows, self.meta)
        work = panels["projects"]["work"]
        self.assertEqual(work["status"], "ok")
        self.assertEqual([r["name"] for r in work["rows"]], ["Shop checkout", "Garden planning", content.NOT_READ])
        self.assertEqual(work["rows"][0]["turns"], 5)
        self.assertTrue(work["rows"][-1]["bucket"])
        self.assertEqual(work["main"]["value"], "Shop checkout")
        self.assertEqual(panels["spotlight"]["projects_default"], ["Shop checkout", "Garden planning"])
        self.assertEqual(panels["spotlight"]["chips_from"], "work")
        self.assertEqual(panels["projects"]["main_project"]["value"], "beta")   # repository detail kept

    def test_routine_category_is_muted_never_main_or_chip(self):
        # "Shop checkout" is the year's largest category, but the merge flags it
        # as a self-running routine: muted with its share, like Not read
        self.meta["categories"]["categories"][1]["routine"] = True
        panels = self.panels()
        charts.apply(panels, self.rows, self.meta)
        work = panels["projects"]["work"]
        rows = {r["name"]: r for r in work["rows"]}
        self.assertTrue(rows["Shop checkout"]["bucket"])
        self.assertTrue(rows["Shop checkout"]["routine"])
        self.assertEqual(rows["Shop checkout"]["turns"], 5)          # still listed with its share
        self.assertEqual(work["main"]["value"], "Garden planning")
        self.assertEqual(panels["spotlight"]["projects_default"], ["Garden planning"])
        cat = panels["months"]["split"]["category"]
        self.assertEqual(cat["keys"], ["Garden planning"])
        feb = cat["months"][1]
        self.assertEqual(feb["main"]["turns"]["key"], "Garden planning")
        self.assertEqual(feb["bucket"][0], 5)                          # the routine's turns, muted
        self.assertIn("Shop checkout", cat["buckets"])

    def test_apply_keeps_the_routine_flag(self):
        rows = [row(0, "2026-06-01T10:00:00")]
        meta = content.apply_categories(rows, {"u1": [0]}, {"u1": "Reports"},
                                        [{"name": "Reports", "description": "d", "routine": True}])
        self.assertTrue(meta["categories"][0]["routine"])
        self.assertNotIn("routine", meta["categories"][-1])

    def test_without_categories_nothing_changes(self):
        panels = self.panels()
        del self.meta["categories"]
        for r in self.rows:
            r.pop("category")
        charts.apply(panels, self.rows, self.meta)
        self.assertNotIn("category", panels["months"]["split"])
        self.assertNotIn("work", panels["projects"])
        self.assertNotIn("chips_from", panels["spotlight"])

    def test_aggregate_file_keeps_categories_for_rechart(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, aggregate.FILE_NAME)
            aggregate.write(path, self.rows, self.meta)
            doc = aggregate.read(path)
        self.assertEqual([r["category"] for r in doc["sessions"]], [r["category"] for r in self.rows])
        self.assertEqual(doc["meta"]["categories"]["categories"][0]["name"], "Garden planning")
        self.assertIn("category", doc["how"])


class Cli(unittest.TestCase):
    def test_apply_writes_aggregate_and_recharts(self):
        _acc, rows, meta = build([
            batch("a", "alpha", prompts=["2026-02-01T10:00:00Z"], turns=["2026-02-01T10:01:00Z"] * 3),
            batch("b", "beta", prompts=["2026-02-02T10:00:00Z"], turns=["2026-02-02T10:01:00Z"] * 5),
        ])
        with tempfile.TemporaryDirectory() as tmp:
            agg = Path(tmp, aggregate.FILE_NAME)
            aggregate.write(agg, rows, meta)
            dig = Path(tmp, "digest")
            units = [{"id": "u1", "text": "Plan beds", "project": "alpha", "rows": [rows[0]["n"]], "turns": 3},
                     {"id": "u2", "text": "Fix checkout", "project": "beta", "rows": [rows[1]["n"]], "turns": 5}]
            content.write_slices(units, dig, 2)
            (dig / "slice-01.out.json").write_text(json.dumps({"categories": [{"code": "A", "name": "Garden"}], "assign": {"u1": "A"}}))
            (dig / "slice-02.out.json").write_text(json.dumps({"categories": [{"code": "A", "name": "Shop"}], "assign": {"u2": "A"}}))
            (dig / "merge.json").write_text(json.dumps({"categories": [{"name": "Garden planning", "description": "g"},
                                                                       {"name": "Shop checkout", "description": "s"}],
                                                        "map": {"01:A": "Garden planning", "02:A": "Shop checkout"}}))
            metrics = Path(tmp, "recap-metrics.json")
            metrics.write_text(json.dumps({"panels": {"projects": {"status": "ok", "rows": []}}}))
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(recap.main(["categories", "apply", str(dig), "--sessions", str(agg),
                                             "--metrics", str(metrics)]), 0)
            doc = aggregate.read(agg)
            data = json.loads(metrics.read_text())
        self.assertEqual(sorted(r["category"] for r in doc["sessions"]), [0, 1])
        self.assertEqual(doc["meta"]["categories"]["coverage"]["read"]["turn_share"], 1.0)
        self.assertEqual(data["panels"]["projects"]["work"]["main"]["value"], "Shop checkout")
        self.assertEqual(data["panels"]["months"]["split"]["category"]["keys"], ["Shop checkout", "Garden planning"])


if __name__ == "__main__":
    unittest.main()
