# Metrics: what every number means

Load when explaining a number or changing a computation. The numbers file
repeats each rule in its `how` field; this page groups them and explains the
judgment calls. Code: `scripts/agent_recap/metrics.py`, `core.py`,
`textsignals.py`.

## Units

| Term | Definition |
|---|---|
| Window | Jan 1 of the year to `--until` (default today), in the user's time zone. Events outside are dropped and counted in `coverage.dropped_outside_window`. |
| Session | One harness conversation. Provider subagents (Claude Code subagent transcripts, Codex spawned threads, Gemini/OpenCode child sessions, DSH delegated sessions) are sessions of kind `subagent`. |
| Model turn | One model response: one unique assistant message id (Claude Code), one moving token_count event (Codex), one model message (Gemini CLI, OpenCode, DSH), one generation step (Antigravity). Archive-only sessions count one turn per assistant reply, a lower bound because the exporter drops tool steps. |
| Prompt | A user-role message that is not a harness wrapper: task notifications, command echoes, interrupted markers, hook output, compaction summaries, skill text a harness injects ("Base directory for this skill:"), or a message that is only image placeholders. In a session archive, resumed and forked sessions are separate files that repeat the earlier conversation in order: when a file's first two or more messages match another file's (same order, minutes and text), those leading messages are a copy and count once. |
| Pasted document | A prompt over 20,000 characters. It counts as a prompt, but its length, words and kind words are left out of the prompt-length percentile, fun facts and manners. |
| Token classes | Cache reads, cache writes, uncached input, visible output, thinking. Codex and Gemini report input including cached reads and output including reasoning; the adapters subtract so the five classes never overlap. A class a log does not report is "not reported", not zero (`token_mix.classes[].turns_reporting`). |
| Activity | A prompt or a model turn, nothing else. A session with neither in the window (opened, never used) is not counted. The first active date and each harness's dates on the coverage line use this same definition. |
| Active time | 5-minute slots with any prompt or model turn. A harness's share is its slots over all slots. |
| Unattended run | Model turns after a prompt and before the next prompt in one session; a turn stamped at a prompt's own time follows it. A run starts only after a prompt: turns before a session's first prompt in the window, and every turn of a session with no prompt in the window, never count. |
| Night break | For each morning, the longest gap between two of your prompts that begins between 18:00 the evening before and 12:00, ends before 18:00 and lasts 2+ hours. The day starts at the prompt after it; the evening ended at the prompt before it. Nights without such a gap are no-break nights. |

## Who wrote a prompt

1. A subagent session's prompts are the parent agent's (`agent`).
2. A message that opens with a relay header, `From <Name>:` or
   `**From <Name> (role):**`, is another agent's (`agent`). Change the pattern
   with `--agent-header REGEX`.
3. A session opening of at least 40 characters repeated word for word in 4+
   sessions (digits and spacing ignored, compared by one-way hash) is a
   scheduler's (`automation`). Short openings ("continue") never count.
4. A session that opens within 2 minutes after another session ran an
   agent-start command in the same folder is that agent's (`agent`), counted
   in `totals.spawned_openings`. Agent-start commands, matched only where a
   command starts (not inside `rg` or `echo` arguments): `happyherd session
   create`, `happyherd session side-chat create`, `codex exec`, `claude -p`,
   `gemini -p`, `opencode run`; add more with `--spawn-pattern REGEX`.
5. A message that opens with a scheduler tag (`[Heartbeat]`, `[Automation]`,
   `[Scheduled]`, `[Cron]`) is a scheduler's.
6. Everything else is person-looking (`human`). A built-in slash command
   (`/model`, `/clear`) is not a prompt; a skill slash command is a skill
   load and its arguments are a prompt.

**Your prompts** are person-looking prompts in sessions at delegation depth 0,
the sessions a person talks to (`totals.prompts_yours`). Person-looking prompts
in other sessions are counted apart and are not yours:

- `totals.prompts_in_scheduler_sessions`: in sessions a scheduler started (the
  opening is a scheduler's by rule 3 or 5, or the log says a scheduler started
  the session);
