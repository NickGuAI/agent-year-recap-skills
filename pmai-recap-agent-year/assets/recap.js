/* Agent year recap page. Reads the embedded numbers and draws every panel,
   then the poster (two styles) on a canvas. No network requests. */
(function () {
  "use strict";
  var DATA = JSON.parse(document.getElementById("recap-data").textContent);
  var P = DATA.panels || {};
  var V = window.PmaiVisuals;
  var C = V.colors;
  var SVGNS = V.svgns;
  var DISPLAY_FONT = V.fonts.display;
  var MON = V.months;

  // ---- drawing: the pmai-draw-visuals skill (window.PmaiVisuals, inlined before this script)
  var val = V.val, int = V.int, big = V.big, bnd = V.bnd, words = V.words, pct = V.pct, plural = V.plural, day = V.day, hour = V.hour,
      esc = V.esc, el = V.el, $ = V.$, nodata = V.nodata, how = V.how, safe = V.safe, stat = V.stat, bars = V.bars,
      segButtons = V.segButtons, wireSeg = V.wireSeg, onWidth = V.onWidth, headsOnWidth = V.watchWidth,
      svgEl = V.svgEl, tip = V.tip, svgText = V.svgText, hatchLines = V.hatchLines, svgBars = V.svgBars,
      dotGrid = V.dotGrid, gridKey = V.gridKey;

  // ---- hero ----------------------------------------------------------------
  var H = P.headline || {};
  function approx(x, text) { return x && x.approx ? "~" + text : text; }
  function reportedSources() {
    var list = ((H.tokens_reported || {}).entries || []).map(function (e) { return e.source; });
    return list.length > 1 ? list.slice(0, -1).join(", ") + " and " + list[list.length - 1] : list[0] || "elsewhere";
  }
  var owner = DATA.owner_label || "";
  var year = DATA.year;
  $("title").innerHTML = (owner ? esc(owner) + "&#8217;s " : "Your ") + '<span class="hl">' + esc(year) + "</span> with agents";
  $("poster-title").textContent = "Your " + year + " poster";
  // Short: signs (+, \u2264) instead of words; what they mean is behind the hero's info toggle.
  var heroLine = "From " + (day(val(H.first_active_date)) ? day(val(H.first_active_date)).label : "the first prompt") + " to " +
    day(DATA.window.to).label + ": " + bnd(H.tokens_total, big(val(H.tokens_total))) + " tokens, " +
    bnd((P.totals || {}).prompts_yours, int(val((P.totals || {}).prompts_yours))) +
    " of your own prompts and " + bnd((P.totals || {}).model_turns, big(val((P.totals || {}).model_turns))) + " model turns" +
    (H.tokens_reported ? ", plus about " + big(val(H.tokens_reported)) + " tokens you reported." : ".");
  $("hero-line").textContent = heroLine;
  var A = P.archetype || {};
  var clock = P.clock || {};
  $("stickers").innerHTML = [
    A.name ? '<span class="sticker">' + esc(A.name) + "</span>" : "",
    val(H.most_used_model) ? '<span class="sticker">' + esc(val(H.most_used_model)) + "</span>" : "",
    clock.peak_hour ? '<span class="sticker">Peak ' + hour(val(clock.peak_hour)) + "</span>" : ""
  ].join("");
  safe("coverage", function () {
    var cov = DATA.coverage || {};
    var line = String(cov.line || "").split(" Missing: ")[0];
    var gaps = cov.gaps || [];
    $("coverage").innerHTML = "<strong>Coverage.</strong> " + esc(line) + (H.tokens_reported ? " Reported usage comes from " + esc(reportedSources()) + "." : "") +
      " <strong>Signs:</strong> + after a number means at least (some logs have no token counts, or hold prompts only); \u2264 means at most (an agent&#8217;s message without a sender header counts as yours)." +
      (DATA.window.partial_year ? " The year is not over: this covers " + esc(DATA.window.from) + " to " + esc(DATA.window.to) + "." : "") +
      (gaps.length ? '<details><summary>What is missing (' + gaps.length + ")</summary><ul>" +
        gaps.map(function (g) { return "<li>" + esc(g) + "</li>"; }).join("") + "</ul>" +
        (cov.backup_hint ? "<p>" + esc(cov.backup_hint) + "</p>" : "") + "</details>" : "") +
      ((cov.sources || []).length ? '<details><summary>What each source added (' + cov.sources.length + ")</summary><ul>" +
        cov.sources.map(function (r) {
          return "<li>" + esc(r.harness) + ", " + esc(r.source) + ": " + int(r.sessions) + " sessions, " + int(r.turns) + " turns, " +
            big(r.tokens) + " tokens</li>";
        }).join("") + "</ul><p>" + esc(cov.sources_how || "") + "</p></details>" : "");
  });

  // 1. Headline as a picture: the year as a strip of weekly tokens with the
  // first active day flagged on it and the token total set against it; the
  // most used model as its share of every model's turns; the daily pace as a
  // row of dots and the active days as a meter of the window. Each figure is a
  // flat .panel (label + value) so the canvas-only card can still read it.
  function headsDayIndex(iso) {
    var y0 = +String(DATA.window.from).slice(0, 4);
    return Math.round((Date.parse(iso + "T00:00:00Z") - Date.UTC(y0, 0, 1)) / 864e5);
  }
  function headsWeeks() {
    var y0 = +String(DATA.window.from).slice(0, 4), cal = (P.records || {}).calendar, i;
    if (cal && cal.status === "ok" && cal.days && cal.days.length) {
      var anyTok = cal.days.some(function (d) { return +d[2] > 0; }), cols = [];
      for (i = 0; i < 52; i++) cols.push({ v: 0, from: new Date(Date.UTC(y0, 0, 1 + i * 7)).toISOString().slice(0, 10) });
      cal.days.forEach(function (d) {
        var k = Math.floor(headsDayIndex(d[0]) / 7);
        if (k >= 0) cols[Math.min(51, k)].v += +(anyTok ? d[2] : d[1]) || 0;
      });
      return { cols: cols, unit: anyTok ? "tokens" : "model turns", per: "week", days: 7 };
    }
    var ser = (P.months || {}).series || [];
    if (!ser.length) return null;
    var tok = ser.some(function (m) { return +m.tokens > 0; });
    return { cols: ser.map(function (m, j) { return { v: +(tok ? m.tokens : m.turns) || 0, from: y0 + "-" + (j < 9 ? "0" : "") + (j + 1) + "-01" }; }),
             unit: tok ? "tokens" : "model turns", per: "month", days: 365 / 12 };
  }
  function headsStrip(holder, flag, wk, width) {
    var narrow = width < 560, L = 2, R = 2, top = 6, h = narrow ? 78 : 112, axis = 22, n = wk.cols.length;
    var bw = (width - L - R) / n, gap = bw > 10 ? 3 : bw > 5 ? 1.5 : 1, base = top + h;
    var max = Math.max.apply(null, wk.cols.map(function (c) { return c.v; }).concat([1]));
    var first = val(H.first_active_date), to = DATA.window.to;
    var svg = svgEl("svg", { width: width, height: base + axis, viewBox: "0 0 " + width + " " + (base + axis), role: "img", "data-heads": "strip",
      "aria-label": wk.unit + " per " + wk.per + ", January to December" + (first ? "; first active day " + day(first).label : "") });
    wk.cols.forEach(function (c, i) {
      var x = L + i * bw + gap / 2, w = Math.max(1, bw - gap), later = c.from > to, bh = c.v ? Math.max(3, h * c.v / max) : 0;
      var lab = (wk.per === "week" ? "Week of " + day(c.from).label : MON[i]) + ": ";
      if (later) tip(svgEl("rect", { x: x.toFixed(1), y: base - 10, width: w.toFixed(1), height: 10, rx: 1.5, fill: "none", stroke: "rgba(21,21,21,0.25)", "stroke-dasharray": "2 2" }, svg), lab + "after the window");
      else if (bh) tip(svgEl("rect", { x: x.toFixed(1), y: (base - bh).toFixed(1), width: w.toFixed(1), height: bh.toFixed(1), rx: Math.min(3, w / 2), fill: C.forest, "data-heads-week": i }, svg), lab + big(c.v) + " " + wk.unit);
      else tip(svgEl("rect", { x: x.toFixed(1), y: base - 2, width: w.toFixed(1), height: 2, fill: "rgba(21,21,21,0.2)" }, svg), lab + "no " + wk.unit);
    });
    svgEl("line", { x1: 0, x2: width, y1: base, y2: base, stroke: C.ink, "stroke-width": 2 }, svg);
    var y0 = +String(DATA.window.from).slice(0, 4);
    MON.forEach(function (m, j) {
      if (narrow && j % 2) return;
      var x = wk.per === "week" ? L + headsDayIndex(new Date(Date.UTC(y0, j, 1)).toISOString().slice(0, 10)) / 7 * bw : L + j * bw;
      svgEl("line", { x1: x.toFixed(1), x2: x.toFixed(1), y1: base, y2: base + 5, stroke: C.ink, "stroke-width": 1.5 }, svg);
      svgText(svg, (x + 2).toFixed(1), base + 18, m, { "font-size": narrow ? 11 : 12, "font-weight": 700, fill: C.soft });
    });
    flag.style.display = "none";
    if (first) {
      var fx = L + Math.max(0, headsDayIndex(first)) / wk.days * bw;
      svgEl("line", { x1: fx.toFixed(1), x2: fx.toFixed(1), y1: 0, y2: base, stroke: C.ink, "stroke-width": 2, "data-heads-flag": first }, svg);
      svgEl("path", { d: "M" + fx.toFixed(1) + " 0 L" + (fx + 14).toFixed(1) + " 6 L" + fx.toFixed(1) + " 12 Z", fill: C.saffron, stroke: C.ink, "stroke-width": 1.5 }, svg);
      tip(svgEl("circle", { cx: fx.toFixed(1), cy: base, r: 5, fill: C.tomato, stroke: C.ink, "stroke-width": 2 }, svg), "First active day: " + day(first).label);
      flag.style.display = "";
      var right = fx > width * 0.62;
      flag.style.left = (right ? fx - 6 : fx + 18).toFixed(1) + "px";
      flag.style.transform = right ? "translateX(-100%)" : "none";
      flag.style.textAlign = right ? "right" : "left";
    }
    holder.innerHTML = "";
    holder.appendChild(svg);
  }
  function headsModelBar(width) {
    var top = val(H.most_used_model), topTurns = +(H.most_used_model || {}).turns || 0;
    var rows = ((P.models || {}).rows || []).filter(function (r) { return +r.turns > 0; }).map(function (r) { return { m: r.model, t: +r.turns }; });
    var total = rows.reduce(function (s, r) { return s + r.t; }, 0);
    if (!rows.length || total < topTurns || !rows.some(function (r) { return r.m === top; })) {
      var all = Math.max(topTurns, +val((P.totals || {}).model_turns) || 0);
      rows = [{ m: top, t: topTurns }].concat(all > topTurns ? [{ m: "other models", t: all - topTurns }] : []);
      total = all || 1;
    } else {
      var everyTurn = +val((P.totals || {}).model_turns) || 0;   // models past the listed rows
      if (everyTurn > total) { rows.push({ m: "other models", t: everyTurn - total }); total = everyTurn; }
    }
    rows.sort(function (a, b) { return (b.m === top) - (a.m === top) || b.t - a.t; });
    var hgt = 30, svg = svgEl("svg", { width: width, height: hgt, viewBox: "0 0 " + width + " " + hgt, role: "img", "data-heads": "model-share",
      "aria-label": (top || "the most used model") + ": " + int(topTurns) + " model turns of " + int(total) });
    var x = 0, tones = [C.sand, "#D9E3DC"];
    rows.forEach(function (r, i) {
      var w = width * r.t / total;
      if (w < 0.5) return;
      tip(svgEl("rect", { x: x.toFixed(1), y: 0, width: Math.max(0.5, w - (i < rows.length - 1 ? 2 : 0)).toFixed(1), height: hgt, rx: 4,
        fill: i === 0 ? C.tomato : tones[i % 2], stroke: i === 0 ? C.ink : "rgba(21,21,21,0.25)", "stroke-width": i === 0 ? 2 : 1, "data-heads-model": i === 0 ? "top" : "other" }, svg),
        r.m + ": " + int(r.t) + " model turns");
      x += w;
    });
    return svg;
  }
  function headsDots(count, width, cls, title) {
    var r = 5, step = 14, perRow = Math.max(5, Math.min(20, Math.floor((width + step - 2 * r) / step))), rowsN = Math.ceil(count / perRow);
    var svg = svgEl("svg", { width: Math.min(width, perRow * step), height: rowsN * step, role: "img", "data-heads": cls, "aria-label": title });
    for (var i = 0; i < count; i++) {
      tip(svgEl("circle", { cx: r + 1 + (i % perRow) * step, cy: r + 1 + Math.floor(i / perRow) * step, r: r, fill: C.tomato, stroke: C.ink, "stroke-width": 1.2 }, svg), title);
    }
    return svg;
  }
  function headsMeter(part, whole, cls, title) {
    var f = whole ? Math.max(0, Math.min(1, part / whole)) : 0;
    return '<div class="hx-meter" role="img" data-heads="' + cls + '" aria-label="' + esc(title) + '" title="' + esc(title) + '"><span style="width:' + (100 * f).toFixed(1) + '%"></span></div>';
  }
  safe("p-headline", function () {
    var box = $("p-headline"), first = val(H.first_active_date), merged = (DATA.display || {}).reported === "merged";
    var lower = H.tokens_total && H.tokens_total.bound === "lower";
    var pace = val(H.daily_pace), days = (H.daily_pace || {}).days, win = DATA.window.days;
    var per = pace > 1000 ? 100 : pace > 100 ? 10 : 1, dots = pace == null ? 0 : Math.max(1, Math.round(pace / per));
    var mc = val((P.models || {}).model_count) || ((P.models || {}).rows || []).length;
    box.innerHTML =
      '<div class="card feature hx-year span-all" data-heads="year">' +
        '<div class="panel hx-fig"><span class="stat-label">All AI tokens</span><span class="stat-value">' + esc(bnd(H.tokens_total, big(val(H.tokens_total)))) + "</span>" +
          (merged ? "" : '<span class="hx-sub">' + int(val(H.tokens_total)) + " measured tokens</span>") + "</div>" +
        '<div class="hx-strip-box"><div class="panel hx-flag"><span class="stat-label">First active date</span><span class="stat-value">' +
          esc(day(first) ? day(first).label + ", " + year : "—") + '</span></div><div class="hx-strip"></div></div>' +
        how((merged ? "All AI tokens in the year" : "Measured tokens in the year") + (lower ? "; some logs have no token counts, so this is at least" : "") +
          ". The strip: tokens per week (model turns when no log has token counts); the flag marks the first day with any agent activity.") +
      "</div>" +
      '<div class="panel hx-model span2" data-heads="model"><span class="stat-label">Most used model</span><span class="stat-value small">' + esc(val(H.most_used_model) || "—") + "</span>" +
        '<div class="hx-model-bar"></div><div class="hx-keys"><span><b>' + int((H.most_used_model || {}).turns) + "</b> model turns</span>" +
        (mc ? "<span>of " + int(mc) + " models</span>" : "") + "</div>" + how("Bar: every model's model turns; the red part is the most used model.") + "</div>" +
      '<div class="panel hx-pace span2" data-heads="pace"><span class="stat-label">Daily pace</span><span class="stat-value">' +
        esc(pace == null ? "—" : bnd(H.daily_pace, String(pace))) + '</span><div class="hx-dots"></div>' +
        '<div class="hx-keys"><span>prompts of yours per active day</span>' + (per > 1 ? "<span>one dot = " + per + "</span>" : "") + "</div>" +
        (days != null ? headsMeter(days, win, "days", int(days) + " days with your prompts, of " + int(win)) + '<div class="hx-keys"><span><b>' + int(days) + "</b> days with your prompts</span>" +
          (win ? "<span>of " + int(win) + "</span>" : "") + "</div>" : "") +
        how("Your prompts divided by the days with any prompt of yours; the meter is those days out of the window's days.") + "</div>" +
      reportedCard();
    var wk = headsWeeks(), strip = box.querySelector(".hx-strip"), flag = box.querySelector(".hx-flag");
    if (wk) headsOnWidth(strip, function (w) { headsStrip(strip, flag, wk, w); });
    else strip.parentNode.classList.add("hx-nostrip");
    var mb = box.querySelector(".hx-model-bar");
    if (val(H.most_used_model)) headsOnWidth(mb, function (w) { mb.innerHTML = ""; mb.appendChild(headsModelBar(w)); });
    var db = box.querySelector(".hx-dots");
    if (dots) headsOnWidth(db, function (w) { db.innerHTML = ""; db.appendChild(headsDots(dots, w, "pace-dots", (per > 1 ? "one dot = " + per + " prompts; " : "") + bnd(H.daily_pace, String(pace)) + " prompts per active day")); });
  });
  // Measured tokens beside usage the user reported (their figure, no logs here).
  function reportedCard() {
    var R = H.tokens_reported, WR = H.tokens_with_reported;
    if (!R || !WR) return "";
    var meas = +val(H.tokens_total) || 0, rep = +val(R) || 0, tot = (meas + rep) || 1;
    var rows = '<dt><span class="swatch" style="background:' + C.forest + '"></span> Measured from this machine&#8217;s logs</dt><dd>' + bnd(H.tokens_total, big(meas)) + "</dd>" +
      R.entries.map(function (e) {
        return '<dt><span class="swatch hatch-saffron"></span> Reported: ' + esc(e.source) + "</dt><dd>" +
          (e.approx ? "~" : "") + big(e.tokens) + "</dd>";
      }).join("") +
      "<dt><strong>Total, measured + reported</strong></dt><dd>" + approx(WR, big(val(WR))) + "</dd>";
    var over = [], overShort = [];
    R.entries.forEach(function (e) { (e.overlap || []).forEach(function (o) { overShort.push(esc(o.label)); over.push(o.label + " tokens measured here (" + big(o.tokens) + ") may already be inside the " + e.source + " figure"); }); });
    var periods = R.entries.map(function (e) { return e.source + ": " + e.period + ", your figure" + (e.note ? "; " + e.note : ""); }).join(". ");
    return '<div class="card span-all"><h3>All AI tokens, measured and reported</h3><div class="reported-bar" role="img" aria-label="measured ' + big(meas) + ", reported " + big(rep) + '">' +
      '<div class="meas" style="width:' + (100 * meas / tot).toFixed(1) + '%">' + bnd(H.tokens_total, big(meas)) + " measured</div>" +
      '<div class="rep" style="width:' + (100 * rep / tot).toFixed(1) + '%">' + approx(R, big(rep)) + " reported</div></div>" +
      '<dl class="kv">' + rows + "</dl>" +
      (over.length ? '<p class="caution">May overlap: ' + overShort.join(", ") + "</p>" + how("Possible overlap: " + over.join("; ") + ". They are not subtracted, so the total may count them twice.") : "") +
      how(periods + ". " + R.how + ". " + WR.how.charAt(0).toUpperCase() + WR.how.slice(1) + ". The leaderboard comparison below uses measured tokens only.") + "</div>";
  }

  // 2. Totals
  var T = P.totals || {};
  function basisText(b) { return b == null ? "" : typeof b === "object" ? String(val(b) || b.how || "") : String(b); }
  // Prompts by who started the session they sit in (newer numbers files only).
  function promptSplit() {
    var sched = T.prompts_in_scheduler_sessions, agent = T.prompts_in_agent_sessions;
    if (val(sched) == null && val(agent) == null) return "";
    var rows = [["In sessions you talk to (your prompts)", T.prompts_yours, C.tomato],
                ["In sessions a scheduler started", sched, C.saffron],
                ["In sessions an agent started", agent, C.forest]];
    var tot = rows.reduce(function (s, r) { return s + (+val(r[1]) || 0); }, 0) || 1;
    var seg = rows.map(function (r) {
      return '<div title="' + esc(r[0]) + '" style="width:' + (100 * (+val(r[1]) || 0) / tot) + "%;background:" + r[2] + '"></div>';
    }).join("");
    var kv = rows.map(function (r) {
      return '<dt><span class="swatch" style="background:' + r[2] + '"></span> ' + esc(r[0]) + "</dt><dd>" +
        (val(r[1]) == null ? "—" : bnd(r[1], int(val(r[1])))) + "</dd>";
    }).join("");
    var cb = basisText((P.clock || {}).basis), mb = basisText((P.manners || {}).basis);
    var basis = (cb ? "The daily clock counts " + cb + ". " : "") + (mb ? "Manners and habits count " + mb + "." : "");
    return '<div class="card span-all"><h3>Prompts by who started the session</h3><div class="split">' + seg + '</div><dl class="kv">' + kv + "</dl>" +
      how("Prompts that sit in sessions a scheduler or another agent started are counted apart from yours. " + basis) + "</div>";
  }
  // The whole year as shapes: the sessions as bars on one scale, the model
  // turns over the months they happened in, the cache rate as a ring. Each
  // figure stays a .panel (label + value) or a .bar-row for the plain card.
  function totalsMonths(width) {
    var ser = (P.months || {}).series || [], n = ser.length, h = 64, axis = 16;
    var svg = svgEl("svg", { width: width, height: h + axis, viewBox: "0 0 " + width + " " + (h + axis), role: "img", "data-heads": "turn-months",
      "aria-label": "model turns per month" });
    var max = Math.max.apply(null, ser.map(function (m) { return +m.turns || 0; }).concat([1])), bw = width / Math.max(1, n);
    ser.forEach(function (m, i) {
      var v = +m.turns || 0, bh = v ? Math.max(3, h * v / max) : 0, x = i * bw + 1.5, w = Math.max(1, bw - 3);
      if (m.in_window === false) svgEl("rect", { x: x.toFixed(1), y: h - 8, width: w.toFixed(1), height: 8, rx: 2, fill: "none", stroke: "rgba(21,21,21,0.25)", "stroke-dasharray": "2 2" }, svg);
      else tip(svgEl("rect", { x: x.toFixed(1), y: (h - Math.max(bh, 2)).toFixed(1), width: w.toFixed(1), height: Math.max(bh, 2).toFixed(1), rx: Math.min(3, w / 2),
        fill: bh ? C.tomato : "rgba(21,21,21,0.2)", "data-heads-month": i }, svg), MON[i] + ": " + bnd(m.turns_bound, int(v)) + " model turns");
      svgText(svg, (i * bw + bw / 2).toFixed(1), h + axis - 2, MON[i].charAt(0), { "text-anchor": "middle", "font-size": 11, "font-weight": 700, fill: C.soft });
    });
    svgEl("line", { x1: 0, x2: width, y1: h, y2: h, stroke: C.ink, "stroke-width": 1.5 }, svg);
    return svg;
  }
  function totalsRing(rate) {
    var f = Math.max(0, Math.min(1, +rate || 0));
    return V.ring(rate, { label: pct(rate) + " of input tokens read from cache", tip: pct(rate) + " read from cache",
      attrs: { "data-heads": "cache-ring" }, arcAttrs: { "data-heads-cache": f.toFixed(3) } });
  }
  safe("p-totals", function () {
    var box = $("p-totals"), lower = T.model_turns && T.model_turns.bound === "lower";
    var rows = [{ name: "Conversations", value: +val(T.conversations) || 0, label: int(val(T.conversations)), color: C.tomato },
                { name: "Subagents", value: +val(T.subagents) || 0, label: int(val(T.subagents)), color: C.forest }];
    if (val(T.delegated_sessions) != null) rows.push({ name: "Agent-started, in all", value: +val(T.delegated_sessions) || 0, label: int(val(T.delegated_sessions)), color: C.lift });
    box.innerHTML =
      '<div class="panel tx-sessions span2" data-heads="sessions"><h3>Sessions</h3>' + bars(rows) +
        how("Conversations: sessions you or an agent opened. Agent-started, in all: every session an agent or a scheduler started, subagents among them.") + "</div>" +
      '<div class="panel tx-turns" data-heads="turns"><span class="stat-label">Model turns</span><span class="stat-value">' + esc(bnd(T.model_turns, big(val(T.model_turns)))) + "</span>" +
        '<div class="tx-months"></div><div class="hx-keys"><span><b>' + int(val(T.model_turns)) + "</b> responses</span></div>" +
        how("Model turns: every model response" + (lower ? "; archive sessions count replies only, so this is at least" : "") + ". The bars: model turns per month.") + "</div>" +
      '<div class="panel tx-cache" data-heads="cache"><span class="stat-label">Cache rate</span><div class="tx-ring"><span class="stat-value">' + esc(pct(val(T.cache_rate))) + "</span></div>" +
        '<div class="hx-keys"><span>input read from cache</span></div>' + how("Cache rate: the share of input tokens read from the cache.") + "</div>" +
      promptSplit();
    box.querySelector(".tx-ring").insertBefore(totalsRing(val(T.cache_rate)), box.querySelector(".tx-ring .stat-value"));
    var tm = box.querySelector(".tx-months");
    if (((P.months || {}).series || []).length) headsOnWidth(tm, function (w) { tm.innerHTML = ""; tm.appendChild(totalsMonths(w)); });
    else tm.innerHTML = headsMeter(1, 1, "turns-bar", bnd(T.model_turns, int(val(T.model_turns))) + " model turns");
  });

  // 3. Token mix
  safe("p-tokens", function () {
    var M = P.token_mix || {};
    var box = $("p-tokens");
    if (M.status !== "ok") { box.innerHTML = nodata(M); return; }
    var colors = { cache_read: C.forest, cache_write: C.saffron, input: C.tomato, output: C.ink, thinking: C.lift };
    var total = M.classes.reduce(function (s, c) { return s + c.value; }, 0) || 1;
    var seg = M.classes.map(function (c) {
      var w = 100 * c.value / total;
      return '<div title="' + esc(c.label) + '" style="width:' + Math.max(w, c.value ? 0.6 : 0) + '%;background:' + colors[c.key] + '"></div>';
    }).join("");
    var rows = M.classes.map(function (c) {
      return "<dt><span class=\"swatch\" style=\"background:" + colors[c.key] + '"></span> ' + esc(c.label) +
        "</dt><dd>" + bnd(c.bound, big(c.value)) + " <small>(" + pct(c.share, c.share < 0.01 ? 2 : 1) + ")</small></dd>";
    }).join("");
    // Log-scale bars: cache reads dwarf the rest, so a linear bar hides the small classes.
    var logMax = Math.log10(Math.max.apply(null, M.classes.map(function (c) { return c.value || 1; }).concat([10])));
    var logBars = M.classes.map(function (c) {
      return { name: c.label, value: c.value > 0 ? Math.max(Math.log10(c.value) - Math.max(logMax - 4, 0), 0.05) : 0,
               label: bnd(c.bound, big(c.value)), color: colors[c.key] };
    });
    var logLead = M.classes.reduce(function (b, c, i) { return c.value > M.classes[b].value ? i : b; }, 0);
    if (logLead !== 0) logBars.unshift(logBars.splice(logLead, 1)[0]);
    box.innerHTML = '<div class="card"><div style="display:flex;height:3rem;border:2px solid #151515;border-radius:12px;overflow:hidden;margin-bottom:1.5rem">' +
      seg + '</div><div class="grid g2"><div><dl class="kv">' + rows + "</dl></div><div>" +
      '<h4 class="mini-head" style="margin-top:0">Each class on a log scale</h4>' + bars(logBars) +
      how("Each class on a log scale: bar length is the number of digits (four decades shown), so small classes stay visible; the numbers are exact.") + "</div></div>" +
      how("Cache rate " + pct(val(M.cache_rate)) + " = cache reads / all input tokens. Tokens measured on " +
        int(val(M.turns_with_tokens)) + " model turns; " + int(val(M.turns_without_tokens)) + " turns come from logs without token counts.") +
      "</div>";
  });

  // 4. Clock

  // 4. Day clock: 48 half-hours round a 24-hour dial (00:00 at the top).
  function dayClockSvg(day, mode) {
    var prompts = mode === "prompts";
    var vals = day.slots.map(function (s) { return prompts ? s.your_prompts : s.conversations; });
    var peak = vals.indexOf(Math.max.apply(null, vals));
    var slots = day.slots.map(function (s, i) {
      var label = s.from + "–" + s.to + ": ";
      if (prompts) {
        return { name: s.from, value: s.your_prompts, tip: label + int(s.your_prompts) + " of your prompts",
          parts: [{ value: s.your_prompts, show: !!s.your_prompts, min: 2, color: i === peak ? C.tomato : C.ink,
                    attrs: { stroke: i === peak ? C.ink : "none", "stroke-width": 2 } }] };
      }
      return { name: s.from, value: s.conversations,
        tip: label + int(s.conversations) + " conversation-days (" + int(s.you_talk_to) + " you talk to, " + int(s.agent_started) +
          " agent- or scheduler-started) · " + int(s.your_prompts) + " of your prompts",
        parts: [{ value: s.you_talk_to, show: !!s.you_talk_to, min: 1.5, color: C.tomato },
                { value: s.conversations - s.you_talk_to, show: !!s.agent_started, min: 1.5, color: C.forest }] };
    });
    return V.dial(slots, { cls: "clock-dial", outlinePeak: !prompts,
      label: prompts ? "your prompts by half-hour of the day" : "conversations active by half-hour of the day" });
  }
  safe("p-clock", function () {
    var box = $("p-clock");
    var day = clock.day;
    if (!day || day.status !== "ok") {
      if (clock.status !== "ok") { box.innerHTML = '<h3>Daily clock</h3>' + nodata(clock); return; }
      var labels = clock.hours.map(function (_, h) { return hour(h); });
      box.innerHTML = '<h3>Daily clock</h3><p class="stat-note">Peak at <strong>' + hour(val(clock.peak_hour)) + "</strong> \u00b7 " +
        pct((clock.peak_hour || {}).share) + "</p>" + how("Peak hour share of " + (basisText(clock.basis) || "prompts") + " (" + clock.tz + ").");
      box.appendChild(svgBars(clock.hours, labels, { every: 3, short: clock.hours.map(function (_, h) { return (h < 10 ? "0" : "") + h; }), aria: "prompts by hour of day" }));
      return;
    }
    var head = el("div", { "class": "section-head", style: "margin-bottom:0.5rem" },
      '<h3 style="margin:0">Your day, round the clock</h3>' + segButtons("Clock measure", [["conversations", "Conversations"], ["prompts", "Your prompts"]], "conversations"));
    var wrap = el("div", { "class": "clock-wrap" });
    var dial = el("div", { "class": "clock-dial-box" });
    var side = el("div", { "class": "clock-side" });
    wrap.appendChild(dial); wrap.appendChild(side);
    box.appendChild(head); box.appendChild(wrap);
    box.appendChild(el("div", null, how(day.how + " Time zone: " + (clock.tz || DATA.tz) + "." +
      (clock.peak_hour ? " Peak hour share is of " + (basisText(clock.basis) || "prompts") + "." : ""))));
    function draw(mode) {
      dial.innerHTML = "";
      dial.appendChild(dayClockSvg(day, mode));
      var key = mode === "prompts" ? "your_prompts" : "conversations";
      var top = day.slots.map(function (s, i) { return { i: i, v: s[key] }; }).sort(function (a, b) { return b.v - a.v || a.i - b.i; }).slice(0, 5);
      var legend = mode === "prompts"
        ? '<div class="legend" style="margin-top:0"><span><span class="swatch" style="background:' + C.ink + '"></span>Your prompts in that half-hour (sessions you talk to)</span></div>'
        : '<div class="legend" style="margin-top:0"><span><span class="swatch" style="background:' + C.tomato + '"></span>Conversations you talk to</span>' +
          '<span><span class="swatch" style="background:' + C.forest + '"></span>Agent- or scheduler-started</span>' +
          '<span><span class="swatch" style="background:' + C.sand + '"></span>18:00–06:00</span></div>';
      var peakHour = clock.peak_hour ? '<dl class="kv" style="margin-top:1rem"><dt>Peak hour, your prompts</dt><dd>' + hour(val(clock.peak_hour)) + " \u00b7 " +
        pct((clock.peak_hour || {}).share) + "</dd><dt>Quietest half-hour</dt><dd>" + esc(val(day.quiet_slot)) + " \u00b7 " +
        plural((day.quiet_slot || {}).conversations, "conversation-day") + "</dd></dl>" : "";
      side.innerHTML = legend + '<h4 class="mini-head">Busiest half-hours</h4>' + bars(top.map(function (t) {
        var s = day.slots[t.i];
        return { name: s.from + "–" + s.to, value: t.v, label: plural(t.v, mode === "prompts" ? "prompt" : "conversation-day") };
      })) + peakHour;
    }
    wireSeg(head, draw);
    draw("conversations");
  });

  // 5. Months: one bar per month, split by project or harness, in turns, tokens or your prompts.
  var TIER_LABEL = { native: "native", archive: "mostly archive", counts: "counts only",
                     history: "history only (prompt counts)", stats: "stats only (tokens)" };
  function monthFlag(s) {
    if (!s) return null;
    if (s.coverage && typeof s.coverage === "object") return s.coverage;
    if (!s.tiers || typeof s.tiers !== "object") return null;
    var total = 0, best = null;
    Object.keys(s.tiers).forEach(function (t) {
      var v = +s.tiers[t] || 0;
      total += v;
      if (t !== "native" && v > 0 && (!best || v > s.tiers[best])) best = t;
    });
    if (!total) return null;
    var native = (+s.tiers.native || 0) / total;
    if (native >= 0.5 || !best) return { tier: "native", label: "native", share: native };
    return { tier: best, label: TIER_LABEL[best] || best + " only", share: s.tiers[best] / total,
             archive_share: (+s.tiers.archive || 0) / total, basis: "turns" };
  }
  var SERIES_COLORS = [C.tomato, C.forest, C.saffron, C.ink, C.lift, C.deep, "#8C6A3F", "#5B7F95"];
  var BUCKET_COLOR = "#D6CCBA";   // muted: folders that are not a project
  var MEASURE_IDX = { turns: 0, tokens: 1, prompts: 2 };
  var MEASURE_NAME = { turns: "model turns", tokens: "tokens", prompts: "your prompts" };
  function monthStack(sp, k, flags, muted, width) {
    var mi = MEASURE_IDX[k], fmt = k === "tokens" ? big : int;
    var narrow = width < 560;
    var w = width, labelRoom = narrow ? 86 : 118, h = narrow ? 330 : 380, base = h - 26;
    var n = 12, gap = narrow ? 5 : 12, bw = (w - gap * (n - 1)) / n;
    var max = Math.max.apply(null, sp.months.map(function (m) { return m.total[mi]; }).concat([1]));
    var scale = (base - labelRoom) / max;
    var svg = svgEl("svg", { viewBox: "0 0 " + w + " " + h, width: w, height: h, "class": "chart", role: "img",
      "aria-label": "months, " + MEASURE_NAME[k] + " by " + sp.by });
    var colorOf = {};
    sp.keys.forEach(function (key, i) { colorOf[key] = SERIES_COLORS[i % SERIES_COLORS.length]; });
    sp.months.forEach(function (m, i) {
      var x = i * (bw + gap), y = base;
      var tot = m.total[mi];
      var segs = sp.keys.filter(function (key) { return m.parts[key] && m.parts[key][mi]; }).map(function (key) { return [key, m.parts[key][mi], colorOf[key]]; });
      if (m.other && m.other[mi]) segs.push([sp.other_label || "other", m.other[mi], C.sand]);
      if (m.bucket && m.bucket[mi]) segs.push([sp.bucket_label || "folders without a project", m.bucket[mi], BUCKET_COLOR]);
      var main = m.main && m.main[k];
      segs.forEach(function (sg) {
        var hh = sg[1] * scale;
        if (hh <= 0) return;
        hh = Math.max(hh, 1.5);
        y -= hh;
        var label = sp.labels && sp.labels[sg[0]] ? sp.labels[sg[0]] : sg[0];
        tip(svgEl("rect", { x: x.toFixed(1), y: y.toFixed(1), width: bw.toFixed(1), height: hh.toFixed(1), fill: muted[i] ? C.sand : sg[2],
          stroke: C.ink, "stroke-width": 1 }, svg), m.month + " · " + label + ": " + fmt(sg[1]) + " " + MEASURE_NAME[k] + " (" + pct(sg[1] / (tot || 1), 0) + ")");
      });
      if (tot && flags[i] && flags[i].tier && flags[i].tier !== "native" && !muted[i]) {
        var top = base - tot * scale;
        hatchLines(svg, x, top, bw, base - top, "rgba(21,21,21,0.55)");
      }
      // main project or harness, rotated above the bar
      if (main && tot) {
        var name = sp.labels && sp.labels[main.key] ? sp.labels[main.key] : main.key;
        var room = Math.floor((labelRoom - 10 + (max - tot) * scale) / (narrow ? 6.4 : 7.2));
        var shown = name.length > room ? name.slice(0, Math.max(room - 1, 3)) + "…" : name;
        var tx = x + bw / 2 + (narrow ? 4 : 5), ty = base - tot * scale - 6;
        tip(svgText(svg, tx.toFixed(1), ty.toFixed(1), shown, { transform: "rotate(-90 " + tx.toFixed(1) + " " + ty.toFixed(1) + ")",
          "font-size": narrow ? 11 : 13, "font-weight": 700, fill: C.ink }), m.month + " main " + sp.by + ": " + name + " (" + pct(main.share, 0) + " of " + MEASURE_NAME[k] + ")");
      }
      svgText(svg, (x + bw / 2).toFixed(1), base + 19, narrow ? m.month.slice(0, 1) : m.month, { "text-anchor": "middle", "font-size": narrow ? 12 : 14, fill: C.soft });
    });
    svgEl("line", { x1: 0, x2: w, y1: base, y2: base, stroke: C.ink, "stroke-width": 2 }, svg);
    return svg;
  }
  function shareStrip(sp, width) {
    var narrow = width < 560, h = narrow ? 170 : 200, base = h - 24, top = 6;
    var n = 12, gap = narrow ? 5 : 12, bw = (width - gap * (n - 1)) / n;
    var svg = svgEl("svg", { viewBox: "0 0 " + width + " " + h, width: width, height: h, "class": "chart", role: "img", "aria-label": "share of model turns by " + sp.by + " per month" });
    sp.months.forEach(function (m, i) {
      var x = i * (bw + gap), y = base, tot = m.total[0];
      if (tot) {
        var segs = sp.keys.map(function (key, j) { return [key, (m.parts[key] || [0])[0], SERIES_COLORS[j % SERIES_COLORS.length]]; });
        if (m.other && m.other[0]) segs.push([sp.other_label || "other", m.other[0], C.sand]);
        segs.forEach(function (sg) {
          if (!sg[1]) return;
          var hh = (base - top) * sg[1] / tot;
          y -= hh;
          tip(svgEl("rect", { x: x.toFixed(1), y: y.toFixed(1), width: bw.toFixed(1), height: hh.toFixed(2), fill: sg[2], stroke: C.ink, "stroke-width": 1 }, svg),
            m.month + " \u00b7 " + ((sp.labels || {})[sg[0]] || sg[0]) + ": " + pct(sg[1] / tot, 0) + " of " + int(tot) + " model turns");
        });
      } else {
        svgEl("rect", { x: x.toFixed(1), y: top, width: bw.toFixed(1), height: base - top, fill: "none", stroke: "rgba(21,21,21,0.25)", "stroke-dasharray": "3 3" }, svg);
      }
      svgText(svg, (x + bw / 2).toFixed(1), base + 18, narrow ? m.month.slice(0, 1) : m.month, { "text-anchor": "middle", "font-size": narrow ? 12 : 14 });
    });
    return svg;
  }
  safe("p-months", function () {
    var box = $("p-months");
    var Mo = P.months || {};
    if (Mo.status !== "ok") { box.innerHTML = "<h3>Months</h3>" + nodata(Mo); return; }
    var split = Mo.split || {};
    var hasSplit = split.project && split.project.status === "ok";
    var hasWork = hasSplit && split.category && split.category.status === "ok";
    var BY_NAME = { category: "work", project: "project", harness: "harness" };
    var head = el("div", { "class": "section-head", style: "margin-bottom:1rem" },
      '<h3 style="margin:0">' + (hasSplit ? "What each month was about" : "Months") + '</h3><div class="seg-row">' +
      segButtons("Measure", [["turns", "Turns"], ["tokens", "Tokens"], ["prompts", "Your prompts"]], "turns") +
      (hasSplit ? segButtons("Split by", (hasWork ? [["category", "Work"]] : []).concat([["project", "Project"], ["harness", "Harness"]]), hasWork ? "category" : "project") : "") + "</div>");
    var note = el("p", { "class": "stat-note" });
    var holder = el("div", { "class": "month-chart" });
    var legend = el("div", { "class": "legend" });
    var mains = el("div", { "class": "month-mains" });
    // Method notes are drawn once (not on each redraw); they go to the info toggle.
    var notes = el("div", { "class": "month-notes" });
    box.appendChild(head); box.appendChild(note); box.appendChild(holder); box.appendChild(legend); box.appendChild(mains); box.appendChild(notes);
    var muted = Mo.series.map(function (s) { return !s.in_window; });
    var flags = Mo.series.map(monthFlag);
    var hatched = flags.map(function (f, i) { return !muted[i] && !!(f && f.tier && f.tier !== "native"); });
    var tips = flags.map(function (f, i) {
      if (!f) return "";
      var parts = [];
      if (hatched[i]) parts.push((f.label || f.tier) + (f.share != null ? ", " + pct(f.share, 0) + " of " + (f.basis === "sessions" ? "sessions" : "model turns") : ""));
      if (Array.isArray(f.not_native) && f.not_native.length) parts.push(f.not_native.join("; "));
      return parts.join("; ");
    });
    var flaggedNames = Mo.series.filter(function (s, i) { return hatched[i]; }).map(function (s) { return s.month; });
    var flagLegend = (flaggedNames.length ? '<span><span class="swatch hatch" aria-hidden="true"></span>Hatched (' + esc(flaggedNames.join(", ")) +
      "): partly logged, runs low</span>" : "") +
      (muted.some(Boolean) ? '<span><span class="swatch later" aria-hidden="true"></span>After the window</span>' : "");
    var state = { k: "turns", by: hasWork ? "category" : "project" };
    function draw() {
      var k = state.k;
      var vals = Mo.series.map(function (s) { return s[k] || 0; });
      var peakIdx = vals.indexOf(Math.max.apply(null, vals));
      note.innerHTML = "Peak month: <strong>" + esc(Mo.series[peakIdx].month) + "</strong> \u00b7 " +
        bnd(Mo.series[peakIdx][k + "_bound"], (k === "tokens" ? big : int)(vals[peakIdx])) + " " + esc(MEASURE_NAME[k]);
      holder.innerHTML = "";
      if (!hasSplit) {
        holder.appendChild(svgBars(vals, Mo.series.map(function (s) { return s.month; }),
          { gap: 10, muted: muted, hatched: hatched, notes: tips, fmt: k === "tokens" ? big : int, short: Mo.series.map(function (s) { return s.month; }), aria: "monthly " + k,
            bounds: Mo.series.map(function (s) { return s[k + "_bound"]; }) }));
        legend.innerHTML = flagLegend; if (!flagLegend) legend.style.display = "none";
        return;
      }
      var sp = split[state.by];
      holder.appendChild(monthStack(sp, k, flags, muted, Math.max(280, holder.clientWidth || box.clientWidth - 48)));
      legend.innerHTML = sp.keys.map(function (key, i) {
        return '<span><span class="swatch" style="background:' + SERIES_COLORS[i % SERIES_COLORS.length] + '"></span>' + esc(sp.labels && sp.labels[key] ? sp.labels[key] : key) + "</span>";
      }).join("") + (sp.other_label ? '<span><span class="swatch" style="background:' + C.sand + '"></span>' + (sp.by === "category" ? "Other work" : "Other " + esc(sp.by) + "s") + "</span>" : "") +
        (sp.bucket_label ? '<span><span class="swatch" style="background:' + BUCKET_COLOR + '"></span>' + esc(sp.bucket_label.charAt(0).toUpperCase() + sp.bucket_label.slice(1)) +
          "</span>" : "") + flagLegend;
      legend.style.display = "";
      mains.innerHTML = '<h4 class="mini-head">Main ' + esc(BY_NAME[sp.by] || sp.by) + " each month, by " + esc(MEASURE_NAME[k]) + '</h4><ol class="mains">' + sp.months.map(function (m, i) {
        var mm = m.main && m.main[k];
        var name = mm ? (sp.labels && sp.labels[mm.key] ? sp.labels[mm.key] : mm.key) : null;
        var bs = m.bucket_share && m.bucket_share[MEASURE_IDX[k]];
        // data-card-row: the month and its main work, for the canvas-only share card
        return "<li title=\"" + (bs ? esc(pct(bs, 0) + " in " + (sp.bucket_label || "folders without a project")) : "") + "\" data-card-row=\"" + esc(m.month) +
          "\" data-card-value=\"" + esc((name || "\u2014") + (mm ? " " + pct(mm.share, 0) : "")) + "\"><span class=\"mon\">" + esc(m.month) +
          "</span><span class=\"who\">" + (name ? esc(name) : "—") + "</span><span class=\"num\">" + (mm ? pct(mm.share, 0) : "") + "</span></li>";
      }).join("") + "</ol>";
    }
    notes.innerHTML = ["category", "project", "harness"].filter(function (b) { return split[b] && split[b].status === "ok" && split[b].how; }).map(function (b) {
      var sb = split[b];
      return how("By " + (BY_NAME[b] || b) + ": " + sb.how + "." + (sb.bucket_label && (sb.buckets || []).length ? " " + sb.bucket_label.charAt(0).toUpperCase() + sb.bucket_label.slice(1) + ": " + sb.buckets.join(", ") + "." : ""));
    }).join("") + how("Turns count every harness's model responses; tokens are dominated by cache reads, which grow with context length; your prompts include months known only from a prompt history. Tooltips mark + on months whose logs miss some token counts." +
      (flaggedNames.length ? " Hatched months (" + flaggedNames.join(", ") + "): most records come from the session archive, counts-only logs, a prompt history or a stats cache, so turns and tokens there run low (see What is missing in the headline's notes)." : ""));
    head.querySelectorAll(".seg").forEach(function (g, gi) {
      wireSeg(g, function (v) { if (gi === 0) state.k = v; else state.by = v; draw(); });
    });
    onWidth(holder, function () { draw(); });
  });

  // 4b. Who did the hours: your hours beside agent-hours as shares of the work
  // (the headline), the same split month by month, agents in parallel, and the
  // share of active clock half-hours with a prompt of yours (second, labelled).
  var TIME_COL = { you: C.tomato, alone: C.forest, other: C.sand };
  // "at least" as ≥ in this section, so it reads beside ≤
  function geq(x, text) { return (x && typeof x === "object" ? x.bound : x) === "lower" ? "≥ " + text : bnd(x, text); }
  // slots per hour (15-minute slots, or half-hours in an older numbers file)
  function slotsPerHour(T) { return 60 / (T.slot_minutes || 30); }
  function activeTitle(T) { return (T.slot_minutes === 15 ? "Quarter-hours" : "Half-hours") + " you were active"; }
  // real durations (agents' turn time, your typing and reading) or clock slots (older numbers files)
  function byTurns(T) { return T.basis === "turns"; }
  // a share near 0 or 1 keeps one decimal, so 0.8% does not read as 1%; rounded
  // outward (small up, large down) so the pair still adds to 100% and a bound stays one
  function spct(x) {
    if (x == null) return pct(x, 0);
    if (x < 0.095) return pct(Math.ceil(x * 1000 - 1e-9) / 1000, 1);
    if (x > 0.905) return pct(Math.floor(x * 1000 + 1e-9) / 1000, 1);
    return pct(x, 0);
  }
  // your time as windows around the prompts you typed: shares are a range (5- to 10-minute windows)
  function byWindows(T) { return byTurns(T) && !!(T.window_minutes || T.measured) && !!T.you_hours_low; }
  // a range keeps one decimal at both ends, rounded outward (low end down, high end up)
  function rangePct(lo, hi) {
    if (lo == null || hi == null) return pct(hi != null ? hi : lo, 1);
    var a = Math.floor(lo * 1000 + 1e-9) / 10, b = Math.ceil(hi * 1000 - 1e-9) / 10;
    return a === b ? a.toFixed(1) + "%" : a.toFixed(1) + "–" + b.toFixed(1) + "%";
  }
  function youShare(T) { return byWindows(T) ? rangePct(val(T.you_work_share_low), val(T.you_work_share)) : geq(T.you_work_share, spct(val(T.you_work_share))); }
  function agentsShare(T) { return byWindows(T) ? rangePct(val(T.agents_work_share), val(T.agents_work_share_high)) : geq(T.agents_work_share, spct(val(T.agents_work_share))); }
  // a month's hours: yours, the agents', yours with agent work not logged
  function monthHours(T, m) {
    if (byTurns(T)) return [m.you_hours || 0, m.agent_hours || 0, m.unlogged_hours || 0];
    var sph = slotsPerHour(T);
    return [m.you / sph, (m.agent_slots || 0) / sph, (m.unlogged || 0) / sph];
  }
  function timeWorkBar(T, width) {
    var narrow = width < 480, big = narrow ? (byWindows(T) ? 26 : 36) : 52, cap = narrow ? 10 : 12, by = big + cap + 22, bh = narrow ? 40 : 52, h = by + bh + 4;
    var you = val(T.you_work_share) || 0, ag = val(T.agents_work_share) || 0;
    var svg = svgEl("svg", { viewBox: "0 0 " + width + " " + h, width: width, height: h, "class": "chart", role: "img", "data-time": "split",
      "aria-label": "share of the work: you " + youShare(T) + ", agents " + agentsShare(T) });
    svgText(svg, 0, big, youShare(T), { "font-size": big, "font-weight": 800, fill: C.ink, "font-family": DISPLAY_FONT });
    svgText(svg, 0, big + cap + 8, "YOU", { "font-size": cap, "font-weight": 800, "letter-spacing": "0.12em", fill: C.soft });
    svgText(svg, width, big, agentsShare(T), { "font-size": big, "font-weight": 800, fill: C.ink, "font-family": DISPLAY_FONT, "text-anchor": "end" });
    svgText(svg, width, big + cap + 8, "AGENTS", { "font-size": cap, "font-weight": 800, "letter-spacing": "0.12em", fill: C.soft, "text-anchor": "end" });
    var x = 1, inner = width - 2, minYou = you > 0 ? 6 : 0;
    [["you", you, bnd(T.you_hours, int(val(T.you_hours)) + " h") + (byWindows(T) ? " around the prompts you typed" : byTurns(T) ? " typing and reading" : " of your prompts")],
     ["alone", ag, int(val(T.agent_hours)) + (byTurns(T) ? " h of agent turns" : " agent-hours")]].forEach(function (p) {
      if (!p[1]) return;
      var w = p[0] === "you" ? Math.max(inner * p[1], minYou) : inner - (x - 1);
      tip(svgEl("rect", { x: x.toFixed(1), y: by, width: Math.max(w, 1).toFixed(1), height: bh, fill: TIME_COL[p[0]], stroke: C.paper, "stroke-width": 2, "data-time-part": p[0] }, svg),
        pct(p[1], 1) + " of the work hours: " + p[2]);
      // your half-hours whose agent work was never logged (prompt history only): hatched
      var nl = p[0] === "you" && T.you_unlogged_hours ? val(T.you_unlogged_hours) / (val(T.work_hours) || 1) : 0;
      if (nl > 0) {
        var g = tip(svgEl("g", { "data-time-unlogged": "year" }, svg), int(val(T.you_unlogged_hours)) + " h of your prompts with agent work not logged");
        hatchLines(g, x, by, Math.max(inner * nl, 2), bh, "rgba(21,21,21,0.55)");
      }
      x += w;
    });
    svgEl("rect", { x: 1, y: by, width: inner, height: bh, rx: 6, fill: "none", stroke: C.ink, "stroke-width": 2, "pointer-events": "none" }, svg);
    return svg;
  }
  // Second figure: the clock's active half-hours, the part with a prompt of yours.
  function timeActiveBar(T, width) {
    var big = 30, cap = 10, by = big + cap + 16, bh = 22, h = by + bh + 4;
    var you = val(T.you_share) || 0, alone = val(T.agents_alone_share) || 0, other = Math.max(0, 1 - you - alone);
    var svg = svgEl("svg", { viewBox: "0 0 " + width + " " + h, width: width, height: h, "class": "chart", role: "img", "data-time": "active",
      "aria-label": activeTitle(T).toLowerCase() + ": " + bnd(T.you_share, pct(you, 0)) + " of active clock time" });
    svgText(svg, 0, big, bnd(T.you_share, pct(you, 0)), { "font-size": big, "font-weight": 800, fill: C.ink, "font-family": DISPLAY_FONT });
    svgText(svg, 0, big + cap + 6, "OF " + int(val(T.active_hours)) + " ACTIVE CLOCK HOURS", { "font-size": cap, "font-weight": 800, "letter-spacing": "0.1em", fill: C.soft });
    var x = 1, inner = width - 2;
    [["you", you, val(T.you_hours), "with a prompt of yours"], ["other", other, val(T.other_hours), "others' prompts only"],
     ["alone", alone, val(T.agents_alone_hours), "agents on their own"]].forEach(function (p) {
      if (!p[1]) return;
      var w = inner * p[1];
      tip(svgEl("rect", { x: x.toFixed(1), y: by, width: Math.max(w, 1).toFixed(1), height: bh, fill: TIME_COL[p[0]], "fill-opacity": p[0] === "alone" ? 0.4 : 1,
        stroke: C.ink, "stroke-width": 1, "data-time-active": p[0] }, svg), pct(p[1], 1) + " of active clock hours, " + p[3] + " (" + int(p[2]) + " h)");
      x += w;
    });
    return svg;
  }
  function timeMonths(T, width) {
    var narrow = width < 480, h = narrow ? 200 : 230, top = 20, base = h - 24;
    var n = T.months.length, gap = narrow ? 4 : 10, bw = (width - gap * (n - 1)) / n;
    var svg = svgEl("svg", { viewBox: "0 0 " + width + " " + h, width: width, height: h, "class": "chart", role: "img", "data-time": "months",
      "aria-label": "your share of the work hours, month by month" });
    T.months.forEach(function (m, i) {
      var x = i * (bw + gap), hh3 = monthHours(T, m), u = hh3[0], ag = hh3[1], nl = hh3[2], a = u + ag;
      svgText(svg, (x + bw / 2).toFixed(1), base + 18, narrow ? m.month.slice(0, 1) : m.month, { "text-anchor": "middle", "font-size": narrow ? 12 : 14 });
      if (!a) {
        svgEl("rect", { x: x.toFixed(1), y: top, width: bw.toFixed(1), height: base - top, fill: "none", stroke: "rgba(21,21,21,0.25)", "stroke-dasharray": "3 3" }, svg);
        return;
      }
      var y = base, text = m.month + ": you " + bnd("upper", int(u) + " h") + " · agents " + int(ag) + " h · you " + spct(m.you_work_share);
      if (nl) text += " · " + int(nl) + " h of yours with agent work not logged (hatched)";
      [["you", u], ["alone", ag]].forEach(function (p) {
        if (p[1] <= 0) return;
        var hh = (base - top) * p[1] / a;
        y -= hh;
        tip(svgEl("rect", { x: x.toFixed(1), y: y.toFixed(1), width: bw.toFixed(1), height: hh.toFixed(2), fill: TIME_COL[p[0]], stroke: C.ink, "stroke-width": 1, "data-time-month": m.ym }, svg), text);
        if (p[0] === "you" && nl) {
          var uh = (base - top) * nl / a;
          var g = tip(svgEl("g", { "data-time-unlogged": m.ym }, svg), text);
          hatchLines(g, x, base - uh, bw, uh, "rgba(21,21,21,0.6)");
        }
      });
      var lab = narrow ? spct(m.you_work_share).replace("%", "") : spct(m.you_work_share);
      svgText(svg, (x + bw / 2).toFixed(1), top - 6, lab, { "text-anchor": "middle", "font-size": narrow ? 10 : 12, "font-weight": 800, fill: C.ink });
    });
    return svg;
  }
  function timeParallel(T, width) {
    var r = val(T.agent_hours_per_your_hour) || 0, units = Math.ceil(r - 1e-9);
    var u = width < 480 ? 22 : 26, gap = 4, perRow = Math.max(4, Math.floor((width + gap) / (u + gap)));
    while (Math.ceil(units / perRow) > 5 && u > 8) { u -= 2; perRow = Math.max(4, Math.floor((width + gap) / (u + gap))); }
    var rows = Math.max(1, Math.ceil(units / perRow)), big = width < 480 ? 36 : 44, cap = 11;
    var y1 = big + cap + 44, y2 = y1 + u + cap + 24, h = y2 + rows * (u + gap) + 2;
    var svg = svgEl("svg", { viewBox: "0 0 " + width + " " + h, width: width, height: h, "class": "chart", role: "img", "data-time": "parallel",
      "aria-label": "agent-hours per hour of yours: " + r });
    svgText(svg, 0, big, (Math.round(r * 10) / 10) + "×", { "font-size": big, "font-weight": 800, fill: C.ink, "font-family": DISPLAY_FONT });
    svgText(svg, 0, big + cap + 8, byTurns(T) ? "AGENT HOURS PER HOUR OF YOURS" : "AGENT-HOURS PER HOUR OF YOURS", { "font-size": cap, "font-weight": 800, "letter-spacing": "0.1em", fill: C.soft });
    svgText(svg, 0, y1 - 6, "Your hour", { "font-size": cap + 1, "font-weight": 700, fill: C.ink });
    tip(svgEl("rect", { x: 1, y: y1, width: u - 2, height: u - 2, rx: 3, fill: C.tomato, stroke: C.ink, "stroke-width": 1.5, "data-time-unit": "you" }, svg), int(val(T.you_hours)) + (byWindows(T) ? " h around the prompts you typed" : byTurns(T) ? " h typing and reading" : " h with your prompts"));
    svgText(svg, 0, y2 - 6, "Agents, side by side", { "font-size": cap + 1, "font-weight": 700, fill: C.ink });
    for (var i = 0; i < units; i++) {
      var frac = Math.min(1, r - i), col = i % perRow, row = Math.floor(i / perRow);
      tip(svgEl("rect", { x: (col * (u + gap) + 1).toFixed(1), y: (y2 + row * (u + gap)).toFixed(1), width: Math.max(2, (u - 2) * frac).toFixed(1), height: u - 2, rx: 3,
        fill: C.forest, stroke: C.ink, "stroke-width": 1.5, "data-time-unit": "agents" }, svg),
        byTurns(T) ? int(val(T.agent_hours)) + " h of agent turns, every session and subagent counted"
          : int(val(T.agent_hours)) + " agent-hours · " + val(T.agents_at_once) + " sessions running in an average active " + (T.slot_minutes === 15 ? "15-minute slot" : "half-hour"));
    }
    return svg;
  }
  safe("p-time", function () {
    var box = $("p-time");
    var T = P.time_split || { status: "no_data", reason: "this numbers file has no time split; run recap.py rechart with the aggregate file" };
    if (T.status === "ok" && (!T.work_hours || !(T.slot_minutes || byTurns(T)))) T = { status: "no_data", reason: "this numbers file has no share of the work hours; run recap.py rechart with the aggregate file" };
    if (T.status !== "ok" || !Array.isArray(T.months)) { box.innerHTML = '<div class="card"><h3>Your time vs theirs</h3>' + nodata(T.status === "ok" ? { reason: "the time split has no months" } : T) + "</div>"; return; }
    var split = el("div", { "class": "card feature" }, "<h3>" + esc(int(val(T.work_hours))) + " work hours</h3>");
    var splitBox = el("div", { "class": "time-chart" });
    split.appendChild(splitBox);
    split.appendChild(el("div", { style: "margin-top:1.25rem" }, bars(byWindows(T) ? [
      { name: "Agent turns", value: val(T.agent_hours), label: int(val(T.agent_hours)) + " h · " + agentsShare(T), color: TIME_COL.alone },
      { name: T.measured ? "You, typing or pause" : "You, " + T.window_minutes[1] + "-min windows", value: val(T.you_hours), label: bnd(T.you_hours, int(val(T.you_hours)) + " h") + " · " + pct(Math.ceil(val(T.you_work_share) * 1000 - 1e-9) / 1000, 1), color: TIME_COL.you },
      { name: T.measured ? "You, typing alone" : "You, " + T.window_minutes[0] + "-min windows", value: val(T.you_hours_low), label: int(val(T.you_hours_low)) + " h · " + pct(Math.floor(val(T.you_work_share_low) * 1000 + 1e-9) / 1000, 1), color: TIME_COL.you }] : byTurns(T) ? [
      { name: "Agent turns", value: val(T.agent_hours), label: int(val(T.agent_hours)) + " h · " + geq(T.agents_work_share, spct(val(T.agents_work_share))), color: TIME_COL.alone },
      { name: "You typing", value: val(T.you_typing_hours), label: bnd(T.you_typing_hours, int(val(T.you_typing_hours)) + " h") + " at " + T.typing_wpm + " wpm", color: TIME_COL.you },
      { name: "You reading", value: val(T.you_reading_hours), label: bnd(T.you_reading_hours, int(val(T.you_reading_hours)) + " h") + " at " + T.reading_wpm + " wpm", color: TIME_COL.you }] : [
      { name: "Your hours", value: val(T.you_hours), label: bnd(T.you_hours, int(val(T.you_hours)) + " h") + " · " + geq(T.you_work_share, pct(val(T.you_work_share), 0)), color: TIME_COL.you },
      { name: "Agent-hours", value: val(T.agent_hours), label: int(val(T.agent_hours)) + " h · " + geq(T.agents_work_share, pct(val(T.agents_work_share), 0)), color: TIME_COL.alone }])));
    var grid = el("div", { "class": "time-grid", style: "margin-top:1.5rem" });
    var months = el("div", { "class": "card" }, "<h3>Your share, month by month</h3>");
    var monthBox = el("div", { "class": "time-chart" });
    months.appendChild(monthBox);
    months.appendChild(el("div", { "class": "legend" },
      '<span><span class="swatch" style="background:' + TIME_COL.you + '"></span>Your hours</span>' +
      '<span><span class="swatch" style="background:' + TIME_COL.alone + '"></span>' + (byTurns(T) ? "Agent turns" : "Agent-hours") + '</span>' +
      (T.you_unlogged_hours ? '<span><span class="swatch swatch-hatch" style="background:' + TIME_COL.you + '"></span>Agent work not logged</span>' : "")));
    // Not shown on the page: the months as rows for the canvas-only share card, which cannot draw the strip.
    months.appendChild(el("ul", { "class": "mains", hidden: "hidden", style: "display:none", "data-time-fallback": "months" }, T.months.filter(function (m) { var hh = monthHours(T, m); return hh[0] + hh[1]; }).map(function (m) {
      var who = "you " + bnd("upper", spct(m.you_work_share)) + " · agents " + geq("lower", spct(m.agents_work_share)) +
        ((m.unlogged_share || 0) >= 0.05 ? " · agent work not logged" : "");
      return '<li data-card-row="' + esc(m.month) + '" data-card-value="' + esc(who) + '"><span class="mon">' + esc(m.month) + '</span><span class="who">' + esc(who) + '</span><span class="num"></span></li>';
    }).join("")));
    var side = el("div", null);
    var par = el("div", { "class": "card" }, "<h3>Agents in parallel</h3>");
    var parBox = el("div", { "class": "time-chart" });
    par.appendChild(parBox);
    par.appendChild(el("div", { style: "margin-top:1.25rem" }, bars(byTurns(T) ? [
      { name: "Agent turns", value: val(T.agent_hours), label: int(val(T.agent_hours)) + " h" + (val(T.agent_hours_per_your_hour) != null ? " · " + val(T.agent_hours_per_your_hour) + "×" : ""), color: TIME_COL.alone },
      { name: "You", value: val(T.you_hours), label: bnd(T.you_hours, int(val(T.you_hours)) + " h"), color: TIME_COL.you }] : [
      { name: "Agent-hours", value: val(T.agent_hours), label: int(val(T.agent_hours)) + " h" + (val(T.agent_hours_per_your_hour) != null ? " · " + (Math.round(val(T.agent_hours_per_your_hour) * 10) / 10) + "×" : ""), color: TIME_COL.alone },
      { name: "Active clock hours", value: val(T.active_hours), label: int(val(T.active_hours)) + " h", color: C.ink }])));
    var act = el("div", { "class": "card", style: "margin-top:1.5rem", "data-time-second": "active" }, "<h3>" + esc(activeTitle(T)) + "</h3>");
    var actBox = el("div", { "class": "time-chart" });
    act.appendChild(actBox);
    // the number lives in the SVG; this row carries it to the canvas-only card
    act.appendChild(el("div", { hidden: "hidden", style: "display:none", "data-card-row": "Share of active clock hours", "data-card-value": bnd(T.you_share, pct(val(T.you_share), 0)) }));
    side.appendChild(par);
    if (!byTurns(T)) side.appendChild(act);  // by real durations the clock-slot figure is left out
    grid.appendChild(months); grid.appendChild(side);
    box.appendChild(split); box.appendChild(grid);
    var hatchedMonths = T.months.filter(function (m) { return (m.unlogged_share || 0) >= 0.05; }).map(function (m) { return m.month; });
    var est = T.you_share_estimate;
    if (byWindows(T)) {
      var rs = (T.untyped_prompts || {}).reasons || {};
      var why = { scheduled: "scheduled or reminder prompts", peer: "other sessions' messages", system: "system prompts", notice: "agents' notices",
                  watcher: "comment-watcher deliveries", repeated: "openings repeated 3+ times in one session", pasted: "pasted documents" };
      var left = Object.keys(rs).map(function (k) { return (why[k] || k + " with no source logged") + " " + int(rs[k].prompts) + " (" + int(rs[k].words) + " words)"; }).join(", ");
      box.appendChild(el("div", null, how(T.how) + how("Agent turns: " + T.agent_hours.how + ".") +
        how(T.measured ? "You: " + T.you_hours.how + ". Typing alone (the low end): " + T.you_hours_low.how + "." +
          (T.you_pauses ? " Pauses: watching " + int((val(T.you_pauses) || {}).watching || 0) + ", came back " + int((val(T.you_pauses) || {})["came back"] || 0) +
            ", none logged " + int((val(T.you_pauses) || {})["none logged"] || 0) + " prompts." : "")
          : "You: " + T.you_hours_low.how + ". Typing alone: " + int(val(T.you_typing_hours)) + " h.") +
        how("Prompts you typed: " + int(val(T.typed_prompts)) + "; " + T.typed_prompts.how + ". Left out: " + int(val(T.untyped_prompts)) + (left ? " (" + left + ")" : "") + ". Month labels: your share of that month's hours" + (T.measured ? ", typing or pause, the larger." : ", 10-minute windows.")) +
        (T.you_unlogged_hours ? how("Hatched" + (hatchedMonths.length ? " (" + hatchedMonths[0] + (hatchedMonths.length > 1 ? "–" + hatchedMonths[hatchedMonths.length - 1] : "") + ")" : "") +
          ": " + int(val(T.you_unlogged_hours)) + " h of yours around prompts kept only in Claude Code's prompt history, which logged no agent turns after them, so your share there is at most what is shown.") : "")));
    } else if (byTurns(T)) {
      box.appendChild(el("div", null, how(T.how) + how("Agent turns: " + T.agent_hours.how + ".") +
        how("You typing: " + T.you_typing_hours.how + ". You reading: " + T.you_reading_hours.how + ". Month labels: your share of that month's hours.") +
        (T.you_unlogged_hours ? how("Hatched" + (hatchedMonths.length ? " (" + hatchedMonths[0] + (hatchedMonths.length > 1 ? "–" + hatchedMonths[hatchedMonths.length - 1] : "") + ")" : "") +
          ": " + int(val(T.you_unlogged_hours)) + " h of yours on prompts kept only in Claude Code's prompt history, which logged no agent turns after them, so your share there is at most what is shown.") : "")));
    } else
    box.appendChild(el("div", null, how(T.how) + how("Agent-hours: " + T.agent_hours.how + ". On average " + val(T.agents_at_once) +
      " sessions had model turns in an active " + (T.slot_minutes === 15 ? "15-minute slot" : "half-hour") + ". Month labels: your share of that month's work hours.") +
      (T.you_unlogged_hours ? how("Hatched" + (hatchedMonths.length ? " (" + hatchedMonths[0] + (hatchedMonths.length > 1 ? "–" + hatchedMonths[hatchedMonths.length - 1] : "") + ")" : "") +
        ": " + int(val(T.you_unlogged_hours)) + " h of your prompts come only from Claude Code's prompt history, which logged no agent work after them, so the agents' hours there are missing and your share is at most what is shown" +
        (est && val(est) != null ? ". " + activeTitle(T) + ": about " + pct(val(est), 0) + " (" + est.points_high + " points lower) at the rest of the year's agents-alone time per hour of yours" : "") + ".") : "")));
    onWidth(splitBox, function (w) { splitBox.innerHTML = ""; splitBox.appendChild(timeWorkBar(T, w)); });
    onWidth(monthBox, function (w) { monthBox.innerHTML = ""; monthBox.appendChild(timeMonths(T, w)); });
    onWidth(parBox, function (w) { parBox.innerHTML = ""; parBox.appendChild(timeParallel(T, w)); });
    if (!byTurns(T)) onWidth(actBox, function (w) { actBox.innerHTML = ""; actBox.appendChild(timeActiveBar(T, w)); });
  });

  // 6. Models
  // The year's engines as one picture: the model bars, then a quarter strip
  // (Q1 to Q4) where each quarter's bar is its model turns, the leader's part in
  // the leader's colour (the same colour on its row above), the rest hatched.
  safe("p-models", function () {
    var box = $("p-models");
    var Md = P.models || {};
    if (Md.status !== "ok") { box.innerHTML = nodata(Md); return; }
    var LEAD = [C.tomato, C.forest, C.saffron, C.lift], colorOf = {}, ranked = Md.rows.map(function (r) { return r.model; });
    Md.quarters.filter(function (x) { return x.model; }).map(function (x) { return x.model; })
      .sort(function (a, b) { return (ranked.indexOf(a) + 1 || 99) - (ranked.indexOf(b) + 1 || 99); })
      .forEach(function (m) { if (!colorOf[m]) colorOf[m] = LEAD[Object.keys(colorOf).length % LEAD.length]; });
    var rows = Md.rows.slice(0, 8).map(function (r) {
      return { name: r.model, value: r.turns, color: colorOf[r.model], label: int(r.turns) + " turns · " + (r.token_turns ? bnd(r.tokens_bound, big(r.tokens)) + " tok" : "no token data") };
    });
    // A quarter's model turns: the months panel counts the same turns.
    var months = (P.months || {}).series || [];
    var qTot = [0, 0, 0, 0], haveTot = false;
    months.forEach(function (mo, i) {
      var k = MON.indexOf(mo.month); if (k < 0) k = i;
      if (mo.turns != null && k >= 0 && k < 12) { qTot[Math.floor(k / 3)] += mo.turns; haveTot = true; }
    });
    var Q = Md.quarters.map(function (x, i) {
      var tot = haveTot ? Math.max(qTot[i] || 0, x.turns || 0) : (x.turns || 0);
      return { q: x, tot: tot };
    });
    var max = Math.max.apply(null, Q.map(function (r) { return r.tot; }).concat([1]));
    var strip = Q.map(function (r, i) {
      var x = r.q, lead = x.model ? 100 * (x.turns || 0) / max : 0, rest = Math.max(0, 100 * (r.tot - (x.turns || 0)) / max);
      var prev = i > 0 ? Md.quarters[i - 1].model : null, isNew = x.model && prev && prev !== x.model;
      var share = r.tot ? pct((x.turns || 0) / r.tot, 0) : "";
      var title = x.model ? x.quarter + ": " + x.model + " led with " + int(x.turns) + " turns" + (haveTot && r.tot ? " (" + share + " of " + int(r.tot) + ")" : "") +
        ", " + plural(x.models_used, "model") + " used" : x.quarter + ": no activity";
      return '<div class="bar-row mq-row' + (x.model ? "" : " mq-idle") + '" data-model-q="' + esc(x.quarter) + '" title="' + esc(title) + '">' +
        '<div class="name"><span class="mq-q">' + esc(x.quarter) + "</span> " + '<span class="mq-who">' + esc(x.model || "no activity") + "</span>" +
        (isNew ? ' <span class="mq-new">new</span>' : "") + "</div>" +
        '<div class="bar-track mq-track">' + (x.model ? '<div class="bar-fill" data-model-lead style="width:' + Math.max(1, lead).toFixed(1) + "%;background:" + colorOf[x.model] + '"></div>' : "") +
        (rest > 0.4 ? '<div class="mq-rest" data-model-rest style="width:' + rest.toFixed(1) + '%"></div>' : "") + "</div>" +
        '<div class="num">' + (x.model ? int(x.turns) + " turns" + (haveTot && r.tot ? " · " + share : "") + " · " + x.models_used + " models" : "—") + "</div></div>";
    }).join("");
    box.innerHTML = '<div class="card">' + bars(rows) + how(Md.how + ". " + int(val(Md.model_count)) + " models in all.") + "</div>" +
      '<div class="card mq" style="margin-top:1.5rem"><h3>Top model, quarter by quarter</h3><div class="mq-strip">' + strip + "</div>" +
      '<div class="fv-legend mq-legend"><span><i class="mq-key-lead"></i>Top model&#8217;s turns</span><span><i class="mq-key-rest"></i>Other models</span></div>' +
      how("Each quarter's bar is all its model turns" + (haveTot ? " (from the months above)" : "") + "; the coloured part is its top model's turns, the hatched part every other model's. " +
          "A colour is one model all year; “new” marks a quarter whose leader changed. The last figure is how many models that quarter used.") + "</div>";
  });

  // 7. Craft
  // Shapes, not tiles: skills you have and skills you used as two unit rows on
  // one scale, skill loads as the who-picked bar, the longest solo run as a
  // staircase of the steps the agent took on one prompt.
  function craftLadder(n, width) {
    var per = Math.max(1, Math.ceil(n / 48)), steps = Math.max(1, Math.ceil(n / per));
    var H = 120, L = 16, R = 8, top = 10, room = Math.max(40, width - L - R), sw = room / steps, gap = sw >= 5 ? 2 : sw >= 3 ? 1 : 0;
    var svg = svgEl("svg", { width: width, height: H + 26, role: "img", "data-craft": "ladder",
      "aria-label": "Longest solo run: " + plural(n, "step") + (per > 1 ? ", one stair per " + per + " steps" : "") });
    svgEl("circle", { cx: 7, cy: H, r: 6, fill: C.tomato, stroke: C.ink, "stroke-width": 2 }, svg);
    for (var i = 0; i < steps; i++) {
      var h = Math.max(3, (H - top) * (i + 1) / steps), x = L + i * sw;
      tip(svgEl("rect", { x: x.toFixed(1), y: (H - h).toFixed(1), width: Math.max(1, sw - gap).toFixed(1), height: h.toFixed(1),
        fill: i === steps - 1 ? C.forest : C.saffron, "data-craft-step": i + 1 }, svg),
        "Steps " + (i * per + 1) + (per > 1 ? "–" + Math.min(n, (i + 1) * per) : "") + " of " + int(n));
    }
    svgEl("line", { x1: 0, x2: width, y1: H + 1, y2: H + 1, stroke: C.ink, "stroke-width": 2 }, svg);
    svgText(svg, 0, H + 20, "your prompt", { "font-size": 12, "font-weight": 700, fill: C.ink });
    svgText(svg, width, H + 20, (per > 1 ? "1 stair = " + per + " steps" : "1 stair = 1 step"), { "font-size": 12, "text-anchor": "end", fill: C.soft });
    return svg;
  }
  safe("p-craft", function () {
    var Cr = P.craft || {};
    var box = $("p-craft");
    if (Cr.status === "no_data") { box.innerHTML = nodata(Cr); return; }
    var you = val(Cr.loads_by_you) || 0, agent = val(Cr.loads_by_agent) || 0, tot = (you + agent) || 1;
    var top = (Cr.top_skills || []).map(function (s) { return { name: s.name, value: s.loads, label: int(s.loads) }; });
    var have = val(Cr.skills_installed) || 0, used = val(Cr.skills_loaded) || 0, per = Math.max(1, Math.ceil(Math.max(have, used) / 120));
    var run = Cr.longest_unattended || {}, steps = val(run) || 0;
    function units(key, label, n, cls) {
      var dots = "";
      for (var i = 0, k = Math.ceil(n / per); i < k; i++) dots += "<i></i>";
      return '<div class="panel cv-unit" data-craft-units="' + key + '" title="' + esc(label + ": " + int(n)) + '"><div class="cv-row"><div class="stat-label">' + esc(label) +
        '</div><div class="stat-value small">' + int(n) + '</div></div><div class="cv-dots ' + cls + '" role="img" aria-label="' + esc(label + ": " + int(n) +
        (per > 1 ? ", one dot = " + per + " skills" : "")) + '">' + dots + "</div></div>";
    }
    box.innerHTML = '<div class="grid g2"><div class="card cv-skills"><h3>Skills you have, skills you used</h3>' +
      units("have", "Skills you have", have, "cv-have") + units("used", "Skills used", used, "cv-used") +
      '<div class="fv-legend"><span><i class="cv-key-have"></i>' + (per > 1 ? "1 dot = " + per + " skills" : "1 dot = 1 skill") + "</span></div>" +
      how("Skills you have: " + ((Cr.skills_installed || {}).how || "installed on this machine") + ". Skills used: " + ((Cr.skills_loaded || {}).how || "different skills loaded this year") +
          ". Used can pass have: a skill loaded from a plugin, a project or another machine's folder is not installed here.") + "</div>" +
      '<div class="card cv-run"><h3>Longest solo run</h3><div class="panel cv-unit" data-craft-run><div class="cv-row"><div class="stat-label">' +
      esc(run.harness ? "On one prompt · " + run.harness : "On one prompt") + '</div><div class="stat-value cv-focal">' + int(steps) + " steps</div></div></div>" +
      '<div class="cv-ladder"></div>' + how("Longest solo run: " + (run.how || "model turns from one of your prompts") + ".") + "</div></div>" +
      '<div class="grid g2" style="margin-top:1.5rem"><div class="card"><h3>Who picked the skill</h3>' +
      '<div class="panel cv-unit" data-craft-loads><div class="cv-row"><div class="stat-label">Skill loads</div><div class="stat-value small">' + int(val(Cr.skill_loads)) + "</div></div></div>" +
      '<div data-craft-split role="img" aria-label="' + esc("Skill loads: you named " + bnd(Cr.loads_by_you, int(you)) + ", the agent chose " + int(agent)) + '" style="display:flex;gap:2px;height:2.25rem;border:2px solid #151515;border-radius:9999px;overflow:hidden;margin:0.5rem 0 1rem;background:#FFFDF8">' +
      '<div style="width:' + (100 * you / tot) + '%;background:#E4572E" title="You named it: ' + esc(bnd(Cr.loads_by_you, int(you))) + '"></div><div style="flex:1;background:#1F4D3A" title="The agent chose it: ' + esc(int(agent)) + '"></div></div>' +
      '<dl class="kv"><dt><span class="swatch" style="background:#E4572E"></span> You named it</dt><dd>' + bnd(Cr.loads_by_you, int(you)) + " (" + pct(you / tot, 0) +
      ')</dd><dt><span class="swatch" style="background:#1F4D3A"></span> The agent chose it</dt><dd>' + int(agent) + " (" + pct(agent / tot, 0) + ")</dd></dl>" +
      how("Skill loads: " + ((Cr.skill_loads || {}).how || "times an agent opened a skill") + "; the bar is every load, split by who picked the skill.") +
      how((Cr.loads_by_you || {}).how) + '</div><div class="card"><h3>Most-loaded skills</h3>' + (top.length ? bars(top) : nodata({ reason: "no skill loads found in the logs" })) +
      "</div></div>";
    var lad = box.querySelector(".cv-ladder");
    if (steps > 0) onWidth(lad, function (w) { lad.innerHTML = ""; lad.appendChild(craftLadder(steps, w)); });
  });

  // 8. Nesting
  safe("p-nesting", function () {
    var N = P.nesting || {};
    var box = $("p-nesting");
    if (N.status !== "ok") { box.innerHTML = nodata(N); return; }
    var html = '<div class="nest">';
    N.levels.forEach(function (l, i) {
      if (i > 0) html += '<div class="nest-arrow" style="padding-left:' + (Math.min(i, 4) * 1.25) + 'rem"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M12 5v14M6 13l6 6 6-6"/></svg> delegates to</div>';
      html += '<div class="nest-level" style="margin-left:' + (Math.min(i, 4) * 1.25) + 'rem"><div class="depth">' + l.depth + '</div><div><div class="lname">' +
        esc(l.label) + '</div><div class="stat-note">' + int(l.sessions) + " sessions</div></div><div class=\"lnum\">" + big(l.turns) +
        "<small>" + pct(l.turn_share) + " of turns</small></div></div>";
    });
    html += "</div>" + how("Deepest chain: depth " + val(N.max_depth) + ". Links: " + int(N.links.provider) + " from provider subagent records, " +
      int(N.links.spawn_call) + " matched to an agent's session-start command, " + int(N.links.unlinked) + " agent-started sessions with no matching command (placed at depth 1). " + N.how);
    box.innerHTML = html;
  });

  // 9. Projects. With categories of work: a river of the year (one smooth band
  // per category, months along the flow, thickness = that month's turns or your
  // prompts), a 100-square waffle of the year's share, then the four tiles.
  function riverBands(sp, k, mutedName) {
    var mi = MEASURE_IDX[k];
    function of(get) { return sp.months.map(function (m) { var a = get(m); return (a && a[mi]) || 0; }); }
    var named = sp.keys.map(function (key, i) {
      return { key: key, name: (sp.labels || {})[key] || key, color: SERIES_COLORS[i % SERIES_COLORS.length], v: of(function (m) { return m.parts[key]; }) };
    });
    // inside out: the biggest category in the middle, smaller ones toward the banks
    var order = [];
    named.forEach(function (b, i) { if (i % 2) order.push(b); else order.unshift(b); });
    var other = { key: "other", name: "Other work", color: C.sand, v: of(function (m) { return m.other; }) };
    var muted = { key: "muted", name: mutedName || "Muted", color: BUCKET_COLOR, muted: true, v: of(function (m) { return m.bucket; }) };
    return [other].concat(order, [muted]).filter(function (b) { return b.v.some(function (x) { return x > 0; }); });
  }
  function workRiver(sp, k, flags, inWindow, mutedName, width) {
    return V.river(riverBands(sp, k, mutedName), sp.months.map(function (m) { return m.month; }), {
      width: width, unit: MEASURE_NAME[k], measure: k, cls: "work-river", label: "work by month, " + MEASURE_NAME[k] + " by category",
      // months whose logs are partial keep the month chart's hatching
      hatch: sp.months.map(function (m, i) { var f = flags[i]; return !!(f && f.tier && f.tier !== "native" && inWindow[i] !== false); }) });
  }
  // The year's share as 100 squares (largest remainder), in the river's colours.
  function workWaffle(groups, width) {
    return V.waffle(groups, width, { cls: "work-waffle", label: "share of the year by category, one square per percent" });
  }
  // A "Main work" style tag on the bar row of that name: the number it would
  // have printed as a tile already sits on the row.
  function markRow(root, name, tag) {
    if (!root || !name) return;
    Array.prototype.some.call(root.querySelectorAll(".bar-row"), function (r) {
      var nm = r.querySelector(".name");
      if (!nm || nm.textContent.trim() !== String(name)) return false;
      r.classList.add("row-main"); r.setAttribute("data-main-row", tag);
      nm.insertAdjacentHTML("beforeend", ' <span class="tag main-tag">' + esc(tag) + "</span>");
      return true;
    });
  }
  safe("p-projects", function () {
    var Pr = P.projects || {};
    var box = $("p-projects");
    if (Pr.status !== "ok") { box.innerHTML = nodata(Pr); return; }
    var rows = Pr.rows.slice(0, 10).map(function (r) { return { name: r.name, value: r.turns, label: big(r.turns) + " turns" }; });
    var bw = Pr.busiest_week_tokens || {}, bt = Pr.busiest_week_turns || {}, ls = Pr.longest_session || {};
    var Wk = Pr.work && Pr.work.status === "ok" ? Pr.work : null;
    var Mo = P.months || {};
    var sp = Wk && Mo.split && Mo.split.category && Mo.split.category.status === "ok" ? Mo.split.category : null;
    var work = "";
    if (Wk) {
      var named = Wk.rows.filter(function (r) { return !r.bucket; });
      var cv = Wk.coverage || {};
      // what is still not read, by reason: a small bar picture behind the info toggle
      var notReadBox = function (nr) {
        if (!nr || !nr.reasons || !nr.reasons.length) return "";
        var rows = nr.reasons.map(function (r) {
          return { name: r.label, value: r.your_prompts, label: int(r.your_prompts) + " prompts · " + big(r.turns) + " turns", color: BUCKET_COLOR };
        });
        return '<div class="how card-skip not-read-box"><h4>Still not read: ' + pct(nr.your_prompt_share, 0) + " of your prompts, " +
          pct(nr.turn_share, 0) + " of turns</h4>" + bars(rows, { lead: false }) + "<p>" + esc(nr.how.charAt(0).toUpperCase() + nr.how.slice(1)) + ".</p></div>";
      };
      var cvText = cv.read ? "Read from the session itself: " + pct(cv.read.turn_share, 0) + " of model turns; subagents and agent-started runs inside a read session take its category: " +
        pct((cv.inherited || {}).turn_share || 0, 0) + "; not read: " + pct((cv["not read"] || {}).turn_share || 0, 0) + "." : "";
      // the category descriptions sit behind the section's info toggle, never on the card
      var described = '<div class="how card-skip">' +
        '<dl class="work-list card-skip">' + named.concat(Wk.rows.filter(function (r) { return r.bucket; })).map(function (r) {
          return "<div" + (r.bucket ? ' class="routine"' : "") + "><dt>" + esc(r.name) + (r.routine ? ' <span class="tag-muted">runs on its own</span>' : "") + "</dt><dd>" + esc(r.description) +
            ' <span class="num">' + int(r.sessions) + " sessions · " + big(r.turns) + " turns · " + pct(r.share, r.share < 0.01 ? 1 : 0) + " of turns</span></dd></div>";
        }).join("") + "</dl></div>";
      work = '<div class="card work-card"><div class="work-top"><h3>Your year, by kind of work</h3>' +
        (sp ? segButtons("Measure", [["turns", "Turns"], ["prompts", "Your prompts"]], "turns") : "") + "</div>" +
        (sp ? '<div class="work-river-box"></div><div class="legend work-legend"></div>' : "") +
        '<div class="work-mix"><div class="work-waffle-box"></div><div class="work-key"></div></div>' +
        described + how(Wk.how + ". " + cvText).replace('<p class="how">', '<p class="how card-skip">') + notReadBox(Wk.not_read) +
        (sp ? how("The river: " + sp.how + ". Hatched months: most records come from the session archive or counts-only logs, so they run low.").replace('<p class="how">', '<p class="how card-skip">') : "") +
        '<p class="caution card-skip">Agents named these categories; check them before sharing.</p></div>';
    }
    // Busiest week: the year's weeks as a strip of token bars from the calendar,
    // the busiest one marked. Longest session: a ticket, as in Records.
    var cal = ((P.records || {}).calendar || {}), wkFrom = (String(val(bw) || "").match(/from (\d{4}-\d{2}-\d{2})/) || [])[1];
    function mondayOf(iso) { var t = Date.UTC(+iso.slice(0, 4), +iso.slice(5, 7) - 1, +iso.slice(8, 10)), d = new Date(t); return new Date(t - ((d.getUTCDay() + 6) % 7) * 864e5).toISOString().slice(0, 10); }
    function weekStrip() {
      var days = cal.status === "ok" && Array.isArray(cal.days) ? cal.days : [], ti = (cal.fields || []).indexOf("tokens"), di = (cal.fields || []).indexOf("date");
      if (!days.length || ti < 0 || di < 0 || !wkFrom) return "";
      var sums = {}, keys = [];
      days.forEach(function (d) { var k = mondayOf(String(d[di])); if (!(k in sums)) { sums[k] = 0; keys.push(k); } sums[k] += +d[ti] || 0; });
      keys.sort();
      var first = keys[0], last = keys[keys.length - 1], weeks = [];
      for (var t = Date.parse(first + "T00:00:00Z"); t <= Date.parse(last + "T00:00:00Z"); t += 7 * 864e5) { var k = new Date(t).toISOString().slice(0, 10); weeks.push({ k: k, v: sums[k] || 0 }); }
      if (!weeks.some(function (w) { return w.k === wkFrom; })) return "";
      var max = Math.max.apply(null, weeks.map(function (w) { return w.v; }).concat([1])), W = 4, G = 1, H = 48, vw = weeks.length * (W + G);
      return '<svg class="wk-strip" viewBox="0 0 ' + vw + " " + H + '" preserveAspectRatio="none" role="img" aria-label="Tokens week by week; the busiest week is marked">' + weeks.map(function (w, i) {
        var h = w.v ? Math.max(1.5, H * w.v / max) : 0, on = w.k === wkFrom;
        return h ? '<rect x="' + i * (W + G) + '" y="' + (H - h).toFixed(1) + '" width="' + W + '" height="' + h.toFixed(1) + '" fill="' + (on ? C.tomato : C.lift) + '"' + (on ? " data-busiest-week" : "") + "></rect>" : "";
      }).join("") + "</svg>";
    }
    var strip = weekStrip(), wkName = val(bw) ? val(bw).replace(/ \(from.*$/, "") : "—";
    var weekBox = '<div class="panel wk-week" data-work-shape="week"><div class="stat-label">Busiest week</div><div class="stat-value small">' + esc(wkName) + "</div>" +
      (strip || '<div class="ticket wk-ticket"><div class="stub"><div class="na">' + esc(wkName) + '</div></div><div class="body"><div class="t-note">most measured tokens</div></div></div>') +
      '<div class="stat-note">' + esc(val(bw) ? bnd(bw.tokens_bound, big(bw.tokens)) + " tokens · " + int(bw.turns) + " turns" : "no token data") + "</div></div>";
    var longBox = '<div class="panel wk-long" data-work-shape="session"><div class="ticket wk-ticket"><div class="stub"><div class="na">one session</div></div><div class="body">' +
      '<div class="t-title stat-label">Longest session</div><div class="t-value stat-value">' + esc(int(val(ls)) + " turns") + '</div><div class="t-note">' + esc([ls.project, ls.harness].filter(Boolean).join(" · ")) + "</div></div></div></div>";
    var projHead = "Where the turns went: " + int(val(Pr.count)) + " folders and repositories";
    box.innerHTML = work + '<div class="grid g2 wk-shapes" data-peers' + (Wk ? ' style="margin-top:1.5rem"' : "") + ">" + weekBox + longBox + "</div>" +
      '<div class="card wk-where" style="margin-top:1.5rem"><h3>' + esc(projHead) + "</h3>" + '<div class="wk-where-list' + (Wk ? " card-skip" : "") + '">' + bars(rows) +
      how((Pr.count || {}).how + ". Busiest week by turns: " + (val(bt) || "—") + " (" + int(bt.turns) + " turns). " +
        (strip ? "The strip: measured tokens week by week from the calendar, Monday to Sunday; the marked bar is the busiest week. " : "") + (Pr.projects_note || "")) +
      '<p class="caution">Project names are your folder and repository names; check them before sharing the poster.</p></div></div>';
    // the main project (no category data) is a tag on its own bar
    if (!Wk && val(Pr.main_project)) markRow(box.querySelector(".wk-where .bars"), val(Pr.main_project), "Main project");
    if (!Wk) return;
    var riverBox = box.querySelector(".work-river-box"), legend = box.querySelector(".work-legend");
    var waffleBox = box.querySelector(".work-waffle-box"), key = box.querySelector(".work-key");
    var series = Mo.series || [];
    var flags = series.map(monthFlag), inWindow = series.map(function (s) { return s.in_window !== false; });
    var hatched = sp ? sp.months.map(function (m, i) { var f = flags[i]; return !!(f && f.tier && f.tier !== "native" && inWindow[i] && m.total[0]); }) : [];
    var state = { k: "turns" };
    var mutedWords = Wk.rows.filter(function (r) { return r.bucket; }).map(function (r) { return r.routine ? "routines" : r.name.toLowerCase(); })
      .filter(function (x, i, a) { return a.indexOf(x) === i; }).join(", ");
    // the year's groups, coloured as in the river: top categories in the accents,
    // the rest as other work, routines and sessions not read or unclear muted
    function groups(k) {
      var field = k === "prompts" ? "your_prompts" : "turns";
      var keys = sp ? sp.keys : [], out = [], other = 0;
      Wk.rows.forEach(function (r) {
        var v = +r[field] || 0, ki = keys.indexOf(r.name);
        if (r.bucket) out.push({ name: r.name, value: v, color: BUCKET_COLOR, muted: true, routine: !!r.routine });
        else if (sp && ki < 0) other += v;
        else out.push({ name: r.name, value: v, color: sp ? SERIES_COLORS[ki % SERIES_COLORS.length] : SERIES_COLORS[out.length % SERIES_COLORS.length], ki: ki });
      });
      if (!sp) out.forEach(function (g, i) { if (!g.muted && i >= 8) g.color = C.sand; });
      var named = out.filter(function (g) { return !g.muted; }), muted = out.filter(function (g) { return g.muted; });
      if (other) named.push({ name: "Other work", value: other, color: C.sand });
      return named.concat(muted).filter(function (g) { return g.value > 0; });
    }
    function draw() {
      var gs = groups(state.k), total = gs.reduce(function (s, g) { return s + g.value; }, 0) || 1;
      if (sp) {
        riverBox.innerHTML = "";
        riverBox.appendChild(workRiver(sp, state.k, flags, inWindow, mutedWords.charAt(0).toUpperCase() + mutedWords.slice(1), Math.max(280, riverBox.clientWidth || box.clientWidth - 48)));
        legend.innerHTML = '<span><span class="swatch muted-dash" aria-hidden="true"></span>Grey: ' + esc(mutedWords) + "</span>" +
          (hatched.some(Boolean) ? '<span><span class="swatch hatch" aria-hidden="true"></span>Hatched: partial logs</span>' : "");
      }
      waffleBox.innerHTML = "";
      waffleBox.appendChild(workWaffle(gs, Math.max(160, Math.min(300, waffleBox.clientWidth || 260))));
      key.innerHTML = bars(gs.map(function (g) {
        return { name: g.name + (g.routine ? " (runs on its own)" : ""), value: g.value, color: g.color, label: pct(g.value / total, g.value / total < 0.01 ? 1 : 0) };
      }), { lead: false }).replace('<div class="bars">', '<div class="bars work-bars">');
      markRow(key, val(Wk.main), "Main work");
    }
    if (sp) wireSeg(box.querySelector(".work-top .seg"), function (v) { state.k = v; draw(); });
    onWidth(riverBox || waffleBox, function () { draw(); });
  });

  // 10. Beyond the terminal
  // Each plugin is a set of bars on its own scale; a pair (PRs opened and
  // merged, commits and those on default branches) is one bar with the inner
  // count drawn inside it. A metric with no data keeps its row, as an empty
  // dashed track.
  safe("p-beyond", function () {
    var B = P.beyond || {};
    var box = $("p-beyond");
    var plugins = B.plugins || [];
    if (!plugins.length) { box.innerHTML = nodata(B); return; }
    var ORDER = { github: ["contributions", "commits", "commits_default_branches", "prs_opened", "prs_merged", "reviews", "private_contributions", "repos"],
                  google: ["emails_sent", "drafts", "docs", "slides", "sheets"] };
    var INNER = { github: { commits: "commits_default_branches", prs_opened: "prs_merged" } };
    var TINT = { github: [C.forest, C.lift], google: [C.tomato, C.saffron] };
    function ordered(p) {
      var keys = Object.keys(p.metrics || {}), first = ORDER[p.name] || [];
      return first.filter(function (k) { return keys.indexOf(k) >= 0; })
        .concat(keys.filter(function (k) { return first.indexOf(k) < 0; }));
    }
    function shown(mm) { return mm.value == null ? "no data" : bnd(mm.bound, int(mm.value)); }
    box.innerHTML = '<div class="grid g2">' + plugins.map(function (p) {
      var on = p.status === "ok" || p.status === "partial", body;
      if (on) {
        var M = p.metrics || {}, inner = INNER[p.name] || {}, tint = TINT[p.name] || [C.ink, C.soft], skip = {}, none = [];
        Object.keys(inner).forEach(function (k) { if (M[k] && M[k].value != null && M[inner[k]] && M[inner[k]].value != null) skip[inner[k]] = k; });
        var max = Math.max.apply(null, Object.keys(M).map(function (k) { return M[k].value || 0; }).concat([1]));
        var rows = ordered(p).filter(function (k) { return !skip[k]; }).map(function (k) {
          var mm = M[k] || {}, ik = inner[k] && skip[inner[k]] === k ? inner[k] : null, im = ik ? M[ik] : null, nd = mm.value == null;
          if (nd) none.push(mm.label || k);
          var w = nd ? 0 : Math.max(1, 100 * mm.value / max), iw = im ? Math.max(0.5, 100 * im.value / max) : 0;
          var name = esc(mm.label || k) + (im ? ' <span class="bv-in"><span class="fv-sr">\u00b7 </span><i style="background:' + tint[0] + '"></i>' + esc(im.label || ik) + "</span>" : "");
          var title = (mm.label || k) + ": " + shown(mm) + (im ? "; " + (im.label || ik) + ": " + shown(im) : "");
          return '<div class="bar-row bv-row' + (nd ? " bv-none" : "") + '" data-beyond-metric="' + esc(k) + '" title="' + esc(title) + '"><div class="name">' + name + "</div>" +
            '<div class="bar-track bv-track">' + (nd ? "" : '<div class="bar-fill" style="width:' + w.toFixed(1) + "%;background:" + (im ? tint[1] : tint[0]) + '"></div>') +
            (im ? '<div class="bv-inner" data-beyond-inner="' + esc(ik) + '" style="width:' + iw.toFixed(1) + "%;background:" + tint[0] + '"></div>' : "") + "</div>" +
            '<div class="num">' + (nd ? '<span class="tag">no data</span>' : esc(shown(mm)) + (im ? " · " + esc(shown(im)) : "")) + "</div></div>";
        }).join("");
        body = '<div class="bars bv-bars">' + rows + "</div>" + (p.notes && p.notes.length ? how(p.notes.join(" ")) : "") +
          (none.length ? how("No data for " + none.join(", ") + ": " + (p.reason || "the plugin could not read it") + ".") : "");
      } else body = nodata({ reason: (p.status === "error" ? "Error: " : "Plugin off: ") + p.reason });
      return '<div class="card bv-card" data-beyond-plugin="' + esc(p.name) + '"><div class="section-head" style="margin-bottom:0.75rem"><h3 style="margin:0">' + esc(p.label) + '</h3><span class="tag ' + (on ? "pos" : "") + '">' +
        esc(on ? (p.status === "partial" ? "partly read" : "read") : "off") + "</span></div>" + body + "</div>";
    }).join("") + "</div>" + how("Each plugin's bars share one scale, its largest count. An inner bar is a part of its row: merged PRs inside opened PRs, default-branch commits inside all commits.");
  });

  // 11. Harnesses
  safe("p-harnesses", function () {
    var Hn = P.harnesses || {};
    var box = $("p-harnesses");
    if (Hn.status !== "ok") { box.innerHTML = nodata(Hn); return; }
    var rows = Hn.rows.filter(function (r) { return r.time_share; }).map(function (r) {
      return { name: r.label, value: r.time_share, label: pct(r.time_share, 0) + " · " + int(r.active_hours) + " h" };
    });
    var off = Hn.rows.filter(function (r) { return !r.time_share; }).map(function (r) { return r.label; });
    var noPrompt = Hn.rows.filter(function (r) { return r.sessions_no_prompt > 0; }).map(function (r) { return r.label + " " + int(r.sessions_no_prompt); });
    var base = String(Hn.how || "").replace(/\.?\s*$/, ".");
    box.innerHTML = '<div class="card">' + bars(rows) + how(base + (off.length ? " Adapters with no data here: " + off.join(", ") + "." : "") +
      (noPrompt.length ? " Sessions with model turns but no prompt read: " + noPrompt.join(", ") + "." : "")) + "</div>";
    var hs = ((P.months || {}).split || {}).harness;
    if (hs && hs.status === "ok") {
      var card = el("div", { "class": "card", style: "margin-top:1.5rem" }, '<h3>Share of model turns by harness, month by month</h3>');
      var holder = el("div", { "class": "month-chart" });
      var legend = el("div", { "class": "legend" });
      card.appendChild(holder); card.appendChild(legend);
      card.appendChild(el("div", null, how("Each bar is 100% of that month's model turns. Months with none are left empty.")));
      box.appendChild(card);
      legend.innerHTML = hs.keys.map(function (key, i) {
        return '<span><span class="swatch" style="background:' + SERIES_COLORS[i % SERIES_COLORS.length] + '"></span>' + esc((hs.labels || {})[key] || key) + "</span>";
      }).join("") + (hs.other_label ? '<span><span class="swatch" style="background:' + C.sand + '"></span>Other</span>' : "");
      onWidth(holder, function (w) { holder.innerHTML = ""; holder.appendChild(shareStrip(hs, Math.max(280, w))); });
    }
  });

  // 12. Records
  safe("p-records", function () {
    var R = P.records || {};
    var box = $("p-records");
    if (R.status !== "ok") { box.innerHTML = nodata(R); return; }
    function ticket(title, dateIso, value, note) {
      var d = day(dateIso);
      return '<div class="ticket"><div class="stub">' + (d ? '<div class="mon">' + d.mon + '</div><div class="day">' + d.day + "</div>" : '<div class="na">all year</div>') +
        '</div><div class="body"><div class="t-title">' + esc(title) + '</div><div class="t-value">' + esc(value) + '</div><div class="t-note">' + esc(note || "") + "</div></div></div>";
    }
    // A ticket shows only when its number is in the file (older files lack some).
    var list = [];
    var hu = R.highest_usage_day, td = R.top_token_day, lw = R.longest_working_day, sw = R.biggest_swarm;
    var ms = R.most_subagents_day, wc = R.widest_clock_span, mp = R.most_prompts_day, lp = R.long_prompt_p99;
    if (hu) list.push(ticket("Highest-usage day", val(hu), int(hu.turns) + " model turns", "most turns in one day"));
    if (td) list.push(ticket("Top token day", val(td), bnd(td.tokens_bound, big(td.tokens)) + " tokens", "most measured tokens in one day"));
    if (lw) list.push(ticket("Longest working day", val(lw), (lw.hours == null ? "—" : lw.hours) + " hours",
      lw.day_hours && lw.day_hours !== 24
        ? "first to last activity; the clocks changed that night, so the day had " + lw.day_hours + " hours"
        : "first to last activity"));
    if (sw) list.push(ticket("Biggest agent swarm", sw.on, int(val(sw)) + " agents at once", "agent- or scheduler-started sessions open together"));
    if (ms) {
      var split = [];
      if (ms.provider != null) split.push(int(ms.provider) + " provider subagents");
      if (ms.spawn_linked != null) split.push(int(ms.spawn_linked) + " spawned");
      var rest = (+val(ms) || 0) - (+ms.provider || 0) - (+ms.spawn_linked || 0);
      if (split.length && rest > 0) split.push(int(rest) + " other agent- or scheduler-started");
      list.push(ticket("Most agent-started sessions in a day", ms.on, int(val(ms)) + " started",
        split.length ? split.join(", ") : "agent- or scheduler-started sessions begun that day"));
    }
    if (wc) list.push(ticket("Widest clock span", null, val(wc) >= 48 ? (val(wc) / 24).toFixed(1) + " days" : val(wc) + " hours",
      "one session, first to last message" + (wc.harness ? " (" + wc.harness + ")" : "")));
    if (mp) list.push(ticket("Most prompts in a day", mp.on, bnd(mp, int(val(mp))) + " prompts", "your own prompts" + (mp.bound === "upper" ? " (at most)" : "")));
    if (lp) {
      var lpNote = [];
      if (lp.words_p99 != null) lpNote.push("about " + int(val(lp.words_p99)) + " words");
      if (lp.longest_under_cutoff != null) lpNote.push("longest measured prompt " + int(val(lp.longest_under_cutoff)) + " characters");
      if (lp.pasted_documents != null) lpNote.push(int(val(lp.pasted_documents)) + " pasted documents left out");
      list.push(ticket("1 in 100 prompts is longer than", null, val(lp) == null ? "—" : bnd(lp, int(val(lp))) + " characters", lpNote.join("; ")));
    } else if (R.longest_prompt) {
      var lo = R.longest_prompt;
      list.push(ticket("Longest single prompt", null, int(val(lo)) + " characters", "about " + int(lo.words) + " words; " +
        int(lo.pasted_documents) + " pasted documents (over 20,000 characters) left out"));
    }
    box.innerHTML = '<div class="tickets">' + list.join("") + "</div>";
    var cal = R.calendar;
    if (cal && cal.status === "ok") {
      var card = el("div", { "class": "card", style: "margin-bottom:1.5rem" });
      var head = el("div", { "class": "section-head", style: "margin-bottom:0.75rem" }, '<h3 style="margin:0">Every day of the year</h3>' +
        segButtons("Calendar measure", [["turns", "Turns"], ["tokens", "Tokens"], ["prompts", "Your prompts"]], "turns"));
      var holder = el("div", { "class": "cal-box" });
      var legend = el("div", { "class": "legend", style: "margin-top:0.5rem" });
      card.appendChild(head); card.appendChild(holder); card.appendChild(legend);
      card.appendChild(el("div", null, how(cal.how + ". Ringed: the record days above.")));
      box.insertBefore(card, box.firstChild);
      var marks = {};
      [hu, td, lw, mp].forEach(function (x) { if (x && val(x)) marks[val(x)] = true; });
      [sw, ms].forEach(function (x) { if (x && x.on) marks[x.on] = true; });
      var measure = "turns";
      function drawCal() {
        holder.innerHTML = "";
        holder.appendChild(calendarSvg(cal.days, measure, Math.max(280, holder.clientWidth), marks, legend));
      }
      wireSeg(head, function (k) { measure = k; drawCal(); });
      onWidth(holder, drawCal);
    }
  });
  function calendarSvg(days, k, width, marks, legend) {
    var idx = { turns: 1, tokens: 2, prompts: 3 }[k];
    return V.calendar(days.map(function (d) { return [d[0], d[idx]]; }), { year: String(DATA.window.from).slice(0, 4), from: DATA.window.from, to: DATA.window.to,
      width: width, unit: MEASURE_NAME[k], fmt: k === "tokens" ? big : int, marks: marks, legend: legend });
  }

  // 13. World: the two public boards as pictures, then your peaks against your
  // normal as bar pairs and your habits as dot grids (no number-only tiles).
  safe("p-world", function () {
    var W = P.world || {};
    var box = $("p-world");
    var L = W.leaderboards || {};
    var ts = L.tokscale || {}, oc = L.opencode || {};
    var lowTok = (W.your_tokens || {}).bound === "lower";
    var tsHtml = ts.status === "ok"
      ? '<div class="stat-label">tokscale.ai leaderboard</div><div class="stat-value" data-card-row="tokscale.ai rank" data-card-value="#' + int(ts.rank) + (lowTok ? " or better" : "") + " of " + int(ts.of) + '">#' + int(ts.rank) + (lowTok ? " or better" : "") + '</div><div class="stat-note">of ' + int(ts.of) +
        " · ahead of " + (lowTok ? "at least " : "") + pct(ts.beats_percent / 100, 1) + " · #1 has " + big(ts.top_total) + "</div>" +
        '<div class="strip" role="img" aria-label="ahead of ' + pct(ts.beats_percent / 100, 1) + '"><div class="fill" style="width:' + Math.max(0, Math.min(100, ts.beats_percent)).toFixed(1) +
        '%"></div><div class="mark" style="left:' + Math.max(0, Math.min(100, ts.beats_percent)).toFixed(1) + '%"></div></div><div class="strip-ends"><span>#' + int(ts.of) + "</span><span>you #" + int(ts.rank) +
        (lowTok ? " or better" : "") + "</span><span>#1</span></div>" +
        how("You plus " + int(ts.participants) + " listed users; read " + ts.read_at + ". " + ts.caveat + (lowTok ? " Your total is a lower bound, so your true rank can only be higher." : ""))
      : '<div class="stat-label">tokscale.ai leaderboard</div>' + nodata({ reason: ts.reason || "not read" });
    var ocHtml = oc.status === "ok"
      ? '<div class="stat-label">opencode.ai/data</div><div class="stat-value small" data-card-row="Your week vs a typical OpenCode week" data-card-value="' + (oc.ratio != null ? bnd(lowTok ? "lower" : null, oc.ratio + "x") : "—") + '">' + (oc.ratio != null ? bnd(lowTok ? "lower" : null, oc.ratio + "x") : "—") +
        '</div><div class="stat-note">your average week vs a typical OpenCode week</div>' +
        (oc.your_average_week && oc.model_user_week_median ? '<div style="margin-top:1rem">' + bars([
          { name: "Your average week", value: oc.your_average_week, label: bnd(lowTok ? "lower" : null, big(oc.your_average_week)) },
          { name: "Typical OpenCode week", value: oc.model_user_week_median, label: big(oc.model_user_week_median) }]) + "</div>" : "") +
        how("Your average week (" + bnd(lowTok ? "lower" : null, big(oc.your_average_week)) + " tokens) against a typical OpenCode model-user week (" + big(oc.model_user_week_median) +
          "). No per-person ranking is published. Read " + oc.read_at + ". " + (oc.caveat || ""))
      : '<div class="stat-label">opencode.ai/data</div>' + nodata({ reason: oc.reason || "not read" });
    // Peaks against normal: each ratio drawn as its two bars.
    var M = W.busiest_vs_typical_month || {}, Wk = W.busiest_vs_average_week || {}, L30 = W.last_30_days;
    var peaks = "", notes = [];
    if (val(M) != null) {
      peaks += '<h3 class="world-sub" data-world-shape="month">Busiest month: ' + bnd(M, val(M) + "x") + " typical</h3>" + bars([
        { name: "Busiest month", value: M.busiest, label: int(M.busiest) + " turns" },
        { name: "Typical month", value: M.typical, label: int(M.typical) }]);
      notes.push("Busiest vs typical month: " + (M.how || "model turns in your busiest month against the median month") + ".");
    }
    if (val(Wk) != null) {
      peaks += '<h3 class="world-sub" data-world-shape="week">Busiest week: ' + bnd(Wk, val(Wk) + "x") + " average</h3>" + bars([
        { name: "Busiest week", value: Wk.busiest, label: bnd(Wk, big(Wk.busiest)) + " tokens" },
        { name: "Average week", value: Wk.average, label: big(Wk.average) }]);
      notes.push("Busiest vs average week: " + (Wk.how || "tokens in your busiest week against the average week") + ".");
    }
    if (L30 && val(L30) != null) {
      var avg30 = Wk.average ? Wk.average * 30 / 7 : null, f = day(L30.from) || {}, t = day(L30.to) || {};
      peaks += '<h3 class="world-sub" data-world-shape="last30">Last 30 days, ' + esc(f.label) + "–" + esc(t.label) + "</h3>" + bars([
        { name: "Last 30 days", value: val(L30), label: bnd(L30, big(val(L30))) }].concat(avg30 ? [
        { name: "An average 30 days", value: avg30, label: "~" + big(avg30) }] : []));
      notes.push("Last 30 days: tokens from " + L30.from + " to " + L30.to + ", to compare with a usage dashboard." +
        (avg30 ? " An average 30 days is your average week × 30 / 7." : ""));
    }
    // Habits as dot grids: every day of the window, and 100 model turns.
    var cons = W.consistency || {}, hoi = W.hands_on_intensity, habits = "";
    if (cons.days) {
      habits += '<h3 class="world-sub" data-world-shape="consistency">' + pct(val(cons), 0) + " of days with any agent activity</h3>" +
        dotGrid("dot", cons.days, cons.active_days, 23, [C.forest, C.paper, "rgba(21,21,21,0.35)"],
          [int(cons.active_days) + " days with any agent activity", int(cons.days - cons.active_days) + " idle days"]) +
        gridKey([[C.forest, int(cons.active_days) + " with any activity", 1], [C.paper, int(cons.days - cons.active_days) + " idle, of " + int(cons.days) + " days", 1]],
          ["Days with any activity", int(cons.active_days) + " of " + int(cons.days)]);
      notes.push("Consistency: " + (cons.how || "days with any activity / days in the window") + "; dots run in order of count, not date.");
    }
    if (val(hoi) != null) {
      var per100 = val(hoi) * 100;
      habits += '<h3 class="world-sub" data-world-shape="hands-on">Hands-on: ' + bnd(hoi, pct(val(hoi))) + " of turns</h3>" +
        dotGrid("square", 100, per100, 20, [C.tomato, C.lift, C.forest],
          [bnd(hoi, per100.toFixed(1).replace(/\.0$/, "")) + " of these 100 model turns answer a prompt of yours", "the rest run on their own"]) +
        gridKey([[C.tomato, "Your prompts, " + bnd(hoi, per100.toFixed(1).replace(/\.0$/, "")) + " per 100"], [C.lift, "100 model turns"]],
          ["Your prompts per 100 model turns", bnd(hoi, per100.toFixed(1).replace(/\.0$/, ""))]);
      notes.push("Hands-on intensity: " + (hoi.how || "your prompts per model turn") + ".");
    }
    box.innerHTML = '<div class="grid g2"><div class="card feature">' + tsHtml + '</div><div class="card">' + ocHtml + "</div></div>" +
      (peaks || habits ? '<div class="grid g2 world-shapes">' + (peaks ? '<div class="card" data-world-card="peaks">' + peaks + "</div>" : "") +
        (habits ? '<div class="card" data-world-card="habits">' + habits + "</div>" : "") + "</div>" : "") +
      how(notes.join(" "));
  });

  // 14. Manners: the working day and the no-break nights, the rates per 100
  // prompts with their counts, and the off-hours days with their prompts.
  safe("p-manners", function () {
    var Mn = P.manners || {};
    var box = $("p-manners");
    if (Mn.status !== "ok") { box.innerHTML = nodata(Mn); return; }
    box.innerHTML = mannersCharts(Mn) +
      how((basisText(Mn.basis) ? "Counted from " + basisText(Mn.basis) + ". " : "") +
        "Per 100: matches in your prompts whose words were counted (the measured prompts); the word lists are in the skill's metrics reference. " +
        "Early start: 1 in 10 days starts earlier; late finish: 1 in 10 evenings ends later. Lunch hour is 12:00 to 13:00; holidays are public holidays. " +
        "A no-break night has no 2-hour gap between your prompts; dots run in order of count, not date.");
  });

  function hm(text) {
    var m = /^(\d{1,2}):(\d{2})$/.exec(String(text || ""));
    return m ? +m[1] + +m[2] / 60 : null;
  }
  function mannersCharts(Mn) {
    var out = "", dayCard = "";
    var e = Mn.earliest || {}, l = Mn.latest || {};
    var early = hm(val(e)), typS = hm(e.typical), late = hm(val(l)), typE = hm(l.typical);
    if (early != null && typS != null && late != null && typE != null) {
      if (e.evening_before) early -= 24;
      if (l.after_midnight || late < 12) late += 24;
      if (typE < 12) typE += 24;
      var lo = Math.floor(Math.min(early, typS)) - 1, hi = Math.ceil(Math.max(late, typE)) + 1, span = hi - lo;
      function at(v) { return (100 * (v - lo) / span).toFixed(2) + "%"; }
      function clockText(v) { v = ((v % 24) + 24) % 24; var hh = Math.floor(v), mm = Math.round((v - hh) * 60); if (mm === 60) { hh = (hh + 1) % 24; mm = 0; } return (hh < 10 ? "0" : "") + hh + ":" + (mm < 10 ? "0" : "") + mm; }
      var ticks = "";
      for (var t = Math.ceil(lo / 3) * 3, ti = 0; t <= hi; t += 3, ti++) ticks += '<span class="tick' + (ti % 2 ? " tick-alt" : "") + '" style="position:absolute;left:' + at(t) + ';transform:translateX(-50%)">' + clockText(t) + "</span>";
      var startNote = e.evening_before ? " (evening before)" : "", endNote = l.after_midnight ? " (after midnight)" : "";
      dayCard += "<h3>Your working day</h3>" +
        '<div class="strip day-strip" role="img" aria-label="typical day ' + esc(e.typical) + " to " + esc(l.typical) + '">' +
        '<div class="fill" style="left:' + at(typS) + ";width:" + (100 * (typE - typS) / span).toFixed(2) + '%;background:' + C.forest + '"></div>' +
        '<div class="mark" style="left:' + at(early) + '" title="early start ' + esc(val(e)) + startNote + '"></div><div class="mark" style="left:' + at(late) + '" title="late finish ' + esc(val(l)) + endNote + '"></div></div>' +
        '<div class="strip-ends" style="position:relative;height:1rem">' + ticks + "</div>" +
        '<dl class="kv" style="margin-top:1rem"><dt data-card-row="Typical day" data-card-value="' + esc(e.typical) + "–" + esc(l.typical) + '"><span class="swatch" style="background:' + C.forest + '"></span> Typical day (median start to end)</dt><dd>' + esc(e.typical) + "–" + esc(l.typical) +
        '</dd><dt data-card-row="Early start" data-card-value="' + esc(val(e)) + startNote + '"><span class="swatch" style="background:' + C.tomato + ';border-radius:50%"></span> Early start' + startNote + "</dt><dd>" + esc(val(e)) +
        '</dd><dt data-card-row="Late finish" data-card-value="' + esc(val(l)) + endNote + '"><span class="swatch" style="background:' + C.tomato + ';border-radius:50%"></span> Late finish' + endNote + "</dt><dd>" + esc(val(l)) + "</dd></dl>";
    }
    var nb = Mn.no_break_nights || {};
    if (val(nb) != null && nb.nights) {
      dayCard += '<h3 class="world-sub" data-manners-shape="nights">' + int(val(nb)) + " of " + int(nb.nights) + " nights: no 2-hour break</h3>" +
        dotGrid("dot", nb.nights, val(nb), 30, [C.tomato, C.lift, C.forest],
          [int(val(nb)) + " nights without a 2-hour break", int(nb.nights - val(nb)) + " nights with one"]) +
        gridKey([[C.tomato, int(val(nb)) + " no-break nights", 1], [C.lift, int(nb.nights - val(nb)) + " with a break", 1]]);
    }
    if (dayCard) out += '<div class="card" data-manners-card="day">' + dayCard + "</div>";
    var rates = [["Thank-yous", Mn.thanks], ["Course corrections", Mn.corrections], ["Apologies", Mn.apologies]].filter(function (r) { return r[1] && r[1].per_100 != null; });
    var offs = [["Weekends", Mn.weekend, (Mn.weekend || {}).share != null ? ", " + pct(Mn.weekend.share, 0) : ""], ["Public holidays", Mn.holidays, ""], ["Lunch hour", Mn.lunch, ""]]
      .filter(function (r) { return r[1] && r[1].days != null; });
    var measured = val(Mn.measured_prompts);
    if (rates.length || offs.length) {
      out += '<div class="card" data-manners-card="rates">' + (rates.length ? '<h3 data-manners-shape="per100">Per 100 of your ' + (measured != null ? int(measured) + " measured " : "") + "prompts</h3>" +
        bars(rates.map(function (r) { return { name: r[0] + " (" + bnd(r[1], int(val(r[1]))).replace(" ", "\u00a0") + ")", value: r[1].per_100, label: String(r[1].per_100) }; })) : "") +
        (offs.length ? '<h3 class="world-sub" data-manners-shape="offdays">Days you worked when most people don&#8217;t</h3>' + bars(offs.map(function (r) {
          return { name: r[0] + " (" + bnd(r[1], int(val(r[1]))).replace(" ", "\u00a0") + "\u00a0prompts" + r[2] + ")", value: r[1].days, label: int(r[1].days) + " days" };
        }), { lead: false }) : "") + "</div>";
    }
    return out ? '<div class="grid g2">' + out + "</div>" : "";
  }

  // 15. Fun facts
  // By the pound as pictures: the printed prompts as a drawn stack of pages
  // with a ruler, beside Everest at the same scale (the stack lifted into view
  // when it is too small to see); the typing time as a row of 24-hour days.
  function funStack(F, a, width) {
    var h = 150, base = h - 22, ev = +val(F.everests) || 0, narrow = width < 420;
    var svg = svgEl("svg", { width: width, height: h, viewBox: "0 0 " + width + " " + h, role: "img", "data-heads": "page-stack",
      "aria-label": bnd(F.pages, int(val(F.pages))) + " pages, a stack " + val(F.stack_m) + " m high, beside Everest" });
    var sw = narrow ? 70 : 92, sx = 6, sheets = 9, mtW = narrow ? 112 : 150, mx = width - mtW - 4;
    for (var i = 0; i < sheets; i++) {
      var y = base - 10 - i * 9, dx = (i % 3 === 1 ? 3 : i % 3 === 2 ? -2 : 0);
      svgEl("path", { d: "M" + (sx + dx) + " " + (y + 8) + " l10 -8 h" + sw + " l-10 8 Z", fill: C.paper, stroke: C.ink, "stroke-width": 1.5, "stroke-linejoin": "round" }, svg);
    }
    var topY = base - 10 - (sheets - 1) * 9;
    var rx = sx + sw + 18;
    svgEl("line", { x1: rx, x2: rx, y1: topY, y2: base + 8, stroke: C.ink, "stroke-width": 2 }, svg);
    [topY, base + 8].forEach(function (yy) { svgEl("line", { x1: rx - 5, x2: rx + 5, y1: yy, y2: yy, stroke: C.ink, "stroke-width": 2 }, svg); });
    svgText(svg, rx + 9, topY + 12, bnd(F.stack_m, val(F.stack_m) + " m"), { "font-size": 14, "font-weight": 800, fill: C.ink, "data-heads-stack": "1" });
    svgText(svg, rx + 9, topY + 28, "high", { "font-size": 12, fill: C.soft });
    // Everest and the stack at one scale: the taller of the two fills the height.
    var tall = 104, mtH = ev > 1 ? Math.max(10, tall / ev) : tall, stH = Math.min(tall, ev * tall);
    var peak = mx + mtW * 0.55;
    tip(svgEl("path", { d: "M" + mx + " " + base + " L" + (mx + mtW * 0.3) + " " + (base - mtH * 0.55) + " L" + (mx + mtW * 0.4) + " " + (base - mtH * 0.48) + " L" + peak + " " + (base - mtH) +
      " L" + (mx + mtW) + " " + base + " Z", fill: C.forest, stroke: C.ink, "stroke-width": 2, "stroke-linejoin": "round" }, svg), "Everest, " + int(a.everest_m) + " m");
    if (mtH > 30) svgEl("path", { d: "M" + (peak - mtW * 0.09) + " " + (base - mtH * 0.82) + " L" + peak + " " + (base - mtH) + " L" + (peak + mtW * 0.08) + " " + (base - mtH * 0.84) + " Z", fill: C.paper }, svg);
    var mark = svgEl("rect", { x: mx - 10, y: (base - Math.max(2, stH)).toFixed(1), width: 6, height: Math.max(2, stH).toFixed(1), fill: C.tomato, stroke: C.ink, "stroke-width": 1, "data-heads-everest": ev }, svg);
    tip(mark, "your stack at the same scale");
    svgEl("line", { x1: 0, x2: width, y1: base, y2: base, stroke: C.ink, "stroke-width": 2 }, svg);
    svgText(svg, Math.min(width - 2, peak + 48), Math.max(12, base - mtH - 8), "Everest " + int(a.everest_m) + " m", { "text-anchor": "end", "font-size": 12, "font-weight": 700, fill: C.soft });
    svgEl("line", { x1: mx - 7, x2: mx - 7, y1: base + 3, y2: base + 9, stroke: C.tomato, "stroke-width": 2 }, svg);
    svgText(svg, mx - 4, h - 4, "your stack", { "text-anchor": "end", "font-size": 12, "font-weight": 700, fill: C.ink });
    return svg;
  }
  function funDays(hours, width) {
    var days = (+hours || 0) / 24, unit = days > 70 ? 7 : 1, n = days / unit, full = Math.floor(n), part = n - full;
    var bw = width < 420 ? 34 : 42, bh = 26, gap = 8, perRow = Math.max(4, Math.floor((width + gap) / (bw + gap))), count = full + (part > 0.001 ? 1 : 0);
    var rowsN = Math.max(1, Math.ceil(count / perRow));
    var svg = svgEl("svg", { width: Math.min(width, perRow * (bw + gap)), height: rowsN * (bh + gap), role: "img", "data-heads": "typing-days",
      "aria-label": (days).toFixed(1) + " days of typing, " + (unit > 1 ? "one block per week" : "one block per 24-hour day") });
    for (var i = 0; i < count; i++) {
      var x = (i % perRow) * (bw + gap), y = Math.floor(i / perRow) * (bh + gap), f = i < full ? 1 : part;
      var g = svgEl("g", { "data-heads-day": i }, svg);
      svgEl("rect", { x: x + 1, y: y + 1, width: bw - 2, height: bh - 2, rx: 4, fill: C.paper, stroke: C.ink, "stroke-width": 1.5 }, g);
      svgEl("rect", { x: x + 1, y: y + 1, width: Math.max(2, (bw - 2) * f).toFixed(1), height: bh - 2, rx: 4, fill: C.tomato }, g);
      for (var t = 1; t < 24; t++) if (t % 6 === 0) svgEl("line", { x1: (x + 1 + (bw - 2) * t / 24).toFixed(1), x2: (x + 1 + (bw - 2) * t / 24).toFixed(1), y1: y + bh - 8, y2: y + bh - 1, stroke: C.ink, "stroke-width": 1, opacity: 0.5 }, g);
      tip(g, (unit > 1 ? "Week " : "Day ") + (i + 1) + ": " + (f === 1 ? (unit > 1 ? "7 days" : "24 hours") : (unit > 1 ? (f * 7).toFixed(1) + " days" : Math.round(f * 24) + " hours")) + " of typing");
    }
    return { svg: svg, unit: unit };
  }
  safe("p-fun", function () {
    var F = P.fun || {};
    var box = $("p-fun");
    if (F.status !== "ok") { box.innerHTML = nodata(F); return; }
    var a = F.assumptions;
    var ev = val(F.everests);
    var evText = ev >= 0.01 ? ev.toFixed(2) + " Everests" : (ev * 100).toFixed(2) + "% of Everest";
    var hrs = val(F.typing_hours), days = bnd(F.typing_hours, (hrs / 24).toFixed(1));
    box.innerHTML = '<div class="grid g2" data-peers><div class="card feature fx-card" data-heads="pages"><div class="panel hx-fig"><span class="stat-label">All your prompts, printed</span><span class="stat-value">' +
      esc(bnd(F.pages, int(val(F.pages)))) + ' pages</span></div><div class="fx-pic fx-stack"></div><div class="hx-keys fx-ev"><span>= <b>' + esc(evText) + "</b></span></div>" +
      how(int(val(F.words)) + " words / " + a.words_per_page + " words per page; " + a.sheet_mm + " mm per sheet; Everest " + int(a.everest_m) + " m. The red bar beside Everest is the stack at the same scale.") +
      '</div><div class="card feature fx-card" data-heads="typing"><div class="panel hx-fig"><span class="stat-label">Typed nonstop at ' + a.typing_wpm + ' wpm</span><span class="stat-value">' +
      esc(bnd(F.typing_hours, Number(hrs).toLocaleString("en-US"))) + ' hours</span></div><div class="fx-pic fx-days"></div><div class="hx-keys"><span>= <b>' + esc(days) + "</b> days without a break</span><span class=\"fx-unit\"></span></div>" +
      how(int(val(F.words)) + " words / " + a.typing_wpm + " words per minute. CJK characters count as one word each. Each block is 24 hours of typing; the last one is the part-day.") + "</div></div>";
    var st = box.querySelector(".fx-stack"), dd = box.querySelector(".fx-days"), un = box.querySelector(".fx-unit");
    headsOnWidth(st, function (w) { st.innerHTML = ""; st.appendChild(funStack(F, a, w)); });
    headsOnWidth(dd, function (w) { var r = funDays(hrs, w); dd.innerHTML = ""; dd.appendChild(r.svg); un.textContent = r.unit > 1 ? "one block = a week" : "one block = 24 hours"; });
  });

  // 16. Year in focus: the quarters as a picture (model turns per quarter,
  // agent- vs you-started, the multiplier between quarters, each quarter's top
  // model and lead harness), four Q1-to-last "from -> to" tiles with a
  // sparkline, and the notes as moments: a big figure and a short label. A
  // note's sentence and cites sit behind a tap on its moment (how(...)).
  var FOCUS_TILES = [
    ["turns_per_prompt", "Turns per prompt", function (v, b) { return bnd(b, String(v)); }, "model turns per prompt of yours"],
    ["subagents", "Subagents", function (v) { return big(v); }, "subagents"],
    ["human_prompts", "Your prompts", function (v, b) { return bnd(b, big(v)); }, "prompts of yours"],
    ["delegated_share", "Agent-started", function (v) { return pct(v, 0); }, "of model turns in agent- or scheduler-started sessions"]
  ];
  function arrowIcon(cls) {
    return '<svg class="' + cls + '" viewBox="0 0 20 12" width="20" height="12" aria-hidden="true"><path d="M1 6h16M12 1l5 5-5 5" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>';
  }
  function focusRatio(a, b) {
    if (!a.turns || b.turns == null) return null;
    var r = b.turns / a.turns, t = "×" + (r >= 10 ? r.toFixed(0) : r.toFixed(1));
    if (a.turns_bound) return { t: "~" + t, how: "ratio of two measured counts; " + a.quarter + "'s is a bound, so this is approximate" };
    return { t: b.turns_bound === "lower" ? t + "+" : t, how: b.turns_bound === "lower" ? b.quarter + "'s count is a lower bound, so at least this" : "ratio of the measured counts" };
  }
  function focusChip(svg, cx, y, text, maxW, fill, tipText, anchorLeft) {
    var size = 11, cw = size * 0.64, room = Math.max(3, Math.floor((maxW - 16) / cw));
    var shown = text.length > room ? text.slice(0, room - 1) + "…" : text;
    var w = shown.length * cw + 16, x = anchorLeft ? cx : cx - w / 2;
    var g = svgEl("g", { "data-focus-chip": "1" }, svg);
    svgEl("rect", { x: x.toFixed(1), y: y, width: w.toFixed(1), height: 20, rx: 10, fill: fill, stroke: C.ink, "stroke-width": 1.5 }, g);
    svgText(g, (x + w / 2).toFixed(1), y + 14, shown, { "text-anchor": "middle", "font-size": size, "font-weight": 700, fill: C.ink });
    tip(g, tipText);
    return w;
  }
  function focusBadge(svg, cx, cy, q) {
    svgEl("circle", { cx: cx, cy: cy, r: 16, fill: C.saffron, stroke: C.ink, "stroke-width": 2 }, svg);
    svgText(svg, cx, cy + 4.5, q, { "text-anchor": "middle", "font-size": 12, "font-weight": 800, fill: C.ink });
  }
  function focusPill(svg, cx, cy, r) {
    var w = r.t.length * 8 + 14, g = svgEl("g", { "data-focus-ratio": r.t }, svg);
    svgEl("rect", { x: (cx - w / 2).toFixed(1), y: cy - 11, width: w.toFixed(1), height: 22, rx: 11, fill: C.paper, stroke: C.ink, "stroke-width": 2 }, g);
    svgText(g, cx.toFixed(1), cy + 4.5, r.t, { "text-anchor": "middle", "font-size": 13, "font-weight": 800, fill: C.ink });
    return g;
  }
  function focusQuarters(Q, width) {
    var narrow = width < 560, n = Q.length;
    var max = Math.max.apply(null, Q.map(function (s) { return s.turns || 0; }).concat([1]));
    var svg = svgEl("svg", { width: width, role: "img", "data-focus": "quarters",
      "aria-label": "Model turns per quarter: " + Q.map(function (s) { return s.quarter + " " + words(s.turns_bound, int(s.turns)); }).join(", ") });
    function segTip(s, part) {
      var all = words(s.turns_bound, int(s.turns)) + " model turns in " + s.quarter;
      var sh = s.delegated_share || 0;
      return all + "; " + (part === "agent" ? pct(sh, 0) + " (" + words(s.turns_bound, int(s.turns * sh)) + ") in agent- or scheduler-started sessions"
                                             : pct(1 - sh, 0) + " (" + words(s.turns_bound, int(s.turns * (1 - sh))) + ") in sessions you started");
    }
    function chips(s, x, y, maxW, left) {
      var w = 0;
      if (s.top_model) w = focusChip(svg, x, y, s.top_model, maxW, C.paper, s.quarter + " top model: " + s.top_model, left);
      if (s.lead_harness) {
        var lt = s.lead_harness + (s.lead_harness_share != null ? " " + pct(s.lead_harness_share, 0) : "");
        var tipT = s.quarter + " lead harness: " + s.lead_harness + (s.lead_harness_share != null ? ", " + pct(s.lead_harness_share, 0) + " of model turns" : "");
        if (left && w && w + 8 + lt.length * 7 + 16 <= maxW) focusChip(svg, x + w + 8, y, lt, maxW - w - 8, "rgba(31, 77, 58, 0.14)", tipT, true);
        else focusChip(svg, x, left ? y + (w ? 26 : 0) : y + 26, lt, maxW, "rgba(31, 77, 58, 0.14)", tipT, left);
      }
    }
    if (narrow) {
      var L = 52, rowH = 100, top = 4, room = width - L - 70;
      svg.setAttribute("height", top + n * rowH - 18);
      Q.forEach(function (s, i) {
        var y = top + i * rowH, len = Math.max(4, room * (s.turns || 0) / max), sh = s.delegated_share || 0;
        if (i > 0) {
          svgEl("line", { x1: L / 2, x2: L / 2, y1: y - rowH + 34, y2: y - 2, stroke: C.ink, "stroke-width": 1.5, "stroke-dasharray": "3 3" }, svg);
          var r = focusRatio(Q[i - 1], s);
          if (r) tip(focusPill(svg, L / 2, y - 22, r), s.quarter + " vs " + Q[i - 1].quarter + ": " + r.t + " model turns (" + r.how + ")");
        }
        focusBadge(svg, L / 2, y + 16, s.quarter);
        var a = Math.max(0, len * sh - 1), u = Math.max(0, len - a - 2);
        tip(svgEl("rect", { x: L, y: y + 5, width: a.toFixed(1), height: 22, fill: C.forest, "data-focus-bar": s.quarter + "-agent" }, svg), segTip(s, "agent"));
        if (u > 0) tip(svgEl("rect", { x: (L + a + 2).toFixed(1), y: y + 5, width: u.toFixed(1), height: 22, rx: 3, fill: C.tomato, "data-focus-bar": s.quarter + "-you" }, svg), segTip(s, "you"));
        svgText(svg, (L + len + 6).toFixed(1), y + 21, bnd(s.turns_bound, big(s.turns)), { "font-size": 14, "font-weight": 800, fill: C.ink });
        chips(s, L, y + 36, width - L, true);
      });
      return svg;
    }
    var padTop = 34, plotH = 210, base = padTop + plotH, colW = width / n, bw = Math.min(96, colW * 0.42);
    svg.setAttribute("height", base + 104);
    var tops = Q.map(function (s) { return base - Math.max(4, plotH * (s.turns || 0) / max); });
    Q.forEach(function (s, i) {
      var x = i * colW + (colW - bw) / 2, hgt = base - tops[i], sh = s.delegated_share || 0;
      var a = Math.max(0, hgt * sh - 1), u = Math.max(0, hgt - a - 2);
      tip(svgEl("rect", { x: x.toFixed(1), y: (base - a).toFixed(1), width: bw.toFixed(1), height: a.toFixed(1), fill: C.forest, "data-focus-bar": s.quarter + "-agent" }, svg), segTip(s, "agent"));
      if (u > 0) tip(svgEl("rect", { x: x.toFixed(1), y: tops[i].toFixed(1), width: bw.toFixed(1), height: u.toFixed(1), rx: 3, fill: C.tomato, "data-focus-bar": s.quarter + "-you" }, svg), segTip(s, "you"));
      svgText(svg, (x + bw / 2).toFixed(1), tops[i] - 9, bnd(s.turns_bound, big(s.turns)), { "text-anchor": "middle", "font-size": 15, "font-weight": 800, fill: C.ink });
      focusBadge(svg, i * colW + colW / 2, base + 22, s.quarter);
      chips(s, i * colW + colW / 2, base + 46, colW - 10, false);
      if (i > 0) {
        var x0 = (i - 1) * colW + (colW + bw) / 2 + 6, x1 = x - 6, y0 = tops[i - 1], y1 = tops[i];
        svgEl("path", { d: "M" + x0.toFixed(1) + " " + y0.toFixed(1) + " L" + (x1 - 2).toFixed(1) + " " + y1.toFixed(1), fill: "none", stroke: C.ink, "stroke-width": 1.5, "stroke-dasharray": "4 3" }, svg);
        var ang = Math.atan2(y1 - y0, x1 - x0), hx = x1, hy = y1;
        svgEl("path", { d: "M" + hx.toFixed(1) + " " + hy.toFixed(1) + " L" + (hx - 9 * Math.cos(ang - 0.45)).toFixed(1) + " " + (hy - 9 * Math.sin(ang - 0.45)).toFixed(1) +
          " L" + (hx - 9 * Math.cos(ang + 0.45)).toFixed(1) + " " + (hy - 9 * Math.sin(ang + 0.45)).toFixed(1) + "Z", fill: C.ink }, svg);
        var r = focusRatio(Q[i - 1], s);
        if (r) tip(focusPill(svg, (x0 + x1) / 2, Math.min(base - 14, Math.max(14, (y0 + y1) / 2 - 16)), r), s.quarter + " vs " + Q[i - 1].quarter + ": " + r.t + " model turns (" + r.how + ")");
      }
    });
    var axis = svgEl("line", { x1: 0, x2: width, y1: base, y2: base, stroke: C.ink, "stroke-width": 2 }, svg);
    svg.insertBefore(axis, svg.firstChild);
    return svg;
  }
  function focusSpark(Q, t, width) {
    var h = 58, pad = 10, n = Q.length, vals = Q.map(function (s) { return s[t[0]] || 0; });
    var max = Math.max.apply(null, vals.concat([t[0] === "delegated_share" ? 1 : 1e-9]));
    var svg = svgEl("svg", { width: width, height: h, "data-focus-spark": t[0], "aria-hidden": "true" });
    var pts = vals.map(function (v, i) { return [pad + i * (width - 2 * pad) / Math.max(1, n - 1), 6 + (h - 28) * (1 - v / max)]; });
    svgEl("line", { x1: 0, x2: width, y1: h - 22, y2: h - 22, stroke: C.ink, "stroke-width": 1, opacity: 0.25 }, svg);
    svgEl("polyline", { points: pts.map(function (p) { return p[0].toFixed(1) + "," + p[1].toFixed(1); }).join(" "), fill: "none", stroke: C.ink, "stroke-width": 2, "stroke-linejoin": "round" }, svg);
    pts.forEach(function (p, i) {
      var s = Q[i];
      tip(svgEl("circle", { cx: p[0].toFixed(1), cy: p[1].toFixed(1), r: 5, fill: i === n - 1 ? C.tomato : C.forest, stroke: C.paper, "stroke-width": 2 }, svg),
          s.quarter + ": " + t[2](s[t[0]], s[t[0] + "_bound"]) + " " + t[3]);
      svgText(svg, p[0].toFixed(1), h - 6, s.quarter, { "text-anchor": i === 0 ? "start" : i === n - 1 ? "end" : "middle", "font-size": 11, "font-weight": 700, fill: C.soft });
    });
    return svg;
  }
  function focusMoment(n, i) {
    var cites = Array.isArray(n.cites) && n.cites.length ? how("From: " + n.cites.join(", ")) : "";
    var face = (n.stat ? '<span class="stat-value">' + esc(n.stat) + "</span>" : "") + (n.label ? '<span class="stat-label">' + esc(n.label) + "</span>" : "");
    return '<details class="moment" data-focus-moment="' + i + '"><summary class="panel"><span class="m-title' + (face ? "" : " stat-label") + '">' + esc(n.title || "") + "</span>" + face +
      '<svg class="m-more" viewBox="0 0 16 16" width="16" height="16" aria-hidden="true"><path d="M8 3v10M3 8h10" stroke="currentColor" stroke-width="2.5" stroke-linecap="round"/></svg></summary>' +
      how(n.text) + cites + "</details>";
  }
  safe("p-focus", function () {
    var Fo = P.focus || {};
    var box = $("p-focus");
    var notes = (Fo.notes && Fo.notes.length) ? Fo.notes : (Fo.drafts || []);
    var Q = (Fo.shifts || []).filter(function (s) { return s && s.quarter; });
    if (!notes.length && Q.length < 2) { box.innerHTML = nodata({ reason: "not enough change across quarters to write about" }); return; }
    var first = Q[0], last = Q[Q.length - 1], html = '<div class="fv">';
    if (Q.length >= 2) {
      html += '<div class="card fv-board"><div class="stat-label">Model turns per quarter</div><div class="fv-q"></div>' +
        '<div class="fv-legend"><span><i style="background:' + C.forest + '"></i>Agent-started</span><span><i style="background:' + C.tomato + '"></i>You started</span></div></div>' +
        '<div class="fv-tiles" data-peers>' + FOCUS_TILES.map(function (t) {
          return '<div class="panel fv-tile" data-focus-tile="' + t[0] + '"><div class="stat-label">' + esc(t[1]) + '</div><div class="fv-spark"></div><div class="stat-value small">' +
            '<span>' + esc(t[2](first[t[0]], first[t[0] + "_bound"])) + "</span>" + arrowIcon("fv-arrow") + '<span class="fv-sr"> to </span><span>' + esc(t[2](last[t[0]], last[t[0] + "_bound"])) + "</span></div></div>";
        }).join("") + "</div>";
    }
    if (notes.length) html += '<div class="fv-moments">' + notes.map(focusMoment).join("") + "</div>";
    box.innerHTML = html + "</div>" + ((Fo.notes && Fo.notes.length) ? "" : how("Draft notes generated from the numbers; the agent running the skill replaces them."));
    if (Q.length >= 2) {
      var qbox = box.querySelector(".fv-q");
      onWidth(qbox, function (w) { qbox.innerHTML = ""; qbox.appendChild(focusQuarters(Q, w)); });
      Array.prototype.forEach.call(box.querySelectorAll(".fv-tile"), function (tile, i) {
        var sb = tile.querySelector(".fv-spark");
        onWidth(sb, function (w) { sb.innerHTML = ""; sb.appendChild(focusSpark(Q, FOCUS_TILES[i], w)); });
      });
    }
  });

  // 17. Archetype
  safe("p-archetype", function () {
    var box = $("p-archetype");
    if (!A.name) { box.innerHTML = nodata({ reason: "archetype not computed" }); return; }
    var v = A.value;
    var shown = v == null ? "—" : (v <= 1 && A.threshold <= 1 ? pct(v, 0) : (typeof v === "number" ? (Math.round(v * 10) / 10).toLocaleString("en-US") : v));
    var th = A.threshold <= 1 && A.threshold > 0 ? pct(A.threshold, 0) : A.threshold;
    // A meter instead of the rule's sentence: your number against the rule's line.
    var METRIC = { delegated_turn_share: "Turns in agent-started sessions", biggest_swarm: "Agents at once", late_share: "Prompts 21:00\u201303:59",
      dawn_share: "Prompts 05:00\u201308:59", longest_unattended: "Steps from one prompt", busiest_vs_typical_month: "Busiest vs typical month",
      harnesses_over_10pct: "Harnesses over 10% of time", skill_loads_per_active_day: "Skill loads per active day", consistency: "Days active",
      weekend_share: "Prompts on weekends", hands_on_intensity: "Your prompts per model turn", cache_rate: "Cache rate", thanks_per_100: "Thank-yous per 100 prompts" };
    var num = typeof v === "number" ? v : null, thr = typeof A.threshold === "number" ? A.threshold : null;
    var meter = "";
    if (num != null && thr) {
      var top = Math.max(num, thr) * 1.15 || 1;
      meter = '<div class="arch-meter" role="img" aria-label="yours ' + esc(shown) + ", rule " + esc(th) + '"><div class="arch-nums"><div><span class="stat-label">' +
        esc(METRIC[A.metric] || String(A.metric || "Your number").replace(/_/g, " ")) + '</span><b>' + esc(shown) + '</b></div><div class="arch-rule"><span class="stat-label">Rule</span><b>' + esc(th) +
        '</b></div></div><div class="arch-track"><div class="arch-fill" style="width:' + (100 * Math.min(num, top) / top).toFixed(1) + '%"></div><div class="arch-line" style="left:' +
        (100 * thr / top).toFixed(1) + '%"></div></div></div>';
    }
    var runners = (A.runners_up || []).length ? '<div class="arch-runners"><span class="stat-label">Runners-up</span>' +
      A.runners_up.map(function (r) { return '<span class="tag">' + esc(r.name) + "</span>"; }).join("") + "</div>" : "";
    box.innerHTML = '<span class="eyebrow">Your archetype</span><h2 class="arch-name">' + esc(A.name) + '</h2><p class="arch-tag"><span class="quote-mark">&#8220;</span>' + esc(A.tagline) +
      '<span class="quote-mark">&#8221;</span></p>' + meter + runners + '<div class="info-slot"></div>' +
      how("Rule: " + A.rule + " Yours: " + shown + " (threshold " + th + "). " + (A.how ? String(A.how).charAt(0).toUpperCase() + String(A.how).slice(1) + "." : ""));
  });

  // ---- poster studio (18) and spotlight (19) ---------------------------------
  var gh = ((P.beyond || {}).plugins || []).filter(function (p) { return p.name === "github" && (p.status === "ok" || p.status === "partial"); })[0];
  var WR = H.tokens_with_reported;
  var HERO = [
    { k: "tokens_total", label: WR ? "AI tokens, measured from logs" : "AI tokens", v: bnd(H.tokens_total, big(val(H.tokens_total))), b: (H.tokens_total || {}).bound },
    { k: "prompts_yours", label: "Your prompts", v: bnd(T.prompts_yours, big(val(T.prompts_yours))), b: (T.prompts_yours || {}).bound },
    { k: "model_turns", label: "Model turns", v: bnd(T.model_turns, big(val(T.model_turns))), b: (T.model_turns || {}).bound },
    { k: "conversations", label: "Conversations", v: big(val(T.conversations)) },
    { k: "subagents", label: "Subagents", v: big(val(T.subagents)) },
    { k: "delegated_sessions", label: "Agent-started sessions", v: big(val(T.delegated_sessions)) },
    { k: "active_days", label: "Active days", v: int(((P.world || {}).consistency || {}).active_days) },
    { k: "daily_pace", label: "Prompts per day", v: val(H.daily_pace) == null ? "—" : bnd(H.daily_pace, String(val(H.daily_pace))), b: (H.daily_pace || {}).bound },
    { k: "longest_unattended", label: "Longest solo run", v: int(val((P.craft || {}).longest_unattended)) + " steps" },
    { k: "biggest_swarm", label: "Agents at once", v: int(val((P.records || {}).biggest_swarm)) },
    { k: "cache_rate", label: "Cache rate", v: pct(val(T.cache_rate), 0) },
    { k: "skill_loads", label: "Skill loads", v: big(val((P.craft || {}).skill_loads)) }
  ];
  if (WR) HERO.unshift({ k: "tokens_with_reported", label: "AI tokens: " + bnd(H.tokens_total, big(val(H.tokens_total))) + " logged + " + approx(H.tokens_reported, big(val(H.tokens_reported))) + " reported",
                         v: approx(WR, big(val(WR))), b: "approx" });
  if (gh && gh.metrics.prs_merged && gh.metrics.prs_merged.value != null) HERO.push({ k: "prs_merged", label: "PRs merged", v: big(gh.metrics.prs_merged.value) });
  if (gh && gh.metrics.commits && gh.metrics.commits.value != null) HERO.push({ k: "commits", label: "Commits", v: big(gh.metrics.commits.value) });
  var lead = ((P.harnesses || {}).rows || [])[0];
  var WORK = (P.projects || {}).work && P.projects.work.status === "ok" ? P.projects.work : null;
  var ts = ((P.world || {}).leaderboards || {}).tokscale || {};
  var CARDS = [
    { k: "archetype", label: "Archetype", v: A.name || "—" },
    { k: "models", label: "Top model", v: val(H.most_used_model) || "—" },
    { k: "clock", label: "Peak hour", v: clock.peak_hour ? hour(val(clock.peak_hour)) : "—" },
    { k: "months", label: "Peak month", v: val((P.months || {}).peak_month) || "—" },
    { k: "projects", label: WORK ? "Main work" : "Main project", v: (WORK ? val(WORK.main) : val((P.projects || {}).main_project)) || "—" },
    { k: "harness", label: "Lead harness", v: lead ? lead.label + " " + pct(lead.time_share, 0) : "—" },
    { k: "week", label: "Busiest week", v: val((P.projects || {}).busiest_week_tokens) ? val(P.projects.busiest_week_tokens).replace(/ \(from.*$/, "") : "—" },
    { k: "longday", label: "Longest day", v: ((P.records || {}).longest_working_day || {}).hours != null ? P.records.longest_working_day.hours + " h" : "—" },
    { k: "fun", label: "Prompts printed", v: (P.fun || {}).status === "ok" ? int(val(P.fun.pages)) + " pages" : "—" }
  ];
  if (ts.status === "ok") CARDS.push({ k: "world", label: "tokscale rank", v: "#" + int(ts.rank) + (((P.world || {}).your_tokens || {}).bound === "lower" ? "+" : "") + " of " + int(ts.of),
                                       b: ((P.world || {}).your_tokens || {}).bound === "lower" ? "rank" : null });
  // Optional: the agents' share of the work hours (agent-hours beside yours), when the page has it.
  var TS = null;
  try {
    var tsp = P.time_split;
    // with your time measured, the agents' share beside your typing-or-pause hours is the low end of their range
    if (tsp && tsp.status === "ok" && val(tsp.agents_work_share) != null) TS = { f: +val(tsp.agents_work_share), x: tsp.measured ? { bound: "lower" } : tsp.agents_work_share };
  } catch (e) { TS = null; }
  // a lower bound rounds down, so 99.6% never reads as 100%
  if (TS) CARDS.push({ k: "time_split", label: "Agents' share", v: ((TS.x || {}).bound === "lower" ? "\u2265 " + pct(Math.floor(TS.f * 100 + 1e-9) / 100, 0) : pct(TS.f, 0)) + " of hours", b: (TS.x || {}).bound === "lower" ? "lower" : null });
  var PROJECTS = WORK ? WORK.rows.filter(function (r) { return !r.bucket; }).slice(0, 10).map(function (r) { return r.name; })
                      : (((P.projects || {}).rows) || []).slice(0, 10).map(function (r) { return r.name; });
  var SP = P.spotlight || {};
  var KEY = "agent-recap-spotlight-" + year + "-" + (DATA.generated_at || "");
  var heroKeys = HERO.map(function (h) { return h.k; }), cardKeys = CARDS.map(function (c) { return c.k; });
  function only(list, allowed, max) {
    return (Array.isArray(list) ? list : []).filter(function (x, i, a) { return allowed.indexOf(x) >= 0 && a.indexOf(x) === i; }).slice(0, max);
  }
  var heroDefault = (SP.hero_default || []).map(function (k) { return WR && k === "tokens_total" ? "tokens_with_reported" : k; });
  var state = { style: "editorial", hero: only(heroDefault, heroKeys, 4), cards: only(SP.cards_default, cardKeys, 3),
                projects: only(SP.projects_default, PROJECTS, 3) };
  try {
    var saved = JSON.parse(localStorage.getItem(KEY) || "null");
    if (saved && typeof saved === "object") {
      state = { style: saved.style === "badge" ? "badge" : "editorial", hero: only(saved.hero, heroKeys, 4),
                cards: only(saved.cards, cardKeys, 3), projects: only(saved.projects, PROJECTS, 3) };
    }
  } catch (e) { /* storage unavailable: defaults */ }

  function checks(holder, items, field, max) {
    holder.innerHTML = items.map(function (it) {
      var key = typeof it === "string" ? it : it.k, label = typeof it === "string" ? it : it.label;
      return '<label class="check"><input type="checkbox" value="' + esc(key) + '"' + (state[field].indexOf(key) >= 0 ? " checked" : "") + "> " + esc(label) + "</label>";
    }).join("");
    holder.querySelectorAll("input").forEach(function (inp) {
      inp.addEventListener("change", function () {
        var list = state[field].filter(function (x) { return x !== inp.value; });
        if (inp.checked) { list.push(inp.value); if (list.length > max) { list.shift(); } }
        state[field] = list;
        holder.querySelectorAll("input").forEach(function (o) { o.checked = list.indexOf(o.value) >= 0; });
        save(); drawPoster();
      });
    });
  }
  function save() { try { localStorage.setItem(KEY, JSON.stringify(state)); } catch (e) { /* ignore */ } }

  var canvas = $("poster");
  var ctx = canvas.getContext("2d");
  var W = 1080, Hh = 1350;
  canvas.width = W; canvas.height = Hh;
  var DISPLAY = '"Bricolage Grotesque", Inter, sans-serif', BODY = 'Inter, system-ui, sans-serif';

  var K = V.canvasKit(ctx);   // pmai-draw-visuals: fit, put, rr, pill, sector, river, dial, shape, ticket
  var fit = K.fit, put = K.put, rr = K.rr, pill = K.pill, sector = K.sector, drawShape = K.shape;
  function pick(list, keys) { return keys.map(function (k) { return list.filter(function (x) { return x.k === k; })[0]; }).filter(Boolean); }
  function footer(y, color) {
    ctx.fillStyle = color; ctx.font = "800 20px " + BODY; ctx.textAlign = "left";
    ctx.fillText("PIONEERING MINDS AI  ·  AGENT YEAR RECAP", 72, y);
    ctx.textAlign = "right"; ctx.fillText(DATA.window.from + " to " + DATA.window.to, W - 72, y); ctx.textAlign = "left";
  }

  function boundNote() {
    var shown = pick(HERO, state.hero).concat(pick(CARDS, state.cards));
    var parts = [];
    if (shown.some(function (h) { return h.b && h.b !== "approx"; }) || shown.some(function (h) { return h.k === "tokens_with_reported"; })) parts.push("+ or ≥ means at least  ·  ≤ means at most");
    if (shown.some(function (h) { return h.b === "approx"; })) parts.push("~ = includes usage you reported (your figure, not from logs)");
    return parts.join("  ·  ");
  }

  // ---- the poster's pictures: drawn from the same numbers as the page ------
  // Short labels: the poster carries a few words per number (the long ones stay on the page).
  var SHORT = { tokens_with_reported: "AI tokens", tokens_total: WR ? "Logged tokens" : "AI tokens", delegated_sessions: "Agent-started" };
  function short(h) { return SHORT[h.k] || h.label; }
  var MO = P.months || {};
  var SERIES = (MO.status === "ok" && MO.series) || [];
  var SPLIT = (function () {
    var s = MO.split || {}, sp = WORK ? s.category : s.project;
    return sp && sp.status === "ok" && (sp.months || []).length ? sp : null;
  })();
  // the same bands and colours as the Work river (riverBands), turns per month
  var BANDS = SPLIT ? riverBands(SPLIT, "turns", "Muted")
    : SERIES.length ? [{ key: "all", name: "All work", color: C.tomato, v: SERIES.map(function (m) { return m.turns || 0; }) }] : [];
  var MONTHS = SERIES.length ? SERIES.map(function (m, i) { return String(m.month || MON[i] || "").charAt(0); })
    : SPLIT ? SPLIT.months.map(function (m) { return String(m.month || "").charAt(0); }) : [];
  function workColor(name, i) {
    if (SPLIT) { var ki = SPLIT.keys.indexOf(name); return ki >= 0 ? SERIES_COLORS[ki % SERIES_COLORS.length] : C.sand; }
    return SERIES_COLORS[i % SERIES_COLORS.length];
  }
  function bandName(b) { return b.key === "all" ? null : b.key; }

  // The work river: one smooth band per category, months along the flow.
  function river(x, y, w, h, featured) { return K.river(BANDS, x, y, w, h, featured, bandName); }
  function monthTicks(x, y, w, color) {
    if (!MONTHS.length) return;
    var step = w / MONTHS.length;
    ctx.font = "800 18px " + BODY; ctx.fillStyle = color; ctx.textAlign = "center";
    MONTHS.forEach(function (m, i) { ctx.fillText(m, x + (i + 0.5) * step, y); });
    ctx.textAlign = "left";
  }
  // The day clock: 48 half-hour wedges (you talk to it, then agent-started on top), night shaded.
  function dayClock(cx, cy, r0, R, o) {
    o = o || {};
    var day = clock.day, slots = day && day.status === "ok" ? day.slots : null;
    var hrs = !slots && clock.status === "ok" ? clock.hours : null;
    if (!slots && !hrs) return false;
    var list;
    if (slots) {
      list = slots.map(function (s) {
        return { name: s.from, value: s.conversations || 0, parts: [
          { value: s.you_talk_to || 0, show: !!s.you_talk_to, min: 1.5, color: C.tomato },
          { value: (s.conversations || 0) - (s.you_talk_to || 0), show: !!s.agent_started, min: 1.5, color: o.agent || C.forest }] };
      });
    } else {
      var peak = hrs.indexOf(Math.max.apply(null, hrs));
      list = hrs.map(function (v, i) { return { name: hour(i), value: v, parts: [{ value: v, color: i === peak ? C.tomato : (o.agent || C.ink) }] }; });
    }
    return K.dial(cx, cy, r0, R, list, o);
  }

  // Each hero number gets its own shape: a month strip, a ring (a share) or a row of agents.
  var DAYS = (function () { var a = Date.parse(DATA.window.from), b = Date.parse(DATA.window.to); return a && b && b >= a ? Math.round((b - a) / 864e5) + 1 : 365; })();
  function heroShape(h) {
    var field = { tokens_total: "tokens", tokens_with_reported: "tokens", prompts_yours: "prompts", model_turns: "turns" }[h.k];
    if (field && SERIES.length) return { kind: "bars", v: SERIES.map(function (m) { return m[field] || 0; }) };
    if (h.k === "subagents" && ((P.focus || {}).shifts || []).length) return { kind: "bars", v: P.focus.shifts.map(function (q) { return q.subagents || 0; }) };
    if (h.k === "cache_rate" && val(T.cache_rate) != null) return { kind: "ring", f: val(T.cache_rate) };
    if (h.k === "active_days" && ((P.world || {}).consistency || {}).active_days != null) return { kind: "ring", f: P.world.consistency.active_days / DAYS };
    if (h.k === "biggest_swarm" && val((P.records || {}).biggest_swarm)) return { kind: "dots", n: val(P.records.biggest_swarm) };
    return { kind: "stamp" };
  }

  // Spotlight icons: drawn from the card's own number where there is one.
  function spotIcon(k, cx, cy, s, o) {
    o = o || {};
    var ink = o.ink || C.ink, r = s / 2;
    ctx.lineWidth = 3; ctx.strokeStyle = ink; ctx.fillStyle = ink;
    if (k === "clock" && clock.peak_hour) {
      ctx.beginPath(); ctx.arc(cx, cy, r, 0, Math.PI * 2); ctx.fillStyle = C.paper; ctx.fill(); ctx.stroke();
      var a = val(clock.peak_hour) / 24 * Math.PI * 2;
      ctx.beginPath(); ctx.moveTo(cx, cy); ctx.lineTo(cx + r * 0.78 * Math.sin(a), cy - r * 0.78 * Math.cos(a)); ctx.strokeStyle = C.tomato; ctx.lineWidth = 5; ctx.stroke();
      ctx.beginPath(); ctx.arc(cx, cy, 4, 0, Math.PI * 2); ctx.fillStyle = ink; ctx.fill();
    } else if (k === "months" && SERIES.length) {
      drawShape({ kind: "bars", v: SERIES.map(function (m) { return m.turns || 0; }) }, cx - r, cy - r, s, s, o);
    } else if (k === "harness" && lead) {
      drawShape({ kind: "ring", f: lead.time_share }, cx - r, cy - r, s, s, o);
    } else if (k === "longday" && ((P.records || {}).longest_working_day || {}).hours != null) {
      drawShape({ kind: "ring", f: P.records.longest_working_day.hours / 24 }, cx - r, cy - r, s, s, o);
    } else if (k === "time_split" && TS) {
      // the ring shows the ticket's own figure (a lower bound rounds down)
      drawShape({ kind: "ring", f: (TS.x || {}).bound === "lower" ? Math.floor(TS.f * 100 + 1e-9) / 100 : TS.f }, cx - r, cy - r, s, s, o);
    } else if (k === "projects") {
      [0, 1, 2].forEach(function (i) {
        ctx.beginPath(); var y = cy - r * 0.55 + i * r * 0.55;
        ctx.moveTo(cx - r, y); ctx.bezierCurveTo(cx - r * 0.3, y - r * 0.35, cx + r * 0.3, y + r * 0.35, cx + r, y);
        ctx.lineWidth = r * 0.36; ctx.lineCap = "round"; ctx.strokeStyle = SERIES_COLORS[i]; ctx.stroke(); ctx.lineCap = "butt";
      });
    } else if (k === "models") {
      rr(cx - r * 0.62, cy - r * 0.62, r * 1.24, r * 1.24, 6); ctx.fillStyle = C.forest; ctx.fill(); ctx.stroke();
      for (var p = -1; p <= 1; p++) {
        [[cx + p * r * 0.38, cy - r, cx + p * r * 0.38, cy - r * 0.62], [cx + p * r * 0.38, cy + r * 0.62, cx + p * r * 0.38, cy + r],
         [cx - r, cy + p * r * 0.38, cx - r * 0.62, cy + p * r * 0.38], [cx + r * 0.62, cy + p * r * 0.38, cx + r, cy + p * r * 0.38]].forEach(function (l) {
          ctx.beginPath(); ctx.moveTo(l[0], l[1]); ctx.lineTo(l[2], l[3]); ctx.strokeStyle = ink; ctx.lineWidth = 3; ctx.stroke();
        });
      }
    } else if (k === "week") {
      for (var d = 0; d < 7; d++) { rr(cx - r + d * s / 7 + 1, cy - r * 0.4, s / 7 - 3, r * 0.8, 3); ctx.fillStyle = d === 3 ? C.tomato : ink; ctx.fill(); }
    } else if (k === "fun") {
      [2, 1, 0].forEach(function (i) { rr(cx - r * 0.6 + i * 6, cy - r * 0.8 + i * 6, r * 1.1, r * 1.4, 4); ctx.fillStyle = i ? C.sand : C.paper; ctx.fill(); ctx.strokeStyle = ink; ctx.lineWidth = 3; ctx.stroke(); });
    } else if (k === "world") {
      [[-1, 0.45, C.sand], [0, 0.9, C.saffron], [1, 0.3, C.sand]].forEach(function (b) {
        var bw = s / 3, bh = s * b[1]; rr(cx - bw / 2 + b[0] * bw, cy + r - bh, bw - 3, bh, 3); ctx.fillStyle = b[2]; ctx.fill(); ctx.strokeStyle = ink; ctx.lineWidth = 3; ctx.stroke();
      });
    } else {   // archetype and anything else: a star
      ctx.beginPath();
      for (var j = 0; j < 10; j++) { var a2 = j * Math.PI / 5, rad = j % 2 ? r * 0.45 : r; ctx[j ? "lineTo" : "moveTo"](cx + rad * Math.sin(a2), cy - rad * Math.cos(a2)); }
      ctx.closePath(); ctx.fillStyle = C.saffron; ctx.fill(); ctx.strokeStyle = ink; ctx.lineWidth = 3; ctx.stroke();
    }
  }
  // A ticket: notched sides, the icon behind a perforation, a short label and its value.
  // A ticket (pmai-draw-visuals) with the card's own icon.
  function ticket(c, x, y, w, h, o) {
    K.ticket(c.label, c.v, x, y, w, h, o, function (cx, cy, s, oo) { spotIcon(c.k, cx, cy, s, oo); });
  }
  // Featured work: chips with the river's colour as a band at the left.
  function workChips(x, y, maxX, h) {
    var px = x, py = y, list = state.projects.slice(0, 3), gap = 12, fs = 22, nat, sum;
    var avail = maxX - x - gap * (list.length - 1);
    do {   // one size for every chip: shrink together until they share the row
      fs -= 1; ctx.font = "800 " + fs + "px " + BODY;
      nat = list.map(function (p) { return ctx.measureText(p).width + 66; });
      sum = nat.reduce(function (a, b) { return a + b; }, 0);
    } while (sum > avail && fs > 16);
    list.forEach(function (p, i) {
      var label = p;
      var w = sum <= avail ? nat[i] : Math.min(nat[i], avail / list.length);
      rr(px, py, w, h, h / 2); ctx.fillStyle = C.paper; ctx.fill();
      ctx.save(); rr(px, py, w, h, h / 2); ctx.clip(); ctx.fillStyle = workColor(p, PROJECTS.indexOf(p)); ctx.fillRect(px, py, 34, h); ctx.restore();
      rr(px, py, w, h, h / 2); ctx.lineWidth = 3; ctx.strokeStyle = C.ink; ctx.stroke();
      ctx.textBaseline = "middle"; put(label, px + 46, py + h / 2 + 1, BODY, fs, w - 62, 800, C.ink); ctx.textBaseline = "alphabetic";
      px += w + gap;
    });
    return py + h;
  }
  // The total as a giant figure set over the picture: a paper knockout keeps it legible.
  function giant(h, x, y, maxW, size, color, label, labelInk) {
    var s = fit(h.v, DISPLAY, size, maxW);
    ctx.lineJoin = "round"; ctx.lineWidth = Math.round(s * 0.14); ctx.strokeStyle = C.paper; ctx.strokeText(h.v, x, y);
    ctx.fillStyle = color; ctx.fillText(h.v, x, y); ctx.lineJoin = "miter";
    if (label) {
      ctx.font = "800 22px " + BODY; var t = short(h).toUpperCase(), tw = Math.min(ctx.measureText(t).width, maxW);
      ctx.fillStyle = C.saffron; ctx.save(); ctx.translate(x - 6, y + 14); ctx.rotate(-0.012); ctx.fillRect(0, 0, tw + 20, 36); ctx.restore();
      put(t, x + 4, y + 41, BODY, 22, maxW, 800, labelInk || C.ink);
    }
    return s;
  }

  function editorial() {
    ctx.fillStyle = C.cream; ctx.fillRect(0, 0, W, Hh);
    ctx.lineWidth = 6; ctx.strokeStyle = C.ink; ctx.strokeRect(30, 30, W - 60, Hh - 60);
    ctx.fillStyle = C.forest; ctx.font = "800 22px " + BODY; ctx.fillText("AGENT YEAR RECAP", 72, 100);
    if (owner) put(owner.toUpperCase(), W - 72, 100, BODY, 22, 420, 800, C.forest, "right");
    ctx.fillStyle = C.saffron; ctx.save(); ctx.translate(72, 232); ctx.rotate(-0.015); ctx.fillRect(0, 0, 340, 38); ctx.restore();
    ctx.fillStyle = C.ink; ctx.font = "800 160px " + DISPLAY; ctx.fillText(String(year), 72, 254);
    ctx.font = "800 76px " + DISPLAY; ctx.fillText("with agents", 72, 342);
    // the day clock sits like a sun in the corner
    dayClock(842, 252, 52, 128);
    var hero = pick(HERO, state.hero), rest = hero.slice(1), cards = pick(CARDS, state.cards);
    // bottom-up: footer, chips, tickets, meters; the river takes the space left
    var bottom = Hh - 120 - 26;
    var chipsY = state.projects.length ? bottom - 46 : bottom;
    var ticketsY = cards.length ? chipsY - 26 - 112 : chipsY;
    var metersY = rest.length ? ticketsY - 34 - 186 : ticketsY;
    var top = 420, riverBot = metersY - 50;
    ctx.fillStyle = C.ink; ctx.fillRect(72, top - 18, W - 144, 3);
    if (river(72, top + 30, W - 144, riverBot - top - 30, state.projects)) monthTicks(72, riverBot + 30, W - 144, C.soft);
    if (hero[0]) giant(hero[0], 72, top + 112, 640, 120, C.tomato, true);
    rest.forEach(function (h, i) {
      var cw = (W - 144 - 2 * 36) / 3, x = 72 + i * (cw + 36), y = metersY;
      var hs = heroShape(h);
      drawShape(hs, x, y, hs.kind === "ring" || hs.kind === "stamp" ? 84 : cw, 84);   // a ring or seal sits at the left, over its number
      put(h.v, x, y + 146, DISPLAY, 54, cw, 800, C.ink);
      put(short(h).toUpperCase(), x, y + 180, BODY, 20, cw, 800, C.soft);
    });
    cards.forEach(function (c, i) {
      var tw = (W - 144 - 2 * 24) / 3; ticket(c, 72 + i * (tw + 24), ticketsY, tw, 112);
    });
    if (state.projects.length) workChips(72, chipsY, W - 72, 46);
    var note = boundNote();
    ctx.fillStyle = C.forest; ctx.fillRect(30, Hh - 120, W - 60, 90);
    footer(note ? Hh - 82 : Hh - 66, C.cream);
    if (note) put(note, 72, Hh - 48, BODY, 18, W - 144, 600, "#CDD6C8");
  }

  function badge() {
    ctx.fillStyle = C.tomato; ctx.fillRect(0, 0, W, Hh);
    ctx.fillStyle = C.ink; rr(78, 84, W - 140, Hh - 150, 40); ctx.fill();
    rr(62, 64, W - 140, Hh - 150, 40); ctx.fillStyle = C.paper; ctx.fill(); ctx.lineWidth = 6; ctx.strokeStyle = C.ink; ctx.stroke();
    var x0 = 62, w0 = W - 140, L = x0 + 44, R = x0 + w0 - 44;
    var pw = pill("NO. " + year, L, 100, C.saffron);
    put((owner ? owner.toUpperCase() + "  ·  " : "") + "COLLECTOR CARD", R, 132, BODY, 22, R - L - pw - 24, 800, C.forest, "right");
    // portrait window: the day clock beside the archetype and the lead number
    rr(L, 172, R - L, 380, 26); ctx.fillStyle = C.forest; ctx.fill(); ctx.lineWidth = 4; ctx.strokeStyle = C.ink; ctx.stroke();
    var drew = dayClock(L + 196, 362, 58, 140, { night: "rgba(246,240,228,0.16)", agent: C.lift, labels: C.cream });
    var tx = drew ? L + 400 : L + 40, tw = R - 36 - tx;
    put("ARCHETYPE", tx, 236, BODY, 20, tw, 800, C.saffron);
    var name = A.name || "Agent pioneer", ws = name.split(" "), l1 = name, l2 = "";
    ctx.font = "800 60px " + DISPLAY;
    if (ws.length > 1 && ctx.measureText(name).width > tw) { l1 = ws.slice(0, Math.ceil(ws.length / 2)).join(" "); l2 = ws.slice(Math.ceil(ws.length / 2)).join(" "); }
    var s1 = put(l1, tx, 300, DISPLAY, 60, tw, 800, C.cream);
    if (l2) put(l2, tx, 300 + s1 + 4, DISPLAY, s1, tw, 800, C.cream);
    var hero = pick(HERO, state.hero), rest = hero.slice(1);
    if (hero[0]) {
      fit(hero[0].v, DISPLAY, 96, tw); ctx.fillStyle = C.saffron; ctx.fillText(hero[0].v, tx, 470);
      put(short(hero[0]).toUpperCase(), tx, 506, BODY, 22, tw, 800, C.cream);
    }
    var cards = pick(CARDS, state.cards).filter(function (c) { return c.k !== "archetype"; });
    // bottom-up: note, tickets, medallions; the river strip takes the space left
    var note = boundNote();
    var bottom = note ? Hh - 140 : Hh - 116;
    var ticketsY = cards.length ? bottom - 100 : bottom;
    var medY = rest.length ? ticketsY - 34 - 214 : ticketsY;
    var chipsY = state.projects.length ? medY - 26 - 46 : medY;
    var top = 584, riverBot = chipsY - 52;
    // holo strip: the year's work river
    ctx.fillStyle = C.saffron; ctx.fillRect(x0 + 3, top - 12, w0 - 6, 10);
    if (river(L, top + 14, R - L, riverBot - top - 14, state.projects)) monthTicks(L, riverBot + 28, R - L, C.soft);
    if (state.projects.length) workChips(L, chipsY, R, 46);
    // medallions: each hero number as a disc of its own shape
    rest.forEach(function (h, i) {
      var cw = (R - L) / 3, cx = L + (i + 0.5) * cw, cy = medY + 82, r = 80;
      ctx.beginPath(); ctx.arc(cx, cy, r, 0, Math.PI * 2); ctx.fillStyle = C.cream; ctx.fill(); ctx.lineWidth = 4; ctx.strokeStyle = C.ink; ctx.stroke();
      var sh = heroShape(h);
      if (sh.kind === "bars") {   // the month strip bent round the disc
        var mx = Math.max.apply(null, sh.v.concat([1])), pk = sh.v.indexOf(mx), st = Math.PI * 2 / sh.v.length;
        sh.v.forEach(function (v, j) { sector(cx, cy, r * 0.62, r * 0.62 + (r * 0.34) * v / mx + 1, j * st + 0.05, (j + 1) * st - 0.05); ctx.fillStyle = j === pk ? C.tomato : C.forest; ctx.fill(); });
        ctx.beginPath(); ctx.arc(cx, cy, r * 0.6, 0, Math.PI * 2); ctx.fillStyle = C.paper; ctx.fill();
      } else if (sh.kind === "ring") {
        sector(cx, cy, r * 0.66, r * 0.94, 0, Math.PI * 2); ctx.fillStyle = C.sand; ctx.fill();
        sector(cx, cy, r * 0.66, r * 0.94, 0, Math.PI * 2 * Math.max(0, Math.min(1, sh.f))); ctx.fillStyle = C.tomato; ctx.fill();
        ctx.beginPath(); ctx.arc(cx, cy, r * 0.64, 0, Math.PI * 2); ctx.fillStyle = C.paper; ctx.fill();
      } else if (sh.kind === "dots") {
        var k = Math.min(sh.n, 36), st2 = Math.PI * 2 / Math.max(k, 1);
        for (var j = 0; j < k; j++) { ctx.beginPath(); ctx.arc(cx + r * 0.8 * Math.sin(j * st2), cy - r * 0.8 * Math.cos(j * st2), Math.min(7, r * 2.4 / Math.max(k, 6)), 0, Math.PI * 2); ctx.fillStyle = j ? C.forest : C.tomato; ctx.fill(); }
        ctx.beginPath(); ctx.arc(cx, cy, r * 0.62, 0, Math.PI * 2); ctx.fillStyle = C.paper; ctx.fill();
      } else {
        for (var q = 0; q < 24; q++) { ctx.beginPath(); var a = q * Math.PI / 12; ctx.moveTo(cx + r * 0.7 * Math.sin(a), cy - r * 0.7 * Math.cos(a)); ctx.lineTo(cx + r * 0.88 * Math.sin(a), cy - r * 0.88 * Math.cos(a)); ctx.strokeStyle = C.saffron; ctx.lineWidth = 5; ctx.stroke(); }
        ctx.beginPath(); ctx.arc(cx, cy, r * 0.62, 0, Math.PI * 2); ctx.fillStyle = C.paper; ctx.fill();
      }
      ctx.textBaseline = "middle"; ctx.font = "800 30px " + DISPLAY;
      var hv = String(h.v), cut = hv.indexOf(" ", 2);
      if (ctx.measureText(hv).width > r * 1.15 && cut > 0) {   // "1,234 steps": the number, its unit below
        put(hv.slice(0, cut), cx, cy - 6, DISPLAY, 34, r * 1.1, 800, C.ink, "center");
        put(hv.slice(cut + 1), cx, cy + 24, BODY, 17, r * 1.0, 800, C.soft, "center");
      } else put(hv, cx, cy + 2, DISPLAY, 36, r * 1.15, 800, C.ink, "center");
      ctx.textBaseline = "alphabetic";
      put(short(h).toUpperCase(), cx, cy + r + 36, BODY, 19, cw - 16, 800, C.soft, "center");
    });
    cards.forEach(function (c, i) {
      var tw2 = (R - L - 2 * 18) / 3; ticket(c, L + i * (tw2 + 18), ticketsY, tw2, 100, { fill: C.cream });
    });
    if (note) put(note, L, Hh - 112, BODY, 20, R - L, 600, C.soft);
    footer(Hh - 26, C.ink);
  }

  function drawPoster() {
    try {
      if (state.style === "badge") badge(); else editorial();
      $("poster-alt").textContent = "Poster (" + state.style + "): " + pick(HERO, state.hero).map(function (h) { return short(h) + " " + h.v; }).join(", ") +
        (state.projects.length ? "; featured work: " + state.projects.join(", ") : "");
    } catch (e) { $("poster-status").textContent = "Could not draw the poster: " + e.message; }
  }
  function blob() { return new Promise(function (res) { canvas.toBlob(function (b) { res(b); }, "image/png"); }); }

  checks($("spot-hero"), HERO, "hero", 4);
  checks($("spot-cards"), CARDS, "cards", 3);
  checks($("spot-projects"), PROJECTS, "projects", 3);
  if (WORK) {
    var fs = $("spot-projects").parentNode, lg = fs.querySelector("legend"), nt = $("spot-note");
    if (lg) lg.textContent = "Featured work (up to 3)";
    if (nt) nt.textContent = "Written by agents that read your sessions: check before sharing.";
  }
  document.querySelectorAll("#poster-style button").forEach(function (b) {
    b.setAttribute("aria-pressed", b.getAttribute("data-style") === state.style ? "true" : "false");
    b.addEventListener("click", function () {
      state.style = b.getAttribute("data-style"); save();
      document.querySelectorAll("#poster-style button").forEach(function (o) { o.setAttribute("aria-pressed", o === b ? "true" : "false"); });
      drawPoster();
    });
  });
  $("btn-download").addEventListener("click", function () {
    blob().then(function (b) {
      var a = document.createElement("a");
      a.href = URL.createObjectURL(b);
      a.download = "agent-recap-" + year + "-" + state.style + ".png";
      document.body.appendChild(a); a.click(); a.remove();
      setTimeout(function () { URL.revokeObjectURL(a.href); }, 4000);
      $("poster-status").textContent = "Downloaded " + a.download + ".";
    });
  });
  $("btn-copy").addEventListener("click", function () {
    var status = $("poster-status");
    if (!navigator.clipboard || typeof window.ClipboardItem === "undefined") { status.textContent = "This browser cannot copy images; use Download instead."; return; }
    navigator.clipboard.write([new ClipboardItem({ "image/png": blob() })])
      .then(function () { status.textContent = "Copied the " + state.style + " poster as an image."; })
      .catch(function (e) { status.textContent = "Copy was blocked (" + (e && e.name ? e.name : "error") + "); use Download instead."; });
  });

  function start() { drawPoster(); }
  if (document.fonts && document.fonts.load) {
    Promise.all([document.fonts.load('800 100px "Bricolage Grotesque"'), document.fonts.load("800 22px Inter"), document.fonts.load("600 26px Inter")])
      .then(start, start);
  } else { start(); }
  try { V.infoToggles({ skip: "#poster" }); } catch (e) { if (window.console) console.warn("info toggles: " + e.message); }
  try {
    V.shareCards({ kicker: "AGENT YEAR RECAP", mark: year, pageClass: "recap-page", skip: "#poster",
      name: function (sec) { return sec.classList.contains("hero") ? "Headline" : null; },
      who: function (name) { return (owner ? owner + "’s " : "My ") + year + " with agents · " + name; },
      line: "PIONEERING MINDS AI · AGENT YEAR RECAP · " + DATA.window.from + " to " + DATA.window.to,
      file: function (key) { return "agent-recap-" + year + "-" + key + ".png"; },
      forcePlain: function () { return window.__recapCardFallback; } });
  } catch (e) { if (window.console) console.warn("share cards: " + e.message); }
  window.__recap = { state: state, draw: drawPoster };
})();
