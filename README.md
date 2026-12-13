# Agent year recap skills

Four agent skills that turn a year of local AI-agent logs into one offline HTML recap page, with a share card per section and a poster.

<img src="sample/collector-card.png" width="360" alt="Sample poster card: a 24-hour activity dial, the year's archetype and token total, a river of work categories by month, and rings for prompts, model turns and the longest solo run">

## The skills

| Skill | CAD | What it does |
|---|---|---|
| `pmai-recap-agent-year/` | 1 | Reads a year of local agent logs and writes the recap page and its numbers files. Start here. |
| `pmai-draw-visuals/` | 0 | Draws bars, rings, a day dial, a river, a waffle, dot grids, a calendar, poster tickets and share cards from data into one offline HTML page. |
| `pmai-check-text-blocks/` | 0 | Counts the visible words in each layout box of a page in headless Chrome. |
| `pmai-scan-privacy/` | 0 | Scans output files for paths, emails, IDs, secret-shaped tokens and listed private strings. Prints counts, never the matches. |

The recap reads Claude Code, Codex, Gemini CLI, Antigravity, OpenCode, DSH and Grok Build logs, plus an optional session archive. Optional plugins add GitHub (`gh`) and Google Workspace (`gog`) numbers.

## How they fit

```text
pmai-recap-agent-year        CAD 1
 ├─ pmai-draw-visuals        CAD 0
 ├─ pmai-check-text-blocks   CAD 0
 └─ pmai-scan-privacy        CAD 0
```

CAD is Composition-Abstraction Depth. A CAD 0 skill does one operation and uses no other skill. A skill that uses others is 1 + the highest level it uses.

## Setup

Copy the four folders side by side into your agent's skills directory, for example `~/.claude/skills/` for Claude Code or `~/.codex/skills/` for Codex. Each folder's `SKILL.md` is the entry point.

```bash
git clone https://github.com/NickGuAI/agent-year-recap-skills.git
cp -R agent-year-recap-skills/pmai-* ~/.claude/skills/
```

## Requirements

- Python 3.9 or later.
- For the page checks: Node 18 or later with Playwright (`npm i -g playwright`), and Chrome or Chromium.
- Optional: `gh` for GitHub numbers, `gog` for Google Workspace numbers, `zstd` for DSH logs and compressed backups.

## Run

Ask your agent for a year recap, or run the steps yourself:

```bash
python3 ~/.claude/skills/pmai-recap-agent-year/scripts/recap.py detect
python3 ~/.claude/skills/pmai-recap-agent-year/scripts/recap.py collect --year 2026 --tz America/New_York --out <folder>
python3 ~/.claude/skills/pmai-recap-agent-year/scripts/recap.py render <folder>/recap-metrics.json --out <folder>/recap-2026.html
```

`detect` lists the logs and plugins found on this machine. The output is a local HTML file plus the numbers files `recap-metrics.json` and `recap-sessions.json.gz`. The skill publishes nothing.

## Privacy

- The skills read local logs read-only and write local files only.
- Nothing is sent anywhere, except a few public leaderboard GET requests when you pass `--world`. Your totals stay on the machine.
- The optional categories step sends short session openings to your agent's own model provider, then deletes its digests.
- `recap-sessions.json.gz` is a private aggregate. Do not share it.
- Run `pmai-scan-privacy` on the page and numbers file before you share them.

## License

MIT. See [LICENSE](LICENSE). The Inter and Bricolage Grotesque fonts in `pmai-draw-visuals` are under the SIL Open Font License.
