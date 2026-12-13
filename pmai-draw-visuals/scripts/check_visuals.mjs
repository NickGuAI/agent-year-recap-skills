#!/usr/bin/env node
// Check a page drawn with pmai-draw-visuals in a real browser (Playwright +
// Chrome/Chromium).
//
//   NODE_PATH=$(npm root -g) node check_visuals.mjs PAGE.html OUT_DIR [--chrome PATH] [--skip SELECTOR]
//
// At 1440 and 390 px: no network request, no console or page error, no
// sideways scroll; every `main > section` but the skipped one (default
// [data-no-card]) holds a drawing (svg, canvas, a bar, split, meter or ticket) or a no-data mark, one closed card-skip info
// toggle that opens and closes from the keyboard, no .how note in view, and a
// share card whose Download gives a PNG; at 390 px the canvas-only card too
// (window.__pmaiCardFallback). Then the perception checks, one per rule in
// SKILL.md "Principles" (references/principles.md): common_region,
// number_beside_shape, one_colour_per_category, one_focal_figure, peers_alike, hierarchy,
// palette_only, hues_per_chart, marks_labelled, words_per_block,
// chunks_per_section, charts_fit_their_box, no_motion. Saves the whole page and
// every card to OUT_DIR, prints one JSON report, exits 1 when a check fails and
// 2 without Playwright.

import { createRequire } from "node:module";
import { statSync, mkdirSync, readFileSync } from "node:fs";
import { resolve, join } from "node:path";
import { pathToFileURL } from "node:url";

const require = createRequire(import.meta.url);
let playwright;
try { playwright = require("playwright"); } catch (e) {
  console.error("playwright is not installed (npm i -g playwright; run with NODE_PATH=$(npm root -g))");
  process.exit(2);
}
const args = process.argv.slice(2);
const page = resolve(args[0] || "");
const out = resolve(args[1] || ".");
const opt = (name) => { const i = args.indexOf(name); return i >= 0 ? args[i + 1] : undefined; };
const executablePath = opt("--chrome");
const skip = opt("--skip") || "[data-no-card]";
mkdirSync(out, { recursive: true });
const report = { page: page.split("/").pop(), checks: {} };
const WORDS = 25, CHUNKS = 9, HUES = 8;

