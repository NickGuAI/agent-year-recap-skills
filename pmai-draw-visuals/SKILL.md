---
name: pmai-draw-visuals
description: >
  Use when any page or report (a recap, a status report, a dashboard, a
  one-off explainer) should show its data as pictures in the PMAI Dopamine
  style: bars, rings, a 24-hour dial, a river of categories over time, a
  waffle, dot grids, a calendar, canvas shapes and tickets for a poster,
  method notes behind one tap per section, and a share card (Copy, Download
  as PNG) for every section, inlined into one offline HTML file. The rules
  come from perception research (Gestalt grouping, hierarchy, encoding) and
  each has a browser check. One operation: draw visuals from data. Not for
  collecting or computing the data, or for publishing or hosting the page.
CAD: 0
uses: []
user-invocable: true
argument-hint: "example --out PAGE.html"
---

# Draw PMAI Dopamine visuals

## Goal

Draw a page's data so that its structure is seen before anything is read.
Each number sits beside its own shape, groups look like groups, one figure
per section leads, method notes are one tap away, and each section can be
shared as an image. The page stays one local file that makes no network
request.

## When to use

- Any agent or Commander writing a page or report for a person: a year
  recap, a weekly status page, a metrics report, a decision page with
  numbers, an explainer with a chart.
- A section with data needs a chart, a share, a count, a timeline or a
  ranking drawn, not printed.
- The page must work offline, as one file, and its sections must be
  shareable as images.

The calling skill owns its data and its sections; this skill owns how they
are drawn and checked.

## Run

```bash
SKILL=~/.claude/skills/pmai-draw-visuals
python3 $SKILL/scripts/pmai_visuals.py example --out "$OUT/example.html"   # the made-up example page
NODE_PATH=$(npm root -g) node $SKILL/scripts/check_visuals.mjs PAGE.html "$OUT/shots" [--chrome PATH] [--skip SELECTOR]
```

A skill that writes its own page inlines the library:

```python
sys.path.insert(0, str(Path(SKILL) / "scripts"))
import pmai_visuals
styles = pmai_visuals.styles()      # @font-face (fonts as base64) + visuals.css, first in <style>
script = pmai_visuals.script()      # visuals.js, in a <script> before the page's own
data = pmai_visuals.json_for_script(numbers)   # for <script type="application/json">
```

The page's own script then draws with `window.PmaiVisuals` (below, `V`).
`examples/` is a complete page to copy: `example.html` (the skeleton),
`example.js` (every visual), `example-data.json` (made-up data).
Requirements: Python 3.9; for the check, Node 18+ with Playwright and Chrome
or Chromium.

## Inputs and outputs

**Page skeleton.** One wrapper element with a page class (`pv-page` by
default) around `<main>`. Each `main > section` holds a `.rail`, then a
`.section-head` (an `.eyebrow`, one `h2`, optionally one short `p`), then
cards (`.card`) or panels (`.panel`). A section that is itself an image (a
poster) carries `data-no-card`. `data-band="sand|saffron|forest|tomato"` on a
section sets its band colour.

**Data in, element out:**

| Visual | Call | Data | Returns |
|---|---|---|---|
| Figure | `V.stat(label, value, note, cls)` | text; `cls: "small"` for a figure that is not the section's main one | HTML |
| Bars, horizontal | `V.bars(rows)` | `[{name, value, label, color}]`; the first is the lead | HTML |
| Bars, vertical | `V.svgBars(values, labels, {hatched, muted, every, short, aria, bounds, notes})` | numbers; the peak is tomato, hatched = partial data | SVG |
| Ring | `V.ring(f, {label, tip, color, attrs, arcAttrs})` | a share from 0 to 1 | SVG |
| 24-hour dial | `V.dial(slots, {cls, label, outlinePeak, shade})` | `[{name, value, tip, parts: [{value, color, min, show, attrs}]}]`; slots round the day, parts stacked outwards | SVG |
| River | `V.river(bands, months, {width, unit, measure, hatch, cls, label})` | `[{name, color, v: [one value per step], muted}]`, banks first; across from 640 px, top to bottom below; names set inside the bands | SVG |
| Waffle | `V.waffle(groups, width, {cls, label})` | `[{name, value, color, muted}]`; 100 squares by largest remainder | SVG |
| Dot grid and key | `V.dotGrid(kind, total, on, cols, colors, tips)`, `V.gridKey(items, row)` | a count and how many are "on" (fractions allowed) | SVG, HTML |
| Calendar | `V.calendar(days, {year, from, to, width, unit, marks, legend, markLabel})` | `[[iso date, value]]`; five shades by quintile; marked days ringed | SVG |
| Canvas | `K = V.canvasKit(ctx)`: `K.river`, `K.dial`, `K.shape({kind: "bars"|"ring"|"dots"}, …)`, `K.ticket(label, value, …, icon)`, `K.put`, `K.fit`, `K.pill`, `K.rr`, `K.sector` | the same data, for a poster or card | draws |
| Method notes | `V.how(text)` anywhere, a block with class `info-note`, then `V.infoToggles({skip})` once | text | moves them behind one closed toggle per section |
| Share cards | `V.shareCards({kicker, mark, who, line, file, name, pageClass, skip, forcePlain})` once | the page's sections | a Copy and Download bar per section; PNG on click |
| Helpers | `V.int`, `V.big`, `V.pct`, `V.bnd`, `V.day`, `V.hour`, `V.esc`, `V.safe(id, fn)`, `V.onWidth(box, draw)`, `V.watchWidth`, `V.segButtons`, `V.wireSeg`, `V.svgEl`, `V.tip`, `V.svgText`, `V.colors`, `V.series`, `V.tones`, `V.palette` | | |

