---
name: pmai-check-text-blocks
description: >
  Use when a rendered HTML page must hold no block of visible text over a
  word limit (default 25): measure every visible text block in headless
  Chrome at given window widths and list the blocks over the limit. One
  operation, one tool. Not for judging wording, layout or screenshots, and
  not for text drawn on a canvas.
CAD: 0
uses: []
user-invocable: true
argument-hint: "PAGE [--limit 25] [--widths 1440,390] [--chrome PATH] [--json]"
---

# Check text blocks

## Goal

Say, for one HTML page, whether any visible block of text holds more words
than the limit, at each window width, and name each block that does.

## Run

```bash
SKILL=~/.claude/skills/pmai-check-text-blocks
python3 $SKILL/scripts/check_text_blocks.py PAGE [--limit 25] [--widths 1440,390] [--chrome PATH] [--json]
```

Python 3.9 and Chrome or Chromium, nothing else. Chrome comes from
`--chrome`, then `$CHROME`, then `google-chrome`, `chromium` or
`chromium-browser` on PATH.

| Exit | Meaning |
|------|---------|
| 0 | No visible block over the limit at any width. |
| 1 | At least one block over the limit; each is printed (words, tag, class, first 80 characters). |
| 2 | Not measured: no Chrome, Chrome gave no result, or the page was not the asked width. |

`--json` prints
`{"pass", "limit", "widths": {"1440": {"blocks", "max", "over", "inner_width"}, ...}}`;
`max` and each `over` item are `{words, tag, cls, text}`. `inner_width` is
the page's `innerWidth` and proves the width took effect.

## What it measures

`scripts/textblocks.js` runs in the page (`textBlocks(limit)`):

- Words are grouped by the box that lays them out: the nearest ancestor
  whose display is not `inline` (a paragraph, a table cell, a flex or grid
  item, an inline-block). Inline markup (`strong`, `em`, `a`, `span`) counts
  with its paragraph.
- Inside SVG, each `<text>` element is one block.
- A word counts only when its text has a rendered box: text in a closed
  `<details>`, `display: none`, `visibility: hidden`, zero opacity or a zero
  size does not count. An open `<details>` counts.
- A word is a run without spaces that holds a letter or a digit.
- Text a script writes after load counts: the measure runs after the load
  event, two animation frames and a short wait.

`scripts/check_text_blocks.py` copies the page to a private temporary folder
(with a `<base>` pointing at the page's folder, so relative files still load),
adds the measure before `</body>`, and for each width opens it in headless
Chrome inside an iframe exactly that wide, under a 5-second virtual time
budget. Media queries follow that width. The page itself is not changed.

## Limits

- Text drawn on a `<canvas>`, inside images or in CSS `content` is not seen.
- Text in a cross-origin iframe is not seen.
- Content that appears only after a click, hover or more than about 5 seconds
  of page time is not measured; open it in the page first if it must count.
- Headless Chrome does not always draw animation frames; the measure waits
  100 ms where a frame does not come, so content drawn only inside
  `requestAnimationFrame` may be missing.
- The count is words, not reading time: a 25-word table cell passes.

## Acceptance criteria

1. On a page whose visible blocks all hold 25 words or fewer, the script
   exits 0 and prints `pass`; with one 30-word paragraph it exits 1 and names
   that paragraph.
2. With `--json`, each width's `inner_width` equals the asked width.
3. Tests: `python3 -m unittest discover -s tests -p 'test_*.py'` passes (it
   skips, saying so, when no Chrome is found).

## References

- `scripts/textblocks.js`: the in-browser measure; other checkers (a
  Playwright page check, for example) load it by path and call
  `textBlocks(limit)`.
