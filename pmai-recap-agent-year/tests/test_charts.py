"""Day clock, month bars, the calendar, reported usage and the aggregate file,
on made-up fixtures."""

from __future__ import annotations

import contextlib
import gzip
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))
sys.path.insert(0, str(HERE))

import recap  # noqa: E402
from agent_recap import aggregate, charts, metrics, reported  # noqa: E402
from agent_recap.core import Accumulator, Prompt, SessionBatch, Tokens, Turn, Window, parse_ts  # noqa: E402
from test_recap import SECRET_TEXT, build_home, run_collect  # noqa: E402


def ts(text):
    return parse_ts(text)


def batch(key, project, prompts=(), turns=(), kind="main", parent=None, harness="x", tokens=10):
    b = SessionBatch(harness, key, kind=kind, parent_key=parent, project=project, cwd="/w/" + project)
    b.prompts = [Prompt(ts=ts(t)) for t in prompts]
    b.turns = [Turn(ts=ts(t), model="m", tokens=Tokens(tokens, 0, 0, 0, 0)) for t in turns]
    return b


def build(batches, until="2026-12-11"):
    acc = Accumulator(Window(2026, "UTC", until))
    for b in batches:
        acc.add(b)
    acc.finalize()
    rows = aggregate.rows_from(acc)
    meta = aggregate.meta_from(acc, {"x": "Harness X", "y": "Harness Y"})
    return acc, rows, meta


class DayClock(unittest.TestCase):
    def setUp(self):
        self.acc, self.rows, self.meta = build([
            # one session: 21:10 and 21:20 on Jun 1 (one conversation-day at 21:00), 21:05 on Jun 2 (another)
            batch("a", "alpha", prompts=["2026-06-01T21:10:00Z", "2026-06-02T21:05:00Z"],
                  turns=["2026-06-01T21:11:00Z", "2026-06-01T21:20:00Z", "2026-06-02T21:06:00Z"]),
            # a provider subagent of it, active 21:15 on Jun 1 and 09:40 on Jun 3
            batch("a-sub", "alpha", kind="subagent", parent="a",
                  turns=["2026-06-01T21:15:00Z", "2026-06-03T09:40:00Z"]),
        ])
        self.clock = charts.day_clock(self.rows)

    def test_conversation_days_per_half_hour(self):
        slot = self.clock["slots"][42]   # 21:00-21:30
        self.assertEqual((slot["from"], slot["to"]), ("21:00", "21:30"))
        self.assertEqual(slot["you_talk_to"], 2)        # session a on Jun 1 and on Jun 2
        self.assertEqual(slot["agent_started"], 1)      # the subagent on Jun 1
        self.assertEqual(slot["conversations"], 3)
        self.assertEqual(slot["your_prompts"], 2)
        self.assertEqual(self.clock["slots"][19]["agent_started"], 1)   # 09:30-10:00
        self.assertEqual(self.clock["slots"][47]["to"], "24:00")
        self.assertEqual(self.clock["peak_slot"]["value"], "21:00")
        self.assertEqual(self.clock["conversation_days"]["value"], 4)
        self.assertIn("how", self.clock)

    def test_local_time_zone(self):
        acc = Accumulator(Window(2026, "America/New_York", "2026-12-11"))
        acc.add(batch("a", "alpha", turns=["2026-06-01T01:10:00Z"]))   # 21:10 the day before in New York
        acc.finalize()
        clock = charts.day_clock(aggregate.rows_from(acc))
        self.assertEqual(clock["slots"][42]["conversations"], 1)

    def test_empty(self):
        self.assertEqual(charts.day_clock([])["status"], "no_data")


