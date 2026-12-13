# Archetypes

Load when the user asks why they got their archetype, or when adding one.
Source of truth: `scripts/agent_recap/archetypes.py`; a test checks this
table lists every archetype.

Each archetype has one rule. Score = your number / the rule's threshold
(1.0 = exactly at it). The highest score of at least 1.0 wins; a tie goes
to the archetype higher in this table. With no rule met you are a Steady
Builder. The page shows the winner, its rule, your number and up to two
runners-up; the numbers file lists every score.

| Archetype | Tagline | Rule |
|---|---|---|
| Agent Fleet Shipper | You run a standing fleet: agents start agents, and the work ships. | At least 40% of model turns ran in sessions an agent started, and (when GitHub is connected) 50+ pull requests merged. |
| Swarm Conductor | Twelve agents at once is a normal afternoon. | At least 12 agent- or scheduler-started sessions ran at the same moment. |
| After Hours | The best ideas show up after 9 pm, and so do you. | At least 30% of your prompts were sent between 21:00 and 03:59. |
| Dawn Patrol | First light, first prompt. | At least 20% of your prompts were sent between 05:00 and 08:59. |
| Marathon Runner | One prompt, hundreds of steps, no hand-holding. | One prompt led to at least 300 model turns before you spoke again. |
| Sprint Shipper | Quiet months, then a month that moves mountains. | Your busiest month had at least 3x the turns of your typical month. |
| Harness Hopper | Right tool, right job, every time. | At least 3 harnesses each took 10% or more of your active time. |
| Skillsmith | You teach your agents a trade, then let them work. | On average 10+ skill loads per active day, across 40+ different skills. |
| Metronome | Show up, every day. | Active on at least 85% of the days in the year so far. |
| Weekend Warrior | Saturdays are for shipping. | At least 35% of your prompts were sent on weekends. |
| Hands-On Pilot | You keep a hand on the wheel. | At least 15 of your own prompts per 100 model turns. |
| Cache Whisperer | Your context is warm before you ask. | Cache reads were at least 95% of input tokens, over 1B+ tokens. |
| Polite Pioneer | Please and thank you, even to a model. | At least 15 thank-yous per 100 prompts. |
| Steady Builder | Consistent, curious, building. | Assigned when no other rule is met. |

Adding one: append an `Archetype` with a rule over a number already in
`metrics.build()` features, add a row here, and cover it in
`tests/test_recap.py`. Keep names playful and rules plain.