SVG charts are drawn at their box's real width and redrawn when it changes
(`V.onWidth`), so text keeps its size on a phone. A number carrying
`bound: "lower"` shows as `12.3B+`, and `"upper"` as `≤ 4.5K` (`V.bnd`).

**Out:** the caller writes one HTML file. The check prints a JSON report and
saves `page-<width>.png` and `card-<section>-<width>.png` to its folder.

## Principles

People see grouping, order and emphasis before they read. The aim is that
what the reader takes in matches how the information is really structured.
First write down the groups, the one main figure and the order (the semantic
structure). Then draw them with these rules. Then run the checks, and last
read the page with every sentence blacked out. The research behind each row,
with its sources, is in [references/principles.md](references/principles.md).

| Principle | Drawing rule | Check (`check_visuals.mjs`) |
|---|---|---|
| Proximity | A number sits beside its own shape in the same card; space between groups is larger than space inside them | `number_beside_shape` |
| Common region | Every chart, bar list and canvas sits inside a card or panel; one idea per card | `common_region` |
| Similarity | One colour per category everywhere on the page; peers (the same kind of fact) are drawn alike, in a row marked `data-peers` | `one_colour_per_category`, `peers_alike` |
| Connectedness | Steps, flows and levels are joined (a river, a timeline, a ladder), not scattered tiles | review |
| Good continuation | Time runs left to right (top to bottom under 640 px) and in order; everything sits on the rail and grid | `charts_fit_their_box`, `no_sideways_scroll` |
| Closure | Icons are minimal outlines; missing data keeps its place with a `V.nodata` mark (a saffron bar and the short reason) where the shape would be, never a gap | `every_section_drawn` (a no-data mark counts), review |
| Figure–ground | One focal figure per section, the largest; other figures are `small`, and muted series recede (sand or grey, dashed) | `one_focal_figure` |
| Common fate | Marks that belong together change together on a toggle; nothing moves on its own, and hover lifts stop under reduced motion | `no_motion` |
| Prägnanz | The simplest reading: one chart per question, no 3D, no second axis, at most 8 hues in a chart | `hues_per_chart` |
| Visual hierarchy | Heading, then the main figure, then the chart, the labels and the notes, ranked by size, weight and contrast; one `h2` per section | `hierarchy`, `one_focal_figure` |
| Alignment | One rail and grid; a chart fills its box and never runs past it | `charts_fit_their_box` |
| Chunking | One idea per section, at most 9 cards or panels | `chunks_per_section` |
| Consistency | The same components throughout, and colours only from `V.palette` (translucent ink, cream, paper and forest allowed) | `palette_only` |
| Progressive disclosure | Method notes and long reasons go through `V.how` or `.info-note`, behind one closed "How it's counted" toggle per section; share cards never show it | `one_closed_info_toggle`, `no_how_note_in_view`, `info_toggle_keyboard` |
| Visual encoding | Quantity by position or length first (bars, rivers, dot counts); angle or area only for a part of a whole (ring, waffle); colour for category or one highlight; shades only where position already carries meaning (a calendar) | `hues_per_chart`, review |
| Signal-to-noise | No decoration without data; no visible block of text over 25 words; every chart names itself and gives its numbers on hover | `words_per_block`, `marks_labelled` |

