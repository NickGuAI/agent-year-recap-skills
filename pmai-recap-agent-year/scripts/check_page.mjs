#!/usr/bin/env node
// Check a rendered recap page in a real browser (Playwright + Chrome/Chromium).
//
//   NODE_PATH=$(npm root -g) node check_page.mjs PAGE.html OUT_DIR [--chrome /path/to/chrome] [--iframe]
//
// --iframe also loads the page the way a report viewer embeds it: as the
// srcdoc of a same-origin iframe without a sandbox, under a click handler that
// takes over plain links (download links are left alone), and repeats the
// poster download and copy checks inside the frame.
//
// Checks: size under 5 MB; no network request on open; no console error or
// page error; no sideways scroll at 1440 and 390 px; every panel rendered;
// both poster styles download as PNG and copy to the clipboard; a spotlight
// change redraws the poster; every section but the finale has a share card that
// downloads as PNG and copies to the clipboard (1440 and 390 px, and
// inside the iframe with --iframe), and so does the canvas-only fallback card
// (forced at 390 px); the day clock, month bars, calendar and reported
// usage are drawn when the numbers file has them; no visible text block holds
// more than 25 words at 1440 and 390 px (text_blocks_<width>, measured by the
// sibling skill's pmai-check-text-blocks/scripts/textblocks.js); every section
// but the finale has exactly one closed, card-skip info toggle, no .how note
// shows on load, and a toggle opens and closes from the keyboard. Writes
// screenshots (the whole page, the clock, months, records and headline panels,
// one opened info toggle), both posters and every share card
// (card-<name>-<width>.png) to OUT_DIR and prints one JSON report. Exit code 1
// when any check fails.

import { createRequire } from "node:module";
import { statSync, mkdirSync, writeFileSync, readFileSync } from "node:fs";
import { resolve, join, dirname } from "node:path";
import { pathToFileURL, fileURLToPath } from "node:url";

const require = createRequire(import.meta.url);
let playwright;
try { playwright = require("playwright"); } catch (e) {
  console.error("playwright is not installed (npm i -g playwright; run with NODE_PATH=$(npm root -g))");
  process.exit(2);
}

const args = process.argv.slice(2);
const page = resolve(args[0] || "");
const out = resolve(args[1] || ".");
const chromeIdx = args.indexOf("--chrome");
const executablePath = chromeIdx >= 0 ? args[chromeIdx + 1] : undefined;
const iframe = args.includes("--iframe");
mkdirSync(out, { recursive: true });

// The text-block measure lives in its own skill, installed beside this one.
const TEXTBLOCKS = resolve(dirname(fileURLToPath(import.meta.url)), "../../pmai-check-text-blocks/scripts/textblocks.js");
let textBlocksJs = null;
try { textBlocksJs = readFileSync(TEXTBLOCKS, "utf8"); } catch (e) { /* reported as a failed check */ }
const WORD_LIMIT = 25;

const PANELS = ["p-headline", "p-totals", "p-tokens", "p-clock", "p-months", "p-time", "p-models", "p-craft", "p-nesting",
  "p-projects", "p-beyond", "p-harnesses", "p-records", "p-world", "p-manners", "p-fun", "p-focus", "p-archetype",
  "spot-hero", "spot-cards", "spot-projects"];
const report = { page: page.split("/").pop(), checks: {} };
const ok = (name, pass, detail) => { report.checks[name] = { pass: !!pass, detail }; };

