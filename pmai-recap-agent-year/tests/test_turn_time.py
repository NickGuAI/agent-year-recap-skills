"""Who did the hours by real durations, on made-up logs and rows: agents' time
is the length of every model turn (from what started it to its last output),
yours is typing your prompts at 64 words a minute plus reading the replies to
them at 250 words a minute. The browser half runs when Node, Playwright and
Chrome are on the machine."""

from __future__ import annotations

import contextlib
import copy
import io
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILL = HERE.parent
sys.path.insert(0, str(SKILL / "scripts"))
sys.path.insert(0, str(HERE))

import recap  # noqa: E402
from agent_recap import aggregate, charts, core, render  # noqa: E402
from test_recap import build_home, run_collect  # noqa: E402


def jl(path: Path, entries):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(e) for e in entries) + "\n")


def usage(n):
    return {"input_tokens": n, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0, "output_tokens": 1}


def claude_home(home: Path) -> None:
    """One Claude Code session you talk to: a prompt answered over a minute
    (with a tool call), a background notice that starts a short turn an hour
    later, and a second prompt."""
    cwd = str(home / "work")
    def asst(mid, ts, text):
        return {"type": "assistant", "sessionId": "s1", "cwd": cwd, "timestamp": ts,
                "message": {"id": mid, "model": "claude-test-1", "usage": usage(1),
                            "content": [{"type": "text", "text": text}]}}
    jl(home / ".claude" / "projects" / "-work" / "s1.jsonl", [
        {"type": "user", "sessionId": "s1", "uuid": "u1", "cwd": cwd, "timestamp": "2026-03-02T10:00:00Z",
         "message": {"role": "user", "content": "Please tidy the notes and say what changed"}},          # 8 words
        asst("m1", "2026-03-02T10:00:04Z", "Looking now."),                                              # 2
        {"type": "user", "sessionId": "s1", "uuid": "u2", "cwd": cwd, "timestamp": "2026-03-02T10:00:30Z",
         "message": {"role": "user", "content": [{"type": "tool_result", "content": "ok"}]}},
        asst("m2", "2026-03-02T10:01:00Z", "I tidied three notes and removed two stale lines."),         # 9
        {"type": "user", "sessionId": "s1", "uuid": "u3", "cwd": cwd, "timestamp": "2026-03-02T11:00:00Z",
         "message": {"role": "user", "content": "<task-notification>done</task-notification>"}},
        asst("m3", "2026-03-02T11:00:10Z", "The background check passed."),                              # 4
        {"type": "user", "sessionId": "s1", "uuid": "u4", "cwd": cwd, "timestamp": "2026-03-02T12:00:00Z",
         "message": {"role": "user", "content": "Thanks, ship it"}},                                      # 3
        asst("m4", "2026-03-02T12:00:20Z", "Shipped."),                                                  # 1
        # not typed by the person: a scheduled prompt, a comment watcher's delivery, a long relay
        {"type": "user", "sessionId": "s1", "uuid": "u5", "cwd": cwd, "timestamp": "2026-03-02T13:00:00Z",
         "turnOrigin": "scheduled", "message": {"role": "user", "content": "Check the build again please"}},
        {"type": "user", "sessionId": "s1", "uuid": "u6", "cwd": cwd, "timestamp": "2026-03-02T13:10:00Z",
         "message": {"role": "user", "content": "Ada wrote on your project page Plans. Please answer the comment"}},
        {"type": "user", "sessionId": "s1", "uuid": "u7", "cwd": cwd, "timestamp": "2026-03-02T13:20:00Z",
         "message": {"role": "user", "content": "word " * 301}},
    ])


