# Design: PMAI Dopamine on the recap page

Load when changing the page's look or answering a question about it.

The page follows the PMAI Dopamine design system: cream paper, 2px ink
outlines, hard offset shadows without blur, and three accents used on
purpose. The tokens, bands, panels, charts, share cards, info toggles and the
two fonts come from [pmai-draw-visuals](../../pmai-draw-visuals/SKILL.md)
(`assets/visuals.css`, `assets/visuals.js`, inlined first);
`assets/recap.css` and `assets/recap.js` hold only this page's panels and
poster. Components use the semantic slots only.

| Rule from the system | On this page |
|---|---|
| Warm, never black | Cream page, paper cards, forest footer; ink only for lines, text, shadows and small pills |
| Bands carry the rhythm | Sand for craft and nesting, saffron for the year in focus (the big idea), forest for the archetype, tomato for the poster (the last call to action) |
| Metric panels are flat and dashed; only clickable things move | Stat tiles are dashed and still; spotlight chips and the copy/download buttons lift 2px on hover; nothing moves under reduced motion |
| Tomato text is large-only; saffron is never text on light | Peak bars and the lead bar are tomato fills; saffron is the date stub of record tickets, the highlight bar and selected chips |
| Short headings, sentence case | One-to-three-word section heads; uppercase only through eyebrow and label styles |
| Real numbers only | Every figure comes from the numbers file; estimates and gaps are labelled |
| Pictures first, few words | Each section is a chart, meter, tickets or tiles with short labels; no visible element holds more than 25 words (`check_page.mjs`, `text_blocks_<width>`). Method notes (`how(...)`), the section head's description and the hero's coverage line sit behind one closed "How it's counted" toggle per section (`details.info card-skip`, a paper pill with a saffron "i", in the section head; the hero's and the archetype's in their `.info-slot`), never on a share card. A note already inside its own `<details>` stays there. The footer shows one line, the rest behind "About this page"; the poster's description is the canvas's accessible name, not a paragraph; a long no-data reason shows its first clause |

Charts (drawn as inline SVG at the box's own width, so text keeps its size on
a phone, and redrawn when the width changes; every mark has a tooltip with its
number, and every chart has the numbers beside or below it in text):

| Chart | Form | Colours |
|---|---|---|
| Day clock | 24-hour dial, 00:00 at the top, 48 half-hour wedges from a paper hub; toggle conversations or your prompts; busiest half-hours as bars beside it | tomato = sessions you talk to, forest = agent- or scheduler-started, sand = 18:00–06:00 band; the peak wedge has an ink outline |
| Months | one stacked bar per month, Jan to Dec, split by project or harness; the main one named above each bar (rotated) and listed below with its share; toggles turns, tokens, your prompts | top series tomato, forest, saffron, ink, lift, deep, then two muted tones; other = sand; hatched months keep their coverage meaning |
| Work river | one smooth band per category of work, Jan to Dec along the flow (top to bottom under 640 px), thickness = that month's turns or your prompts; the biggest band in the middle, each named inside at its widest clear stretch; a 100-square waffle and a key give the year's share | categories in the month chart's colours; other work = sand; routines, Not read and Unclear one grey dashed band at the bank (squares and key rows grey too), never an accent; hatched months keep their coverage meaning |
| Calendar | one square per day, Monday rows; two halves of the year under 640 px | five forest steps by quintile of active days; record days ringed in tomato |
| Measured vs reported (`--reported-display separate`) | one split bar; with `merged` there is no bar, only the one total | forest = measured, saffron stripes = reported (never solid, so it never reads as measured) |
| Year in focus | one column per quarter (rows under 560 px, on a dashed timeline), height = model turns, split agent-started vs you-started; the multiplier between quarters in an ink pill (`+` = at least, `~` = from two bounds); each quarter's top model and lead harness as chips; four Q1-to-last tiles with a sparkline (turns per prompt, subagents, your prompts, agent-started share); the notes as moment cards (title, big figure, label; sentence and cites behind a tap) | forest = agent-started, tomato = you started; saffron quarter badges and highlight bar under each moment's figure |
| Rank strip, week bars, working day, per-100 bars | pill tracks and bar rows from the kit | forest fill, tomato marker |

Share cards (`V.shareCards` in pmai-draw-visuals): every section but the
finale ends with "Share this card", Copy and Download. The card is the section as laid out at the current width (its
toggles and its info toggle hidden), drawn through an SVG
foreignObject with the page's own CSS and inline fonts, so it needs no network
and works inside a same-origin iframe; a canvas frames it in cream with an ink
border, "AGENT YEAR RECAP" and the year in tomato above, and a forest footer
with the owner's name, the year, the section and the window. Files are
`agent-recap-<year>-<section>.png`; at most 2x pixels and 15,000 px tall.
Anything marked `card-skip` stays on the page but not on the card: the Work
card shows the river, the waffle and the tiles, and leaves out the folder and
repository list (folder names can be personal), the category descriptions and
the method notes, so it is about as tall as the other cards. A browser that refuses to export the foreignObject
drawing (Safari can) gets a canvas-only card instead: the section's title,
its stat tiles, its bar lists and each month's main work, in the same frame;
`check_page.mjs` forces it at 390 px. The canvas-only card has not been seen
in WebKit itself (Playwright's WebKit needs Ubuntu system libraries).

Components reused from the kit: event tickets (records, saffron date stub and
dashed tear line), membership-card radius (the collector-card poster), the
saffron highlight bar (hero year), stickers (archetype, top model, peak hour).

Checked against the live site on 2026-12-11: the token values in the docs are
the values the site serves; the site has no dark mode, so the page is light
only. Arrows are SVG icons because the Latin font subsets lack arrow glyphs.

## Fonts

Inter and Bricolage Grotesque (SIL Open Font License 1.1) ship with
pmai-draw-visuals, with their licences and hashes in its SKILL.md.