class MonthBars(unittest.TestCase):
    def setUp(self):
        self.acc, self.rows, self.meta = build([
            batch("a", "alpha", prompts=["2026-01-05T10:00:00Z"], turns=["2026-01-05T10:01:00Z"] * 3),
            batch("b", "beta", prompts=["2026-01-06T10:00:00Z"], turns=["2026-01-06T10:01:00Z"] * 1, tokens=100),
            batch("c", "gamma", prompts=["2026-02-01T10:00:00Z", "2026-02-01T11:00:00Z"],
                  turns=["2026-02-01T10:01:00Z"] * 5, harness="y"),
            batch("d", "alpha", turns=["2026-02-03T10:01:00Z"] * 2),
        ])

    def test_split_and_main_per_measure(self):
        sp = charts.month_split(self.rows, self.meta, "project")
        self.assertEqual(sp["keys"], ["alpha", "gamma", "beta"])     # by the year's turns: 5, 5 (name order), 1
        jan, feb = sp["months"][0], sp["months"][1]
        self.assertEqual(jan["parts"], {"alpha": [3, 30, 1], "beta": [1, 100, 1]})
        self.assertEqual(jan["main"]["turns"], {"key": "alpha", "share": 0.75})
        self.assertEqual(jan["main"]["tokens"]["key"], "beta")
        self.assertEqual(feb["main"]["turns"]["key"], "gamma")
        self.assertEqual(feb["main"]["prompts"], {"key": "gamma", "share": 1.0})
        self.assertEqual(sp["months"][5]["total"], [0, 0, 0])
        self.assertEqual(sp["months"][5]["main"], {})

    def test_top_and_other(self):
        sp = charts.month_split(self.rows, self.meta, "project", top=1)
        self.assertEqual(sp["keys"], ["alpha"])
        self.assertEqual(sp["other_label"], "other")
        self.assertEqual(sp["months"][0]["other"], [1, 100, 1])
        self.assertEqual(sp["months"][1]["main"]["turns"]["key"], "gamma")   # named even outside the top

    def test_by_harness_uses_labels(self):
        sp = charts.month_split(self.rows, self.meta, "harness")
        self.assertEqual(sp["labels"], {"x": "Harness X", "y": "Harness Y"})

    def test_totals_match_the_month_series(self):
        body = metrics.build(self.acc, [], [], {"leaderboards": {}}, 0, "m", "US", None)
        series = body["panels"]["months"]["series"]
        sp = charts.month_split(self.rows, self.meta, "project")
        for s, m in zip(series, sp["months"]):
            self.assertEqual(m["total"], [s["turns"], s["tokens"], s["prompts"]])

    def test_bucket_is_never_main(self):
        _acc, rows, meta = build([
            # March: "home folder" holds most turns, then a named project; April: buckets only
            batch("h", "home folder", prompts=["2026-03-02T10:00:00Z"], turns=["2026-03-02T10:01:00Z"] * 6),
            batch("s", "scratch folders", turns=["2026-03-03T10:01:00Z"] * 2),
            batch("d", "delta", prompts=["2026-03-04T10:00:00Z"], turns=["2026-03-04T10:01:00Z"] * 2),
            batch("e", "epsilon", turns=["2026-03-05T10:01:00Z"] * 1),
            batch("r", "Herd runtime", turns=["2026-04-01T10:01:00Z"] * 4),
        ])
        sp = charts.month_split(rows, meta, "project")
        self.assertEqual(sp["keys"], ["delta", "epsilon"])            # buckets never get a colour of their own
        mar, apr = sp["months"][2], sp["months"][3]
        self.assertEqual(mar["main"]["turns"], {"key": "delta", "share": 0.1818})   # 2 of 11 turns, not home folder's 6
        self.assertEqual(mar["main"]["prompts"]["key"], "delta")
        self.assertEqual(mar["bucket"], [8, 80, 1])                    # home + scratch, one muted part
        self.assertEqual(mar["bucket_share"][0], 0.7273)
        self.assertEqual([sum(v[i] for v in mar["parts"].values()) + mar["other"][i] + mar["bucket"][i] for i in range(3)], mar["total"])
        self.assertEqual(apr["main"], {})                              # buckets only: no main project
        self.assertEqual(apr["bucket"], [4, 40, 0])
        self.assertEqual(sp["bucket_label"], charts.BUCKET_LABEL)
        hs = charts.month_split(rows, meta, "harness")
        self.assertNotIn("bucket", hs["months"][2])                    # harness split has no buckets

    def test_default_poster_chips_skip_buckets(self):
        panels = {"projects": {"rows": [{"name": n} for n in ("home folder", "alpha", "scratch folders", "beta", "Herd runtime", "gamma", "delta")]},
                  "spotlight": {"projects_default": ["home folder", "alpha", "scratch folders"]}}
        charts.apply(panels, self.rows, self.meta)
        self.assertEqual(panels["spotlight"]["projects_default"], ["alpha", "beta", "gamma"])
        _acc, rows, meta = build([batch("h", "home folder", turns=["2026-03-02T10:01:00Z"] * 9),
                                  batch("a", "alpha", turns=["2026-03-02T10:01:00Z"] * 2)])
        body = metrics.build(_acc, [], [], {"leaderboards": {}}, 0, "m", "US", None)
        self.assertEqual(body["panels"]["spotlight"]["projects_default"], ["alpha"])

    def test_year_main_project_and_longest_session_skip_buckets(self):
        panels = {"projects": {"rows": [{"name": n} for n in ("home folder", "scratch folders", "alpha", "beta")],
                               "main_project": {"value": "home folder", "how": "project with the most model turns"},
                               "longest_session": {"value": 900, "how": "h", "project": "home folder", "harness": "Codex"}}}
        charts.apply(panels, self.rows, self.meta)
        self.assertEqual(panels["projects"]["main_project"]["value"], "alpha")
        self.assertIn("named project", panels["projects"]["main_project"]["how"])
        self.assertIsNone(panels["projects"]["longest_session"]["project"])        # harness only on the card
        self.assertEqual(panels["projects"]["longest_session"]["harness"], "Codex")
        self.assertEqual(panels["projects"]["longest_session"]["value"], 900)
        named = {"projects": {"rows": [{"name": "home folder"}], "main_project": {"value": "home folder", "how": "h"},
                              "longest_session": {"value": 5, "how": "h", "project": "gamma", "harness": "Codex"}}}
        charts.apply(named, self.rows, self.meta)
        self.assertIsNone(named["projects"]["main_project"]["value"])              # buckets only: no main project
        self.assertEqual(named["projects"]["longest_session"]["project"], "gamma")  # a named project stays

    def test_calendar(self):
        cal = charts.calendar(self.rows, self.meta)
        self.assertEqual(cal["days"][0], ["2026-01-05", 3, 30, 1])
        self.assertEqual(len(cal["days"]), 4)