// Every share card: present under each section but the finale, downloads as a
// PNG and (when `copy`) hands a PNG to the clipboard. `frame` is the page or the
// iframe's frame; `p` the page that receives the download event.
async function checkCards(frame, p, width, copy, save) {
  const sections = await frame.$$eval("main > section", (l) => l.map((s) => ({
    finale: !!s.querySelector("#poster"), card: (s.querySelector(".share") || {}).dataset ? s.querySelector(".share").dataset.card : null })));
  const keys = sections.filter((x) => !x.finale).map((x) => x.card);
  const missing = keys.filter((k) => !k).length;
  const failed = [];
  for (const k of keys.filter(Boolean)) {
    const sel = `.share[data-card="${k}"]`;
    try {
      const [dl] = await Promise.all([p.waitForEvent("download", { timeout: 15000 }), frame.click(`${sel} [data-act="download"]`)]);
      const file = join(out, `card-${k}-${save}.png`);
      await dl.saveAs(file);
      const head = readFileSync(file).subarray(0, 8).toString("hex");
      if (head !== "89504e470d0a1a0a" || !/\.png$/.test(dl.suggestedFilename())) failed.push(`${k}: download is not a PNG`);
      if (copy) {
        await frame.click(`${sel} [data-act="copy"]`);
        let status = "";
        for (let i = 0; i < 40 && !/^(Copied|Copy was blocked|This browser)/.test(status); i++) { await p.waitForTimeout(100); status = (await frame.textContent(`${sel} .share-status`)) || ""; }
        const handed = await frame.evaluate(() => (window.__clip || []).splice(0));
        const clip = await p.evaluate(async () => { try { const items = await navigator.clipboard.read(); return items.flatMap((i) => i.types); } catch (e) { return []; } });
        const wrote = handed.some((h) => h.type === "image/png" && h.bytes > 1000) || clip.includes("image/png");
        if (!/^Copied/.test(status) || !wrote) failed.push(`${k}: copy (${status})`);
      }
    } catch (e) { failed.push(`${k}: ${String(e).split("\n")[0]}`); }
    await p.waitForTimeout(300);   // rapid back-to-back downloads can be throttled by the browser
  }
  return { pass: keys.length > 0 && !missing && !failed.length,
           detail: failed.length || missing ? { cards: keys.length, missing, failed } : `${keys.length} cards (${copy ? "download and copy" : "download"})` };
}

const size = statSync(page).size;
ok("size_under_5mb", size < 5 * 1024 * 1024, `${size} bytes`);

