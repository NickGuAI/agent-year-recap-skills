"""Agent year recap: collect a year of local AI-agent usage and render it.

Package layout (see references/adapters.md and references/plugins.md):

- core.py        normalized records, the accumulator, time windows
- textsignals.py prompt measurements (length, kind words); text is never kept
- projects.py    project labels from working folders and repositories
- adapters/      one module per harness behind the Adapter interface
- plugins/       one module per outside tool behind the Plugin interface
- metrics.py     panel numbers, each with the computation that produced it
- archetypes.py  the archetype set and its rules
- world.py       public leaderboard comparison (read-only GETs)
- render.py      the self-contained HTML page
"""

SCHEMA = "agent-year-recap/1"
