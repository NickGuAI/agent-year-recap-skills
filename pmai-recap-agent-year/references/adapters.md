# Harness adapters

Load when a harness is missing, new, or reads wrong. One harness = one module
in `scripts/agent_recap/adapters/`, listed in `adapters/__init__.py`.

## Interface

```python
class MyHarnessAdapter(Adapter):          # adapters/base.py
    name = "my-harness"                   # stable id, used by --harness and --source
    label = "My Harness"                  # display name
    provides = ["sessions", "prompts", "model turns", "tokens (...)"]
    missing = ["what its logs cannot give"]

    def default_roots(self) -> list[str]: # where the store lives under self.ctx.home
        ...
    def collect(self, acc) -> AdapterReport:
        # read-only; per session:
        batch = SessionBatch(self.name, opaque(self.name, native_id), kind="main"|"subagent",
                             parent_key=opaque(self.name, parent_id) or None)
        batch.cwd = folder; batch.project = self.ctx.labeler.label(folder)
        batch.prompts.append(measure(ts, text, self.ctx.origin.classify(text, is_subagent)))
        batch.turns.append(Turn(ts, model, Tokens(cache_read, cache_write, input, output, thinking)))
        batch.skills.append(SkillLoad(ts, name, "user"|"agent"))
        spawn = self.ctx.spawn_from_command(ts, shell_command)   # agent-start commands
        acc.add(batch)
        ...
        return report                      # status ok | not_found | counts_only | error
```

Rules:

- Read only. Open SQLite stores with `mode=ro`. Decompress into memory.
- Measure text with `textsignals.measure()` and drop it; never store text,
  paths or native IDs (`core.opaque()` makes the session key).
- Use `Tokens(...)` with non-overlapping classes and set `reported` to the
  classes the log really has.
- Use the same `opaque(name, native_id)` key the session archive would make
  from that harness's `session_id`, so archive copies are skipped.