def codex_home(home: Path) -> None:
    """One Codex thread: a prompt answered in 40 seconds, then a turn that
    starts without a user message and lasts 5 seconds."""
    def tok(ts, total):
        u = {"input_tokens": total, "cached_input_tokens": 0, "output_tokens": 0, "reasoning_output_tokens": 0,
             "total_tokens": total}
        return {"timestamp": ts, "type": "event_msg", "payload": {"type": "token_count",
                "info": {"total_token_usage": u, "last_token_usage": u}}}
    jl(home / ".codex" / "sessions" / "2026" / "03" / "03" / "rollout-2026-03-03T09-00-00-t1.jsonl", [
        {"timestamp": "2026-03-03T09:00:00Z", "type": "session_meta", "payload": {"id": "t1", "cwd": str(home / "work"), "source": "cli"}},
        {"timestamp": "2026-03-03T09:00:00Z", "type": "turn_context", "payload": {"model": "gpt-test-1"}},
        {"timestamp": "2026-03-03T09:00:01Z", "type": "event_msg", "payload": {"type": "task_started"}},
        {"timestamp": "2026-03-03T09:00:01Z", "type": "event_msg", "payload": {"type": "user_message", "message": "Rename the helper"}},
        {"timestamp": "2026-03-03T09:00:40Z", "type": "response_item", "payload": {
            "type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "Renamed it in two files."}]}},
        tok("2026-03-03T09:00:41Z", 100),
        {"timestamp": "2026-03-03T09:30:00Z", "type": "event_msg", "payload": {"type": "task_started"}},
        tok("2026-03-03T09:30:05Z", 250),
    ])


def sdk_home(home: Path) -> None:
    """An Agent SDK stream transcript: assistant lines carry no time, tool
    results do, and each run ends with a result line giving its length."""
    def asst(mid, text):
        return {"type": "assistant", "session_id": "r1", "message": {"id": mid, "model": "claude-test-1", "usage": usage(1),
                "content": [{"type": "text", "text": text}]}}
    def tool(ts):
        return {"type": "user", "session_id": "r1", "timestamp": ts,
                "message": {"role": "user", "content": [{"type": "tool_result", "content": "ok"}]}}
    jl(home / ".claude" / "projects" / "-run" / "2026-03-04T08-00-00-run1" / "transcript.jsonl", [
        {"type": "system", "subtype": "init", "session_id": "r1", "cwd": str(home / "work")},
        asst("a1", "Checking."), tool("2026-03-04T08:00:30Z"),
        asst("a2", "Fixing."), tool("2026-03-04T08:02:00Z"),
        asst("a3", "Done."),
        {"type": "result", "subtype": "success", "duration_ms": 184000, "num_turns": 3},
    ])


def relay_home(home: Path) -> None:
    """A session the person talks to, where agents also send messages: a
    worker's notice, a comment watcher's delivery, the same reminder three
    times, and one prompt the person typed."""
    cwd = str(home / "work")
    def user(uid, ts, text):
        return {"type": "user", "sessionId": "s3", "uuid": uid, "cwd": cwd, "timestamp": ts,
                "message": {"role": "user", "content": text}}
    jl(home / ".claude" / "projects" / "-work" / "s3.jsonl", [
        user("v1", "2026-03-05T09:00:00Z", "Please rename the export button"),                                     # typed
        user("v2", "2026-03-05T09:10:00Z", "B12 ready: the page is in the sample folder, checks pass."),           # notice
        user("v3", "2026-03-05T09:20:00Z", "Ready for parent verification. Evidence: the handoff file."),          # notice
        user("v4", "2026-03-05T09:30:00Z", "From the comment watcher: a new comment on the plan page asks for a date."),  # watcher
        user("v5", "2026-03-05T10:00:00Z", "Check the follow-up queue for open items and report them, run 1"),     # repeated
        user("v6", "2026-03-05T11:00:00Z", "Check the follow-up queue for open items and report them, run 2"),
        user("v7", "2026-03-05T12:00:00Z", "Check the follow-up queue for open items and report them, run 3"),
    ])


def collect(home: Path, out: Path, harness: str) -> dict:
    args = ["collect", "--home", str(home), "--year", "2026", "--tz", "UTC", "--until", "2026-12-11",
            "--harness", harness, "--plugins", "", "--quiet", "--machine-label", "test box", "--out", str(out)]
    with contextlib.redirect_stdout(io.StringIO()):
        recap.main(args)
    return aggregate.read(out / aggregate.FILE_NAME)


def tsum(row, i):
    return sum(c[i] for c in row["tcells"])


class Spans(unittest.TestCase):
    def test_turn_runs_from_its_start_to_its_last_output(self):
        # starts at 0 and 100; outputs at 5, 30 (first turn) and 100, 160, 2000 (second, with a 1840 s pause)
        spans = core.turn_spans([0.0, 100.0], [5.0, 30.0, 100.0, 160.0, 2000.0])
        self.assertEqual(spans, [(0.0, 30.0, 0.0), (100.0, 1900.0, 1840.0)])

    def test_output_before_any_start_runs_from_its_first_line(self):
        self.assertEqual(core.turn_spans([50.0], [10.0, 20.0, 60.0]), [(10.0, 10.0, 0.0), (50.0, 10.0, 0.0)])
        self.assertEqual(core.turn_spans([], []), [])
        self.assertEqual(core.turn_spans([5.0], []), [])

    def test_reply_words_stop_at_the_next_prompt(self):
        class P:
            def __init__(self, ts):
                self.ts = ts
        self.assertEqual(core.reply_words([P(0), P(100)], [(1, 4), (50, 6), (100, 2), (300, 1)]), [10, 3])


class Collected(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(cls.tmp.name)
        claude_home(root / "a")
        codex_home(root / "b")
        sdk_home(root / "c")
        relay_home(root / "d")
        cls.claude = collect(root / "a", root / "outa", "claude-code")
        cls.codex = collect(root / "b", root / "outb", "codex")
        cls.sdk = collect(root / "c", root / "outc", "claude-code")
        cls.relay = collect(root / "d", root / "outd", "claude-code")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_claude_code_turns_typing_and_reading(self):
        self.assertIn("tcell_fields", self.claude)
        (r,) = self.claude["sessions"]
        self.assertEqual(r["your_prompts"], 5)
        self.assertEqual(tsum(r, 1), 60 + 10 + 20)     # 10:00-10:01, the notice's turn, 12:00-12:00:20
        self.assertEqual(tsum(r, 2), 0)                # no pause of 30 minutes inside a turn
        self.assertEqual(tsum(r, 3), 8 + 3 + 5 + 11 + 301)  # words of your prompts (all, before the source rule)
        self.assertEqual(tsum(r, 4), 2 + 9 + 4 + 1)    # every reply word after your prompts, the notice's turn too
        self.assertEqual((tsum(r, 5), tsum(r, 6), tsum(r, 7)), (0, 0, 301))

    def test_typed_prompts_and_the_rest_by_reason(self):
        (r,) = self.claude["sessions"]
        # 10:00 (the session's first line: no earlier output) and 12:00 (the last output, 11:00:10, came 3,590 s before)
        self.assertEqual(r["typed"], [[1772445600, 8, -1], [1772452800, 3, 3590]])
        self.assertEqual(r["untyped"], {"over 300 words": [1, 301], "scheduled": [1, 5], "watcher": [1, 11]})

    def test_sdk_stream_runs_take_the_result_line_s_length(self):
        (r,) = self.sdk["sessions"]
        self.assertEqual(r["turns"], 3)
        self.assertEqual(tsum(r, 1), 184)                # the run's duration_ms, ending at its last timed line
        self.assertEqual(r["end"] - r["start"], 90)      # the turns sit at the tool results' times

    def test_agent_sent_messages_are_not_typed(self):
        (r,) = self.relay["sessions"]
        self.assertEqual(r["your_prompts"], 7)
        self.assertEqual([t[1] for t in r["typed"]], [5])                     # only the prompt the person typed
        self.assertEqual({k: v[0] for k, v in r["untyped"].items()}, {"notice": 2, "watcher": 1, "repeated": 3})

    def test_codex_turns_typing_and_reading(self):
        (r,) = self.codex["sessions"]
        self.assertEqual(r["your_prompts"], 1)
        self.assertEqual(tsum(r, 1), 40 + 5)           # a turn without a user message counts from task_started
        self.assertEqual(tsum(r, 3), 3)
        self.assertEqual(tsum(r, 4), 5)

    def test_no_text_is_written(self):
        for out in ("outa", "outb"):
            text = (Path(self.tmp.name) / out / aggregate.FILE_NAME).read_bytes()
            import gzip
            body = gzip.decompress(text).decode()
            for needle in ("tidied", "Renamed", "ship it", "helper"):
                self.assertNotIn(needle, body)


def trow(n, tier, depth, yours, tcells):
    return {"n": n, "harness": "x", "project": "alpha", "kind": "main", "tier": tier, "depth": depth,
            "started_by": "you" if depth == 0 else "agent", "turns": 1, "tokens": 0, "prompts": yours,
            "your_prompts": yours, "cells": [], "tcells": tcells}


META = {"year": 2026, "tz": "UTC", "from": "2026-01-01", "to": "2026-03-31", "harness_labels": {}}
# tcells: [day, turn s, pause s, typed words, reply words, unmeasured, replies not logged, typed words in long prompts]
TROWS = [
    trow(0, "native", 0, 2, [[0, 36000, 0, 640, 2500, 0, 0, 0]]),     # Jan 1: 10 agent h; 10 min typing, 10 min reading
    trow(1, "history", 0, 1, [[40, 0, 0, 64, 0, 0, 1, 0]]),          # Feb 10: 1 min typing, its reply not logged
    trow(2, "native", 1, 0, [[0, 36000, 1800, 0, 0, 0, 0, 0]]),      # Jan 1: a worker's 10 h
]


class Split(unittest.TestCase):
    def setUp(self):
        self.T = charts.time_split(copy.deepcopy(TROWS), META)

    def test_shares_by_real_durations(self):
        T = self.T
        self.assertEqual(T["basis"], "turns")
        self.assertEqual((T["typing_wpm"], T["reading_wpm"]), (64, 250))
        self.assertEqual(T["agent_hours"]["value"], 20.0)
        self.assertEqual(T["agent_hours"]["pause_hours"], 0.5)
        self.assertEqual(T["you_typing_hours"]["value"], round(11 / 60, 1))        # 704 words / 64
        # the reply not logged gets the average logged reply (2,500 / 2 prompts): 15 min reading
        self.assertEqual(T["you_reading_hours"]["value"], round(15 / 60, 1))
        you = 26 / 60
        self.assertEqual(T["you_work_share"]["value"], round(you / (20 + you), 4))
        self.assertEqual(T["agents_work_share"]["value"], round(20 / (20 + you), 4))
        self.assertEqual(T["you_work_share"]["bound"], "upper")
        self.assertEqual(T["agents_work_share"]["bound"], "lower")
        self.assertEqual(T["you_unlogged_hours"]["value"], round(6 / 60, 1))       # Feb's typing and imputed reading

    def test_months(self):
        jan, feb, mar = self.T["months"]
        self.assertEqual(jan["agent_hours"], 20.0)
        self.assertEqual(jan["you_hours"], round(20 / 60, 2))
        self.assertEqual(jan["you_work_share"], round((20 / 60) / (20 + 20 / 60), 4))
        self.assertEqual(feb["you_work_share"], 1.0)
        self.assertEqual(feb["unlogged_share"], 1.0)
        self.assertIsNone(mar["you_work_share"])

    def test_every_number_says_how_and_the_speeds(self):
        for k, v in self.T.items():
            if isinstance(v, dict):
                self.assertTrue(v.get("how"), k)
        self.assertIn("64 words a minute", self.T["how"])
        self.assertIn("250 words a minute", self.T["how"])

    def test_without_tcells_the_slot_count_stays(self):
        rows = copy.deepcopy(TROWS)
        del rows[0]["tcells"]
        self.assertNotEqual(charts.time_split(rows, META).get("basis"), "turns")


T0 = 1767225600   # 2026-01-01 00:00 UTC


def wrow(tier, typed, tcells, untyped=None):
    return {"n": 0, "harness": "x", "project": "alpha", "kind": "main", "tier": tier, "depth": 0, "started_by": "you",
            "turns": 1, "tokens": 0, "prompts": len(typed), "your_prompts": len(typed), "cells": [],
            "tcells": tcells, "typed": typed, "untyped": untyped or {}}


# Jan 1: a prompt 2 minutes after the agent's last output (watching), one 20 seconds after (its span overlaps the
# first), a long typed prompt (640 words: 10 minutes of typing) an hour after the last output (came back: 1 minute);
# a worker's 10 agent hours. Feb 10: one counts-only prompt from the prompt history (no output logged: 1 minute).
WROWS = [
    wrow("native", [[T0 + 3600, 10, 120], [T0 + 3620, 10, 20], [T0 + 7200, 640, 3600]], [[0, 36000, 0, 660, 0, 0, 0, 640]],
         {"watcher": [2, 30], "over 300 words": [1, 400]}),
    wrow("history", [[T0 + 40 * 86400, -1, -1]], [[40, 0, 0, 0, 0, 1, 1, 0]]),
]
AVG = (10 + 10 + 640) / 3               # the counts-only prompt's length
TYPE = lambda w: w * 60 / 64            # seconds to type w words


class Measured(unittest.TestCase):
    def setUp(self):
        self.T = charts.time_split(copy.deepcopy(WROWS), META)

    def test_typing_plus_the_pause_before_each_prompt_merged(self):
        T = self.T
        self.assertTrue(T["measured"])
        # the larger of typing and pause: [3600 - 120, 3600] and [3620 - 20, 3620] overlap -> one span 3480-3620;
        # the long prompt's 10 minutes of typing beat its 1-minute glance; the counts-only prompt types 206 s > 60 s
        first = 3620 - (3600 - 120)
        high = first + max(TYPE(640), 60) + max(TYPE(AVG), 60)
        low = TYPE(10) * 2 + TYPE(640) + TYPE(AVG)     # typing alone; the two short spans do not overlap
        self.assertEqual(T["you_hours"]["value"], round(high / 3600, 1))
        self.assertEqual(T["you_hours_low"]["value"], round(low / 3600, 1))
        self.assertEqual(T["you_work_share"]["value"], round((high / 3600) / (10 + high / 3600), 4))
        self.assertEqual(T["you_work_share_low"]["value"], round((low / 3600) / (10 + low / 3600), 4))
        self.assertEqual(T["you_pauses"]["value"], {"watching": 2, "came back": 1, "none logged": 1})
        self.assertNotIn("you_reading_hours", T)

    def test_pauses_inside_a_turn_are_left_out(self):
        rows = copy.deepcopy(WROWS)
        rows[0]["tcells"][0][2] = 5400        # 1.5 h of the 10 h is one pause inside a turn (a resumed session)
        T = charts.time_split(rows, META)
        self.assertEqual(T["agent_hours"]["value"], 8.5)
        self.assertEqual(T["agent_hours"]["pause_hours_left_out"], 1.5)
        self.assertIn("pauses of 30 minutes or more", T["agent_hours"]["how"])
        self.assertEqual(T["months"][0]["agent_hours"], 8.5)

    def test_left_out_prompts_by_reason(self):
        self.assertEqual(self.T["typed_prompts"]["value"], 4)
        self.assertEqual(self.T["untyped_prompts"]["value"], 3)
        self.assertEqual(self.T["untyped_prompts"]["reasons"],
                         {"watcher": {"prompts": 2, "words": 30}, "over 300 words": {"prompts": 1, "words": 400}})

    def test_months_and_the_hatch(self):
        jan, feb, _ = self.T["months"]
        self.assertEqual(jan["agent_hours"], 10.0)
        self.assertEqual(feb["unlogged_share"], 1.0)
        self.assertEqual(feb["you_hours"], round(max(TYPE(AVG), 60) / 3600, 2))

    def test_every_number_says_how(self):
        for k, v in self.T.items():
            if isinstance(v, dict):
                self.assertTrue(v.get("how"), k)
        self.assertIn("the larger of its typing time", self.T["how"])
        self.assertIn("Typing alone is the low end", self.T["how"])


class SplitPage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(cls.tmp.name)
        data = run_collect(build_home(root), root / "out", ["--owner-label", "Ada"])
        rows = copy.deepcopy(TROWS)
        rows[2]["tcells"][0][1] = 36000 * 4      # 50 agent hours: you under 1%
        data["panels"]["time_split"] = charts.time_split(rows, META)
        cls.T = data["panels"]["time_split"]
        cls.page = root / "page.html"
        cls.page.write_text(render.page(data), encoding="utf-8")
        wrows = copy.deepcopy(WROWS)
        wrows[0]["tcells"][0][1] = 36000 * 6       # 60 agent hours
        data["panels"]["time_split"] = charts.time_split(wrows, META)
        cls.W = data["panels"]["time_split"]
        cls.wpage = root / "wpage.html"
        cls.wpage.write_text(render.page(data), encoding="utf-8")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    @unittest.skipUnless(shutil.which("node") and os.path.exists("/usr/bin/google-chrome"), "needs node and Chrome")
    def test_in_the_browser(self):
        npm_root = subprocess.run(["npm", "root", "-g"], capture_output=True, text=True).stdout.strip()
        if not (Path(npm_root) / "playwright").exists():
            self.skipTest("needs playwright")
        script = """
const { chromium } = require("playwright");
(async () => {
  const b = await chromium.launch({ executablePath: "/usr/bin/google-chrome" });
  const out = {};
  for (const [name, file] of [["", process.argv[2]], ["w", process.argv[3]]]) for (const w of [390, 1440]) {
    const p = await b.newPage({ viewport: { width: w, height: 900 } });
    const errs = []; p.on("pageerror", e => errs.push(e.message));
    p.on("console", m => { if (m.type() === "error") errs.push(m.text()); });
    await p.goto("file://" + file); await p.waitForTimeout(600);
    out[name + w] = await p.evaluate(() => {
      const box = document.getElementById("p-time"), sec = box.closest("section");
      const vis = e => e.checkVisibility({ visibilityProperty: true }) && e.getClientRects().length > 0;
      const head = box.querySelector('svg[data-time="split"]');
      return { split: box.querySelectorAll('svg[data-time="split"] [data-time-part]').length,
               headText: head ? head.textContent : "",
               text: box.textContent,
               active: box.querySelectorAll('[data-time-second="active"]').length,
               months: box.querySelectorAll('svg[data-time="months"] [data-time-month]').length,
               hatched: box.querySelectorAll('svg[data-time="months"] [data-time-unlogged]').length,
               fallback: Array.from(box.querySelectorAll('[data-time-fallback] li')).map(li => li.textContent),
               howVisible: Array.from(sec.querySelectorAll(".how")).filter(vis).length,
               how: Array.from(sec.querySelectorAll(".how")).map(e => e.textContent).join(" "),
               nodata: !!box.querySelector(".nodata"),
               scroll: document.documentElement.scrollWidth - document.documentElement.clientWidth };
    });
    out[name + w].errors = errs;
    const head = await p.$('#p-time svg[data-time="split"]');
    const hb = head ? await head.boundingBox() : null;
    out[name + w].headWidth = hb ? hb.width : 0;
    out[name + w].headTextWidth = await p.evaluate(() => {
      const t = Array.from(document.querySelectorAll('#p-time svg[data-time="split"] text')).slice(0, 4);
      return t.map(e => e.getBBox()).map(b => [b.x, b.x + b.width]);
    });
    await p.close();
  }
  await b.close();
  console.log(JSON.stringify(out));
})();
"""
        js = Path(self.tmp.name) / "check.cjs"
        js.write_text(script)
        res = subprocess.run(["node", str(js), str(self.page), str(self.wpage)], capture_output=True, text=True,
                             env=dict(os.environ, NODE_PATH=npm_root), timeout=120)
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout.strip().splitlines()[-1])
        v = self.T["you_work_share"]["value"]
        self.assertLess(v, 0.01)
        you = "%.1f%%" % (math.ceil(v * 1000) / 10)                  # rounded up: at most
        for w in ("390", "1440"):
            r = out[w]
            self.assertEqual(r["errors"], [], w)
            self.assertFalse(r["nodata"], w)
            self.assertEqual(r["split"], 2, w)
            self.assertIn("≤ " + you, r["headText"], w)          # under 1%: one decimal
            for label in ("Agent turns", "You typing", "You reading", "64 wpm", "250 wpm"):
                self.assertIn(label, r["text"], (w, label))
            self.assertEqual(r["active"], 0, w)                         # the clock-slot figure is left out
            self.assertEqual(r["months"], 3, w)                         # Jan: you + agents; Feb: you only
            self.assertEqual(r["hatched"], 1, w)                        # Feb: agent work not logged
            self.assertEqual(len(r["fallback"]), 2, w)
            self.assertEqual(r["howVisible"], 0, w)                     # the definition sits behind the tap
            self.assertIn("64 words a minute", r["how"], w)
            self.assertIn("250 words a minute", r["how"], w)
            self.assertLessEqual(r["scroll"], 0, w)
            r = out["w" + w]
            self.assertEqual(r["errors"], [], w)
            lo = "%.1f" % (math.floor(self.W["you_work_share_low"]["value"] * 1000) / 10)   # range: low end down, high end up
            hi = "%.1f%%" % (math.ceil(self.W["you_work_share"]["value"] * 1000) / 10)
            self.assertIn(lo + "\u2013" + hi, r["headText"], w)          # your share as a range
            for label in ("Agent turns", "You, typing or pause", "You, typing alone"):
                self.assertIn(label, r["text"], (w, label))
            self.assertNotIn("You reading", r["text"], w)
            self.assertIn("comment-watcher deliveries 2 (30 words)", r["how"], w)
            self.assertNotIn("typing and reading", r["text"], w)
            self.assertIn("over 300 words with no source logged 1 (400 words)", r["how"], w)
            self.assertEqual(r["howVisible"], 0, w)
            boxes = r["headTextWidth"]                                       # YOU and AGENTS figures do not overlap
            self.assertLess(boxes[0][1], boxes[2][0], (w, boxes))
            self.assertLessEqual(r["scroll"], 0, w)


if __name__ == "__main__":
    unittest.main()
