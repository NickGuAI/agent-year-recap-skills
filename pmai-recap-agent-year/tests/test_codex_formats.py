"""Codex rollouts in the current and the old format, on made-up fixtures.

Since September 2026 Codex writes user input as `response_item` messages
(role user, input_text parts) and `item_completed` items of type UserMessage,
no longer as `event_msg` / `user_message`. These tests build small rollouts in
a temporary home and check that each input counts once, that injected context
is skipped, and that a parallel run equals a sequential one.
"""

from __future__ import annotations

import json
import os
import re
import sys
import tempfile
import unittest
from unittest import mock
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))

from agent_recap import parallel  # noqa: E402
from agent_recap.adapters.base import AdapterContext  # noqa: E402
from agent_recap.adapters.codex import CodexAdapter  # noqa: E402
from agent_recap.core import Accumulator, Window  # noqa: E402
from agent_recap.projects import ProjectLabeler  # noqa: E402
from agent_recap.textsignals import OriginRules  # noqa: E402

SKILL = "fixture-helper"


def jl(path: Path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")


def usage(inp, cached, out, rsn):
    return {"input_tokens": inp, "cached_input_tokens": cached, "output_tokens": out,
            "reasoning_output_tokens": rsn, "total_tokens": inp + out}


def meta(t, sid, cwd, source="cli"):
    return {"timestamp": t, "ordinal": 0, "type": "session_meta", "payload": {"id": sid, "cwd": cwd, "source": source}}


def turn_ctx(t, model="gpt-test-2"):
    return {"timestamp": t, "ordinal": 1, "type": "turn_context", "payload": {"model": model}}


def tokens(t, total, last):
    return {"timestamp": t, "ordinal": 2, "type": "event_msg", "payload": {"type": "token_count", "info": {
        "total_token_usage": total, "last_token_usage": last}}}


def message(t, role, *parts):
    content = [{"type": "input_text", "text": p} if isinstance(p, str) else p for p in parts]
    return {"timestamp": t, "ordinal": 3, "type": "response_item",
            "payload": {"type": "message", "id": "msg-x", "role": role, "content": content,
                        "internal_chat_message_metadata_passthrough": {"turn_id": "turn-x", "create_time": 0.0,
                                                                       "content_item_kinds": ["text"]}}}


def user_item(t, *parts):
    return message(t, "user", *parts)


def user_done(t, *parts):
    content = [{"type": "text", "text": p, "text_elements": []} if isinstance(p, str) else p for p in parts]
    return {"timestamp": t, "ordinal": 4, "type": "event_msg",
            "payload": {"type": "item_completed", "thread_id": "thread-x", "turn_id": "turn-x",
                        "item": {"type": "UserMessage", "id": "item-x", "content": content},
                        "started_at_ms": 0, "completed_at_ms": 0}}


def old_user(t, text):
    return {"timestamp": t, "type": "event_msg",
            "payload": {"type": "user_message", "message": text, "images": [], "local_images": [], "text_elements": []}}


def shell_call(t, call_id, cmd):
    return {"timestamp": t, "ordinal": 5, "type": "response_item",
            "payload": {"type": "function_call", "name": "exec_command", "call_id": call_id,
                        "arguments": json.dumps({"cmd": cmd})}}


def ts(day, clock):
    return f"2026-{day}T{clock}Z"


def new_format_main(cwd: str, skill_path: str):
    """Main session, current format: every input in both forms, plus injected context."""
    d = "11-03"
    return [
        meta(ts(d, "10:00:00.000"), "thread-nf-a", cwd),
        turn_ctx(ts(d, "10:00:00.010")),
        message(ts(d, "10:00:00.050"), "developer", "<permissions instructions>\nsandboxed\n</permissions instructions>"),
        user_item(ts(d, "10:00:00.100"),
                  "# AGENTS.md instructions for /work/demo\n\n<INSTRUCTIONS>\nbe brief\n</INSTRUCTIONS>",
                  "<environment_context>\n  <cwd>/work/demo</cwd>\n</environment_context>"),
        user_item(ts(d, "10:00:01.010"), f"Please tidy the parser and use {SKILL}."),
        user_done(ts(d, "10:00:01.050"), f"Please tidy the parser and use {SKILL}."),
        tokens(ts(d, "10:00:05.000"), usage(1000, 800, 100, 40), usage(1000, 800, 100, 40)),
        tokens(ts(d, "10:00:06.000"), usage(1000, 800, 100, 40), usage(1000, 800, 100, 40)),   # repeated emission
        shell_call(ts(d, "10:00:07.000"), "call-1", "sed -n 1,80p " + skill_path),
        tokens(ts(d, "10:00:09.000"), usage(3000, 2500, 300, 100), usage(2000, 1700, 200, 60)),
        # an image prompt: the response item wraps the image in markers; the
        # UserMessage item lands in the next second
        user_item(ts(d, "10:01:00.990"), "<image name=[Image #1]>",
                  {"type": "input_image", "image_url": "data:image/png;base64,AAAA"}, "</image>",
                  "What does this chart show?"),
        user_done(ts(d, "10:01:01.020"), "What does this chart show?", {"type": "local_image", "path": "/tmp/chart.png"}),
        user_item(ts(d, "10:01:30.000"), "<codex_internal_context>\nnote\n</codex_internal_context>"),
        user_item(ts(d, "10:01:31.000"), f"<skill>\n<name>{SKILL}</name>\nbody\n</skill>"),
        user_item(ts(d, "10:01:32.000"), "<recommended_plugins>\nnone\n</recommended_plugins>",
                  "<environment_context>\n  <cwd>/work/demo</cwd>\n</environment_context>"),
        user_item(ts(d, "10:02:00.200"), "[Heartbeat] check the build queue"),
        user_done(ts(d, "10:02:00.240"), "[Heartbeat] check the build queue"),
        user_item(ts(d, "10:03:00.300"), "**From Ada (PM):** please also run the linter"),
        user_done(ts(d, "10:03:00.330"), "**From Ada (PM):** please also run the linter"),
        tokens(ts(d, "10:03:05.000"), usage(4000, 3300, 400, 120), usage(1000, 800, 100, 20)),
        user_item(ts(d, "10:04:00.000"), "<turn_aborted>\nThe user interrupted.\n</turn_aborted>"),
        # the same words again, a minute later: a second input, not a copy
        user_item(ts(d, "10:05:00.100"), "What does this chart show?"),
        user_done(ts(d, "10:05:00.150"), "What does this chart show?"),
    ]


def new_format_subagent(cwd: str):
    """A subagent thread: its brief is a response item only (no UserMessage item)."""
    d = "11-03"
    spawn = {"subagent": {"thread_spawn": {"parent_thread_id": "thread-nf-a", "depth": 1}}}
    return [
        meta(ts(d, "10:02:30.000"), "thread-nf-b", cwd, spawn),
        meta(ts(d, "10:00:00.000"), "thread-nf-a", cwd),       # the parent's meta, repeated
        turn_ctx(ts(d, "10:02:30.010")),
        user_item(ts(d, "10:02:30.100"), "<environment_context>\n  <cwd>/work/demo</cwd>\n</environment_context>"),
        user_item(ts(d, "10:02:30.200"), "Check the tests in the parser module."),
        tokens(ts(d, "10:02:35.000"), usage(100, 0, 10, 0), usage(100, 0, 10, 0)),
    ]


def old_format(cwd: str):
    """Before September 2026: user_message events next to the response items."""
    d = "08-10"
    return [
        meta(ts(d, "09:00:00.000"), "thread-old-c", cwd),
        turn_ctx(ts(d, "09:00:00.010")),
        user_item(ts(d, "09:00:00.500"), "<environment_context>\n  <cwd>/work/demo</cwd>\n</environment_context>"),
        user_item(ts(d, "09:00:01.000"), "Summarise the open issues, thanks"),
        old_user(ts(d, "09:00:01.040"), "Summarise the open issues, thanks"),
        tokens(ts(d, "09:00:04.000"), usage(500, 100, 50, 10), usage(500, 100, 50, 10)),
        old_user(ts(d, "09:01:00.000"), "One more: sort them by age"),
    ]


def build(root: Path) -> dict:
    home = root / "home"
    cwd = str(home / "work" / "demo")
    os.makedirs(cwd)
    skill_path = str(home / ".codex" / "skills" / SKILL / "SKILL.md")
    sess = home / ".codex" / "sessions" / "2026"
    a = sess / "11" / "03" / "rollout-2026-11-03T10-00-00-thread-nf-a.jsonl"
    jl(a, new_format_main(cwd, skill_path))
    jl(sess / "11" / "03" / "rollout-2026-11-03T10-02-30-thread-nf-b.jsonl", new_format_subagent(cwd))
    jl(sess / "08" / "10" / "rollout-2026-08-10T09-00-00-thread-old-c.jsonl", old_format(cwd))
    return {"home": home, "cwd": cwd, "a": a, "skill_path": skill_path}


def ctx_for(home: Path, extra=None) -> AdapterContext:
    return AdapterContext(window=Window(2026, "UTC", "2026-12-11"), labeler=ProjectLabeler(str(home)),
                          origin=OriginRules(), home=str(home), extra_roots=extra or {})


def unit_batches(adapter):
    return {Path(u.items[0][0]).name: adapter.parse_unit(u).batches for u in adapter.plan()}


def origins(batches):
    return Counter(p.origin for b in batches for p in b.prompts)


class CurrentFormat(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.env = build(Path(cls.tmp.name))
        cls.adapter = CodexAdapter(ctx_for(cls.env["home"]))
        cls.batches = unit_batches(cls.adapter)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def main(self):
        return self.batches["rollout-2026-11-03T10-00-00-thread-nf-a.jsonl"]

    def test_each_input_counts_once_and_injected_context_is_skipped(self):
        # 3 human (one with an image, one repeated a minute later), 1 scheduler ping, 1 relayed brief;
        # AGENTS.md, environment, internal context, skill text, plugin list and the abort marker are skipped
        self.assertEqual(origins(self.main()), Counter({"human": 3, "automation": 1, "agent": 1}))
        chars = sorted(p.chars for p in self.main()[0].prompts if p.origin == "human")
        self.assertEqual(chars, sorted([len(f"Please tidy the parser and use {SKILL}."),
                                        len("What does this chart show?"), len("What does this chart show?")]))

    def test_subagent_brief_from_response_item(self):
        sub = self.batches["rollout-2026-11-03T10-02-30-thread-nf-b.jsonl"]
        self.assertEqual(origins(sub), Counter({"agent": 1}))
        self.assertEqual(sub[0].kind, "subagent")
        self.assertEqual(sub[0].provider_depth, 1)
        self.assertEqual(len(sub[0].turns), 1)

    def test_tokens_unchanged(self):
        b = self.main()[0]
        self.assertEqual(len(b.turns), 3)                                     # the repeated emission is not a turn
        got = [(t.tokens.cache_read, t.tokens.input, t.tokens.output, t.tokens.thinking) for t in b.turns]
        self.assertEqual(got, [(800, 200, 60, 40), (1700, 300, 140, 60), (800, 200, 80, 20)])

    def test_skill_load_follows_your_prompt(self):
        b = self.main()[0]
        self.assertEqual([(s.name, s.trigger) for s in b.skills], [(SKILL, "user")])

    def test_stable_keys(self):
        b = self.main()[0]
        self.assertTrue(all(re.fullmatch(r"u\|[0-9a-f]{24}", p.key) for p in b.prompts))
        self.assertTrue(all(re.fullmatch(r"t\|[0-9a-f]{24}", t.key) for t in b.turns))
        self.assertEqual([s.key for s in b.skills], ["c|call-1"])
        self.assertEqual(len({p.key for p in b.prompts}), len(b.prompts))

    def test_parse_unit_is_pure(self):
        unit = self.adapter.plan()[0]
        first = self.adapter.parse_unit(unit).batches[0]
        again = self.adapter.parse_unit(unit).batches[0]
        self.assertEqual([p.key for p in first.prompts], [p.key for p in again.prompts])
        self.assertEqual([t.key for t in first.turns], [t.key for t in again.turns])
        self.assertFalse(hasattr(self.adapter, "_seen_events"))

    def test_old_format_still_works(self):
        old = self.batches["rollout-2026-08-10T09-00-00-thread-old-c.jsonl"]
        self.assertEqual(origins(old), Counter({"human": 2}))                 # user_message + its response item: once
        self.assertEqual(len(old[0].turns), 1)

    def test_plan_order_and_collect(self):
        names = [Path(u.items[0][0]).name for u in self.adapter.plan()]
        self.assertEqual(names, sorted(names))
        acc = Accumulator(self.adapter.ctx.window)
        report = CodexAdapter(ctx_for(self.env["home"])).collect(acc)
        self.assertEqual((report.status, report.sessions, report.files), ("ok", 3, 3))
        self.assertEqual(report.tiers, {"native": 3})

    def test_no_rollouts(self):
        with tempfile.TemporaryDirectory() as d:
            report = CodexAdapter(ctx_for(Path(d))).collect(Accumulator(Window(2026, "UTC", "2026-12-11")))
        self.assertEqual(report.status, "not_found")
        self.assertIn("no Codex rollouts found", report.notes)


def snapshot(acc: Accumulator, report) -> dict:
    acc.finalize()
    return {
        "turns": acc.turns,
        "token_turns": acc.token_turns,
        "tokens": dict(acc.tokens),
        "prompts": dict(acc.prompts),
        "sessions": [(s.key, s.kind, s.turns, s.prompts, s.human_prompts, s.tokens, s.depth) for s in acc.sessions],
        "skills": {k: dict(v) for k, v in acc.skills.items()},
        "by_source": {"|".join(k): dict(v) for k, v in acc.by_source.items()},
        "report": (report.status, report.sessions, report.files, report.unreadable, report.first_ts, report.last_ts),
    }


class ParallelEqualsSequential(unittest.TestCase):
    def test_workers_do_not_change_numbers(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            env = build(root)
            sess = env["home"] / ".codex" / "sessions" / "2026"
            # a fork of the main session as Codex 0.14x writes it: its own meta
            # (forked_from_id), then the parent's whole rollout re-stamped
            parent = [json.loads(ln) for ln in env["a"].read_text().splitlines()]
            spawn = {"subagent": {"thread_spawn": {"parent_thread_id": "thread-nf-a", "depth": 1}}}
            fork = [dict(meta(ts("11-03", "10:06:00.000"), "thread-nf-fork", env["cwd"], spawn))]
            fork[0]["payload"]["forked_from_id"] = "thread-nf-a"
            fork += [dict(row, timestamp=ts("11-03", "10:06:00.001")) for row in parent]
            (sess / "11" / "03" / "rollout-2026-11-03T10-06-00-thread-nf-fork.jsonl").write_text(
                "\n".join(json.dumps(r) for r in fork) + "\n")
            # a backup root: a full copy of the main session (older file) and one session only it holds
            backup = root / "codex-backup"
            copy = backup / "sessions" / "2026" / "11" / "03" / env["a"].name
            copy.parent.mkdir(parents=True)
            copy.write_text(env["a"].read_text())
            os.utime(copy, (1, 1))
            jl(backup / "archived_sessions" / "rollout-2026-07-01T08-00-00-thread-only-backup.jsonl", [
                meta(ts("07-01", "08:00:00.000"), "thread-only-backup", env["cwd"]),
                turn_ctx(ts("07-01", "08:00:00.010")),
                user_item(ts("07-01", "08:00:01.000"), "Draft the release notes for the parser"),
                user_done(ts("07-01", "08:00:01.020"), "Draft the release notes for the parser"),
                tokens(ts("07-01", "08:00:05.000"), usage(200, 0, 20, 5), usage(200, 0, 20, 5)),
            ])
            extra = {"codex": [str(backup)]}
            plan = CodexAdapter(ctx_for(env["home"], extra)).plan()
            self.assertEqual(len(plan), 5)                                     # main (2 copies), sub, old, fork, backup-only
            self.assertEqual([len(u.items) for u in plan if u.items[0][0].endswith(env["a"].name)], [2])
            snaps = {}
            for workers in (1, 3):
                acc = Accumulator(Window(2026, "UTC", "2026-12-11"))
                report = parallel.run_adapter(CodexAdapter(ctx_for(env["home"], extra)), acc, workers=workers)
                snaps[workers] = snapshot(acc, report)
        self.assertEqual(snaps[1], snaps[3])
        s = snaps[1]
        self.assertEqual(s["turns"], 3 + 1 + 1 + 1)       # main, sub, old, backup-only; fork and copy add nothing
        self.assertEqual(len(s["sessions"]), 4)
        self.assertEqual(s["report"][:4], ("ok", 4, 6, 0))
        self.assertEqual(sum(s["prompts"].values()), 5 + 1 + 2 + 1)
        self.assertEqual(s["skills"][SKILL]["loads"], 1)                    # the copy and the fork add no load


def fork_of(parent_rows, fork_id, parent_id, at, own_rows, cwd):
    """A fork as Codex 0.14x writes it: own meta naming the parent, a copy of
    the parent's rollout re-stamped at the fork's time, then its own work."""
    spawn = {"subagent": {"thread_spawn": {"parent_thread_id": parent_id, "depth": 1}}}
    head = meta(at, fork_id, cwd, spawn)
    head["payload"]["forked_from_id"] = parent_id
    return [head] + [dict(row, timestamp=at) for row in parent_rows] + own_rows


def brief(t, text):
    return {"timestamp": t, "type": "response_item", "payload": {"type": "agent_message", "content": text}}


class ForkReplay(unittest.TestCase):
    """Forks replay their parent's history with new times; each call counts once."""

    def collect(self, home):
        acc = Accumulator(Window(2026, "UTC", "2026-12-11"))
        report = parallel.run_adapter(CodexAdapter(ctx_for(home)), acc, workers=2)
        return snapshot(acc, report), acc

    def parent_rows(self, cwd, skill_path):
        d = "08-31"
        return [
            meta(ts(d, "09:00:00.000"), "thread-p", cwd),
            turn_ctx(ts(d, "09:00:00.010")),
            user_item(ts(d, "09:00:01.000"), "Review the release branch"),
            tokens(ts(d, "09:00:05.000"), usage(1000, 0, 100, 10), usage(1000, 0, 100, 10)),
            shell_call(ts(d, "09:00:06.000"), "call-p1", "cat " + skill_path),
            shell_call(ts(d, "09:00:07.000"), "call-p2", "codex exec 'run the tests'"),
            tokens(ts(d, "09:00:09.000"), usage(3000, 900, 250, 30), usage(2000, 900, 150, 20)),
            user_item(ts(d, "09:10:00.000"), "Now split the work"),
            tokens(ts(d, "09:10:05.000"), usage(6000, 3500, 400, 50), usage(3000, 2600, 150, 20)),
        ]

    def own_rows(self, t0, base, extra):
        """A fork's own first turn: its brief, then calls continuing the parent's total."""
        inp, cached, out, rsn = base
        return [brief(ts("08-31", t0 + ":00.500"), f"Take part {extra} of the work"),
                tokens(ts("08-31", t0 + ":05.000"), usage(inp + 7000 + extra, cached + 6000, out + 90 + extra, rsn + 9),
                       usage(7000 + extra, 6000, 90 + extra, 9))]

    def test_copies_count_once_and_own_work_counts(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d); home = root / "home"; cwd = str(home / "w"); os.makedirs(cwd)
            skill_path = str(home / ".codex" / "skills" / SKILL / "SKILL.md")
            day = home / ".codex" / "sessions" / "2026" / "08" / "31"
            parent = self.parent_rows(cwd, skill_path)
            jl(day / "rollout-2026-08-31T09-00-00-thread-p.jsonl", parent)
            base = (6000, 3500, 400, 50)
            for i, t0 in enumerate(("09:20", "09:21"), start=1):
                jl(day / f"rollout-2026-08-31T{t0.replace(':', '-')}-00-thread-f{i}.jsonl",
                   fork_of(parent, f"thread-f{i}", "thread-p", ts("08-31", t0 + ":00.001"), self.own_rows(t0, base, i), cwd))
            snap, acc = self.collect(home)
        self.assertEqual(snap["turns"], 3 + 1 + 1)                     # parent's 3, each fork's own 1
        parent_tokens = 1100 + 2150 + 3150
        self.assertEqual(sum(snap["tokens"].values()), parent_tokens + (7000 + 1 + 90 + 1) + (7000 + 2 + 90 + 2))
        self.assertEqual(snap["prompts"], {"human": 2, "agent": 2})   # parent's prompts once, each brief once
        self.assertEqual(snap["skills"][SKILL]["loads"], 1)
        self.assertEqual(len(acc.spawns), 1)
        by_key = {k: v for k, *_, v in [(s[0], s[2]) for s in snap["sessions"]]}
        self.assertEqual(sorted(by_key.values()), [1, 1, 3])           # turns per session

    def test_parent_gone_copies_count_once(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d); home = root / "home"; cwd = str(home / "w"); os.makedirs(cwd)
            day = home / ".codex" / "sessions" / "2026" / "08" / "31"
            parent = self.parent_rows(cwd, str(home / "x" / "SKILL.md"))
            base = (6000, 3500, 400, 50)
            for i, t0 in enumerate(("09:20", "09:21"), start=1):
                jl(day / f"rollout-2026-08-31T{t0.replace(':', '-')}-00-thread-f{i}.jsonl",
                   fork_of(parent, f"thread-f{i}", "thread-p", ts("08-31", t0 + ":00.001"), self.own_rows(t0, base, i), cwd))
            snap, _ = self.collect(home)
        self.assertEqual(snap["turns"], 3 + 2)                         # the copied history once, plus each fork's own
        # the copied prompts count once, inside the first fork: a subagent session, so they read as agent prompts
        self.assertEqual(snap["prompts"], {"agent": 2 + 2})

    def test_subagents_that_only_repeat_the_parent_meta_stay_apart(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d); home = root / "home"; cwd = str(home / "w"); os.makedirs(cwd)
            day = home / ".codex" / "sessions" / "2026" / "11" / "03"
            spawn = {"subagent": {"thread_spawn": {"parent_thread_id": "thread-q", "depth": 1}}}
            for i in (1, 2):   # two workers, same brief, same first call (fresh context, no copy)
                jl(day / f"rollout-2026-11-03T10-00-0{i}-thread-w{i}.jsonl", [
                    meta(ts("11-03", f"10:00:0{i}.000"), f"thread-w{i}", cwd, spawn),
                    meta(ts("11-03", "09:00:00.000"), "thread-q", cwd),
                    brief(ts("11-03", f"10:00:0{i}.100"), "Check the parser tests"),
                    tokens(ts("11-03", f"10:00:0{i}.900"), usage(500, 0, 20, 0), usage(500, 0, 20, 0))])
            snap, _ = self.collect(home)
        self.assertEqual(snap["turns"], 2)
        self.assertEqual(snap["prompts"], {"agent": 2})


class ParseCache(unittest.TestCase):
    """--cache: a re-run reads cached units; new code or a changed file parses again."""

    def run_once(self, home, cache, calls):
        adapter = CodexAdapter(ctx_for(home))
        real = adapter.parse_unit
        def counted(unit):
            calls.append(Path(unit.items[0][0]).name)
            return real(unit)
        adapter.parse_unit = counted
        acc = Accumulator(Window(2026, "UTC", "2026-12-11"))
        return snapshot(acc, parallel.run_adapter(adapter, acc, workers=1, cache_dir=cache))

    def test_cache_hits_and_misses(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            env = build(root)
            cache = str(root / "cache")
            first, calls = self.run_once(env["home"], cache, []), []
            again = self.run_once(env["home"], cache, calls)
            self.assertEqual(again, first)
            self.assertEqual(calls, [])                                     # every unit from the cache
            os.utime(env["a"], (5, 5))                                      # one file changed
            calls = []
            self.assertEqual(self.run_once(env["home"], cache, calls), first)
            self.assertEqual(calls, [env["a"].name])
            calls = []
            with mock.patch.object(parallel, "_CODE_HASH", "other code"):   # the skill was updated
                self.assertEqual(self.run_once(env["home"], cache, calls), first)
            self.assertEqual(len(calls), 3)

    def test_code_version_covers_the_package_sources(self):
        v = parallel.code_version()
        self.assertRegex(v, r"^[0-9a-f]{32}$")
        with mock.patch.object(parallel, "_CODE_HASH", None):
            self.assertEqual(parallel.code_version(), v)                    # stable across calls


if __name__ == "__main__":
    unittest.main()


class SubagentBrief(unittest.TestCase):
    def test_agent_message_is_the_subagents_prompt(self):
        import json as _json
        import tempfile as _tf
        from pathlib import Path as _P
        from agent_recap import parallel as _par
        from agent_recap.adapters.base import AdapterContext as _Ctx
        from agent_recap.adapters.codex import CodexAdapter as _Codex
        from agent_recap.core import Accumulator as _Acc, Window as _Win
        from agent_recap.projects import ProjectLabeler as _Lab
        from agent_recap.textsignals import OriginRules as _Rules
        with _tf.TemporaryDirectory() as d:
            day = _P(d) / ".codex" / "sessions" / "2026" / "11" / "02"
            day.mkdir(parents=True)
            rows = [
                {"timestamp": "2026-11-02T10:00:00Z", "type": "session_meta", "payload": {
                    "id": "sub-1", "cwd": d, "source": {"subagent": {"thread_spawn": {"parent_thread_id": "p-1", "depth": 1}}}}},
                {"timestamp": "2026-11-02T10:00:01Z", "type": "response_item", "payload": {
                    "type": "agent_message", "author": "parent", "recipient": "sub", "content": "Check the tests and report."}},
                {"timestamp": "2026-11-02T10:00:05Z", "type": "event_msg", "payload": {"type": "token_count", "info": {
                    "total_token_usage": {"input_tokens": 10, "cached_input_tokens": 0, "output_tokens": 1, "reasoning_output_tokens": 0, "total_tokens": 11},
                    "last_token_usage": {"input_tokens": 10, "cached_input_tokens": 0, "output_tokens": 1, "reasoning_output_tokens": 0, "total_tokens": 11}}}},
            ]
            (day / "rollout-2026-11-02T10-00-00-sub-1.jsonl").write_text("\n".join(_json.dumps(r) for r in rows) + "\n")
            ctx = _Ctx(window=_Win(2026, "UTC", "2026-12-11"), labeler=_Lab(d), origin=_Rules(), home=d)
            acc = _Acc(ctx.window)
            _par.run_adapter(_Codex(ctx), acc)
            acc.finalize()
        self.assertEqual(acc.prompts["agent"], 1)
        self.assertEqual(acc.harness["codex"]["sessions_no_prompt"], 0)