const browser = await playwright.chromium.launch({ executablePath, args: ["--no-sandbox"] });
const url = pathToFileURL(page).href;
for (const width of [1440, 390]) {
  const ctx = await browser.newContext({ viewport: { width, height: 900 }, acceptDownloads: true, deviceScaleFactor: 1 });
  await ctx.grantPermissions(["clipboard-read", "clipboard-write"]).catch(() => {});
  const p = await ctx.newPage();
  const errors = [];
  const requests = [];
  p.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
  p.on("pageerror", (e) => errors.push(String(e)));
  p.on("request", (r) => { if (!r.url().startsWith("file:") && !r.url().startsWith("data:") && !r.url().startsWith("blob:")) requests.push(r.url()); });
  // Record what the page hands to the clipboard API (file:// pages may not be
  // allowed to read the clipboard back in a headless browser).
  await p.addInitScript(() => {
    window.__clip = [];
    const real = navigator.clipboard && navigator.clipboard.write ? navigator.clipboard.write.bind(navigator.clipboard) : null;
    if (real) navigator.clipboard.write = async (items) => {
      for (const it of items) for (const t of it.types) { const b = await it.getType(t); window.__clip.push({ type: t, bytes: b.size }); }
      return real(items);
    };
  });
  await p.goto(url, { waitUntil: "load" });
  await p.waitForTimeout(800);
  const scroll = await p.evaluate(() => ({ sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth }));
  ok(`no_sideways_scroll_${width}`, scroll.sw <= scroll.cw, scroll);
  const empty = await p.evaluate((ids) => ids.filter((id) => { const e = document.getElementById(id); return !e || !e.innerHTML.trim(); }), PANELS);
  ok(`panels_rendered_${width}`, empty.length === 0, empty.length ? { empty } : `${PANELS.length} panels`);
  // No text blocks: every visible element holds at most WORD_LIMIT words.
  if (textBlocksJs) {
    const tb = await p.evaluate(`${textBlocksJs}\n;textBlocks(${WORD_LIMIT})`);
    ok(`text_blocks_${width}`, tb.over.length === 0, tb.over.length
      ? { limit: WORD_LIMIT, blocks: tb.blocks, over: tb.over.map((o) => `${o.words} words, ${o.tag}${o.cls ? "." + o.cls.split(" ").join(".") : ""}: ${o.text}`) }
      : `${tb.blocks} blocks, largest ${tb.max ? tb.max.words : 0} words (limit ${WORD_LIMIT})`);
  } else ok(`text_blocks_${width}`, false, `textblocks.js not found at ${TEXTBLOCKS} (install pmai-check-text-blocks beside this skill)`);
  // Method notes behind one closed info toggle per section; none shows on load.
  const info = await p.evaluate(() => {
    const bad = [];
    document.querySelectorAll("main > section").forEach((s, i) => {
      if (s.querySelector("#poster")) return;
      const name = ((s.querySelector(".eyebrow") || {}).textContent || `section ${i + 1}`).trim();
      const t = s.querySelectorAll("details.info");
      if (t.length !== 1) { bad.push(`${name}: ${t.length} info toggles`); return; }
      if (t[0].open) bad.push(`${name}: info toggle open on load`);
      if (!t[0].classList.contains("card-skip")) bad.push(`${name}: info toggle is not card-skip`);
      if (!t[0].querySelector(":scope > summary")) bad.push(`${name}: info toggle has no summary`);
    });
    const shown = [...document.querySelectorAll(".how")].filter((n) => [...n.getClientRects()].some((r) => r.width > 1 && r.height > 1) &&
      (!n.checkVisibility || n.checkVisibility({ opacityProperty: true, visibilityProperty: true })));
    shown.forEach((n) => bad.push(`.how visible: ${n.textContent.trim().slice(0, 60)}`));
    return bad;
  });
  ok(`info_toggles_${width}`, info.length === 0, info.length ? info : "one closed info toggle per section; no .how visible");
  await p.screenshot({ path: join(out, `page-${width}.png`), fullPage: true });
  // A toggle opens and closes from the keyboard (saved open: info-open-<width>.png).
  try {
    const sum = await p.$("main > section .section-head > details.info > summary");
    await sum.focus();
    await p.keyboard.press("Enter");
    const opened = await sum.evaluate((s) => s.parentElement.open);
    const sec = await sum.evaluateHandle((s) => s.closest("section"));
    await sec.asElement().screenshot({ path: join(out, `info-open-${width}.png`) });
    await p.keyboard.press("Enter");
    const closed = await sum.evaluate((s) => !s.parentElement.open);
    ok(`info_toggle_keyboard_${width}`, opened && closed, { opened, closed });
  } catch (e) { ok(`info_toggle_keyboard_${width}`, false, String(e).split("\n")[0]); }
  // The day clock, the month bars and the calendar: drawn, and saved one by one.
  const charts = await p.evaluate(() => ({
    clock_wedges: document.querySelectorAll("#p-clock svg.clock-dial path").length,
    month_bars: document.querySelectorAll("#p-months .month-chart svg rect").length,
    calendar_days: document.querySelectorAll("#p-records .cal-box svg rect").length,
    reported: !!document.querySelector("#p-headline .reported-bar"),
  }));
  const hasDay = await p.evaluate(() => { const d = JSON.parse(document.getElementById("recap-data").textContent).panels; return {
    day: !!(d.clock && d.clock.day && d.clock.day.status === "ok"), split: !!(d.months && d.months.split && d.months.split.project && d.months.split.project.status === "ok"),
    cal: !!(d.records && d.records.calendar && d.records.calendar.status === "ok"), rep: !!(d.headline && d.headline.tokens_reported) }; });
  ok(`charts_drawn_${width}`, (!hasDay.day || charts.clock_wedges > 0) && (!hasDay.split || charts.month_bars > 0) &&
    (!hasDay.cal || charts.calendar_days > 0) && (!hasDay.rep || charts.reported), charts);
  for (const [id, name] of [["#p-clock", "clock"], ["#p-months", "months"], ["#p-records", "records"], ["#p-headline", "headline"]]) {
    const elh = await p.$(id);
    if (elh) await elh.screenshot({ path: join(out, `${name}-${width}.png`) });
  }

  if (width === 1440) try {
    p.setDefaultTimeout(8000);
    const hash = () => p.evaluate(() => { const d = document.getElementById("poster").toDataURL(); let h = 0; for (let i = 0; i < d.length; i += 97) h = (h * 31 + d.charCodeAt(i)) | 0; return h; });
    for (const style of ["editorial", "badge"]) {
      await p.click(`#poster-style button[data-style="${style}"]`);
      await p.waitForTimeout(150);
      const [dl] = await Promise.all([p.waitForEvent("download"), p.click("#btn-download")]);
      const file = join(out, `poster-${style}.png`);
      await dl.saveAs(file);
      const head = readFileSync(file).subarray(0, 8).toString("hex");
      ok(`download_${style}`, head === "89504e470d0a1a0a", `${dl.suggestedFilename()} (${statSync(file).size} bytes)`);
      await p.click("#btn-copy");
      await p.waitForTimeout(400);
      const clip = await p.evaluate(async () => {
        try { const items = await navigator.clipboard.read(); return items.flatMap((i) => i.types); } catch (e) { return ["read-back:" + e.name]; }
      });
      const handed = await p.evaluate(() => window.__clip.splice(0));
      const status = await p.textContent("#poster-status");
      const wrote = handed.some((h) => h.type === "image/png" && h.bytes > 1000) && /^Copied/.test(status || "");
      ok(`copy_${style}`, clip.includes("image/png") || wrote, { handed_to_clipboard: handed, read_back: clip, status });
    }
    const before = await hash();
    const box = await p.$("#spot-hero input:not(:checked)");
    if (box) await box.click();
    await p.waitForTimeout(150);
    const afterHero = await hash();
    const proj = await p.$("#spot-projects input");
    if (proj) await proj.click();
    await p.waitForTimeout(150);
    const afterProj = await hash();
    ok("spotlight_changes_poster", before !== afterHero && afterHero !== afterProj, { before, afterHero, afterProj });
    await p.screenshot({ path: join(out, "studio-1440.png"), clip: await (await p.$("#poster")).boundingBox().then((b) => ({ x: 0, y: Math.max(0, b.y - 120), width: 1440, height: Math.min(1300, b.height + 240) })) });
  } catch (e) {
    ok("poster_interactions", false, String(e).split("\n")[0]);
  }
  const cards = await checkCards(p, p, width, true, String(width));
  ok(`share_cards_${width}`, cards.pass, cards.detail);
  if (width === 390) {
    // the canvas-only card a browser gets when it will not export the
    // foreignObject drawing (Safari can refuse it): forced here, every card
    await p.evaluate(() => { window.__recapCardFallback = true; });
    const plain = await checkCards(p, p, width, true, "390-fallback");
    await p.evaluate(() => { window.__recapCardFallback = false; });
    ok("share_cards_fallback_390", plain.pass, plain.detail);
  }
  ok(`no_console_errors_${width}`, errors.length === 0, errors.slice(0, 5));
  ok(`no_network_requests_${width}`, requests.length === 0, requests.slice(0, 5));
  await ctx.close();
}
if (iframe) {
  const html = readFileSync(page, "utf8");
  const host = join(out, "iframe-host.html");
  writeFileSync(host, "<!doctype html><meta charset=utf-8><title>host</title><style>body{margin:0}iframe{width:100%;height:100vh;border:0}</style>" +
    "<iframe id=f title=report></iframe><script>var f=document.getElementById('f');" +
    "f.addEventListener('load',function(){f.contentDocument.addEventListener('click',function(e){var a=e.target.closest&&e.target.closest('a[href]');" +
    "if(!a||a.hasAttribute('download'))return;e.preventDefault();});});f.srcdoc=" + JSON.stringify(html).replace(/</g, "\\u003c") + ";</script>");
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, acceptDownloads: true });
  await ctx.grantPermissions(["clipboard-read", "clipboard-write"]).catch(() => {});
  const p = await ctx.newPage();
  const errors = [];
  p.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
  p.on("pageerror", (e) => errors.push(String(e)));
  p.setDefaultTimeout(8000);
  try {
    await p.goto(pathToFileURL(host).href, { waitUntil: "load" });
    const frame = await (await p.waitForSelector("#f")).contentFrame();
    await frame.waitForSelector("#btn-download");
    await p.waitForTimeout(800);
    for (const style of ["editorial", "badge"]) {
      await frame.click(`#poster-style button[data-style="${style}"]`);
      const [dl] = await Promise.all([p.waitForEvent("download"), frame.click("#btn-download")]);
      ok(`iframe_download_${style}`, /\.png$/.test(dl.suggestedFilename()), dl.suggestedFilename());
      await frame.click("#btn-copy");
      await p.waitForTimeout(400);
      const status = await frame.textContent("#poster-status");
      const clip = await p.evaluate(async () => {
        try { const items = await navigator.clipboard.read(); return items.flatMap((i) => i.types); } catch (e) { return ["read-back:" + e.name]; }
      });
      ok(`iframe_copy_${style}`, /^Copied/.test(status || "") && clip.includes("image/png"), { status, read_back: clip });
    }
    const cards = await checkCards(frame, p, 1440, true, "iframe");
    ok("iframe_share_cards", cards.pass, cards.detail);
  } catch (e) {
    ok("iframe_interactions", false, String(e).split("\n")[0]);
  }
  ok("iframe_no_console_errors", errors.length === 0, errors.slice(0, 5));
  await ctx.close();
}
await browser.close();
report.pass = Object.values(report.checks).every((c) => c.pass);
writeFileSync(join(out, "page-check.json"), JSON.stringify(report, null, 1));
console.log(JSON.stringify(report, null, 1));
process.exit(report.pass ? 0 : 1);