- `totals.prompts_in_agent_sessions`: in every other session at depth 1 or
  more (provider subagents, sessions an agent-start command opened, sessions
  that open with an agent's message).

Your prompts are still an upper bound: an agent's message without a relay
header, sent into a session you talk to, counts as yours. Daily pace, the
clock, months' prompts, harnesses' prompts, manners (kind words, weekend,
holiday and lunch prompts, work rhythm), fun facts, most prompts in a day, the
prompt-length percentile, the quarters' prompts and skills you named use only
your prompts. The clock and manners say so in `basis`: "your prompts in
sessions you talk to". Prompts are counted only after every session's depth is
known (`Accumulator.finalize`).

## Delegation depth (panel 8)

Depth 0 is a session you talk to. A provider subagent sits one level below its
parent session. Any other session links to the latest spawn call from another
session in the same folder: up to 15 minutes before it opens when its opening
came from an agent or scheduler, up to 2 minutes otherwise. A spawn command
without `--path`/`--cd`/`-C` is matched to the spawning session's folder.
Agent- or scheduler-started sessions with no matching call sit at depth 1
(`links.unlinked`). Depth counts hops along these links.

## Panels

| # | Panel | Numbers |
|---|---|---|
| 1 | Headline | first active date; all tokens (five classes); most-used model by turns (and by tokens); daily pace = your prompts / days with one of your prompts; with `--reported`, `tokens_reported` (usage you report from places with no logs here, your figure, each entry with its `overlap`: measured tokens of the harnesses it may already include) and `tokens_with_reported` (measured + reported, `approx` when any entry is approximate; nothing is subtracted; its `how` names every part, source and possible overlap). The page shows them apart or, with `render --reported-display merged`, as one total in `tokens_total` (the parts stay in the numbers file only) |
| 2 | Totals | conversations (non-subagent sessions); subagents; agent-started sessions (depth ≥ 1); model turns; cache rate = cache reads / (cache reads + cache writes + uncached input); your, agents' and scheduled prompts; person-looking prompts in scheduler-started sessions (`prompts_in_scheduler_sessions`) and in agent-started sessions (`prompts_in_agent_sessions`) |
| 3 | Token mix | each class's total and share; turns with and without token counts |
| 4 | Daily clock | your prompts per local hour; peak hour and its share; `basis`; `day`: the round day clock, 48 local half-hours, each with `conversations` = conversation-days (a session counts once in a half-hour for each day it had a prompt or model turn there), split in `you_talk_to` (depth 0) and `agent_started` (depth ≥ 1), plus `your_prompts`; `peak_slot`, `quiet_slot`, `peak_slot_yours` |
| 5 | Months | turns, tokens and your prompts per month; `tiers`: the month's model turns by their session's record tier (`native`, `archive`, `counts`, `history`, `stats`), summed over harnesses (per harness in `Accumulator.month_tier_turns[(harness, month)]`); peak month by turns and by tokens (months after the window are greyed); `split.project` and `split.harness`: per month `[turns, tokens, your prompts]` for the year's top projects (6, by turns) or harnesses (8), the rest in `other`, and `main` = the project or harness with the most of each measure in the month and its share. The page defaults to turns: they count every harness's model work, while tokens are mostly cache reads that grow with context length and some harnesses report none; tokens and your prompts are one click away |
| 6 | Models | turns, tokens and token-reporting turns per model (date and context-size suffixes removed); each quarter's top model by turns |
| 7 | Your craft | skills installed (folders with a SKILL.md under the agents' skill folders); distinct skills loaded; loads (Skill tool calls, `/skill` commands, commands that read a SKILL.md; re-reads of one skill within 10 minutes count once); who picked it: you when your own last prompt (not an agent's brief) named the skill (`/name`, `$name` or the bare name) in a session you talk to, else the agent (a skill a prompt named in a scheduler- or agent-started session counts as the agent's); longest solo run = the longest unattended run (above) after one of your prompts in a session you talk to; runs after a scheduler's prompt, a relayed agent message or a subagent's brief are left out, and the longest run after any prompt is kept beside it as `after_any_prompt` |
| 8 | Agent nesting | sessions and turns per depth; link counts; share of turns at depth ≥ 1 |
| 9 | Projects | label = harness project when the log names one, else the git remote's repository name for the folder (`repo/app` for `apps/`, `packages/`, `services/`, `projects/`, `libs/` folders), else the folder name; "home folder" and "scratch folders" for those; busiest ISO week by tokens and by turns; longest session by turns; main project by turns |
| 10 | Beyond the terminal | plugin results (references/plugins.md) |
| 11 | Harnesses | active hours, time share, sessions, your prompts, turns, tokens, active days, record tiers (native, archive, counts); `sessions_no_prompt` = sessions with model turns but no prompt in the window (many of them suggest the harness's prompts are not being read) |
| 12 | Records | day with most turns; day with most tokens; longest working day (first to last activity on a calendar day); biggest swarm = most depth ≥ 1 sessions open at one moment; most subagents in a day (`most_subagents_day`) = most sessions begun on one local day whose parent link is `provider` (provider subagents) or `spawn-call` (opened by another session's agent-start command), split in `provider` and `spawn_linked`; scheduled runs and unlinked sessions are left out; widest clock span (one session, first to last event); most of your prompts in a day; `long_prompt_p99` = the 99th percentile (linear interpolation) of your measured prompts' character lengths, "1 in 100 of your prompts is longer than N characters", with `words_p99`, `longest_under_cutoff` (the longest measured prompt) and `pasted_documents` (your prompts over 20,000 characters). A percentile replaces the longest prompt because the longest prompts sit at the paste cutoff; `calendar`: every active local day's model turns, tokens and your prompts (the page's day grid, record days ringed) |
| 13 | You vs the world | tokscale.ai rank among listed users for the same dates (binary search over its public pages, 50 rows each); opencode.ai/data typical tokens per model-user week vs your average week (no per-person ranking exists there); busiest/typical month (turns, median of active months); busiest/average week (tokens); consistency = active days / window days; hands-on intensity = your prompts / model turns; `last_30_days`: tokens (by class and harness) for the 30 local days ending on the last day, to set beside a usage dashboard (which may count a rolling 30×24 hours, other machines on the account, or model calls a transcript does not show) |
| 14 | Manners and habits | `basis`; counts in your measured prompts of the word lists below, also per 100 prompts; weekend, public-holiday (US federal by default, `--holidays none`) and 12:00–12:59 prompts and days; early start = 10th percentile of day starts and late finish = 90th percentile of evening ends (night breaks, above), with the median as "typical"; no-break nights |
| 15 | Fun facts | words = Latin words + one per CJK character; pages = words / 500; stack = pages × 0.1 mm; Everests = stack / 8,849 m; typing time = words / 64 wpm |
| 16 | Year in focus | `shifts`: per quarter turns, sessions, subagents, your prompts, share of turns at depth ≥ 1, turns per prompt (all turns / your prompts, `turns_per_prompt_bound: "lower"`), lead harness, top model; `drafts`: rule-based starting notes; `notes`: what the agent wrote |
| 17 | Archetype | references/archetypes.md |
| 18–19 | Poster, spotlight | defaults: four hero numbers, three cards, three top projects; the page stores the user's choices in browser storage |
| 20 | Time split (`time_split`) | your time vs the agents' (below) |

## Built from the aggregate file

`clock.day`, `months.split` and `records.calendar` come from the per-session
aggregate rows (`agent_recap/charts.py`), which `collect` also writes as
`recap-sessions.json.gz`: one row per session with its harness, project label,
kind, depth, starter, first and last activity, totals, and its model turns,
tokens, prompts and your prompts per local day and half-hour (and its model
turns, prompts and your prompts per 15 minutes, `qcells`; and per local day
its model-turn seconds and the words of your prompts and of the replies to
them, `tcells`; the times and word counts of the prompts you typed, `typed`;
and the prompts of yours left out as not typed, by reason, `untyped`). No
prompt text,
paths or native IDs; rows are numbered by start time. It carries every
session's folder label, not only those the page shows, so it is private like
the numbers file. Month bars never name a folder bucket (home folder, scratch
folders, unlabeled folder, Herd runtime) as a month's main project; buckets add
up in one muted part (`bucket`, `bucket_share`), and the poster's default
project chips skip them too. `recap.py rechart` rebuilds these
charts (and the reported usage) from that file without reading logs, and the
monthly totals equal the month series exactly.

## Your time vs theirs (panel 20)

`time_split` comes from the aggregate rows, so `rechart` rebuilds it. Agents'
time is real turn durations from the rows' `tcells`; your time is windows
on the prompts you typed, from the rows' `typed` list
(`time_split_windows`). The page's "Who did the hours" section leads with
your share as a range; the definition, both windows and the prompts left out
sit behind the section's tap.

| Number | Rule |
|---|---|
| A model turn | from what started it (your prompt, an agent's or a scheduler's message, or another input that starts the model: a Claude Code notice or injected message, a Codex `task_started`) to the model's last output line before the next start. Tool calls inside it count; the idle time after it does not. Output before any start runs from its first line. A log that keeps no output time after the start (one timestamp for the whole turn, counts-only tiers, prompt history) gives the turn no length |
| `agent_hours` | the sum of every model turn's length, each session and subagent counted separately, so agents side by side each count. Pauses of 30 minutes or more inside a turn are left out (`pause_hours_left_out`): a session that stopped mid-turn and resumed later, with no new user line, would otherwise count its downtime as one long turn |
| A prompt you typed | one of your prompts (a human prompt in a session you talk to) that was not sent by an agent or a schedule: not marked so by the log (Claude Code `turnOrigin` scheduled, peer or task notification, or `promptSource` system); not a comment watcher's delivery ("From the comment watcher", "… wrote on your project page"); not a worker's notice ("Ready for …", "Blocked:", "<ID> ready …", or a note of 120 words or fewer with an Evidence line); not a follow-up or reminder tag; and not an opening (first 160 characters, digits and spacing ignored) repeated 3 or more times in one session, the form scheduled and cron prompts take. Pasted documents (over 20,000 characters) are left out, and where the log names no source, prompts over 300 words (taken as pasted or relayed). Counts-only prompts count as typed, at the average prompt's length. `typed_prompts`; `untyped_prompts.reasons` counts the rest by reason (prompts and words) |
| `you_hours`, `you_hours_low` | your time, measured (`measured: true`): each prompt you typed counts the larger of its typing time at `typing_wpm` (64) and your pause before it (the pause already holds the typing), the time since the agent's last output line in that session, in full when 5 minutes or less (`watching_minutes`: you were watching), else 1 minute (`glance_minutes`: you came back, glanced and typed), also when no earlier output is logged. Each prompt is the span ending when it was sent; overlapping spans merge across sessions, so no minute counts twice. Reading is not counted. `you_hours_low` is typing alone, merged the same way. `you_pauses` counts the prompts by their pause |
| `work_hours` | your hours (typing or pause, the larger) + agent hours |
| `you_work_share_low`, `you_work_share` | **the headline range**: your share with typing alone (the low end) and with the larger of typing and pause. `agents_work_share` and `agents_work_share_high` are the rest. The page keeps one decimal, rounded outward |
| `months[]` | per local calendar month, on the larger of typing and pause: `you_hours` (and `you_hours_low`), `agent_hours`, `you_work_share`, `agents_work_share`. A merged window counts in the month it starts |
| `you_unlogged_hours`, `months[].unlogged_hours` | your hours around prompts that come only from Claude Code's prompt history (typed prompts, no model turns): the agents' turns after them are missing, so those months are hatched "agent work not logged" |
| `agent_hours_per_your_hour` | agent hours / your hours |

An aggregate file with `tcells` but no `typed` list gives turn time beside
typing (64 wpm) and reading (250 wpm) of every prompt of yours
(`time_split_turns`).

The clock-slot fallback (`slot_minutes` 15 from `qcells`, else 30 from
`cells`) counts your hours as slots with one of your prompts and agent-hours as
every session's slots with model turns, and adds the share of active clock
slots with a prompt of yours (`you_share`). By real durations that figure is
left out.

No cells: `no_data` with a reason.

## Categories of work (read from contents)

`projects.work`, `months.split.category` and the poster's default chips come
from `recap.py categories` (SKILL.md, "What you worked on"). Agents read a
digest of each session (title and the opening of its first three prompts,
scrubbed of addresses, links, paths and IDs; identical openings once), one
slice each, and name 6–12 categories; a merge maps every slice's codes to one
list. Each aggregate row then carries `category`.

| Number | Rule |
|---|---|
| A session's category | its digest's category ("read"); else, for a subagent or a session an agent or scheduler started, the category of the latest read session in the same harness and folder whose span (start to end + 5 minutes) holds its start ("inherited"); else "Not read" |
| `work.rows[].share` | the category's model turns / all model turns |
| `work.main` | the category with the most model turns, "Not read", "Unclear" and categories the merge flagged `routine` left out |
| `months.split.category` | as the project split, with the top 8 categories; "Not read", "Unclear" and `routine` categories (self-running scheduled reports and their helper runs) add up in one muted part and are never a month's main or a default poster chip |
| `work.coverage` | sessions and model turns read, inherited and not read |

Folder and repository names stay in `projects.rows` and `months.split.project`
as secondary detail.

## Bounds

A number the logs can only bound carries `"bound": "lower"` (at least) or
`"upper"` (at most) in the numbers file; the page shows `12.3B+` and
`≤ 4.5K` (or "at least" and "up to" in sentences), and a poster that shows
one prints a footnote.

| Bound | Numbers | Why |
|---|---|---|
| Lower | token totals and every token sum (classes, months, weeks, days, models, projects), model turns when archive sessions exist (a quarter's `turns_bound` when that quarter holds archive sessions), the leaderboard rank ("or better"), Gmail counts when Gmail returns a lower bound | some turns come from logs without token counts, and sessions known only from a prompt history have no turns or tokens at all (their days, weeks, months and projects are marked); archive sessions count replies, not every model call |
| Upper | your prompts and everything counted from them: daily pace, months' prompts, a quarter's prompts (`human_prompts_bound`), most prompts in a day, hands-on intensity, skills you named (`loads_by_you`), kind-word counts, weekend/holiday/lunch prompts, words, pages and typing time | an agent's message without a relay header counts as yours |
| Lower (ratio) | turns per prompt in each quarter (`focus.shifts[].turns_per_prompt_bound`) | turns are at least, prompts at most, so their ratio is at least. A ratio of an upper over a lower bound (hands-on intensity) is an upper bound. Ratios of two numbers bounded the same way (cache rate, shares, busiest vs typical month, per-100 rates) have no known direction and carry no mark |

The longest working day's card states when that calendar day had 25 or 23
hours (the clocks changed).

## Word lists (panel 14)

Case-insensitive, whole words; Chinese phrases match anywhere.

- Thank-yous and praise: thank, thanks, thank you, thx, ty, appreciate(d),
  great job/work, nice job/work, well done, good job, awesome, perfect, love
  it, brilliant; 谢谢, 感谢, 多谢, 辛苦了, 太棒了, 很好, 干得好.
- Course corrections: that's wrong, that's not right/what, not what I
  asked/meant/want, you missed/forgot/ignored, don't/do not/stop/never do
  that/this, undo, revert that/this/it, try again, wrong, "instead,", "no,",
  nope, "actually,", I said; 不对, 不是这样, 错了, 别这样, 不要这样, 重新来,
  我说的是.
- Apologies: sorry, apologise/apologize, my bad, my mistake, excuse me,
  pardon; 抱歉, 对不起, 不好意思.

Counts are matches, so one prompt can count twice. They are signals, not a
sentiment model.