// The perception checks, run inside the page (see SKILL.md "Principles").
function principles(arg) {
  const { skip, WORDS, CHUNKS, HUES } = arg;
  const V = window.PmaiVisuals || {};
  const pal = new Set((V.palette || []).map((c) => c.toUpperCase()));
  const shown = (n) => !!(n.getClientRects().length && !n.closest("details:not([open])") && getComputedStyle(n).visibility !== "hidden");
  const secs = [...document.querySelectorAll("main > section")].map((s, i) => ({ s, i, name: ((s.querySelector(".eyebrow") || s.querySelector("h2, h1") || {}).textContent || "section " + i).trim() }))
    .filter((x) => !(x.s.matches(skip) || x.s.querySelector(skip)));
  const out = {};
  const box = (n) => n.closest(".card, .panel, .ticket, .note, details");
  // Common region: every drawing sits inside a card or panel.
  out.common_region = secs.flatMap((x) => [...x.s.querySelectorAll("svg.chart, svg.dot-grid, .bars, canvas")].filter((n) => shown(n) && !box(n)).map(() => x.name));
  // Proximity: a printed figure shares its card with its own shape.
  out.number_beside_shape = secs.flatMap((x) => [...x.s.querySelectorAll(".stat-value")].filter(shown).filter((n) => {
    const c = n.closest(".card") || n.closest(".panel");
    return !c || !c.querySelector("svg, canvas, .bar-track, .split, .strip, .ticket, [role=img]");
  }).map((n) => x.name + ": " + n.textContent.trim().slice(0, 30)));
  // Similarity: one colour per category everywhere.
  const fills = {};
  document.querySelectorAll("path[data-band][fill], rect[data-band][fill], circle[data-band][fill]").forEach((n) => { const k = n.getAttribute("data-band"), f = n.getAttribute("fill"); if (f && f !== "transparent" && f !== "none") (fills[k] = fills[k] || new Set()).add(f.toUpperCase()); });
  out.one_colour_per_category = Object.entries(fills).filter(([, v]) => v.size > 1).map(([k, v]) => k + ": " + [...v].join(" "));
  // Figure-ground and hierarchy: one largest figure per section, unless the largest
  // figures are one declared row of peers ([data-peers]: the same kind of fact).
  const size = (n) => parseFloat(getComputedStyle(n).fontSize);
  out.one_focal_figure = secs.filter((x) => {
    const vals = [...x.s.querySelectorAll(".stat-value")].filter(shown);
    if (!vals.length) return false;
    const max = Math.max(...vals.map(size)), top = vals.filter((n) => size(n) >= max - 0.5);
    if (top.length === 1) return false;
    const row = top[0].closest("[data-peers]");
    return !row || top.some((n) => n.closest("[data-peers]") !== row);
  }).map((x) => x.name);
  // Similarity: peers in one row are drawn alike (one figure size).
  out.peers_alike = [...document.querySelectorAll("main [data-peers]")].filter((row) => {
    const z = [...row.querySelectorAll(".stat-value")].filter(shown).map(size);
    return z.length > 1 && Math.max(...z) - Math.min(...z) > 0.5;
  }).map((row) => (row.className || row.tagName).toString().slice(0, 40));
  out.hierarchy = secs.filter((x) => {
    const h = [...x.s.querySelectorAll("h1, h2")].filter(shown);
    if (h.length !== 1) return true;
    const top = parseFloat(getComputedStyle(h[0]).fontSize);
    return [...x.s.querySelectorAll("h3, .stat-value")].filter(shown).some((n) => n.tagName === "H3" && parseFloat(getComputedStyle(n).fontSize) >= top);
  }).map((x) => x.name);
  // Consistency: SVG colours come from the palette (translucent ink, cream, paper, forest allowed).
  const okColour = (c) => !c || /^(none|transparent|currentcolor|inherit)$/i.test(c) || /^url\(/.test(c) || pal.has(c.toUpperCase()) ||
    /^rgba?\(\s*(21,\s*21,\s*21|246,\s*240,\s*228|255,\s*253,\s*248|31,\s*77,\s*58)\b/.test(c);
  const odd = new Set();
  document.querySelectorAll("main svg [fill], main svg [stroke]").forEach((n) => ["fill", "stroke"].forEach((a) => { const c = n.getAttribute(a); if (!okColour(c)) odd.add(c); }));
  out.palette_only = pal.size ? [...odd] : ["window.PmaiVisuals.palette not found"];
  // Visual encoding and Prägnanz: at most HUES colours per chart (neutrals not counted).
  const neutral = new Set(["#151515", "#3D3A35", "#F6F0E4", "#FFFDF8", "#EFE6D6"]);
  out.hues_per_chart = secs.flatMap((x) => [...x.s.querySelectorAll("svg.chart")].filter((svg) => {
    const hues = new Set([...svg.querySelectorAll("[fill]")].map((n) => (n.getAttribute("fill") || "").toUpperCase()).filter((c) => /^#[0-9A-F]{6}$/.test(c) && !neutral.has(c)));
    return hues.size > HUES;
  }).map(() => x.name));
  // Signal-to-noise: every chart names itself and gives its numbers on hover.
  out.marks_labelled = secs.flatMap((x) => [...x.s.querySelectorAll("svg.chart, svg.dot-grid")].filter((svg) => !svg.getAttribute("aria-label") || !svg.querySelector("title")).map(() => x.name));
  // Signal-to-noise and Prägnanz: no visible block of text over WORDS words.
  const blocks = new Map();
  const walker = document.createTreeWalker(document.querySelector("main") || document.body, NodeFilter.SHOW_TEXT);
  for (let t = walker.nextNode(); t; t = walker.nextNode()) {
    let e = t.parentElement;
    if (!e || !shown(e) || e.closest("script, style")) continue;
    while (e.parentElement && getComputedStyle(e).display === "inline" && e.namespaceURI !== "http://www.w3.org/2000/svg") e = e.parentElement;
    const n = (t.textContent.match(/\S*[\p{L}\p{N}]\S*/gu) || []).length;
    if (n) blocks.set(e, (blocks.get(e) || 0) + n);
  }
  out.words_per_block = [...blocks].filter(([, n]) => n > WORDS).map(([e, n]) => n + " words: " + e.textContent.trim().slice(0, 60));
  // Chunking: a section holds at most CHUNKS top-level cards or panels.
  out.chunks_per_section = secs.filter((x) => [...x.s.querySelectorAll(".card, .panel, .ticket")].filter((n) => shown(n) && !n.parentElement.closest(".card, .panel, .ticket")).length > CHUNKS)
    .map((x) => x.name);
  // Good continuation and alignment: a chart never runs past its box.
  out.charts_fit_their_box = secs.flatMap((x) => [...x.s.querySelectorAll("svg.chart")].filter(shown).filter((svg) => {
    const p = svg.parentElement.getBoundingClientRect(), r = svg.getBoundingClientRect();
    return r.width > p.width + 1;
  }).map(() => x.name));
  // Common fate: nothing moves on its own (hover lifts only).
  out.no_motion = (document.getAnimations ? document.getAnimations() : []).filter((a) => a.playState === "running").map((a) => a.constructor.name);
  return out;
}
const ok = (name, pass, detail) => { report.checks[name] = { pass: !!pass, detail }; };
ok("size_under_5mb", statSync(page).size < 5 * 1024 * 1024, `${statSync(page).size} bytes`);

async function cards(p, save) {
  const keys = await p.$$eval("main > section", (l, skip) => l.filter((s) => !(s.matches(skip) || s.querySelector(skip)))
    .map((s) => { const b = s.querySelector(".share"); return b ? b.dataset.card : null; }), skip);
  const failed = [];
  if (keys.some((k) => !k)) failed.push("a section has no share card");
  for (const k of keys.filter(Boolean)) {
    try {
      const [dl] = await Promise.all([p.waitForEvent("download", { timeout: 15000 }), p.click(`.share[data-card="${k}"] [data-act="download"]`)]);
      const file = join(out, `card-${k}-${save}.png`);
      await dl.saveAs(file);
      if (readFileSync(file).subarray(0, 8).toString("hex") !== "89504e470d0a1a0a") failed.push(`${k}: not a PNG`);
    } catch (e) { failed.push(`${k}: ${String(e).split("\n")[0]}`); }
    await p.waitForTimeout(250);
  }
  return { pass: keys.length > 0 && !failed.length, detail: failed.length ? failed : `${keys.length} cards` };
}

const browser = await playwright.chromium.launch({ executablePath, args: ["--no-sandbox"] });
for (const width of [1440, 390]) {
  const ctx = await browser.newContext({ viewport: { width, height: 900 }, acceptDownloads: true, deviceScaleFactor: 1 });
  const p = await ctx.newPage();
  const errors = [], requests = [];
  p.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
  p.on("pageerror", (e) => errors.push(String(e)));
  p.on("request", (r) => { if (!/^(file|data|blob):/.test(r.url())) requests.push(r.url()); });
  await p.goto(pathToFileURL(page).href, { waitUntil: "load" });
  await p.waitForTimeout(600);
  const s = await p.evaluate(() => ({ sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth }));
  ok(`no_sideways_scroll_${width}`, s.sw <= s.cw, s);
  const sec = await p.$$eval("main > section", (l, skip) => l.map((x, i) => {
    const skipped = x.matches(skip) || !!x.querySelector(skip);
    const info = x.querySelectorAll("details.info");
    return { i, skipped, drawn: !!x.querySelector("svg, canvas, .bar-track, .split, .strip, .ticket, [role=img], .nodata"), info: info.length, closed: [...info].every((d) => !d.open && d.classList.contains("card-skip")),
             howShown: [...x.querySelectorAll(".how")].filter((n) => !n.closest("details") && n.getClientRects().length).length };
  }), skip);
  ok(`every_section_drawn_${width}`, sec.every((x) => x.drawn), sec.filter((x) => !x.drawn).map((x) => x.i));
  ok(`one_closed_info_toggle_${width}`, sec.filter((x) => !x.skipped).every((x) => x.info === 1 && x.closed), sec.map((x) => [x.i, x.info, x.closed]));
  ok(`no_how_note_in_view_${width}`, sec.every((x) => !x.howShown), sec.filter((x) => x.howShown).map((x) => x.i));
  const kb = await p.evaluate(() => { const d = document.querySelector("details.info"); return d ? true : false; });
  if (kb) {
    await p.focus("details.info > summary"); await p.keyboard.press("Enter");
    const opened = await p.evaluate(() => document.querySelector("details.info").open);
    await p.keyboard.press("Enter");
    const closed = await p.evaluate(() => !document.querySelector("details.info").open);
    ok(`info_toggle_keyboard_${width}`, opened && closed, { opened, closed });
  }
  const pr = await p.evaluate(principles, { skip, WORDS, CHUNKS, HUES });
  for (const [k, bad] of Object.entries(pr)) ok(`${k}_${width}`, bad.length === 0, bad.length ? bad.slice(0, 8) : "ok");
  await p.screenshot({ path: join(out, `page-${width}.png`), fullPage: true });
  const c = await cards(p, String(width));
  ok(`share_cards_${width}`, c.pass, c.detail);
  if (width === 390) {
    await p.evaluate(() => { window.__pmaiCardFallback = true; });
    const f = await cards(p, "390-fallback");
    await p.evaluate(() => { window.__pmaiCardFallback = false; });
    ok("share_cards_fallback_390", f.pass, f.detail);
  }
  ok(`no_console_errors_${width}`, errors.length === 0, errors.slice(0, 5));
  ok(`no_network_requests_${width}`, requests.length === 0, requests.slice(0, 5));
  await ctx.close();
}
await browser.close();
report.pass = Object.values(report.checks).every((c) => c.pass);
console.log(JSON.stringify(report, null, 2));
process.exit(report.pass ? 0 : 1);
