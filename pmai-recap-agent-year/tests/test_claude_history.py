"""Claude Code prompt history and stats cache tiers, and the claude-code
adapter's parallel interface, on made-up fixtures in a temporary home."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))

from agent_recap import parallel  # noqa: E402
from agent_recap.adapters.base import AdapterContext  # noqa: E402
from agent_recap.adapters.claude_code import ClaudeCodeAdapter  # noqa: E402
from agent_recap.adapters.claude_history import ClaudeHistoryAdapter  # noqa: E402
from agent_recap.core import Accumulator, Window, opaque, parse_ts  # noqa: E402
from agent_recap.projects import ProjectLabeler  # noqa: E402
from agent_recap.textsignals import OriginRules  # noqa: E402

SECRET_TEXT = "the quick zebra history phrase"
SKILL_NAME = "fixture-helper"


def jl(path: Path, rows, mtime=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    if mtime is not None:
        os.utime(path, (mtime, mtime))


def user(sid, uuid, ts, text, cwd, **extra):
    return {"type": "user", "sessionId": sid, "uuid": uuid, "cwd": cwd, "timestamp": ts,
            "message": {"role": "user", "content": text}, **extra}


def asst(sid, mid, ts, cwd, content=(), tokens=(1, 10, 0, 2), **extra):
    inp, cache_read, cache_write, out = tokens
    return {"type": "assistant", "sessionId": sid, "cwd": cwd, "timestamp": ts, **extra,
            "message": {"id": mid, "model": "claude-test-1", "content": list(content),
                        "usage": {"input_tokens": inp, "cache_read_input_tokens": cache_read,
                                  "cache_creation_input_tokens": cache_write, "output_tokens": out}}}


def hist(sid, ts, display, project):
    return {"display": display, "pastedContents": {}, "timestamp": int(parse_ts(ts) * 1000),
            "project": project, "sessionId": sid}


def build_home(root: Path) -> dict:
    """Six Claude Code sessions (one subagent, one fork copying another
    session's messages, one copy in a second root plus one only there), a
    prompt history and a stats cache."""
    home = root / "home"
    work = home / "work" / "demo-repo"
    (work / ".git").mkdir(parents=True)
    (work / ".git" / "config").write_text('[remote "origin"]\n\turl = git@example.com:someone/demo-repo.git\n')
    cwd = str(work)
    proj = home / ".claude" / "projects" / "-work-demo"
    spawn = {"type": "tool_use", "name": "Bash", "input": {"command": f"happyherd session create --path {cwd}"}}
    skill = {"type": "tool_use", "name": "Skill", "input": {"skill": SKILL_NAME}}
    sess_a = [
        user("sess-a", "ua1", "2026-05-06T15:00:00Z", "Plan the release notes.", cwd),
        asst("sess-a", "ma1", "2026-05-06T15:00:05Z", cwd, [skill]),
        asst("sess-a", "ma1", "2026-05-06T15:00:06Z", cwd, [spawn]),
    ]
    jl(proj / "sess-a.jsonl", sess_a, mtime=1000)
    jl(proj / "sess-b.jsonl", [
        user("sess-b", "ub1", "2026-05-08T10:00:00Z", "Check the build.", cwd),
        asst("sess-b", "mb1", "2026-05-08T10:00:05Z", cwd),
    ], mtime=2000)
    jl(proj / "sess-b" / "subagents" / "agent-x.jsonl", [
        user("sess-b", "sb1", "2026-05-08T10:00:10Z", "Find the config file.", cwd, isSidechain=True),
        asst("sess-b", "mbx1", "2026-05-08T10:00:20Z", cwd, isSidechain=True),
    ], mtime=2500)
    sess_c = [
        user("sess-c", "uc1", "2026-05-09T09:00:00Z", "Fix the flaky test.", cwd),
        asst("sess-c", "mc1", "2026-05-09T09:00:05Z", cwd),
        asst("sess-c", "mc2", "2026-05-09T09:01:05Z", cwd),
    ]
    jl(proj / "sess-c.jsonl", sess_c, mtime=3000)
    # a resumed session: a new id whose file repeats sess-a's messages first
    jl(proj / "sess-fork.jsonl", sess_a + [
        user("sess-fork", "uf1", "2026-05-10T08:00:00Z", "Now the changelog.", cwd),
        asst("sess-fork", "mf1", "2026-05-10T08:00:05Z", cwd),
    ], mtime=4000)
    # a second root: a copy of sess-c with one more turn, and a session only there
    backup = root / "backup"
    jl(backup / "projects" / "-work-demo" / "sess-c.jsonl",
       sess_c + [asst("sess-c", "mc3", "2026-05-09T09:02:05Z", cwd)], mtime=100)
    jl(backup / "projects" / "-work-demo" / "sess-d.jsonl", [
        user("sess-d", "ud1", "2026-05-12T01:59:00Z", "An evening question.", cwd),
        asst("sess-d", "md1", "2026-05-12T02:00:05Z", cwd),     # May 11 in New York
    ], mtime=100)

    # prompt history: sess-a has a transcript; hist-1 and hist-2 do not
    jl(home / ".claude" / "history.jsonl", [
        hist("hist-old", "2025-12-20T10:00:00Z", "last year", cwd),
        hist("hist-1", "2026-02-03T10:00:00Z", SECRET_TEXT, cwd),
        hist("hist-1", "2026-02-03T10:05:00Z", "/model", cwd),
        hist("hist-1", "2026-02-03T10:06:00Z", "and one more " + SECRET_TEXT, cwd),
        hist("hist-2", "2026-02-04T11:00:00Z", "!ls -la", cwd),
        hist("hist-2", "2026-02-04T11:01:00Z", "a question", cwd),
        hist("hist-3", "2026-02-05T11:00:00Z", "/clear", cwd),
        hist("sess-a", "2026-05-06T15:00:00Z", "Plan the release notes.", cwd),
        hist("sess-a", "2026-05-06T15:20:00Z", "typed but lost from the transcript", cwd),
    ])
    # stats cache: claude-test-1's daily figures sum to its input + output
    stats = {
        "version": 1, "lastComputedDate": "2026-05-21",
        "dailyModelTokens": [
            {"date": "2026-05-06", "tokensByModel": {"claude-test-1": 100}},
            {"date": "2026-05-11", "tokensByModel": {"claude-test-1": 40}},
            {"date": "2026-05-20", "tokensByModel": {"claude-test-1": 160}},
            {"date": "2026-05-21", "tokensByModel": {"claude-test-1": 100, "claude-test-2": 20}},
        ],
        "modelUsage": {
            "claude-test-1": {"inputTokens": 100, "outputTokens": 300, "cacheReadInputTokens": 3600,
                              "cacheCreationInputTokens": 400, "webSearchRequests": 0, "costUSD": 0},
            "claude-test-2": {"inputTokens": 10, "outputTokens": 10, "cacheReadInputTokens": 80,
                              "cacheCreationInputTokens": 0},
        },
    }
    (home / ".claude" / "stats-cache.json").write_text(json.dumps(stats))
    return {"home": home, "backup": backup, "cwd": cwd}


def make_ctx(env: dict, tz: str = "UTC") -> AdapterContext:
    window = Window(2026, tz, "2026-12-11")
    return AdapterContext(window=window, labeler=ProjectLabeler(str(env["home"])), origin=OriginRules(),
                          home=str(env["home"]), extra_roots={"claude-code": [str(env["backup"])]},
                          known_skills={SKILL_NAME})


def snapshot(acc: Accumulator, report) -> dict:
    """Every number the claude-code adapter feeds, in a comparable form."""
    return {
        "sessions": [(s.key, s.kind, s.parent_key, s.tier, s.project, s.start, s.end, s.turns, s.prompts,
                      s.human_prompts, s.first_origin, s.max_unattended, s.tokens, s.depth, s.parent_link)
                     for s in acc.sessions],
        "tokens": dict(acc.tokens), "token_reported": dict(acc.token_reported), "turns": acc.turns,
        "token_turns": acc.token_turns, "prompts": dict(acc.prompts),
        "skills": {k: dict(v) for k, v in acc.skills.items()}, "spawns": sorted(acc.spawns, key=repr),
        "by_source": {k: dict(v) for k, v in acc.by_source.items()},
        "harness": {k: dict(v) for k, v in acc.harness.items()}, "models": {k: dict(v) for k, v in acc.models.items()},
        "daily": {k: dict(v) for k, v in acc.daily.items()}, "manners": dict(acc.manners),
        "report": (report.status, report.sessions, report.files, report.unreadable, report.first_ts,
                   report.last_ts, report.tiers, report.notes),
    }


class _Home(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = build_home(Path(self.tmp.name))
        env = dict(os.environ)
        env.pop("CLAUDE_CONFIG_DIR", None)   # never read the real config folder
        self.environ = mock.patch.dict(os.environ, env, clear=True)
        self.environ.start()

    def tearDown(self):
        self.environ.stop()
        self.tmp.cleanup()

    def collect(self, tz="UTC", history=True):
        ctx = make_ctx(self.env, tz)
        acc = Accumulator(ctx.window)
        native = ClaudeCodeAdapter(ctx).collect(acc)
        extra = ClaudeHistoryAdapter(ctx).collect(acc) if history else None
        return acc, native, extra


class HistoryTier(_Home):
    def test_sessions_with_transcripts_are_skipped(self):
        acc, native, rep = self.collect()
        self.assertEqual(native.sessions, 6)
        self.assertTrue(acc.has_session("claude-code", opaque("claude-code", "sess-a")))
        self.assertEqual(rep.tiers["history"], 2)                 # hist-1, hist-2; not sess-a, hist-3, hist-old
        keys = {s.key for s in acc.sessions if s.tier == "history"}
        self.assertEqual(keys, {opaque("claude-code", "hist-1"), opaque("claude-code", "hist-2")})
        sess_a = next(s for s in acc.sessions if s.key == opaque("claude-code", "sess-a"))
        self.assertEqual(sess_a.prompts, 1)                        # the history's extra sess-a line is not added
        self.assertIn("skipped 1 sessions already counted", " ".join(rep.notes))

    def test_other_sessions_add_counts_only_prompts(self):
        acc, _native, rep = self.collect()
        acc.finalize()
        hist = [s for s in acc.sessions if s.tier == "history"]
        self.assertEqual(sorted(s.prompts for s in hist), [1, 2])  # "/model", "/clear" and "!ls" skipped
        self.assertTrue(all(s.harness == "claude-code" and s.kind == "main" and s.turns == 0 for s in hist))
        self.assertEqual({s.project for s in hist}, {"demo-repo"})
        self.assertEqual(acc.by_source[("claude-code", "claude history")]["prompts"], 3)
        self.assertEqual(acc.by_source[("claude-code", "claude history")]["sessions"], 2)
        self.assertEqual(acc.manners["unmeasured_prompts"], 3)     # counts only: no length, words or manners
        self.assertEqual(acc.harness["claude-code"]["prompts_human"], 3 + 5)   # + transcripts: ua1 ub1 uc1 uf1 ud1
        self.assertEqual(rep.status, "ok")
        self.assertEqual(rep.first_ts, parse_ts("2026-02-03T10:00:00Z"))
        self.assertIn("3 prompts (times only) in 2 sessions", " ".join(rep.notes))
        self.assertIn("3 slash or shell commands", " ".join(rep.notes))   # /model, !ls, /clear
        text = repr(vars(acc)) + repr(rep)
        self.assertNotIn("zebra", text)
        self.assertNotIn("a question", text)

    def test_a_second_config_folder_with_the_same_history_counts_once(self):
        other = Path(self.tmp.name) / "config2"
        other.mkdir()
        (other / "history.jsonl").write_text((self.env["home"] / ".claude" / "history.jsonl").read_text())
        os.environ["CLAUDE_CONFIG_DIR"] = str(other)
        acc, _native, rep = self.collect()
        self.assertEqual(rep.tiers["history"], 2)
        self.assertEqual(acc.by_source[("claude-code", "claude history")]["prompts"], 3)

    def test_no_files_is_not_found(self):
        (self.env["home"] / ".claude" / "history.jsonl").unlink()
        (self.env["home"] / ".claude" / "stats-cache.json").unlink()
        _acc, _native, rep = self.collect()
        self.assertEqual(rep.status, "not_found")
        self.assertEqual(rep.sessions, 0)


class HistoryOrigins(_Home):
    def test_relayed_and_scheduled_history_prompts_are_not_yours(self):
        path = self.env["home"] / ".claude" / "history.jsonl"
        cwd = str(self.env["home"] / "work" / "demo-repo")
        before, _n, _r = self.collect()
        before.finalize()
        base = before.prompts["agent"] + before.prompts["automation"]
        rows = [json.loads(l) for l in path.read_text().splitlines()]
        rows += [hist("hist-r", "2026-03-01T09:00:00Z", "**From Ada (PM):** please run the checks", cwd),
                 hist("hist-r", "2026-03-01T09:05:00Z", "[Heartbeat] check the queue", cwd)]
        jl(path, rows)
        acc, _native, rep = self.collect()
        acc.finalize()
        rel = next(s for s in acc.sessions if s.key == opaque("claude-code", "hist-r"))
        self.assertEqual(rel.human_prompts, 0)
        self.assertEqual(acc.prompts["agent"] + acc.prompts["automation"], base + 2)
        self.assertEqual(acc.prompts_yours, before.prompts_yours)
        self.assertNotIn("run the checks", repr(vars(acc)) + repr(rep))
        self.assertNotIn("check the queue", repr(vars(acc)) + repr(rep))


class StatsTier(_Home):
    def stats_turns(self, acc):
        return [s for s in acc.sessions if s.tier == "stats"]

    def test_days_with_transcript_tokens_are_skipped_others_filled(self):
        acc, _native, rep = self.collect()
        days = sorted(acc.window.local(s.start).date().isoformat() for s in self.stats_turns(acc))
        self.assertEqual(days, ["2026-05-11", "2026-05-20", "2026-05-21"])   # 05-06 has transcript tokens
        # tokensByModel = input + output; cache reads and writes added in the
        # model's modelUsage proportions (9x and 1x of input + output)
        self.assertEqual(acc.by_source[("claude-code", "claude stats cache")]["tokens"], 440 + 1760 + 1100 + 100)
        self.assertEqual(acc.by_source[("claude-code", "claude stats cache")]["turns"], 4)
        self.assertEqual(acc.models["claude-test-2"]["cache_read"], 80)
        self.assertEqual(acc.models["claude-test-2"]["input"], 10)
        may20 = next(s for s in self.stats_turns(acc) if acc.window.local(s.start).date().isoformat() == "2026-05-20")
        self.assertEqual(acc.window.local(may20.start).hour, 12)
        self.assertEqual(may20.prompts, 0)
        self.assertEqual(rep.tiers["stats"], 3)
        notes = " ".join(rep.notes)
        self.assertIn("estimated class split", notes)
        self.assertIn("filled 3 days (2026-05-11 to 2026-05-21) with 3,400 tokens", notes)
        self.assertIn("1 cache days skipped", notes)

    def test_local_dates_follow_the_window(self):
        # sess-d's turn is on May 12 in UTC but May 11 in New York
        acc, _native, rep = self.collect(tz="America/New_York")
        days = sorted(acc.window.local(s.start).date().isoformat() for s in self.stats_turns(acc))
        self.assertEqual(days, ["2026-05-20", "2026-05-21"])
        self.assertEqual(acc.by_source[("claude-code", "claude stats cache")]["tokens"], 1760 + 1100 + 100)
        self.assertIn("2 cache days skipped", " ".join(rep.notes))


class ClaudeCodeParallel(_Home):
    def run_with(self, workers):
        ctx = make_ctx(self.env)
        acc = Accumulator(ctx.window)
        rep = parallel.run_adapter(ClaudeCodeAdapter(ctx), acc, workers=workers)
        acc.finalize()
        return snapshot(acc, rep)

    def test_plan_groups_copies_in_read_order(self):
        units = ClaudeCodeAdapter(make_ctx(self.env)).plan()
        self.assertEqual(len(units), 6)
        names = [[(os.path.basename(p), label) for p, label in u.items] for u in units]
        self.assertEqual(names[:4], [[("sess-a.jsonl", "local")], [("sess-b.jsonl", "local")],
                                     [("agent-x.jsonl", "local")], [("sess-c.jsonl", "local"), ("sess-c.jsonl", "backup")]])
        self.assertEqual(names[5], [("sess-d.jsonl", "backup")])

    def test_parse_unit_sets_stable_keys(self):
        adapter = ClaudeCodeAdapter(make_ctx(self.env))
        fork = next(u for u in adapter.plan() if u.items[0][0].endswith("sess-fork.jsonl"))
        batch = adapter.parse_unit(fork).batches[0]
        self.assertEqual([t.key for t in batch.turns], ["m|ma1", "m|mf1"])
        self.assertEqual([p.key for p in batch.prompts], ["p|ua1", "p|uf1"])
        self.assertEqual([s.key for s in batch.skills], ["m|ma1"])
        self.assertEqual([s.key for s in batch.spawns], ["m|ma1"])

    def test_same_numbers_with_one_or_three_workers(self):
        one, three = self.run_with(1), self.run_with(3)
        self.assertEqual(one, three)
        ctx = make_ctx(self.env)
        acc = Accumulator(ctx.window)
        rep = ClaudeCodeAdapter(ctx).collect(acc)
        acc.finalize()
        self.assertEqual(snapshot(acc, rep), one)
        # the fork's copies of sess-a's prompt, turn, skill and spawn count once;
        # the backup adds mc3 and sess-d
        self.assertEqual(one["turns"], 8)
        self.assertEqual(sum(one["prompts"].values()), 6)
        self.assertEqual(one["skills"][SKILL_NAME]["loads"], 1)
        self.assertEqual(len(one["spawns"]), 1)
        self.assertEqual(one["by_source"][("claude-code", "backup")]["turns"], 2)
        self.assertEqual(one["report"][:4], ("ok", 6, 7, 0))

    def test_workflow_agents_one_folder_deeper_are_read(self):
        cwd = str(self.env["home"] / "work" / "demo-repo")
        wf = self.env["home"] / ".claude" / "projects" / "-work-demo" / "sess-b" / "subagents" / "workflows" / "wf_1"
        rows = [user("sess-b", "sw1", "2026-05-08T10:01:00Z", "Review module one.", cwd, isSidechain=True),
                asst("sess-b", "mw1", "2026-05-08T10:01:10Z", cwd, isSidechain=True),
                asst("sess-b", "mw2", "2026-05-08T10:01:20Z", cwd, isSidechain=True)]
        jl(wf / "agent-w1.jsonl", rows)
        jl(Path(self.env["backup"]) / "projects" / "-work-demo" / "sess-b" / "subagents" / "workflows" / "wf_1" / "agent-w1.jsonl", rows)
        units = ClaudeCodeAdapter(make_ctx(self.env)).plan()
        wf_units = [u for u in units if "workflows" in u.items[0][0]]
        self.assertEqual(len(wf_units), 1)                       # the copy in the backup joins the same unit
        self.assertEqual(len(wf_units[0].items), 2)
        snap = self.run_with(2)
        sub = [x for x in snap["sessions"] if x[1] == "subagent"]
        self.assertEqual(len(sub), 2)                            # agent-x and the workflow agent
        parent = opaque("claude-code", "sess-b")
        self.assertTrue(all(x[2] == parent for x in sub))       # both under sess-b
        self.assertEqual(snap["turns"], 8 + 2)

    def test_sdk_stream_without_a_prompt_was_started_by_a_program(self):
        cwd = str(self.env["home"] / "work" / "demo-repo")
        sdk = Path(self.env["backup"]) / "projects" / "runs"
        init = {"type": "system", "subtype": "init", "cwd": cwd}
        turn = lambda sid, mid: {"type": "assistant", "session_id": sid, "message": {
            "id": mid, "model": "claude-test-1", "content": [],
            "usage": {"input_tokens": 1, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0, "output_tokens": 1}}}
        result = lambda sid, ts: {"type": "user", "session_id": sid, "uuid": "r-" + sid, "timestamp": ts,
                                  "message": {"role": "user", "content": [{"type": "tool_result", "content": "ok"}]}}
        # a run whose prompt the stream never recorded: only turns and a tool result
        jl(sdk / "run-2026-06-01T10-00-00-000Z" / "transcript.v1.jsonl", [dict(init, session_id="sdk-1"), turn("sdk-1", "s1"),
                                                   result("sdk-1", "2026-06-01T10:00:01Z"), turn("sdk-1", "s2")])
        # a run whose stream did record a prompt (streaming input)
        jl(sdk / "run-2026-06-01T11-00-00-000Z" / "transcript.v1.jsonl", [dict(init, session_id="sdk-2"),
                                                   user("sdk-2", "u-sdk-2", "2026-06-01T11:00:00Z", "please tidy the notes", cwd),
                                                   turn("sdk-2", "s3")])
        adapter = ClaudeCodeAdapter(make_ctx(self.env))
        by_dir = {os.path.basename(os.path.dirname(u.items[0][0])): adapter.parse_unit(u).batches[0]
                  for u in adapter.plan() if u.items[0][0].endswith("transcript.v1.jsonl")}
        self.assertEqual(by_dir["run-2026-06-01T10-00-00-000Z"].started_by, "automation")
        self.assertEqual(len(by_dir["run-2026-06-01T10-00-00-000Z"].turns), 2)
        self.assertIsNone(by_dir["run-2026-06-01T11-00-00-000Z"].started_by)
        # a plain transcript with no prompt (a continuation file) keeps no starter
        jl(Path(self.env["backup"]) / "projects" / "-cont" / "sess-cont.jsonl",
           [asst("sess-cont", "c1", "2026-06-02T10:00:00Z", cwd)])
        cont = next(u for u in adapter.plan() if u.items[0][0].endswith("sess-cont.jsonl"))
        self.assertIsNone(adapter.parse_unit(cont).batches[0].started_by)


if __name__ == "__main__":
    unittest.main()