class Reported(unittest.TestCase):
    ENTRY = {"source": "Elsewhere", "tokens": 5e9, "period": "2026", "note": "my figure", "may_include": ["y"]}

    def data(self):
        return {"panels": {"headline": {"tokens_total": {"value": 1000, "bound": "lower", "how": "h"}},
                           "harnesses": {"rows": [{"name": "y", "label": "Harness Y", "tokens": 40}]}}}

    def test_kept_apart_with_overlap(self):
        d = reported.apply(self.data(), reported.validate([self.ENTRY]))
        h = d["panels"]["headline"]
        self.assertEqual(h["tokens_total"]["value"], 1000)                       # measured unchanged
        self.assertEqual(h["tokens_reported"]["value"], 5_000_000_000)
        self.assertTrue(h["tokens_reported"]["approx"])
        self.assertEqual(h["tokens_with_reported"]["value"], 5_000_001_000)
        self.assertEqual(h["tokens_with_reported"]["measured_bound"], "lower")
        self.assertEqual(h["tokens_with_reported"]["possible_overlap"], 40)       # shown, not subtracted
        self.assertEqual(h["tokens_reported"]["entries"][0]["overlap"][0]["label"], "Harness Y")
        self.assertIn("how", h["tokens_reported"])
        self.assertIn("how", h["tokens_with_reported"])

    def test_none_removes(self):
        d = reported.apply(self.data(), reported.validate([self.ENTRY]))
        reported.apply(d, None)
        self.assertNotIn("tokens_reported", d["panels"]["headline"])

    def test_bad_input(self):
        for bad in ([], [{"source": "", "tokens": 1, "period": "2026"}], [{"source": "a", "tokens": -1, "period": "2026"}],
                    [{"source": "a", "tokens": True, "period": "2026"}], [{"source": "a", "tokens": 1, "period": "2026", "extra": 1}],
                    [{"source": "a", "tokens": 1, "period": "2026", "note": "x" * 161}], {"source": "a"}):
            with self.assertRaises(SystemExit):
                reported.validate(bad)