- `--source NAME=DIR` adds folders to the default roots (exported or
  backed-up copies of a store). Copies of one session are read into one
  batch, the harness's own store first and then each extra folder in the
  order given, and deduplicated by message, so a backup adds only what the
  live store lacks and a partial backup never hides the live file's later
  turns. `coverage.sources` in the numbers file shows what each folder added
  (the label is the folder's name).
- Backups may be compressed: Claude Code and Codex adapters read
  `*.jsonl.zst` through the `zstd` command.
- Add a fixture to `tests/test_recap.py` (`build_home`) and assert its numbers.

## Turn timing (the time split)

A model turn runs from what started it to the last model output before the
next start (`core.turn_spans`); reply words are the visible text after each of
your prompts, before the next one (`core.reply_words`). Adapters add starts
and output lines to `SessionBatch.starts` and `SessionBatch.texts`; every
prompt is a start and every model turn an output line.

| Adapter | Start | End | Reply words |
|---|---|---|---|
| `claude-code` | every user line that is not a tool result (prompts, notices, injected and slash-command lines); in an Agent SDK stream, also each run's start: its result line's `duration_ms` before the run's last timed line | the last assistant line (any content block) before the next start. An SDK stream times only its user lines, so its assistant lines take the latest tool-result time, and a run ends at its last timed line | `text` blocks of assistant lines |
| `codex` | prompts and `task_started` events (a turn with no user message) | the last assistant message or token count before the next start | `output_text` of assistant `response_item` messages |
| others | prompts | the last model turn before the next prompt | none logged: your prompts there get the year's average reply |

A turn with one timestamp (counts-only tiers, a single dated stats line) has no
length; prompt history has no turns at all.

A prompt's source (`Prompt.source`, for "prompts you typed"): Claude Code
reads `turnOrigin` (scheduled, peer, task_notification) and `promptSource`
(system) on the user line; every adapter marks a comment watcher's delivery
by its opening (`textsignals.delivered`). Codex and the others log no source.

## Adapters in this skill

| Adapter | Store read | Gives | Does not give |
|---|---|---|---|
| `claude-code` | `~/.claude/projects/*/*.jsonl`, `*/subagents/*.jsonl`, workflow agents in `*/subagents/workflows/*/*.jsonl` (and `$CLAUDE_CONFIG_DIR`); also Agent SDK stream transcripts `projects/*/<session>/transcript*.jsonl` (no timestamps on assistant lines: each takes the time of the last stamped line before it, else the run folder's start time; the stream never records the prompt that started the run, so one with no prompt read is marked as started by a program, like a Codex `exec` run) | sessions, prompts, turns (unique message id), five token classes (thinking only in newer versions), subagents, Skill calls, `/skill` commands, SKILL.md reads, Bash spawn calls | transcripts older than its retention (weeks) |
| `codex` | `~/.codex/sessions/**/rollout-*.jsonl(.zst)`, `archived_sessions/` (and `$CODEX_HOME`) | sessions; prompts from all three forms (`event_msg` user_message before Sep 2026, `response_item` user messages and `item_completed` UserMessage items after; one input written in two forms counts once, matched by text within ±1 s; injected context such as `<environment_context>` and AGENTS.md blocks skipped); a spawned thread's brief (`agent_message`) as the subagent's prompt; turns (moving cumulative totals); a fork (Codex 0.14x, `forked_from_id`) opens with a copy of its parent's rollout re-stamped at the fork's time, so turns, prompts, skill loads and spawns are keyed by content (cumulative and call usage, text with its place in the thread, tool call id), never by time, and each counts once; tokens (cached, uncached, output, reasoning; cache writes in newer versions); subagent threads with parent and depth; SKILL.md reads; spawn calls | sessions moved to other homes |
| `gemini-cli` | `~/.gemini/tmp/*/chats/session-*.json(l)`, nested subagent chats | sessions, prompts (`@file` paste cut), turns, tokens (cached, uncached + tool, output, thoughts), subagents, folder from `.project_root` | cache writes, skills, spawn calls |
| `agy` | `~/.gemini/antigravity-cli/conversations/*.db` | sessions, prompts (counts), turns (generation steps), model names, step times | tokens and prompt text (protobuf without a published schema) |
| `opencode` | `~/.local/share/opencode/opencode.db` | sessions, child sessions, prompts, turns, five token classes (reasoning as reported; unverified whether some providers also include it in output) | legacy pre-database JSON sessions (counted in notes) |
| `dsh` | `~/.dsh/sessions/**/session.jsonl.zstd` (needs `zstd`) | sessions, delegation depth, prompts, turns, tokens (cache reads, uncached, output, reasoning) | cache writes, skills |
| `grok` | `~/.grok/sessions/*/prompt_history.jsonl` | prompt counts and times, sessions | everything else, by design: counts only |
| `herd-runtime` | `--source herd-runtime=DIR` only: the retired Herd's normalized run logs (`<run>/transcript*.jsonl`, lines with `schemaVersion`, `source`, `ev`) | Codex runs: turns and tokens from `thread/tokenUsage/updated` (counted as HappyHerd counts), prompts as counts; sessions count under Codex by thread id | models, folders, prompt text; Claude runs (read from their own transcripts) |
| `claude-history` | `~/.claude/history.jsonl` and `stats-cache.json` (and `$CLAUDE_CONFIG_DIR`); runs after the archive | sessions no transcript or archive holds: prompt times and counts from the prompt history (text never kept; `/` and `!` lines skipped); daily tokens from the stats cache on days no transcript reports tokens (its daily figure is input plus output; the class split is estimated from its totals) | models per prompt, turns, prompt text measures |
| `session-archive` | `--archive DIR`: Markdown exports (`claude_code/`, `codex/`, `gemini/`, `dsh/`, `opencode/`) with frontmatter and `## User [HH:MM]` headers | sessions no native store holds: prompts, assistant replies (lower-bound turns), models; leading messages copied from another file (resumed or forked sessions) count once | tokens, tool steps, subagents, skills |

Adding a harness (Cursor, Windsurf, Kiro, a new CLI): write the module, list
it in `ADAPTERS` before `ArchiveAdapter`, add its fixture and test, and add a
row above.
