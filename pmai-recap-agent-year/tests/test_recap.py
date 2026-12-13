"""Tests on made-up fixtures: a fake home with one small log per harness."""

from __future__ import annotations

import contextlib
import io
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))

import recap  # noqa: E402
from agent_recap import archetypes, render, world  # noqa: E402
from agent_recap.core import Accumulator, Prompt, SessionBatch, Tokens, Turn, Window, max_concurrency, parse_ts  # noqa: E402
from agent_recap.plugins import base as plugin_base  # noqa: E402
from agent_recap.plugins.github import GitHubPlugin  # noqa: E402
from agent_recap.projects import ProjectLabeler  # noqa: E402
from agent_recap.textsignals import OriginRules, is_wrapper, measure, word_count  # noqa: E402

SECRET_TEXT = "the quick zebra fixture phrase"
SKILL_NAME = "fixture-helper"


def jl(path: Path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")


def varint(n: int) -> bytes:
    out = b""
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out += bytes([b | 0x80])
        else:
            return out + bytes([b])


def pb_field(num: int, payload) -> bytes:
    if isinstance(payload, int):
        return varint(num << 3) + varint(payload)
    if isinstance(payload, str):
        payload = payload.encode()
    return varint(num << 3 | 2) + varint(len(payload)) + payload


def build_home(root: Path) -> dict:
    """Write one small, made-up log per harness under a fake home."""
    home = root / "home"
    work = home / "work" / "demo-repo"
    (work / ".git").mkdir(parents=True)
    (work / ".git" / "config").write_text('[remote "origin"]\n\turl = git@example.com:someone/demo-repo.git\n')
    (work / "apps" / "web").mkdir(parents=True)
    skill_dir = home.joinpath(".claude", "skills", SKILL_NAME)
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text("---\nname: x\n---\n")
    cwd = str(work)
    proj = home / ".claude" / "projects" / "-work-demo"

    # Claude Code main session: a person prompt, two assistant entries that
    # share one message id (one turn), a Skill call, a spawn call.
    jl(proj / "sess-main.jsonl", [
        {"type": "user", "sessionId": "sess-main", "uuid": "u1", "cwd": cwd, "timestamp": "2026-03-02T14:00:00Z",
         "message": {"role": "user", "content": f"Please use {SKILL_NAME}. {SECRET_TEXT} thank you"}},
        {"type": "assistant", "sessionId": "sess-main", "cwd": cwd, "timestamp": "2026-03-02T14:00:05Z",
         "message": {"id": "m1", "model": "claude-test-1", "usage": {"input_tokens": 10, "cache_read_input_tokens": 1000,
                     "cache_creation_input_tokens": 100, "output_tokens": 50, "output_tokens_details": {"thinking_tokens": 20}},
                     "content": [{"type": "thinking", "thinking": ""}]}},
        {"type": "assistant", "sessionId": "sess-main", "cwd": cwd, "timestamp": "2026-03-02T14:00:06Z",
         "message": {"id": "m1", "model": "claude-test-1", "usage": {"input_tokens": 10, "cache_read_input_tokens": 1000,
                     "cache_creation_input_tokens": 100, "output_tokens": 50, "output_tokens_details": {"thinking_tokens": 20}},
                     "content": [{"type": "tool_use", "name": "Skill", "input": {"skill": SKILL_NAME}}]}},
        {"type": "user", "sessionId": "sess-main", "uuid": "u2", "cwd": cwd, "timestamp": "2026-03-02T14:00:07Z",
         "message": {"role": "user", "content": [{"type": "tool_result", "content": "ok"}]}},
        {"type": "assistant", "sessionId": "sess-main", "cwd": cwd, "timestamp": "2026-03-02T14:00:09Z",
         "message": {"id": "m2", "model": "claude-test-1[1m]", "usage": {"input_tokens": 5, "cache_read_input_tokens": 2000,
                     "cache_creation_input_tokens": 0, "output_tokens": 30},
                     "content": [{"type": "tool_use", "name": "Bash",
                                  "input": {"command": f"happyherd session create --local --path {cwd} --provider codex --json"}}]}},
        {"type": "user", "sessionId": "sess-main", "uuid": "u3", "cwd": cwd, "timestamp": "2026-03-02T14:01:00Z",
         "message": {"role": "user", "content": "<task-notification>done</task-notification>"}},
        {"type": "user", "sessionId": "sess-main", "uuid": "u4", "cwd": cwd, "timestamp": "2025-12-31T12:00:00Z",
         "message": {"role": "user", "content": "outside the window"}},
    ])
    # Claude Code subagent of that session
    jl(proj / "sess-main" / "subagents" / "agent-a1.jsonl", [
        {"type": "user", "sessionId": "sess-main", "isSidechain": True, "uuid": "s1", "cwd": cwd,
         "timestamp": "2026-03-02T14:00:10Z", "message": {"role": "user", "content": "Find the config file."}},
        {"type": "assistant", "sessionId": "sess-main", "isSidechain": True, "cwd": cwd, "timestamp": "2026-03-02T14:00:20Z",
         "message": {"id": "m3", "model": "claude-test-2", "usage": {"input_tokens": 1, "cache_read_input_tokens": 10,
                     "cache_creation_input_tokens": 0, "output_tokens": 2}, "content": []}},
    ])
    # Four scheduled runs with the same opening (dates differ only in digits)
    for i in range(4):
        jl(proj / f"sched-{i}.jsonl", [
            {"type": "user", "sessionId": f"sched-{i}", "uuid": f"sc{i}", "cwd": str(home), "timestamp": f"2026-04-0{i + 1}T09:00:00Z",
             "message": {"role": "user", "content": f"Daily check for 2026-04-0{i + 1}: run the review and file the summary note."}},
            {"type": "assistant", "sessionId": f"sched-{i}", "cwd": str(home), "timestamp": f"2026-04-0{i + 1}T09:00:30Z",
             "message": {"id": f"scm{i}", "model": "claude-test-1", "usage": {"input_tokens": 1, "cache_read_input_tokens": 1,
                         "cache_creation_input_tokens": 1, "output_tokens": 1}, "content": []}},
        ])

    # Codex: the worker the Claude session spawned (opens with a relay header),
    # cumulative token counts, a SKILL.md read, and a spawned subagent thread.
    cx = home / ".codex" / "sessions" / "2026" / "03" / "02"
    skill_path = os.path.join(str(home), ".codex", "skills", SKILL_NAME, "SKILL.md")
    jl(cx / "rollout-2026-03-02T14-02-00-thread-a.jsonl", [
        {"timestamp": "2026-03-02T14:02:00Z", "type": "session_meta",
         "payload": {"id": "thread-a", "cwd": cwd, "source": "cli", "git": {"repository_url": "https://example.com/someone/demo-repo.git"}}},
        {"timestamp": "2026-03-02T14:02:00Z", "type": "turn_context", "payload": {"model": "gpt-test-1"}},
        {"timestamp": "2026-03-02T14:02:01Z", "type": "event_msg",
         "payload": {"type": "user_message", "message": "**From Ada (PM):** please fix the build"}},
        {"timestamp": "2026-03-02T14:02:05Z", "type": "event_msg", "payload": {"type": "token_count", "info": {
            "total_token_usage": {"input_tokens": 1000, "cached_input_tokens": 800, "output_tokens": 100, "reasoning_output_tokens": 40, "total_tokens": 1100},
            "last_token_usage": {"input_tokens": 1000, "cached_input_tokens": 800, "output_tokens": 100, "reasoning_output_tokens": 40, "total_tokens": 1100}}}},
        {"timestamp": "2026-03-02T14:02:06Z", "type": "event_msg", "payload": {"type": "token_count", "info": {
            "total_token_usage": {"input_tokens": 1000, "cached_input_tokens": 800, "output_tokens": 100, "reasoning_output_tokens": 40, "total_tokens": 1100},
            "last_token_usage": {"input_tokens": 1000, "cached_input_tokens": 800, "output_tokens": 100, "reasoning_output_tokens": 40, "total_tokens": 1100}}}},
        {"timestamp": "2026-03-02T14:02:07Z", "type": "response_item",
         "payload": {"type": "function_call", "name": "exec_command", "call_id": "c1",
                     "arguments": json.dumps({"cmd": "sed -n 1,80p " + skill_path})}},
        {"timestamp": "2026-03-02T14:02:09Z", "type": "event_msg", "payload": {"type": "token_count", "info": {
            "total_token_usage": {"input_tokens": 3000, "cached_input_tokens": 2500, "output_tokens": 300, "reasoning_output_tokens": 100, "total_tokens": 3300},
            "last_token_usage": {"input_tokens": 2000, "cached_input_tokens": 1700, "output_tokens": 200, "reasoning_output_tokens": 60, "total_tokens": 2200}}}},
    ])
    jl(cx / "rollout-2026-03-02T14-03-00-thread-b.jsonl", [
        {"timestamp": "2026-03-02T14:03:00Z", "type": "session_meta",
         "payload": {"id": "thread-b", "cwd": cwd, "source": {"subagent": {"thread_spawn": {"parent_thread_id": "thread-a", "depth": 1}}}}},
        {"timestamp": "2026-03-02T14:03:00Z", "type": "turn_context", "payload": {"model": "gpt-test-1"}},
        {"timestamp": "2026-03-02T14:03:01Z", "type": "event_msg", "payload": {"type": "user_message", "message": "Check the tests."}},
        {"timestamp": "2026-03-02T14:03:05Z", "type": "event_msg", "payload": {"type": "token_count", "info": {
            "total_token_usage": {"input_tokens": 100, "cached_input_tokens": 0, "output_tokens": 10, "reasoning_output_tokens": 0, "total_tokens": 110},
            "last_token_usage": {"input_tokens": 100, "cached_input_tokens": 0, "output_tokens": 10, "reasoning_output_tokens": 0, "total_tokens": 110}}}},
    ])

    # A Codex session opened and never used (no prompt, no model turn)
    jl(home / ".codex" / "sessions" / "2026" / "01" / "20" / "rollout-2026-01-20T09-00-00-thread-empty.jsonl", [
        {"timestamp": "2026-01-20T09:00:00Z", "type": "session_meta", "payload": {"id": "thread-empty", "cwd": cwd, "source": "cli"}}])

    # Gemini CLI (older single-JSON format) with an @file paste.
    gem = home / ".gemini" / "tmp" / "demo" / "chats"
    gem.mkdir(parents=True)
    (home / ".gemini" / "tmp" / "demo" / ".project_root").write_text(str(work / "apps" / "web"))
    (gem / "session-2026-05-01.json").write_text(json.dumps({"sessionId": "g1", "startTime": "2026-05-01T10:00:00Z", "messages": [
        {"id": "1", "timestamp": "2026-05-01T10:00:00Z", "type": "user",
         "content": "Summarise this\n--- Content from referenced files ---\n" + "x " * 5000},
        {"id": "2", "timestamp": "2026-05-01T10:00:04Z", "type": "gemini", "model": "gemini-test",
         "tokens": {"input": 500, "output": 20, "cached": 300, "thoughts": 7, "tool": 0, "total": 527}},
    ]}))

    # OpenCode database
    oc = home / ".local" / "share" / "opencode"
    oc.mkdir(parents=True)
    con = sqlite3.connect(oc / "opencode.db")
    con.executescript("""
      create table session (id text, project_id text, parent_id text, directory text, time_created integer);
      create table message (id text, session_id text, time_created integer, time_updated integer, data text);
      create table part (id text, message_id text, session_id text, time_created integer, time_updated integer, data text);
    """)
    con.execute("insert into session values ('o1','p','', ?, 1780000000000)", (cwd,))
    con.execute("insert into message values ('om1','o1',1780000000000,0,?)", (json.dumps({"role": "user", "time": {"created": 1780000000000}}),))
    con.execute("insert into part values ('op1','om1','o1',0,0,?)", (json.dumps({"type": "text", "text": "hello there"}),))
    con.execute("insert into message values ('om2','o1',1780000005000,0,?)", (json.dumps({
        "role": "assistant", "modelID": "oc-test", "time": {"created": 1780000005000},
        "tokens": {"input": 3, "output": 4, "reasoning": 1, "cache": {"read": 9, "write": 2}}}),))
    con.commit()
    con.close()

    # DSH (uncompressed variant of its event log)
    jl(home / ".dsh" / "sessions" / "folder" / "d1" / "session.jsonl", [
        {"type": "session", "id": "d1", "createdAt": 1788300000000, "cwd": cwd, "delegationDepth": 0},
        {"type": "request/context", "seq": 1, "time": 1788300000500, "data": {"model": "dsh-test"}},
        {"type": "user/message", "seq": 2, "time": 1788300001000, "data": {"content": "sorry, try again", "role": "user"}},
        {"type": "assistant/message", "seq": 3, "time": 1788300004000, "data": {"usage": {
            "inputTokens": 5, "outputTokens": 9, "cacheReadTokens": 40, "reasoningTokens": 3}}},
    ])

    # Grok Build prompt history (counts only)
    jl(home / ".grok" / "sessions" / "%2Fwork%2Fdemo" / "prompt_history.jsonl", [
        {"timestamp": "2026-10-28T11:20:06Z", "session_id": "k1", "prompt": SECRET_TEXT, "is_bash": False},
        {"timestamp": "2026-10-28T11:25:06Z", "session_id": "k1", "prompt": SECRET_TEXT, "is_bash": False},
    ])

    # Antigravity conversation (protobuf rows)
    agy = home / ".gemini" / "antigravity-cli" / "conversations"
    agy.mkdir(parents=True)
    con = sqlite3.connect(agy / "conv-1.db")
    con.executescript("""
      create table steps (idx integer, step_type integer, metadata blob);
      create table gen_metadata (idx integer, data blob);
      create table trajectory_metadata_blob (id text, data blob);
    """)
    ts0 = 1796900000   # made up: 2026-12-10 11:33:20 UTC
    con.execute("insert into steps values (0, 14, ?)", (pb_field(1, pb_field(1, ts0)),))
    con.execute("insert into steps values (1, 15, ?)", (pb_field(1, pb_field(1, ts0 + 3)),))
    con.execute("insert into gen_metadata values (0, ?)", (pb_field(1, pb_field(19, "agy-test-model")),))
    con.execute("insert into trajectory_metadata_blob values ('main', ?)", (pb_field(5, pb_field(2, cwd)),))
    con.commit()
    con.close()

    # Session archive: one Claude session no native store holds (filled), and
    # a copy of sess-main (skipped because the native store has it).
    arch = root / "archive"
    (arch / "claude_code").mkdir(parents=True)
    (arch / "claude_code" / "2026-02-10_old.md").write_text(
        '---\nsource: claude_code\nsession_id: "old-1"\ndate: "2026-02-10"\nmessage_count: 3\n'
        f'project_directory: "{cwd}"\nmodels_used: ["claude-test-0"]\nturn_models: ["", "claude-test-0", "claude-test-0"]\n---\n\n'
        "## User [23:50]\n\nLate idea, thanks\n\n## Assistant [23:55]\n\nSure.\n\n## Assistant [00:10]\n\nDone.\n")
    (arch / "claude_code" / "2026-02-10_old_resumed.md").write_text(
        '---\nsource: claude_code\nsession_id: "old-1-resumed"\ndate: "2026-02-10"\nmessage_count: 4\n---\n\n'
        "## User [23:50]\n\nLate idea, thanks\n\n## Assistant [23:55]\n\nSure.\n\n## Assistant [00:10]\n\nDone.\n\n"
        "## User [00:20]\n\nOne more thing\n")
    (arch / "claude_code" / "2026-03-02_dup.md").write_text(
        '---\nsource: claude_code\nsession_id: "sess-main"\ndate: "2026-03-02"\nmessage_count: 2\n---\n\n## User [14:00]\n\nx\n\n## Assistant [14:00]\n\ny\n')
    return {"home": home, "archive": arch, "cwd": cwd}


def run_collect(env: dict, out: Path, extra=()):
    args = ["collect", "--home", str(env["home"]), "--year", "2026", "--tz", "UTC", "--until", "2026-12-11",
            "--archive", str(env["archive"]), "--archive-tz", "UTC", "--plugins", "", "--quiet",
            "--machine-label", "test box", "--out", str(out)] + list(extra)
    with contextlib.redirect_stdout(io.StringIO()):
        recap.main(args)
    return json.loads((out / "recap-metrics.json").read_text())


class EndToEnd(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(cls.tmp.name)
        cls.env = build_home(root)
        cls.out = root / "out"
        cls.data = run_collect(cls.env, cls.out)
        cls.P = cls.data["panels"]

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_every_harness_found(self):
        status = {h["name"]: h["status"] for h in self.data["coverage"]["harnesses"]}
        self.assertEqual(status["claude-code"], "ok")
        self.assertEqual(status["codex"], "ok")
        self.assertEqual(status["gemini-cli"], "ok")
        self.assertEqual(status["opencode"], "ok")
        self.assertEqual(status["dsh"], "ok")
        self.assertEqual(status["grok"], "counts_only")
        self.assertEqual(status["agy"], "counts_only")
        self.assertEqual(status["session-archive"], "ok")

    def test_token_classes(self):
        mix = {c["key"]: c["value"] for c in self.P["token_mix"]["classes"]}
        # Claude: m1 once (dedup) + m2 + subagent m3 + 4 scheduled runs
        claude = {"cache_read": 1000 + 2000 + 10 + 4, "cache_write": 100 + 4, "input": 10 + 5 + 1 + 4,
                  "output": 30 + 30 + 2 + 4, "thinking": 20}
        # Codex thread-a: first call 1000/800/100/40, delta call 2000/1700/200/60; thread-b 100/0/10/0
        codex = {"cache_read": 800 + 1700, "cache_write": 0, "input": 200 + 300 + 100, "output": 60 + 140 + 10, "thinking": 100}
        gem = {"cache_read": 300, "cache_write": 0, "input": 200, "output": 20, "thinking": 7}
        oc = {"cache_read": 9, "cache_write": 2, "input": 3, "output": 4, "thinking": 1}
        dsh = {"cache_read": 40, "cache_write": 0, "input": 5, "output": 6, "thinking": 3}
        for key in mix:
            self.assertEqual(mix[key], claude[key] + codex[key] + gem[key] + oc[key] + dsh[key], key)
        total = self.P["headline"]["tokens_total"]["value"]
        self.assertEqual(total, sum(mix.values()))

    def test_one_activity_definition(self):
        firsts = [h["first"] for h in self.data["coverage"]["harnesses"] if h["first"] and h["name"] != "session-archive"]
        self.assertEqual(min(firsts), self.P["headline"]["first_active_date"]["value"])
        codex = next(h for h in self.data["coverage"]["harnesses"] if h["name"] == "codex")
        self.assertEqual(codex["first"], "2026-03-02")      # the unused Jan 20 session is not activity
        self.assertEqual(codex["sessions"], 2)

    def test_bounds_are_marked(self):
        P = self.P
        self.assertEqual(P["headline"]["tokens_total"].get("bound"), "lower")   # archive and agy turns have no tokens
        self.assertEqual(P["totals"]["prompts_yours"].get("bound"), "upper")
        self.assertEqual(P["totals"]["model_turns"].get("bound"), "lower")      # archive replies only
        self.assertEqual(P["headline"]["daily_pace"].get("bound"), "upper")
        self.assertTrue(all(c.get("bound") == "lower" for c in P["token_mix"]["classes"]))

    def test_window_drops_old_events(self):
        self.assertGreaterEqual(self.data["coverage"]["dropped_outside_window"], 1)
        self.assertEqual(self.P["headline"]["first_active_date"]["value"], "2026-02-10")

    def test_origins(self):
        T = self.P["totals"]
        self.assertEqual(T["prompts_scheduled"]["value"], 4)
        # relay header (codex worker) + subagent briefs (claude, codex)
        self.assertEqual(T["prompts_agents"]["value"], 3)
        # sess-main, gemini, opencode, dsh, archive old-1 (its resumed copy adds
        # only "One more thing"; the copied line is skipped), grok x2, agy x1
        self.assertEqual(T["prompts_yours"]["value"], 9)

    def test_nesting_links(self):
        N = self.P["nesting"]
        levels = {lv["depth"]: lv["sessions"] for lv in N["levels"]}
        self.assertEqual(N["links"]["spawn_call"], 1)       # codex worker <- claude spawn call
        self.assertEqual(N["links"]["provider"], 2)          # claude subagent, codex thread-b
        self.assertEqual(N["max_depth"]["value"], 2)         # claude -> codex worker -> codex subagent
        self.assertEqual(levels[2], 1)
        self.assertEqual(levels[1], 1 + 1 + 4)               # worker, claude subagent, 4 scheduled runs

    def test_skills(self):
        C = self.P["craft"]
        self.assertEqual(C["skill_loads"]["value"], 2)
        self.assertEqual(C["loads_by_you"]["value"], 1)      # named in the Claude prompt
        self.assertEqual(C["loads_by_agent"]["value"], 1)    # codex read it unasked
        self.assertEqual(C["skills_installed"]["value"], 1)

    def test_projects_use_repo_names(self):
        names = {r["name"] for r in self.P["projects"]["rows"]}
        self.assertIn("demo-repo", names)
        self.assertIn("demo-repo/web", names)                # monorepo app folder
        self.assertIn("home folder", names)

    def test_archive_fills_only_missing_sessions(self):
        # old-1 plus its resumed copy (which adds one new message); the copy of
        # a native session (sess-main) is skipped
        arch = next(h for h in self.data["coverage"]["harnesses"] if h["name"] == "session-archive")
        self.assertEqual(arch["sessions"], 2)
        rows = {r["name"]: r for r in self.P["harnesses"]["rows"]}
        self.assertEqual(rows["claude-code"]["tiers"].get("archive"), 2)
        self.assertTrue(any("3 copied messages" in n for n in arch["notes"]))

    def test_archive_result_does_not_depend_on_listing_order(self):
        import glob as globmod
        real = globmod.glob
        with tempfile.TemporaryDirectory() as d:
            env = build_home(Path(d))
            results = []
            for flip in (False, True):
                def fake(pattern, *a, **k):
                    out = sorted(real(pattern, *a, **k))
                    return out[::-1] if flip else out
                globmod.glob = fake
                try:
                    data = run_collect(env, Path(d) / f"o{int(flip)}")
                finally:
                    globmod.glob = real
                arch = next(h for h in data["coverage"]["harnesses"] if h["name"] == "session-archive")
                results.append((arch["sessions"], data["panels"]["totals"]["prompts_yours"]["value"],
                                data["panels"]["totals"]["model_turns"]["value"]))
        self.assertEqual(results[0], results[1])

    def test_gemini_paste_not_counted_as_typing(self):
        self.assertLess(self.P["records"]["long_prompt_p99"]["longest_under_cutoff"], 200)

    def test_manners(self):
        M = self.P["manners"]
        self.assertGreaterEqual(M["thanks"]["value"], 2)
        self.assertGreaterEqual(M["apologies"]["value"], 1)

    def test_world_off_by_default(self):
        self.assertEqual(self.P["world"]["leaderboards"]["tokscale"]["status"], "off")

    def test_every_panel_present(self):
        for key in ("headline", "totals", "token_mix", "clock", "months", "models", "craft", "nesting", "projects",
                    "beyond", "harnesses", "records", "world", "manners", "fun", "focus", "archetype", "poster", "spotlight"):
            self.assertIn(key, self.P)
        self.assertIn("Machine: test box", self.data["coverage"]["line"])

    def test_numbers_file_has_no_private_strings(self):
        text = (self.out / "recap-metrics.json").read_text()
        for needle in (str(self.env["home"]), SECRET_TEXT, "sess-main", "thread-a", "please fix the build", "@example.com"):
            self.assertNotIn(needle, text)

    def test_render_is_self_contained(self):
        page = self.out / "recap.html"
        render.write(self.data, page, [{"title": "T", "text": "A note.", "cites": ["totals.model_turns"]}])
        html = page.read_text()
        self.assertLess(len(html.encode()), 5 * 1024 * 1024)
        self.assertNotRegex(html, r'(?:src|href)\s*=\s*["\']https?://')
        self.assertNotIn("@import", html)
        self.assertNotIn(str(self.env["home"]), html)
        self.assertNotIn(SECRET_TEXT, html)
        self.assertIn('"notes":[{"title":"T"', html)


class Units(unittest.TestCase):
    def test_parse_ts(self):
        self.assertEqual(parse_ts("2026-01-01T00:00:00.123456789Z"), parse_ts("2026-01-01T00:00:00.123456Z"))
        self.assertEqual(parse_ts(1780000000000), 1780000000.0)

    def test_text_signals(self):
        self.assertTrue(is_wrapper("<command-name>/x</command-name>"))
        self.assertEqual(word_count("hello world 你好"), 4)
        p = measure(0, "Thanks! That's wrong, try again. Sorry.")
        self.assertEqual((p.thanks, p.corrections >= 2, p.apologies), (1, True, 1))
        rules = OriginRules()
        self.assertEqual(rules.classify("From Ada: do this"), "agent")
        self.assertEqual(rules.classify("**From Ada (PM):** brief"), "agent")
        self.assertEqual(rules.classify("from the top, please"), "human")

    def test_labeler(self):
        with tempfile.TemporaryDirectory() as d:
            lab = ProjectLabeler(d)
            self.assertEqual(lab.label(d), "home folder")
            self.assertEqual(lab.label("/tmp/whatever"), "scratch folders")
            self.assertEqual(lab.label(os.path.join(d, "gone", "proj-x")), "proj-x")

    def test_work_rhythm_splits_at_the_night_break(self):
        from agent_recap import metrics
        w = Window(2026, "UTC", "2026-12-11")
        acc = Accumulator(w)
        t = lambda iso: parse_ts(iso + "Z")
        # night 1: work till 02:30, back at 09:15; night 2: till 23:10, back at 07:40;
        # night 3: round the clock (prompts every 30 minutes) -> no-break night
        acc.human_ts = [t("2026-06-01T14:00:00"), t("2026-06-02T02:30:00"), t("2026-06-02T09:15:00"),
                        t("2026-06-02T23:10:00"), t("2026-06-03T07:40:00"), t("2026-06-03T16:00:00")]
        acc.human_ts += [t("2026-06-03T18:00:00") + 1800 * i for i in range(40)]
        r = metrics.work_rhythm(acc)
        self.assertEqual(sorted(metrics._clock(x) for x in r["starts"]), ["07:40", "09:15"])
        self.assertEqual(sorted(metrics._clock(x) for x in r["finishes"]), ["02:30", "23:10"])
        self.assertEqual(r["no_break"], 1)

    def test_day_hours_on_clock_change(self):
        from zoneinfo import ZoneInfo
        from agent_recap import metrics
        import datetime as dt
        self.assertEqual(metrics._day_hours(dt.date(2026, 11, 1), ZoneInfo("America/New_York")), 25.0)
        self.assertEqual(metrics._day_hours(dt.date(2026, 6, 1), ZoneInfo("America/New_York")), 24.0)

    def test_concurrency(self):
        self.assertEqual(max_concurrency([(0, 10), (5, 15), (6, 7), (20, 30)])[0], 3)

    def test_archetype_rules(self):
        base = {k: None for k in ("delegated_turn_share", "prs_merged", "biggest_swarm", "late_share")}
        self.assertEqual(archetypes.choose(base)["name"], "Steady Builder")
        f = dict(base, late_share=0.45, biggest_swarm=12)
        self.assertEqual(archetypes.choose(f)["key"], "after_hours")   # 1.5 beats 1.0
        f = dict(base, delegated_turn_share=0.8, prs_merged=10)
        self.assertNotEqual(archetypes.choose(f)["key"], "fleet")      # PR rule not met
        f = dict(base, delegated_turn_share=0.48, prs_merged=60, biggest_swarm=14.4)
        self.assertEqual(archetypes.choose(f)["key"], "fleet")         # tie 1.2 vs 1.2: earlier wins

    def test_archetype_reference_lists_all(self):
        text = (HERE.parent / "references" / "archetypes.md").read_text()
        for arch in archetypes.ARCHETYPES + [archetypes.DEFAULT]:
            self.assertIn(f"| {arch.name} |", text)

    def test_accumulator_unattended_and_window(self):
        w = Window(2026, "UTC", "2026-12-11")
        acc = Accumulator(w)
        b = SessionBatch("x", "k")
        b.prompts = [Prompt(ts=parse_ts("2026-06-01T10:00:00Z"))]
        b.turns = [Turn(ts=parse_ts("2026-06-01T10:00:%02dZ" % i), model="m", tokens=Tokens(1, 0, 0, 0, 0)) for i in range(1, 6)]
        acc.add(b)
        acc.finalize()
        self.assertEqual(acc.sessions[0].max_unattended, 5)
        self.assertEqual(acc.prompts["human"], 1)


class ReviewRegressions(unittest.TestCase):
    """Cases from the independent review, each on made-up data."""

    def ctx(self, home="/nonexistent"):
        from agent_recap.adapters.base import AdapterContext
        return AdapterContext(window=Window(2026, "UTC", "2026-12-11"), labeler=ProjectLabeler(home), origin=OriginRules(), home=home)

    def test_spawn_needs_command_position(self):
        c = self.ctx()
        self.assertIsNone(c.spawn_from_command(0, "rg -n 'codex exec' src/"))
        self.assertIsNone(c.spawn_from_command(0, "echo happyherd session create --path /w"))
        self.assertIsNotNone(c.spawn_from_command(0, "cd /w && codex exec 'do it'"))
        self.assertIsNotNone(c.spawn_from_command(0, "FOO=1 timeout 60 claude -p 'x' | tee out"))
        self.assertEqual(c.spawn_from_command(0, "happyherd session create --local --path /w/a --json").path, "/w/a")

    def test_non_typing_messages(self):
        from agent_recap.textsignals import measure as m2
        rules = OriginRules()
        self.assertIsNone(rules.classify("[Image: original 1280x720]"))
        self.assertIsNone(rules.classify("Base directory for this skill: somewhere"))
        self.assertEqual(rules.classify("[Heartbeat] check in"), "automation")
        self.assertEqual(rules.classify("[Image #1] what is this?"), "human")
        p = m2(0, "x" * 25000)
        self.assertTrue(p.pasted and not p.measured)

    def test_short_repeated_openings_are_not_scheduled(self):
        from agent_recap.textsignals import signature
        self.assertIsNone(signature("continue"))
        self.assertIsNotNone(signature("Run the daily review for 2026-04-01 and file a summary."))

    def test_other_machines_homes_are_not_project_names(self):
        lab = ProjectLabeler("/nonexistent-home")
        self.assertEqual(lab.label("/Users/someone"), "home folder")
        self.assertEqual(lab.label("/home/someone/"), "home folder")

    def test_page_json_survives_html_comment_and_script_text(self):
        data = {"year": 2026, "owner_label": "", "window": {"from": "2026-01-01", "to": "2026-12-11"}, "tz": "UTC",
                "panels": {"focus": {"notes": []}}, "note": "<!-- </script> -->"}
        html = render.page(data, [{"title": "<b>", "text": "x </script>", "cites": []}])
        start = html.index('<script id="recap-data" type="application/json">') + len('<script id="recap-data" type="application/json">')
        blob = html[start:html.index("</script>", start)]
        self.assertEqual(json.loads(blob)["note"], "<!-- </script> -->")

    def test_render_writes_a_local_page_with_no_host_option(self):
        # the page is a local file; a host's markers or uploads are not the skill's job
        data = {"year": 2026, "owner_label": "", "window": {"from": "2026-01-01", "to": "2026-12-11"}, "tz": "UTC",
                "panels": {"focus": {"notes": []}}}
        page = render.page(data)
        self.assertIn('<div class="recap-page">', page)
        self.assertIn("window.PmaiVisuals", page)                     # the drawing skill, inlined
        self.assertLess(page.index("root.PmaiVisuals = {"), page.index("var V = window.PmaiVisuals;"))
        self.assertFalse(hasattr(render, "root_attrs"))
        import subprocess
        script = Path(__file__).resolve().parents[1] / "scripts" / "recap.py"
        help_text = subprocess.run([sys.executable, str(script), "render", "--help"], capture_output=True, text=True).stdout
        self.assertNotIn("--root-attr", help_text)

    def test_notes_must_have_list_cites(self):
        with tempfile.TemporaryDirectory() as d:
            bad = Path(d) / "n.json"
            bad.write_text(json.dumps([{"title": "t", "text": "x", "cites": "a"}]))
            with self.assertRaises(SystemExit):
                recap._load_notes(str(bad))

    def test_archive_copies_vs_genuine_repeats(self):
        from agent_recap.adapters.archive import ArchiveAdapter
        with tempfile.TemporaryDirectory() as d:
            arch = Path(d) / "claude_code"
            arch.mkdir()
            head = '---\nsource: claude_code\nsession_id: "%s"\ndate: "2026-05-01"\nmessage_count: 4\n---\n\n'
            # two sessions, same short answer in the same minute: both real
            (arch / "a.md").write_text(head % "s-a" + "## User [10:00]\n\nyes\n\n## Assistant [10:01]\n\nDone.\n\n## Assistant [10:01]\n\nDone.\n")
            (arch / "b.md").write_text(head % "s-b" + "## User [10:00]\n\nyes\n")
            # a resumed copy of s-a with one new message
            (arch / "c.md").write_text(head % "s-a-resumed" + "## User [10:00]\n\nyes\n\n## Assistant [10:01]\n\nDone.\n\n"
                                       "## Assistant [10:01]\n\nDone.\n\n## User [10:05]\n\nnext\n")
            from agent_recap.adapters.base import AdapterContext
            ctx = AdapterContext(window=Window(2026, "UTC", "2026-12-11"), labeler=ProjectLabeler(d), origin=OriginRules(),
                                 home=d, extra_roots={"session-archive": [d], "session-archive-tz": ["UTC"]})
            acc = Accumulator(ctx.window)
            rep = ArchiveAdapter(ctx).collect(acc)
            acc.finalize()
        self.assertEqual(acc.prompts["human"], 3)   # yes (a), yes (b), next
        self.assertEqual(acc.turns, 2)              # both "Done." replies in a
        self.assertTrue(any("3 copied messages" in n for n in rep.notes))

    def test_long_archive_header_is_read(self):
        from agent_recap.adapters.archive import _frontmatter
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "a.md"
            models = json.dumps(["claude-test-0"] * 900)
            f.write_text(f'---\nsource: claude_code\nsession_id: "x"\ndate: "2026-02-10"\nturn_models: {models}\n---\n\n## User [10:00]\n\nhi\n')
            self.assertEqual(_frontmatter(str(f))["session_id"], "x")

    def test_backup_copy_merges_and_fork_is_not_double_counted(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            env = build_home(root)
            # backup of the Claude main session holding only its first turn, plus
            # one older session that exists only in the backup
            src = env["home"] / ".claude" / "projects" / "-work-demo" / "sess-main.jsonl"
            backup = root / "backup" / "projects" / "-work-demo"
            backup.mkdir(parents=True)
            (backup / "sess-main.jsonl").write_text("\n".join(src.read_text().splitlines()[:2]) + "\n")
            jl(backup / "only-in-backup.jsonl", [
                {"type": "user", "sessionId": "only-in-backup", "uuid": "b1", "cwd": env["cwd"], "timestamp": "2026-01-15T10:00:00Z",
                 "message": {"role": "user", "content": "an old question"}},
                {"type": "assistant", "sessionId": "only-in-backup", "cwd": env["cwd"], "timestamp": "2026-01-15T10:00:05Z",
                 "message": {"id": "bm1", "model": "claude-test-1", "usage": {"input_tokens": 1, "cache_read_input_tokens": 0,
                             "cache_creation_input_tokens": 0, "output_tokens": 1}, "content": []}}])
            os.utime(backup / "sess-main.jsonl", (1, 1))
            # a Codex fork as Codex 0.14x writes it: its own meta naming the parent
            # (forked_from_id), then a copy of the parent's rollout re-stamped
            # with the fork's time
            cx = env["home"] / ".codex" / "sessions" / "2026" / "03" / "02"
            parent = [json.loads(ln) for ln in (cx / "rollout-2026-03-02T14-02-00-thread-a.jsonl").read_text().splitlines()]
            parent_id = parent[0]["payload"]["id"]
            fork = [{"timestamp": "2026-03-02T14:05:00Z", "type": "session_meta",
                     "payload": {"id": "thread-fork", "forked_from_id": parent_id, "cwd": env["cwd"],
                                 "source": {"subagent": {"thread_spawn": {"parent_thread_id": parent_id, "depth": 1}}}}}]
            fork += [dict(row, timestamp="2026-03-02T14:05:00.001Z") for row in parent]
            (cx / "rollout-2026-03-02T14-05-00-thread-fork.jsonl").write_text("\n".join(json.dumps(r) for r in fork) + "\n")
            base = run_collect(env, root / "o1")
            merged = run_collect(env, root / "o2", ["--source", "claude-code=" + str(root / "backup")])
        claude = lambda d: next(r for r in d["panels"]["harnesses"]["rows"] if r["name"] == "claude-code")
        codex = lambda d: next(r for r in d["panels"]["harnesses"]["rows"] if r["name"] == "codex")
        self.assertEqual(claude(merged)["turns"], claude(base)["turns"] + 1)   # live turns kept, backup-only session added
        self.assertEqual(codex(base)["turns"], 3)                              # fork's copied turns not counted again

    def test_agent_brief_naming_a_skill_is_not_your_pick(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            env = build_home(root)
            sub = env["home"] / ".claude" / "projects" / "-work-demo" / "sess-main" / "subagents" / "agent-a2.jsonl"
            jl(sub, [
                {"type": "user", "sessionId": "sess-main", "isSidechain": True, "uuid": "s9", "cwd": env["cwd"],
                 "timestamp": "2026-03-02T14:00:30Z", "message": {"role": "user", "content": f"Use {SKILL_NAME} for this."}},
                {"type": "assistant", "sessionId": "sess-main", "isSidechain": True, "cwd": env["cwd"], "timestamp": "2026-03-02T14:00:40Z",
                 "message": {"id": "m9", "model": "claude-test-2", "usage": {"input_tokens": 1, "cache_read_input_tokens": 1,
                             "cache_creation_input_tokens": 0, "output_tokens": 1},
                             "content": [{"type": "tool_use", "name": "Skill", "input": {"skill": SKILL_NAME}}]}}])
            data = run_collect(env, root / "o")
        self.assertEqual(data["panels"]["craft"]["loads_by_agent"]["value"], 2)
        self.assertEqual(data["panels"]["craft"]["loads_by_you"]["value"], 1)


class BackupSources(unittest.TestCase):
    """Compressed backups, Agent SDK transcripts and per-source accounting."""

    @unittest.skipUnless(__import__("shutil").which("zstd"), "zstd not installed")
    def test_backup_copies_and_sdk_transcripts(self):
        import subprocess
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            env = build_home(root)
            # A backup holding: a compressed copy of sess-main plus one more turn,
            # and an Agent SDK transcript (no timestamps on assistant lines).
            bk = root / "claude-backup" / "projects"
            src = (env["home"] / ".claude" / "projects" / "-work-demo" / "sess-main.jsonl").read_text().splitlines()
            extra = json.dumps({"type": "assistant", "sessionId": "sess-main", "cwd": env["cwd"], "timestamp": "2026-03-02T14:30:00Z",
                                "message": {"id": "m-backup-only", "model": "claude-test-1", "usage": {"input_tokens": 7,
                                            "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0, "output_tokens": 3}, "content": []}})
            (bk / "-work-demo").mkdir(parents=True)
            plain = bk / "-work-demo" / "sess-main.jsonl"
            plain.write_text("\n".join(src + [extra]) + "\n")
            subprocess.run(["zstd", "-q", "--rm", str(plain)], check=True)
            sdk = bk / "herd-runtime" / "run-2026-05-08T13-00-00-047Z"
            sdk.mkdir(parents=True)
            jl(sdk / "transcript.v1.jsonl", [
                {"type": "system", "subtype": "init", "cwd": env["cwd"], "session_id": "sdk-1", "model": "claude-test-1"},
                {"type": "assistant", "session_id": "sdk-1", "uuid": "a0",
                 "message": {"id": "sdk-m0", "model": "claude-test-1", "usage": {"input_tokens": 2, "cache_read_input_tokens": 10,
                             "cache_creation_input_tokens": 0, "output_tokens": 1}, "content": []}},
                {"type": "user", "session_id": "sdk-1", "uuid": "u0", "timestamp": "2026-05-08T13:00:05Z",
                 "message": {"role": "user", "content": "check the nightly job and summarise it for the morning"}},
                {"type": "assistant", "session_id": "sdk-1", "uuid": "a1",
                 "message": {"id": "sdk-m1", "model": "claude-test-1", "usage": {"input_tokens": 1, "cache_read_input_tokens": 20,
                             "cache_creation_input_tokens": 0, "output_tokens": 2}, "content": []}}])
            subprocess.run(["zstd", "-q", "--rm", str(sdk / "transcript.v1.jsonl")], check=True)
            base = run_collect(env, root / "o1")
            more = run_collect(env, root / "o2", ["--source", "claude-code=" + str(root / "claude-backup")])
        claude = lambda data: next(r for r in data["panels"]["harnesses"]["rows"] if r["name"] == "claude-code")
        self.assertEqual(claude(more)["turns"], claude(base)["turns"] + 3)          # 1 backup-only turn + 2 SDK turns
        self.assertEqual(claude(more)["tokens"], claude(base)["tokens"] + 10 + 13 + 23)
        srcs = {(r["harness"], r["source"]): r for r in more["coverage"]["sources"]}
        self.assertEqual(srcs[("Claude Code", "claude-backup")]["turns"], 3)       # backup adds only what local lacks
        self.assertEqual(srcs[("Claude Code", "claude-backup")]["sessions"], 1)    # the SDK session; sess-main stays local
        self.assertIn(("Claude Code", "session archive"), srcs)
        l30 = more["panels"]["world"]["last_30_days"]
        self.assertEqual(l30["from"], "2026-11-12")
        self.assertIn("classes", l30)


class HerdRuntimeLogs(unittest.TestCase):
    def test_codex_runs_from_normalized_logs(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            env = build_home(root)
            run = root / "herd-logs" / "run-1"
            def ev(t, raw, ev_body, provider="codex", sid="thread-h"):
                return {"schemaVersion": 1, "id": "x", "time": t, "seq": 0,
                        "source": {"provider": provider, "backend": "rpc", "sessionId": sid, "rawEventType": raw}, "ev": ev_body}
            usage = lambda tot, inp, cached, out, rsn: {"totalTokens": tot, "inputTokens": inp, "cachedInputTokens": cached,
                                                      "outputTokens": out, "reasoningOutputTokens": rsn}
            jl(run / "transcript.v1.jsonl", [
                ev("2026-07-01T10:00:00Z", "herd/user", {"type": "message.start", "role": "user"}),
                ev("2026-07-01T10:00:05Z", "thread/tokenUsage/updated", {"type": "provider.raw", "payload": {"tokenUsage": {
                    "total": usage(1100, 1000, 800, 100, 40), "last": usage(1100, 1000, 800, 100, 40)}}}),
                ev("2026-07-01T10:00:06Z", "thread/tokenUsage/updated", {"type": "provider.raw", "payload": {"tokenUsage": {
                    "total": usage(1100, 1000, 800, 100, 40), "last": usage(1100, 1000, 800, 100, 40)}}}),
                ev("2026-07-01T10:00:09Z", "thread/tokenUsage/updated", {"type": "provider.raw", "payload": {"tokenUsage": {
                    "total": usage(3300, 3000, 2500, 300, 100), "last": usage(2200, 2000, 1700, 200, 60)}}}),
                ev("2026-07-01T10:01:00Z", "relay/user", {"type": "message.start", "role": "user"}),
                ev("2026-07-01T10:01:05Z", "x", {"type": "message.start", "role": "user"}, provider="claude", sid="c-1"),
            ])
            base = run_collect(env, root / "o1")
            more = run_collect(env, root / "o2", ["--source", "herd-runtime=" + str(root / "herd-logs")])
        codex = lambda data: next(r for r in data["panels"]["harnesses"]["rows"] if r["name"] == "codex")
        self.assertEqual(codex(more)["turns"], codex(base)["turns"] + 2)        # repeated notice counted once
        self.assertEqual(codex(more)["tokens"], codex(base)["tokens"] + 3300)   # cumulative total, as HappyHerd counts
        self.assertEqual(more["panels"]["totals"]["prompts_agents"]["value"], base["panels"]["totals"]["prompts_agents"]["value"] + 1)
        self.assertNotIn("herd-runtime", [r["name"] for r in more["panels"]["harnesses"]["rows"]])


class Plugins(unittest.TestCase):
    def test_scrub(self):
        self.assertEqual(plugin_base.scrub("auth failed for someone@example.org token " + "a" * 40),
                         "auth failed for <address> token <id>")

    def test_missing_tool_is_off(self):
        old = os.environ.get("PATH", "")
        with tempfile.TemporaryDirectory() as empty:
            os.environ["PATH"] = empty
            try:
                res = GitHubPlugin().collect(Window(2026, "UTC", "2026-12-11"))
            finally:
                os.environ["PATH"] = old
        self.assertEqual(res.status, "off")
        self.assertIn("not installed", res.reason)


class World(unittest.TestCase):
    def fake_tokscale(self, totals, per_page=3):
        def get(url):
            page = int(url.split("page=")[1].split("&")[0])
            rows = totals[(page - 1) * per_page: page * per_page]
            data = {"initialData": {"users": [{"rank": 0, "totalTokens": t} for t in rows],
                                    "pagination": {"page": page, "limit": per_page, "totalUsers": len(totals),
                                                   "totalPages": (len(totals) + per_page - 1) // per_page},
                                    "stats": {"totalTokens": sum(totals)}, "period": "custom"}}
            chunk = json.dumps([1, json.dumps(data)])
            return f"<script>self.__next_f.push({chunk})</script>"
        return get

    def test_rank_by_binary_search(self):
        totals = [1000, 900, 800, 700, 600, 500, 400, 300, 200, 100]
        get = self.fake_tokscale(totals)
        res = world.place_on_tokscale(650, "2026-01-01", "2026-12-11", get=get, delay=0)
        self.assertEqual(res["rank"], 5)
        self.assertEqual(res["participants"], 10)
        self.assertEqual(world.place_on_tokscale(5000, "2026-01-01", "2026-12-11", get=get, delay=0)["rank"], 1)
        self.assertEqual(world.place_on_tokscale(1, "2026-01-01", "2026-12-11", get=get, delay=0)["rank"], 11)

    def test_opencode_context(self):
        doc = {"updatedAt": "x", "weeklyTokens": [{"date": "2026-07-27", "total": 100}, {"date": "2026-08-03", "total": 300},
                                                   {"date": "2026-08-10", "total": 999}],
               "weeklyUniqueUsers": [{"total": 10}, {"total": 10}, {"total": 1}]}
        res = world.opencode_context(40.0, get=lambda url: json.dumps(doc))
        self.assertEqual(res["model_user_week_median"], 30)
        self.assertEqual(res["ratio"], 1.3)


if __name__ == "__main__":
    unittest.main()