class IdShapedFolders(unittest.TestCase):
    """A folder named after a session's UUID or a long hex key must not put that ID in any output."""

    def test_labels_without_ids(self):
        from agent_recap.projects import ProjectLabeler, without_ids
        uid = "3f2a1b4c-1234-4abc-8def-0123456789ab"
        lab = ProjectLabeler("/nonexistent-home")
        self.assertEqual(lab.label("/w/" + uid), "unlabeled folder")
        self.assertEqual(lab.label("/w/commander-" + uid + "-conversation-0123456789abcdef01"), "commander-\u2026-conversation-\u2026")
        self.assertEqual(without_ids("deadbeefdeadbeef"), "unlabeled folder")
        for keep in ("demo-repo", "a12-demo-task", "2026", "notes/x", "cafe"):
            self.assertEqual(without_ids(keep), keep)

    def test_aggregate_rows_carry_no_ids(self):
        from agent_recap.projects import ProjectLabeler
        lab = ProjectLabeler("/nonexistent-home")
        _acc, rows, _meta = build([batch("a", lab.label("/w/3f2a1b4c-1234-4abc-8def-0123456789ab"), turns=["2026-03-01T10:00:00Z"])])
        self.assertEqual(rows[0]["project"], "unlabeled folder")


class AggregateFile(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(cls.tmp.name)
        cls.env = build_home(root)
        cls.out = root / "out"
        rep = root / "reported.json"
        rep.write_text(json.dumps([{"source": "Elsewhere", "tokens": 7e9, "period": "2026", "may_include": ["gemini-cli"]}]))
        cls.rep = rep
        cls.data = run_collect(cls.env, cls.out, ["--reported", str(rep)])

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_written_with_numbers_only(self):
        path = self.out / aggregate.FILE_NAME
        doc = aggregate.read(path)
        self.assertEqual(doc["schema"], aggregate.SCHEMA)
        self.assertEqual(len(doc["sessions"]), self.data["panels"]["totals"]["conversations"]["value"]
                         + self.data["panels"]["totals"]["subagents"]["value"])
        text = gzip.open(path).read().decode()
        for needle in (str(self.env["home"]), SECRET_TEXT, "sess-main", "thread-a", "please fix the build", "@example.com", "/work/"):
            self.assertNotIn(needle, text)
        self.assertIn("Private", doc["how"])
        self.assertIn("project label", doc["how"])
        row = doc["sessions"][0]
        self.assertEqual(sorted(row), sorted(["n", "harness", "project", "kind", "tier", "depth", "started_by", "link", "start", "end",
                                              "turns", "tokens", "prompts", "your_prompts", "cells", "qcells", "tcells", "typed", "untyped"]))
        self.assertEqual(sum(c[2] for r in doc["sessions"] for c in r["cells"]), self.data["panels"]["totals"]["model_turns"]["value"])
        self.assertEqual(sum(c[2] for r in doc["sessions"] for c in r["qcells"]), self.data["panels"]["totals"]["model_turns"]["value"])

    def test_rechart_rebuilds_the_same_charts(self):
        stripped = json.loads(json.dumps(self.data))
        for key, sub in (("clock", "day"), ("months", "split"), ("records", "calendar")):
            stripped["panels"][key].pop(sub)
        src = self.out / "stripped.json"
        src.write_text(json.dumps(stripped))
        dst = self.out / "rebuilt.json"
        with contextlib.redirect_stdout(io.StringIO()):
            recap.main(["rechart", str(src), "--sessions", str(self.out / aggregate.FILE_NAME), "--out", str(dst)])
        rebuilt = json.loads(dst.read_text())
        for key, sub in (("clock", "day"), ("months", "split"), ("records", "calendar")):
            self.assertEqual(rebuilt["panels"][key][sub], self.data["panels"][key][sub])
        self.assertEqual(rebuilt["panels"]["headline"]["tokens_reported"]["value"], 7_000_000_000)   # kept by default

    def test_rechart_replaces_and_drops_reported(self):
        src = self.out / "recap-metrics.json"
        rep2 = self.out / "rep2.json"
        rep2.write_text(json.dumps([{"source": "Other", "tokens": 3, "period": "Q4", "approx": False}]))
        dst = self.out / "r2.json"
        with contextlib.redirect_stdout(io.StringIO()):
            recap.main(["rechart", str(src), "--sessions", str(self.out / aggregate.FILE_NAME), "--reported", str(rep2), "--out", str(dst)])
        head = json.loads(dst.read_text())["panels"]["headline"]
        self.assertEqual(head["tokens_reported"]["value"], 3)
        self.assertFalse(head["tokens_with_reported"]["approx"])
        with contextlib.redirect_stdout(io.StringIO()):
            recap.main(["rechart", str(dst), "--sessions", str(self.out / aggregate.FILE_NAME), "--drop-reported"])
        self.assertNotIn("tokens_reported", json.loads(dst.read_text())["panels"]["headline"])

    def test_rechart_refuses_another_window(self):
        other = json.loads(json.dumps(self.data))
        other["window"]["to"] = "2026-11-30"
        src = self.out / "other.json"
        src.write_text(json.dumps(other))
        with self.assertRaises(SystemExit):
            with contextlib.redirect_stdout(io.StringIO()):
                recap.main(["rechart", str(src), "--sessions", str(self.out / aggregate.FILE_NAME)])

    def test_validates(self):
        import validate_metrics
        self.assertEqual(validate_metrics.problems(self.data), [])

    def payload(self, html):
        import re
        return json.loads(re.search(r'<script id="recap-data" type="application/json">(.*?)</script>', html, re.S).group(1))

    def test_reported_display_separate(self):
        from agent_recap import render
        html = render.page(self.data)            # the default
        head = self.payload(html)["panels"]["headline"]
        self.assertEqual(head["tokens_total"]["value"], self.data["panels"]["headline"]["tokens_total"]["value"])
        self.assertEqual(head["tokens_reported"]["value"], 7_000_000_000)
        self.assertIn("tokens_with_reported", head)
        self.assertIn("Elsewhere", html)

    def test_reported_display_merged(self):
        from agent_recap import render
        before = json.dumps(self.data, sort_keys=True)
        html = render.page(self.data, reported_display="merged")
        data = self.payload(html)
        head = data["panels"]["headline"]
        measured = self.data["panels"]["headline"]["tokens_total"]
        self.assertEqual(head["tokens_total"]["value"], measured["value"] + 7_000_000_000)   # one total
        self.assertEqual(head["tokens_total"].get("bound"), measured.get("bound"))          # keeps "+" when measured is a lower bound
        self.assertNotIn("tokens_reported", head)
        self.assertNotIn("tokens_with_reported", head)
        self.assertEqual(data["display"], {"reported": "merged"})
        self.assertNotIn("Elsewhere", html)
        embedded = json.dumps(data)
        for needle in ("your figure", "possible_overlap", "tokens_reported", "tokens_with_reported", "may already be inside"):
            self.assertNotIn(needle, embedded)
        self.assertEqual(json.dumps(self.data, sort_keys=True), before)                      # the numbers file keeps every part
        self.assertIn("Elsewhere (2026): 7,000,000,000 reported", self.data["panels"]["headline"]["tokens_with_reported"]["how"])
        self.assertIn("Gemini CLI tokens measured here", self.data["panels"]["headline"]["tokens_with_reported"]["how"])

    def test_reported_display_merged_without_reported_usage(self):
        from agent_recap import render
        plain = json.loads(json.dumps(self.data))
        reported.apply(plain, None)
        head = self.payload(render.page(plain, reported_display="merged"))["panels"]["headline"]
        self.assertEqual(head["tokens_total"], plain["panels"]["headline"]["tokens_total"])

    def test_reported_display_cli(self):
        page = self.out / "merged.html"
        with contextlib.redirect_stdout(io.StringIO()):
            recap.main(["render", str(self.out / "recap-metrics.json"), "--reported-display", "merged", "--out", str(page)])
        self.assertNotIn("tokens_reported", self.payload(page.read_text())["panels"]["headline"])
        with self.assertRaises(SystemExit):
            from agent_recap import render
            render.page(self.data, reported_display="hidden")

    def test_page_carries_the_charts(self):
        from agent_recap import render
        html = render.page(self.data)
        for needle in ('"day":{"status":"ok"', '"split":{"project"', '"calendar":{"status":"ok"', '"tokens_with_reported"'):
            self.assertIn(needle, html)


if __name__ == "__main__":
    unittest.main()