"Review" rows have no mechanical check. Confirm them by eye at 1440 and 390
px before handing the page over.

Two more rules hold for every page:

- The canvas-only share card reads only headings, `.panel` > `.stat-label` +
  `.stat-value`, `.bar-row` and `[data-card-row]` (label) with
  `data-card-value`. A number that lives only inside an SVG also gets one of
  these, or the card a browser draws without SVG export loses it.
- Canvas text goes through `K.put` (fit, then ellipsis).

## Share cards

Each section's card is the section as laid out at the current width, drawn
through an SVG `foreignObject` with the page's own CSS and inlined fonts (no
network; works in a same-origin iframe), and framed on a canvas: `kicker` and
`mark` above, `who(name)` and `line` in a forest footer, saved as
`file(key)`, at most 2x pixels and 15,000 px tall. `name(sec)` may name a
section; otherwise its eyebrow does. Anything marked `card-skip` stays on the
page but not on the card. A browser that refuses to export the drawing
(Safari can) gets a canvas-only card with the section's title, figures and
bars; `forcePlain()` (by default `window.__pmaiCardFallback`) forces it.

## Acceptance criteria

1. `python3 scripts/pmai_visuals.py example --out PAGE` writes the example
   page: under 5 MB, and no `http` or `https` reference except the SVG and
   XHTML namespaces.
2. `node scripts/check_visuals.mjs PAGE SHOTS` prints `"pass": true` at 1440
   and 390 px. It checks no network request, no console error, no sideways
   scroll, every section drawn, the info toggles, every share card
   downloading as PNG (and the canvas-only fallback at 390), and every
   principle check above.
3. Tests: `python3 -m unittest discover -s tests -p 'test_*.py'` passes. The
   browser tests skip, saying so, without Node, Playwright or Chrome.

## Boundaries

- Draws only. The data comes from the caller; nothing is collected,
  computed, uploaded or published. The page is a local file the caller
  writes. Hosting it, if anyone wants to, is outside this skill.
- No network request when the page opens; fonts are inlined.
- No personal information in the skill; the example's data is made up.

## Fonts

Embedded as base64 so the page works offline. Both are SIL Open Font License
1.1, which allows embedding; the licence texts ship beside the files.

| File | Family, axes | Source | SHA-256 |
|---|---|---|---|
| `assets/fonts/BricolageGrotesque-Variable-latin.woff2` | Bricolage Grotesque, opsz 12–96, wght 200–800 (Latin) | Google Fonts | `c85c2f55d133d94342abacbf91eaff0c57422b626e2f62c34bdd45b3c19c16a5` |
| `assets/fonts/Inter-Variable-latin.woff2` | Inter 4.001, wght 100–900 (Latin) | Google Fonts | `7607354f1c7c3affaa83d5efbc70b35528d5f4a9d2976f5537c21a5ffc9caa90` |
| `assets/fonts/BricolageGrotesque-OFL.txt`, `assets/fonts/Inter-OFL.txt` | licences | google/fonts repository | |

Chinese and other non-Latin text falls back to system fonts (Noto Sans SC,
PingFang SC, Microsoft YaHei), as the font stacks in `assets/visuals.css`
specify.

## Known failure modes

- A pattern fill referenced as `url(#id)` breaks under a host page's `<base>`,
  so hatching is drawn as plain lines (`V.hatchLines`).
- Parts drawn before the resize batch exists need `V.watchWidth`, which
  listens on its own.
- One panel's bad data must not blank the rest. Draw each panel through
  `V.safe(id, fn)`, which logs the error so the page check fails.
- A row of same-kind figures at one size is right (Similarity). Without
  `data-peers` it reads to the check as a section with no main figure.
- The canvas-only card has not been seen in WebKit itself, because
  Playwright's WebKit needs system libraries some hosts lack. In Chrome the
  fallback is forced and checked.

## References

- [references/principles.md](references/principles.md): the perception and
  information-design research behind each rule, with its sources. Load when
  choosing how to draw something new.
- `assets/visuals.js`: the library (`window.PmaiVisuals`). `assets/visuals.css`:
  the PMAI Dopamine tokens, bands, panels, charts, share cards and info
  toggles.
- `examples/`: the made-up example's skeleton, script and data.
