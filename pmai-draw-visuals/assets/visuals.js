/* PMAI Dopamine visuals: bar charts, rings, a day dial, a river of categories
   by month, a waffle, dot grids, a calendar, canvas shapes and tickets, info
   toggles and a share card (Copy, Download) for every section, all drawn from
   plain data. One global, window.PmaiVisuals. No network requests. */
(function (root) {
  "use strict";
  var C = { ink: "#151515", soft: "#3D3A35", cream: "#F6F0E4", paper: "#FFFDF8", sand: "#EFE6D6",
            tomato: "#E4572E", deep: "#B83F1C", saffron: "#F2B632", forest: "#1F4D3A", lift: "#7FB89A" };
  // Colours for a set of series (categories, projects), in order.
  var SERIES = [C.tomato, C.forest, C.saffron, C.ink, C.lift, C.deep, "#8C6A3F", "#5B7F95"];
  // Series colours dark enough to carry paper-coloured text.
  var PAPER_TEXT = [C.tomato, C.forest, C.ink, C.deep, "#8C6A3F", "#5B7F95"];
  // Quiet tones: muted series, a second track, soft text on forest, the calendar's five steps.
  var TONES = { muted: "#D6CCBA", mist: "#D9E3DC", sage: "#CDD6C8", cal: ["#E3EDE5", "#B5D3BF", C.lift, "#3E7A5E", C.forest] };
  // Every colour a drawing may use (Consistency): the tokens, the series and the quiet tones;
  // translucent ink, cream, paper and forest are allowed too (see check_visuals.mjs).
  var PALETTE = Object.keys(C).map(function (k) { return C[k]; }).concat(SERIES, [TONES.muted, TONES.mist, TONES.sage], TONES.cal)
    .filter(function (c, i, a) { return a.indexOf(c) === i; });
  var SVGNS = "http://www.w3.org/2000/svg";
  var DISPLAY_FONT = '"Bricolage Grotesque", Inter, sans-serif';
  var DISPLAY = '"Bricolage Grotesque", Inter, sans-serif', BODY = 'Inter, system-ui, sans-serif';
  var MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

  // ---- formatting -------------------------------------------------------
  // A number may be a plain value or {value, bound, how}: bound "lower" shows
  // as 12.3B+ (at least), "upper" as ≤ 4.5K (at most).
  function val(x) { return x && typeof x === "object" && "value" in x ? x.value : x; }
  function int(n) { return n == null ? "—" : Math.round(n).toLocaleString("en-US"); }
  function big(n) {
    if (n == null) return "—";
    var a = Math.abs(n), units = [[1e12, "T"], [1e9, "B"], [1e6, "M"], [1e3, "K"]];
    for (var i = 0; i < units.length; i++) {
      if (a >= units[i][0]) {
        var v = n / units[i][0];
        return (v >= 100 ? v.toFixed(0) : v >= 10 ? v.toFixed(1) : v.toFixed(2)).replace(/\.0+$/, "") + units[i][1];
      }
    }
    return int(n);
  }
  function bnd(x, text) {
    var b = x && typeof x === "object" ? x.bound : x;
    return b === "lower" ? text + "+" : b === "upper" ? "\u2264 " + text : text;
  }
  function words(x, text) {
    var b = x && typeof x === "object" ? x.bound : x;
    return b === "lower" ? "at least " + text : b === "upper" ? "up to " + text : text;
  }
  function pct(x, d) { return x == null ? "—" : (x * 100).toFixed(d == null ? 1 : d).replace(/\.0$/, "") + "%"; }
  function plural(n, word) { return int(n) + " " + word + (n === 1 ? "" : "s"); }
  function day(iso) {
    if (!iso) return null;
    var p = iso.split("-");
    return { mon: MON[+p[1] - 1], day: +p[2], label: MON[+p[1] - 1] + " " + (+p[2]) };
  }
  function hour(h) { return (h < 10 ? "0" : "") + h + ":00"; }
  function esc(s) { return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]; }); }

  // ---- page parts ---------------------------------------------------------
  function el(tag, attrs, html) {
    var e = document.createElement(tag);
    if (attrs) for (var k in attrs) { if (attrs[k] != null) e.setAttribute(k, attrs[k]); }
    if (html != null) e.innerHTML = html;
    return e;
  }
  function $(id) { return document.getElementById(id); }
  // A long reason shows its first clause; the whole reason goes to the info toggle.
  function nodata(panel) {
    var reason = String(panel && panel.reason ? panel.reason : "This machine's logs do not hold this number.");
    if (reason.split(/\s+/).length <= 16) return '<p class="nodata"><strong>No data.</strong> ' + esc(reason) + "</p>";
    var first = reason.split(/[.;:(]\s/)[0];
    if (first.split(/\s+/).length > 16) first = first.split(/\s+/).slice(0, 12).join(" ") + "\u2026";
    return '<p class="nodata"><strong>No data.</strong> ' + esc(first) + "</p>" + how("No data: " + reason);
  }
  // A method note: moved behind the section's info toggle by infoToggles().
  function how(text) { return text ? '<p class="how">' + esc(String(text).charAt(0).toUpperCase() + String(text).slice(1)) + "</p>" : ""; }
  // Each panel draws on its own: one panel's bad data cannot blank the rest.
  function safe(id, fn) {
    try { fn(); } catch (e) {
      // Reported, so a page check fails on a panel that could not be drawn.
      if (window.console) console.error("panel " + id + ": " + (e && e.message));
      var b = document.getElementById(id);
      if (b) b.innerHTML = '<p class="nodata"><strong>Could not draw this panel.</strong> ' + esc(e && e.message) + "</p>";
    }
  }
  // A flat figure: label and value (the canvas-only share card reads these).
  function stat(label, value, note, cls) {
    return '<div class="panel"><div class="stat-label">' + esc(label) + '</div><div class="stat-value ' + (cls || "") + '">' +
      esc(value) + '</div>' + (note ? '<div class="stat-note">' + esc(note) + "</div>" : "") + "</div>";
  }
  // Horizontal bars: rows of {name, value, label, color}; the first is the lead.
  function bars(rows, opts) {
    opts = opts || {};
    var max = Math.max.apply(null, rows.map(function (r) { return r.value || 0; }).concat([1]));
    return '<div class="bars">' + rows.map(function (r, i) {
      var w = Math.max(1, Math.round(100 * (r.value || 0) / max));
      return '<div class="bar-row"><div class="name">' + esc(r.name) + '</div><div class="bar-track"><div class="bar-fill' +
        (i === 0 && opts.lead !== false && !r.color ? " lead" : "") + '" style="width:' + w + "%" + (r.color ? ";background:" + r.color : "") + '"></div></div><div class="num">' + esc(r.label) + "</div></div>";
    }).join("") + "</div>";
  }
  function segButtons(label, items, current) {
    return '<div class="seg" role="group" aria-label="' + esc(label) + '">' + items.map(function (it) {
      return '<button type="button" data-k="' + esc(it[0]) + '" aria-pressed="' + (it[0] === current ? "true" : "false") + '">' + esc(it[1]) + "</button>";
    }).join("") + "</div>";
  }
  function wireSeg(holder, fn) {
    holder.querySelectorAll("button").forEach(function (b) {
      b.addEventListener("click", function () {
        holder.querySelectorAll("button").forEach(function (o) { o.setAttribute("aria-pressed", o === b ? "true" : "false"); });
        fn(b.getAttribute("data-k"));
      });
    });
  }
  // Draw at the box's real width (text keeps its size on a phone) and redraw
  // when the width changes. onWidth batches redraws after a resize settles;
  // watchWidth listens on its own, for parts drawn before the batch exists.
  var redraws = [];
  function onWidth(box, draw) {
    var last = -1;
    function go() { var w = Math.round(box.clientWidth); if (w && w !== last) { last = w; draw(w); } }
    redraws.push(go); go();
  }
  var resizeTimer = null;
  window.addEventListener("resize", function () {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(function () { redraws.forEach(function (f) { try { f(); } catch (e) { if (window.console) console.error("redraw: " + e.message); } }); }, 120);
  });
  function watchWidth(box, draw) {
    var last = -1;
    function go() {
      var w = Math.round(box.clientWidth);
      if (!w || w === last) return;
      last = w;
      try { draw(w); } catch (e) { if (window.console) console.error("redraw: " + e.message); }
    }
    go();
    window.addEventListener("resize", go);
  }

  // ---- SVG ------------------------------------------------------------------
  function svgEl(tag, attrs, parent) {
    var e = document.createElementNS(SVGNS, tag);
    for (var k in attrs) { if (attrs[k] != null) e.setAttribute(k, attrs[k]); }
    if (parent) parent.appendChild(e);
    return e;
  }
  function tip(node, text) { var t = document.createElementNS(SVGNS, "title"); t.textContent = text; node.appendChild(t); return node; }
  function svgText(parent, x, y, text, attrs) {
    var a = { x: x, y: y, "font-size": 13, fill: C.soft };
    for (var k in attrs || {}) a[k] = attrs[k];
    var t = svgEl("text", a, parent); t.textContent = text; return t;
  }
  // Diagonal hatch lines inside one bar, drawn as plain lines (no url(#id)
  // pattern references, which a host page's <base> can break).
  function hatchLines(svg, x, y, bw, bh, color) {
    for (var k = -bh; k < bw; k += 7) {
      var t0 = Math.max(0, -k), t1 = Math.min(bh, bw - k);
      if (t1 - t0 < 1) continue;
      var ln = document.createElementNS(SVGNS, "line");
      ln.setAttribute("x1", (x + k + t0).toFixed(1)); ln.setAttribute("y1", (y + bh - t0).toFixed(1));
      ln.setAttribute("x2", (x + k + t1).toFixed(1)); ln.setAttribute("y2", (y + bh - t1).toFixed(1));
      ln.setAttribute("stroke", color); ln.setAttribute("stroke-width", 2); ln.setAttribute("pointer-events", "none");
      svg.appendChild(ln);
    }
  }
  // Vertical bars with labels: opts {gap, every, short, aria, fmt, bounds, notes, muted, hatched}.
  function svgBars(values, labels, opts) {
    var w = 720, h = 220, pad = 28, n = values.length, gap = opts.gap || 4;
    var max = Math.max.apply(null, values.concat([1]));
    var bw = (w - gap * (n - 1)) / n;
    var svg = document.createElementNS(SVGNS, "svg");
    svg.setAttribute("viewBox", "0 0 " + w + " " + (h + pad));
    svg.setAttribute("class", "chart");
    svg.setAttribute("role", "img");
    svg.setAttribute("aria-label", opts.aria || "bar chart");
    var peak = values.indexOf(max);
    for (var i = 0; i < n; i++) {
      var bh = Math.max(values[i] ? 3 : 0, Math.round((h - 8) * values[i] / max));
      var r = document.createElementNS(SVGNS, "rect");
      var x = i * (bw + gap);
      r.setAttribute("x", x.toFixed(1));
      r.setAttribute("y", h - bh);
      r.setAttribute("width", bw.toFixed(1));
      r.setAttribute("height", bh);
      r.setAttribute("rx", 3);
      var muted = opts.muted && opts.muted[i];
      var hatched = !muted && opts.hatched && opts.hatched[i] && bh > 0;
      r.setAttribute("fill", hatched ? C.paper : i === peak ? C.tomato : muted ? C.sand : C.ink);
      if (muted) { r.setAttribute("stroke", C.ink); r.setAttribute("stroke-dasharray", "3 3"); }
      if (hatched) { r.setAttribute("stroke", i === peak ? C.tomato : C.ink); r.setAttribute("stroke-width", 2); }
      var t = document.createElementNS(SVGNS, "title");
      t.textContent = labels[i] + ": " + bnd(opts.bounds ? opts.bounds[i] : null, (opts.fmt || int)(values[i])) +
        (opts.notes && opts.notes[i] ? " · " + opts.notes[i] : "");
      r.appendChild(t);
      svg.appendChild(r);
      if (hatched) hatchLines(svg, x, h - bh, bw, bh, i === peak ? C.tomato : C.ink);
      if (!opts.every || i % opts.every === 0) {
        var tx = document.createElementNS(SVGNS, "text");
        tx.setAttribute("x", (i * (bw + gap) + bw / 2).toFixed(1));
        tx.setAttribute("y", h + 20);
        tx.setAttribute("text-anchor", "middle");
        tx.setAttribute("font-size", "15");
        tx.setAttribute("fill", C.soft);
        tx.textContent = opts.short ? opts.short[i] : labels[i];
        svg.appendChild(tx);
      }
    }
    var base = document.createElementNS(SVGNS, "line");
    base.setAttribute("x1", 0); base.setAttribute("x2", w); base.setAttribute("y1", h); base.setAttribute("y2", h);
    base.setAttribute("stroke", C.ink); base.setAttribute("stroke-width", 2);
    svg.appendChild(base);
    return svg;
  }
  function annular(cx, cy, r0, r1, a0, a1) {
    function pt(r, a) { return (cx + r * Math.sin(a)).toFixed(2) + " " + (cy - r * Math.cos(a)).toFixed(2); }
    var large = a1 - a0 > Math.PI ? 1 : 0;
    return "M" + pt(r0, a0) + " L" + pt(r1, a0) + " A" + r1 + " " + r1 + " 0 " + large + " 1 " + pt(r1, a1) +
      " L" + pt(r0, a1) + " A" + r0 + " " + r0 + " 0 " + large + " 0 " + pt(r0, a0) + " Z";
  }
  // A share as a ring: f from 0 to 1. o {r, width, color, track, label, tip,
  // attrs (on the svg), arcAttrs (on the coloured arc)}.
  function ring(f, o) {
    o = o || {};
    var r = o.r || 46, sw = o.width || 16, c = 2 * Math.PI * r, s = 2 * (r + sw / 2) + 4, k;
    var label = o.label || pct(f);
    f = Math.max(0, Math.min(1, +f || 0));
    var a = { width: s, height: s, viewBox: "0 0 " + s + " " + s, role: "img" };
    for (k in o.attrs || {}) a[k] = o.attrs[k];
    a["aria-label"] = label;
    var svg = svgEl("svg", a);
    svgEl("circle", { cx: s / 2, cy: s / 2, r: r, fill: "none", stroke: o.track || C.sand, "stroke-width": sw }, svg);
    var arc = { cx: s / 2, cy: s / 2, r: r, fill: "none", stroke: o.color || C.forest, "stroke-width": sw, "stroke-linecap": f > 0 && f < 1 ? "round" : "butt",
      "stroke-dasharray": (c * f).toFixed(1) + " " + c.toFixed(1), transform: "rotate(-90 " + s / 2 + " " + s / 2 + ")" };
    for (k in o.arcAttrs || {}) arc[k] = o.arcAttrs[k];
    tip(svgEl("circle", arc, svg), o.tip || label);
    svgEl("circle", { cx: s / 2, cy: s / 2, r: r + sw / 2, fill: "none", stroke: C.ink, "stroke-width": 2 }, svg);
    svgEl("circle", { cx: s / 2, cy: s / 2, r: r - sw / 2, fill: "none", stroke: C.ink, "stroke-width": 2 }, svg);
    return svg;
  }

  // A 24-hour dial (00:00 at the top), one wedge per slot. slots: [{name, value,
  // tip, parts: [{value, color, min, show, attrs}]}]; parts stack outwards and
  // value (the slot's whole height) sets the scale and the peak. o {size, r0,
  // r1, cls, label, shade (18:00-06:00, default on), outlinePeak, kicker}.
  function dial(slots, o) {
    o = o || {};
    var S = o.size || 440, cx = S / 2, cy = S / 2, r0 = o.r0 || 78, R = o.r1 || 186, n = slots.length;
    var svg = svgEl("svg", { viewBox: "0 0 " + S + " " + S, "class": "chart " + (o.cls || "dial"), role: "img", "aria-label": o.label || "a day by slot" });
    var vals = slots.map(function (s) { return s.value; });
    var max = Math.max.apply(null, vals.concat([1]));
    var peak = vals.indexOf(Math.max.apply(null, vals));
    // night shading (18:00-06:00) and guide rings
    if (o.shade !== false) svgEl("path", { d: annular(cx, cy, r0, R, Math.PI * 1.5, Math.PI * 2.5), fill: C.sand, stroke: "none" }, svg);
    [0.5, 1].forEach(function (f) {
      svgEl("circle", { cx: cx, cy: cy, r: (r0 + (R - r0) * f).toFixed(1), fill: "none", stroke: "rgba(21,21,21,0.25)", "stroke-width": 1, "stroke-dasharray": "3 4" }, svg);
    });
    var step = Math.PI * 2 / n, gap = 0.012;
    slots.forEach(function (s, i) {
      var a0 = i * step + gap, a1 = (i + 1) * step - gap, acc = 0, inner = r0;
      (s.parts || []).forEach(function (p) {
        acc += p.value || 0;
        var outer = r0 + (R - r0) * acc / max;
        var show = p.show == null ? !!p.value : p.show;
        if (show) {
          var a = { d: annular(cx, cy, inner, Math.max(outer, inner + (p.min || 0)), a0, a1), fill: p.color || C.ink };
          for (var k in p.attrs || {}) a[k] = p.attrs[k];
          tip(svgEl("path", a, svg), s.tip || s.name + ": " + int(s.value));
        }
        inner = outer;
      });
      if (o.outlinePeak && i === peak) svgEl("path", { d: annular(cx, cy, r0, Math.max(inner, r0 + 2), a0, a1), fill: "none", stroke: C.ink, "stroke-width": 2.5, "pointer-events": "none" }, svg);
    });
    svgEl("circle", { cx: cx, cy: cy, r: r0 - 1, fill: C.paper, stroke: C.ink, "stroke-width": 2 }, svg);
    for (var h = 0; h < 24; h += 3) {
      var a = h * (n / 24) * step, sn = Math.sin(a), side = sn > 0.5 ? "start" : sn < -0.5 ? "end" : "middle", rx = side === "middle" ? R + 20 : R + 13;
      svgText(svg, (cx + rx * sn).toFixed(1), (cy - rx * Math.cos(a) + 5).toFixed(1), (h < 10 ? "0" : "") + h,
        { "text-anchor": side, "font-size": 15, "font-weight": 700, fill: C.ink });
    }
    svgText(svg, cx, cy - 18, o.kicker || "PEAK", { "text-anchor": "middle", "font-size": 11, "font-weight": 800, "letter-spacing": "0.16em", fill: C.soft });
    svgText(svg, cx, cy + 12, slots[peak].name, { "text-anchor": "middle", "font-size": 30, "font-weight": 800, fill: C.ink, "font-family": DISPLAY_FONT });
    svgText(svg, cx, cy + 32, int(vals[peak]), { "text-anchor": "middle", "font-size": 13, "font-weight": 700, fill: C.soft });
    return svg;
  }

  // A river: one smooth band per series, the months along the flow, thickness =
  // that month's value; across at 640 px and wider, top to bottom below.
  // bands: [{name, color, v: [one value per month], muted}] (listed bank to
  // bank); months: labels. o {width, unit, fmt, measure, cls, label, hatch
  // ([bool] per month: partial logs, hatched), paperText (colours that take
  // paper-coloured names)}.
  var riverSeq = 0;
  function river(bands, months, o) {
    o = o || {};
    var width = o.width, unit = o.unit || "", cls = o.cls || "river", hatched = o.hatch || [], paperText = o.paperText || PAPER_TEXT;
    var vert = width < 640, n = months.length, fmt = o.fmt || int;
    var tot = months.map(function (m, i) { return bands.reduce(function (s, b) { return s + b.v[i]; }, 0); });
    var year = tot.reduce(function (s, x) { return s + x; }, 0) || 1;
    var max = Math.max.apply(null, tot.concat([1]));
    var w = width, h, t0, t1, c0, c1;
    if (vert) { h = n * 46 + 16; t0 = 8; t1 = h - 8; c0 = 34; c1 = w - 2; }
    else { h = w < 900 ? 340 : 400; t0 = 0; t1 = w; c0 = 8; c1 = h - 34; }
    var step = (t1 - t0) / n, mid = (c0 + c1) / 2, scale = (c1 - c0) / max;
    var seq = ++riverSeq;
    var svg = svgEl("svg", { viewBox: "0 0 " + w + " " + h, width: w, height: h, "class": "chart " + cls, role: "img",
      "data-measure": o.measure, "data-orient": vert ? "down" : "across", "aria-label": o.label || "by month, " + unit + " by series" });
    // knots: each month's centre, plus the two ends of the axis carrying the first and last month
    var ts = [t0].concat(months.map(function (m, i) { return t0 + (i + 0.5) * step; }), [t1]);
    function knot(arr) { return [arr[0]].concat(arr, [arr[arr.length - 1]]); }
    var edge = tot.map(function (x) { return mid - x * scale / 2; });
    bands.forEach(function (b) {
      b.lo = edge.slice(); b.hi = edge.map(function (e, i) { return e + b.v[i] * scale; }); edge = b.hi;
      b.sum = b.v.reduce(function (s, x) { return s + x; }, 0);
    });
    function pt(t, c) { return vert ? c.toFixed(1) + " " + t.toFixed(1) : t.toFixed(1) + " " + c.toFixed(1); }
    // a smooth edge through the knots: control points halfway along the flow, so a
    // band never overshoots its months and two edges never cross
    function curve(cs, back) {
      var idx = ts.map(function (_, j) { return j; });
      if (back) idx.reverse();
      return idx.map(function (j, q) {
        if (!q) return (back ? " L " : "M ") + pt(ts[j], cs[j]);
        var p = idx[q - 1], m = (ts[p] + ts[j]) / 2;
        return " C " + pt(m, cs[p]) + " " + pt(m, cs[j]) + " " + pt(ts[j], cs[j]);
      }).join("");
    }
    var defs = svgEl("defs", {}, svg);
    var banks = bands.length ? curve(knot(bands[0].lo)) + curve(knot(bands[bands.length - 1].hi), true) + " Z" : "";
    svgEl("path", { d: banks }, svgEl("clipPath", { id: cls + "-clip-" + seq }, defs));
    bands.forEach(function (b) {
      tip(svgEl("path", { d: curve(knot(b.lo)) + curve(knot(b.hi), true) + " Z", fill: b.color, stroke: C.paper, "stroke-width": 1.5,
        "stroke-dasharray": b.muted ? "4 3" : null, "class": "river-band" + (b.muted ? " muted" : ""), "data-band": b.name,
        "data-muted": b.muted ? "true" : null }, svg), b.name + ": " + fmt(b.sum) + " " + unit + " (" + pct(b.sum / year, 0) + " of the year)");
    });
    // months whose logs are partial are hatched
    var hatch = svgEl("g", { "clip-path": "url(#" + cls + "-clip-" + seq + ")", "pointer-events": "none" }, svg);
    months.forEach(function (m, i) {
      if (!tot[i] || !hatched[i]) return;
      var a = ts[i + 1] - step / 2;
      if (vert) hatchLines(hatch, c0, a, c1 - c0, step, "rgba(21,21,21,0.45)");
      else hatchLines(hatch, a, c0, step, c1 - c0, "rgba(21,21,21,0.45)");
    });
    svgEl("path", { d: banks, fill: "none", stroke: C.ink, "stroke-width": 2, "pointer-events": "none" }, svg);
    // one tooltip per band per month
    var hits = svgEl("g", { "class": "river-hits" }, svg);
    months.forEach(function (m, i) {
      bands.forEach(function (b) {
        if (!b.v[i]) return;
        var a = ts[i + 1] - step / 2, lo = b.lo[i], th = Math.max(b.hi[i] - lo, 3);
        var r = vert ? { x: lo.toFixed(1), y: a.toFixed(1), width: th.toFixed(1), height: step.toFixed(1) }
                     : { x: a.toFixed(1), y: lo.toFixed(1), width: step.toFixed(1), height: th.toFixed(1) };
        r.fill = "transparent"; r["data-band"] = b.name; r["data-month"] = m;
        tip(svgEl("rect", r, hits), m + " · " + b.name + ": " + fmt(b.v[i]) + " " + unit + " (" + pct(b.v[i] / (tot[i] || 1), 0) + " of the month)");
      });
    });
    // inline names inside each band, at its widest month that leaves the name
    // clear of the band's edges; a name that fits nowhere is left to the key
    function edgeAt(cs, t) {   // the curve() edge at position t along the flow
      for (var j = 1; j < ts.length; j++) {
        if (t > ts[j] && j < ts.length - 1) continue;
        var d = ts[j] - ts[j - 1], lo = 0, hi = 1;
        for (var q = 0; q < 24; q++) { var s = (lo + hi) / 2; if ((1.5 * s * (1 - s) + s * s * s) * d + ts[j - 1] < t) lo = s; else hi = s; }
        var S = (lo + hi) / 2;
        return cs[j - 1] + (cs[j] - cs[j - 1]) * (3 * S * S - 2 * S * S * S);
      }
      return cs[cs.length - 1];
    }
    var placed = [], FS = vert ? 12 : 13, CH = FS * 0.56;
    bands.slice().sort(function (a, b) { return b.sum - a.sum; }).forEach(function (b) {
      var lo = knot(b.lo), hi = knot(b.hi), share = pct(b.sum / year, 0), wd = b.name.split(/\s+/);
      var widest = b.v.map(function (x, i) { return i; }).sort(function (p, q) { return b.v[q] - b.v[p]; }).slice(0, 6);
      // ways to set the name, longest first: name over share, one line, the name
      // wrapped over two lines, then shortened
      var sets = [[b.name, share], [b.name + " " + share]];
      if (wd.length > 1) {
        var cut = 1, best = 1e9;
        for (var j = 1; j < wd.length; j++) {
          var d = Math.abs(wd.slice(0, j).join(" ").length - wd.slice(j).join(" ").length);
          if (d < best) { best = d; cut = j; }
        }
        sets.push([wd.slice(0, cut).join(" "), wd.slice(cut).join(" ") + " " + share], [wd.slice(0, cut).join(" "), wd.slice(cut).join(" "), share]);
        if (wd.length <= 4) sets.push(wd.concat([share]));
      }
      for (var c = b.name.length - 3; c >= 10; c -= 3) sets.push([b.name.slice(0, c).replace(/\s+$/, "") + "…", share], [b.name.slice(0, c).replace(/\s+$/, "") + "… " + share]);
      var done = false;
      sets.forEach(function (lines) {
        widest.forEach(function (i) {
          [0, -0.2, 0.2, -0.4, 0.4, -0.6, 0.6, -0.8, 0.8].forEach(function (shift) {
            if (done || !b.v[i]) return;
            var len = Math.max.apply(null, lines.map(function (l) { return l.length; })) * CH + 4, tall = lines.length * (FS + 2);
            var tc = ts[i + 1] + shift * step, half = (vert ? tall : len) / 2, wide = (vert ? len : tall) / 2;
            tc = Math.max(t0 + half + 2, Math.min(t1 - half - 2, tc));
            // the strip that stays inside the band all along the label
            var L = -1e9, R = 1e9;
            for (var q = 0; q <= 6; q++) {
              var t = tc - half + q * half / 3;
              L = Math.max(L, edgeAt(lo, t)); R = Math.min(R, edgeAt(hi, t));
            }
            if (R - L < 2 * wide + 2) return;
            var cc = (L + R) / 2;
            var box = vert ? { x0: cc - wide, x1: cc + wide, y0: tc - half, y1: tc + half } : { x0: tc - half, x1: tc + half, y0: cc - wide, y1: cc + wide };
            if (placed.some(function (o) { return box.x0 < o.x1 + 4 && o.x0 < box.x1 + 4 && box.y0 < o.y1 + 2 && o.y0 < box.y1 + 2; })) return;
            placed.push(box); done = true;
            var fill = !b.muted && paperText.indexOf(b.color) >= 0 ? C.paper : C.ink;
            var x = vert ? cc : tc, y = (vert ? tc : cc) - (lines.length - 1) * (FS + 2) / 2 + FS * 0.35;
            lines.forEach(function (l, li) {
              svgText(svg, x.toFixed(1), (y + li * (FS + 2)).toFixed(1), l, { "text-anchor": "middle", "font-size": l === share ? FS - 1 : FS,
                "font-weight": l === share ? 600 : 700, fill: fill, "pointer-events": "none", "class": li ? null : "river-label", "data-band": li ? null : b.name });
            });
          });
        });
      });
    });
    months.forEach(function (m, i) {
      if (vert) svgText(svg, 0, (ts[i + 1] + 4.5).toFixed(1), m, { "font-size": 12, "font-weight": 600 });
      else svgText(svg, ts[i + 1].toFixed(1), h - 10, m, { "text-anchor": "middle", "font-size": w < 900 ? 12 : 14, "font-weight": 600 });
    });
    return svg;
  }
  // A share of the whole as 100 squares (largest remainder). groups: [{name,
  // value, color, muted}]; o {cls, label}.
  function waffle(groups, width, o) {
    o = o || {};
    var total = groups.reduce(function (s, g) { return s + g.value; }, 0) || 1;
    var seats = groups.map(function (g, i) { var q = 100 * g.value / total; return { i: i, n: Math.floor(q), r: q - Math.floor(q) }; });
    var left = 100 - seats.reduce(function (s, x) { return s + x.n; }, 0);
    seats.slice().sort(function (a, b) { return b.r - a.r; }).slice(0, left).forEach(function (x) { x.n += 1; });
    var side = Math.min(width, 300), cell = side / 10, gap = Math.max(2, Math.round(cell * 0.12));
    var svg = svgEl("svg", { viewBox: "0 0 " + side + " " + side, width: side, height: side, "class": "chart " + (o.cls || "waffle"), role: "img",
      "aria-label": o.label || "share of the whole, one square per percent" });
    var q = 0;
    seats.forEach(function (s) {
      var g = groups[s.i];
      for (var j = 0; j < s.n; j++, q++) {
        var col = q % 10, row = Math.floor(q / 10);
        tip(svgEl("rect", { x: (col * cell + gap / 2).toFixed(1), y: (row * cell + gap / 2).toFixed(1), width: (cell - gap).toFixed(1), height: (cell - gap).toFixed(1),
          rx: 3, fill: g.color, stroke: C.ink, "stroke-width": g.muted ? 1 : 1.5, "stroke-dasharray": g.muted ? "3 2" : null,
          "data-band": g.name, "data-muted": g.muted ? "true" : null }, svg), g.name + ": " + pct(g.value / total, g.value / total < 0.01 ? 1 : 0));
      }
    });
    return svg;
  }
  // A grid of `total` marks ("dot" or "square"), the first `on` (a fraction
  // allowed) in colors[0]; colors [on, off, off stroke]; tips [on, off]. Drawn
  // in a viewBox so it scales to the card, with no text inside.
  function dotGrid(kind, total, on, cols, colors, tips) {
    total = Math.max(0, Math.round(total || 0)); on = Math.max(0, Math.min(total, on || 0)); cols = Math.max(1, Math.min(cols, total || 1));
    var cell = 12, rows = Math.ceil(total / cols), full = Math.floor(on), part = on - full, s = "", s2 = "";
    for (var i = 0; i < total; i++) {
      var x = (i % cols) * cell, y = Math.floor(i / cols) * cell, isOn = i < full;
      var shape = kind === "square"
        ? '<rect x="' + (x + 1.5) + '" y="' + (y + 1.5) + '" width="9" height="9" rx="2"'
        : '<circle cx="' + (x + 6) + '" cy="' + (y + 6) + '" r="4.25"';
      var mark = shape + ' data-on="' + (isOn ? 1 : 0) + '" fill="' + (isOn ? colors[0] : colors[1]) + '" stroke="' + (isOn ? C.ink : colors[2]) + '" stroke-width="1.25"/>';
      if (isOn) s += mark; else s2 += mark;
      if (i === full && part > 0.05 && kind === "square")
        s2 += '<rect x="' + (x + 1.5) + '" y="' + (y + 1.5) + '" width="' + (9 * part).toFixed(2) + '" height="9" rx="1" data-part="' + part.toFixed(2) + '" fill="' + colors[0] + '"/>';
    }
    return '<svg class="dot-grid" data-grid="' + kind + '" viewBox="-1 -1 ' + (cols * cell + 2) + " " + (rows * cell + 2) + '" role="img" aria-label="' + esc(tips[0] + "; " + tips[1]) + '">' +
      '<g data-grid-on="1"><title>' + esc(tips[0]) + "</title>" + s + '</g><g><title>' + esc(tips[1]) + "</title>" + s2 + "</g></svg>";
  }
  // A key for a grid: items [colour, label, round]. `row` ([label, value]) is
  // what the canvas-only share card prints for the grid.
  function gridKey(items, row) {
    return '<div class="legend"' + (row ? ' data-card-row="' + esc(row[0]) + '" data-card-value="' + esc(row[1]) + '"' : "") + ">" + items.map(function (k) {
      return '<span><span class="swatch" style="background:' + k[0] + (k[2] ? ";border-radius:50%" : "") + '"></span>' + esc(k[1]) + "</span>";
    }).join("") + "</div>";
  }

  // A year's calendar, one square per day in five shades. days: [[iso, value]];
  // o {year, from, to (the window; days outside are dashed), width, unit, fmt,
  // marks ({iso: true}, ringed), legend (an element that gets the key)}.
  function calendar(days, o) {
    var CAL_COLORS = TONES.cal;
    var fmt = o.fmt || int, unit = o.unit || "", marks = o.marks || {}, width = o.width, legend = o.legend;
    var byDay = {}, vals = [];
    days.forEach(function (d) { byDay[d[0]] = d[1]; if (d[1] > 0) vals.push(d[1]); });
    vals.sort(function (a, b) { return a - b; });
    var cuts = [0.2, 0.4, 0.6, 0.8].map(function (q) { return vals.length ? vals[Math.min(vals.length - 1, Math.floor(q * vals.length))] : 0; });
    function level(v) { var l = 0; while (l < 4 && v > cuts[l]) l++; return l; }
    var y0 = +o.year, last = new Date(Date.UTC(y0, 11, 31));
    var halves = width < 640 ? [[0, 5], [6, 11]] : [[0, 11]];
    var left = 26, top = 18, blockGap = 16;
    var cols = halves.map(function (hv) {
      var a = new Date(Date.UTC(y0, hv[0], 1)), b = hv[1] === 11 ? last : new Date(Date.UTC(y0, hv[1] + 1, 0));
      var off = (a.getUTCDay() + 6) % 7;
      return { a: a, b: b, off: off, n: Math.ceil((off + Math.round((b - a) / 864e5) + 1) / 7) };
    });
    var maxCols = Math.max.apply(null, cols.map(function (c) { return c.n; }));
    var cell = Math.max(5, Math.min(18, Math.floor((width - left) / maxCols)));
    var blockH = top + 7 * cell;
    var h = halves.length * blockH + (halves.length - 1) * blockGap + 4;
    var svg = svgEl("svg", { viewBox: "0 0 " + width + " " + h, width: width, height: h, "class": "chart", role: "img", "aria-label": o.label || "every day of the year, " + unit });
    cols.forEach(function (c, bi) {
      var by = bi * (blockH + blockGap);
      ["Mon", "Wed", "Fri"].forEach(function (lab, j) { svgText(svg, 0, by + top + (j * 2) * cell + cell - 1, lab, { "font-size": 10 }); });
      for (var t = c.a.getTime(), i = 0; t <= c.b.getTime(); t += 864e5, i++) {
        var d = new Date(t), iso = d.toISOString().slice(0, 10);
        var pos = c.off + i, col = Math.floor(pos / 7), row = pos % 7;
        var x = left + col * cell, y = by + top + row * cell;
        if (d.getUTCDate() === 1) svgText(svg, x, by + 12, MON[d.getUTCMonth()], { "font-size": 11, "font-weight": 700, fill: C.ink });
        var v = byDay[iso], inWin = iso >= o.from && iso <= o.to;
        var r = svgEl("rect", { x: x + 0.5, y: y + 0.5, width: cell - 1.5, height: cell - 1.5, rx: 2,
          fill: !inWin ? "none" : v ? CAL_COLORS[level(v)] : C.paper,
          stroke: marks[iso] ? C.tomato : inWin ? "rgba(21,21,21,0.18)" : "rgba(21,21,21,0.12)", "stroke-width": marks[iso] ? 2.5 : 1,
          "stroke-dasharray": inWin ? null : "2 2" }, svg);
        tip(r, day(iso).label + ": " + (v ? fmt(v) + " " + unit : inWin ? "no " + unit : "after the window"));
      }
    });
    if (legend) legend.innerHTML = "<span>Less</span>" + CAL_COLORS.map(function (c2, i) {
      return '<span title="' + (i ? "above " + fmt(cuts[i - 1]) : "up to " + fmt(cuts[0])) + '"><span class="swatch" style="background:' + c2 + '"></span></span>';
    }).join("") + "<span>More</span>" + '<span><span class="swatch" style="background:' + C.paper + ';border-color:' + C.tomato + '"></span>' + esc(o.markLabel || "Record day") + "</span>";
    return svg;
  }

  // ---- canvas -----------------------------------------------------------------
  // Drawing helpers bound to one 2D context (a poster, a card).
  function canvasKit(ctx) {
    function fit(text, font, size, maxW, weight) {
      var s = size;
      ctx.font = (weight || 800) + " " + s + "px " + font;
      while (ctx.measureText(text).width > maxW && s > 14) { s -= 2; ctx.font = (weight || 800) + " " + s + "px " + font; }
      return s;
    }
    // Fit, then cut with an ellipsis when even the smallest size is too wide; draws and returns the size.
    function put(text, x, y, font, size, maxW, weight, color, align) {
      text = String(text == null ? "" : text);
      var s = fit(text, font, size, maxW, weight);
      if (ctx.measureText(text).width > maxW) {
        while (text.length > 1 && ctx.measureText(text + "…").width > maxW) text = text.slice(0, -1);
        text = text.replace(/\s+$/, "") + "…";
      }
      ctx.fillStyle = color; ctx.textAlign = align || "left"; ctx.fillText(text, x, y); ctx.textAlign = "left";
      return s;
    }
    function rr(x, y, w, h, r) {
      ctx.beginPath(); ctx.moveTo(x + r, y); ctx.lineTo(x + w - r, y); ctx.quadraticCurveTo(x + w, y, x + w, y + r);
      ctx.lineTo(x + w, y + h - r); ctx.quadraticCurveTo(x + w, y + h, x + w - r, y + h); ctx.lineTo(x + r, y + h);
      ctx.quadraticCurveTo(x, y + h, x, y + h - r); ctx.lineTo(x, y + r); ctx.quadraticCurveTo(x, y, x + r, y); ctx.closePath();
    }
    function pill(text, x, y, fill, ink) {
      ctx.font = "800 22px " + BODY;
      var w = ctx.measureText(text).width + 40;
      rr(x, y, w, 46, 23); ctx.fillStyle = fill; ctx.fill(); ctx.lineWidth = 3; ctx.strokeStyle = C.ink; ctx.stroke();
      ctx.fillStyle = ink || C.ink; ctx.textBaseline = "middle"; ctx.fillText(text, x + 20, y + 24); ctx.textBaseline = "alphabetic";
      return w;
    }
    function sector(cx, cy, r0, r1, a0, a1) {   // a = 0 at the top, clockwise
      ctx.beginPath(); ctx.arc(cx, cy, r1, a0 - Math.PI / 2, a1 - Math.PI / 2); ctx.arc(cx, cy, r0, a1 - Math.PI / 2, a0 - Math.PI / 2, true); ctx.closePath();
    }
    // A river on the canvas: bands as in river(), across from x to x + w;
    // featured: band keys drawn full and outlined, the rest faded.
    function river(bands, x, y, w, h, featured, keyOf) {
      if (!bands.length) return false;
      keyOf = keyOf || function (b) { return b.name; };
      var n = bands[0].v.length;
      var tot = bands[0].v.map(function (_, i) { return bands.reduce(function (s, b) { return s + (b.v[i] || 0); }, 0); });
      var max = Math.max.apply(null, tot.concat([1])), scale = h / max, mid = y + h / 2, step = w / n;
      var ts = [x].concat(tot.map(function (_, i) { return x + (i + 0.5) * step; }), [x + w]);
      function knot(a) { return [a[0]].concat(a, [a[a.length - 1]]); }
      var edge = tot.map(function (t) { return mid - t * scale / 2; });
      bands.forEach(function (b) { b.lo = edge.slice(); b.hi = edge.map(function (e, i) { return e + (b.v[i] || 0) * scale; }); edge = b.hi; });
      function trace(cs, back) {
        var idx = ts.map(function (_, j) { return j; });
        if (back) idx.reverse();
        idx.forEach(function (j, q) {
          if (!q) { if (back) ctx.lineTo(ts[j], cs[j]); else ctx.moveTo(ts[j], cs[j]); return; }
          var p = idx[q - 1], m = (ts[p] + ts[j]) / 2;
          ctx.bezierCurveTo(m, cs[p], m, cs[j], ts[j], cs[j]);
        });
      }
      var any = featured.length > 0;
      bands.forEach(function (b) {
        var on = !any || featured.indexOf(keyOf(b)) >= 0;
        ctx.beginPath(); trace(knot(b.lo)); trace(knot(b.hi), true); ctx.closePath();
        ctx.globalAlpha = on ? 1 : 0.3; ctx.fillStyle = b.color; ctx.fill();
        ctx.lineWidth = 2; ctx.strokeStyle = C.paper; ctx.stroke(); ctx.globalAlpha = 1;
      });
      bands.forEach(function (b) {
        if (!any || featured.indexOf(keyOf(b)) < 0) return;
        ctx.beginPath(); trace(knot(b.lo)); trace(knot(b.hi), true); ctx.closePath();
        ctx.lineWidth = 3; ctx.strokeStyle = C.ink; ctx.stroke();
      });
      return true;
    }
    // A 24-hour dial on the canvas: slots as in dial(); o {night, labels}.
    function dial(cx, cy, r0, R, slots, o) {
      o = o || {};
      if (!slots || !slots.length) return false;
      sector(cx, cy, r0, R, Math.PI * 1.5, Math.PI * 2.5); ctx.fillStyle = o.night || C.sand; ctx.fill();   // 18:00 to 06:00
      var n = slots.length, step = Math.PI * 2 / n, gap = 0.012;
      var vals = slots.map(function (s) { return s.value || 0; });
      var max = Math.max.apply(null, vals.concat([1])), peak = vals.indexOf(Math.max.apply(null, vals));
      vals.forEach(function (v, i) {
        if (!v) return;
        var a0 = i * step + gap, a1 = (i + 1) * step - gap, acc = 0, inner = r0;
        (slots[i].parts || []).forEach(function (p) {
          acc += p.value || 0;
          var outer = r0 + (R - r0) * acc / max;
          if (p.show == null ? p.value : p.show) { sector(cx, cy, inner, Math.max(outer, inner + (p.min || 0)), a0, a1); ctx.fillStyle = p.color || C.ink; ctx.fill(); }
          inner = outer;
        });
      });
      ctx.beginPath(); ctx.arc(cx, cy, r0 - 2, 0, Math.PI * 2); ctx.fillStyle = C.paper; ctx.fill(); ctx.lineWidth = 3; ctx.strokeStyle = C.ink; ctx.stroke();
      ctx.font = "800 " + Math.round(R * 0.13) + "px " + BODY; ctx.fillStyle = o.labels || C.ink; ctx.textAlign = "center"; ctx.textBaseline = "middle";
      [["00", 0], ["06", 0.25], ["12", 0.5], ["18", 0.75]].forEach(function (t) {
        var a = t[1] * Math.PI * 2, rx = R + R * 0.12;
        ctx.fillText(t[0], cx + rx * Math.sin(a), cy - rx * Math.cos(a));
      });
      var peakText = slots[peak].name;
      ctx.fillStyle = C.soft; ctx.font = "800 " + Math.round(r0 * 0.24) + "px " + BODY; ctx.fillText(o.kicker || "PEAK", cx, cy - r0 * 0.32);
      ctx.fillStyle = C.ink; fit(peakText, DISPLAY, Math.round(r0 * 0.5), r0 * 1.6); ctx.fillText(peakText, cx, cy + r0 * 0.14);
      ctx.textAlign = "left"; ctx.textBaseline = "alphabetic";
      return true;
    }
    // A number's shape in a box: {kind: "bars", v: [...]}, {kind: "ring", f},
    // {kind: "dots", n}, anything else a seal. o {ink, track}.
    function drawShape(sh, x, y, w, h, o) {
      o = o || {};
      var ink = o.ink || C.ink;
      if (sh.kind === "bars") {
        var n = sh.v.length, max = Math.max.apply(null, sh.v.concat([1])), pk = sh.v.indexOf(Math.max.apply(null, sh.v));
        var bw = w / n, gap = Math.max(3, bw * 0.22);
        sh.v.forEach(function (v, i) {
          var bh = Math.max(3, h * v / max);
          rr(x + i * bw + gap / 2, y + h - bh, bw - gap, bh, Math.min(4, (bw - gap) / 2)); ctx.fillStyle = i === pk ? C.tomato : ink; ctx.fill();
        });
      } else if (sh.kind === "ring") {
        var r = Math.min(w, h) / 2, cx = x + w / 2, cy = y + h / 2, f = Math.max(0, Math.min(1, sh.f || 0));
        sector(cx, cy, r * 0.62, r, 0, Math.PI * 2); ctx.fillStyle = o.track || C.sand; ctx.fill();
        if (f > 0) { sector(cx, cy, r * 0.62, r, 0, Math.PI * 2 * f); ctx.fillStyle = C.tomato; ctx.fill(); }
        ctx.fillStyle = ink; ctx.font = "800 " + Math.round(r * 0.42) + "px " + BODY; ctx.textAlign = "center"; ctx.textBaseline = "middle";
        ctx.fillText(Math.round(f * 100) + "%", cx, cy + 1); ctx.textAlign = "left"; ctx.textBaseline = "alphabetic";
      } else if (sh.kind === "dots") {
        var k = Math.min(sh.n, 40), cols = Math.min(k, 10), rows = Math.ceil(k / cols), d = Math.min(w / cols, h / Math.max(rows, 2));
        for (var i = 0; i < k; i++) {
          ctx.beginPath(); ctx.arc(x + (i % cols + 0.5) * d, y + h - (Math.floor(i / cols) + 0.5) * d, d * 0.34, 0, Math.PI * 2);
          ctx.fillStyle = i === 0 ? C.tomato : ink; ctx.fill();
        }
      } else {   // a seal: twelve points round a disc
        var sr = Math.min(w, h) / 2, sx = x + w / 2, sy = y + h / 2;
        ctx.beginPath();
        for (var j = 0; j < 24; j++) { var a = j * Math.PI / 12, rad = j % 2 ? sr * 0.82 : sr; ctx[j ? "lineTo" : "moveTo"](sx + rad * Math.sin(a), sy - rad * Math.cos(a)); }
        ctx.closePath(); ctx.fillStyle = C.saffron; ctx.fill(); ctx.lineWidth = 3; ctx.strokeStyle = C.ink; ctx.stroke();
        ctx.beginPath(); ctx.arc(sx, sy, sr * 0.5, 0, Math.PI * 2); ctx.fillStyle = C.paper; ctx.fill(); ctx.stroke();
      }
    }
    // A ticket: notched sides, an icon behind a perforation, a short label and
    // its value. icon(cx, cy, size, o) draws the icon; o {fill, perf, ink, labelInk}.
    function ticket(label, value, x, y, w, h, o, icon) {
      o = o || {};
      var nr = 12;
      ctx.beginPath(); ctx.moveTo(x + 14, y); ctx.lineTo(x + w - 14, y); ctx.quadraticCurveTo(x + w, y, x + w, y + 14);
      ctx.lineTo(x + w, y + h / 2 - nr); ctx.arc(x + w, y + h / 2, nr, -Math.PI / 2, Math.PI / 2, true); ctx.lineTo(x + w, y + h - 14);
      ctx.quadraticCurveTo(x + w, y + h, x + w - 14, y + h); ctx.lineTo(x + 14, y + h); ctx.quadraticCurveTo(x, y + h, x, y + h - 14);
      ctx.lineTo(x, y + h / 2 + nr); ctx.arc(x, y + h / 2, nr, Math.PI / 2, -Math.PI / 2, true); ctx.lineTo(x, y + 14); ctx.quadraticCurveTo(x, y, x + 14, y); ctx.closePath();
      ctx.fillStyle = o.fill || C.paper; ctx.fill(); ctx.lineWidth = 3; ctx.strokeStyle = C.ink; ctx.stroke();
      var iw = Math.min(h, 96);
      ctx.setLineDash([6, 6]); ctx.lineWidth = 2; ctx.strokeStyle = o.perf || "rgba(21,21,21,0.45)";
      ctx.beginPath(); ctx.moveTo(x + iw, y + 10); ctx.lineTo(x + iw, y + h - 10); ctx.stroke(); ctx.setLineDash([]);
      if (icon) icon(x + iw / 2, y + h / 2, iw * 0.5, o);
      var tx = x + iw + 16, tw = w - iw - 30;
      ctx.font = "800 17px " + BODY;
      put(String(label).toUpperCase(), tx, y + h / 2 - 12, BODY, 17, tw, 800, o.labelInk || C.forest);
      ctx.font = "800 32px " + DISPLAY;
      var v = String(value), sp = v.indexOf(" ", Math.floor(v.length / 2) - 4);
      if (ctx.measureText(v).width > tw * 1.3 && v.indexOf(" ") > 0) {   // a long name takes two lines
        if (sp < 0) sp = v.lastIndexOf(" ");
        var s2 = put(v.slice(0, sp), tx, y + h / 2 + 16, DISPLAY, 26, tw, 800, o.ink || C.ink);
        put(v.slice(sp + 1), tx, y + h / 2 + 18 + s2, DISPLAY, s2, tw, 800, o.ink || C.ink);
      } else put(v, tx, y + h / 2 + 26, DISPLAY, 32, tw, 800, o.ink || C.ink);
    }
    return { ctx: ctx, fit: fit, put: put, rr: rr, pill: pill, sector: sector, river: river, dial: dial, shape: drawShape, ticket: ticket };
  }
  // ---- share cards: every section as its own image ---------------------------
  // Each section (but o.skip) gets Copy and Download. The card is the section
  // as laid out on the page at this width: a clone is drawn through an SVG
  // foreignObject with the page's own CSS and fonts, then framed on a canvas
  // with o.kicker and o.mark in the header, o.who(name) and o.line in the
  // footer, saved as o.file(key). o.pageClass is the class of the page's
  // wrapper (the clone is measured inside one); o.forcePlain() (by default
  // window.__pmaiCardFallback) forces the canvas-only card.
  function shareCards(o) {
    o = o || {};
    var kicker = o.kicker || "SHARE CARD", mark = String(o.mark == null ? "" : o.mark), pageClass = o.pageClass || "pv-page";
    var skip = o.skip || "[data-no-card]";
    var who = o.who || function (name) { return name; };
    var file = o.file || function (key) { return key + ".png"; };
    var forcePlain = o.forcePlain || function () { return !!window.__pmaiCardFallback; };
    var CSS_TEXT = Array.prototype.map.call(document.querySelectorAll("head style"), function (s) { return s.textContent; }).join("\n");
    var CARD_PAD = 28, CARD_HEAD = 56, CARD_FOOT = 88, MAX_PX = 15000;
    var used = {};
    function slug(text) {
      var s = String(text || "section").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "") || "section";
      var k = s, n = 2;
      while (used[k]) k = s + "-" + n++;
      used[k] = true;
      return k;
    }
    function cardName(sec) {
      if (o.name) { var nm = o.name(sec); if (nm) return nm; }
      var e = sec.querySelector(".section-head .eyebrow") || sec.querySelector(".eyebrow") || sec.querySelector("h2, h1");
      return e ? e.textContent.trim() : "Section";
    }
    function fitText(c, text, font, size, maxW, weight) {
      var s = size;
      c.font = weight + " " + s + "px " + font;
      while (c.measureText(text).width > maxW && s > 9) { s -= 1; c.font = weight + " " + s + "px " + font; }
      return s;
    }
    // The section as an image of its rail (the page's own layout at this width).
    function snap(sec) {
      var vw = document.documentElement.clientWidth;
      var clone = sec.cloneNode(true);
      Array.prototype.forEach.call(clone.querySelectorAll(".share, .card-skip, script, canvas"), function (n) { n.remove(); });
      var host = document.createElement("div");
      host.className = pageClass + " card-measure";
      host.setAttribute("aria-hidden", "true");
      host.style.cssText = "position:fixed;left:0;top:0;width:" + vw + "px;visibility:hidden;pointer-events:none;z-index:-1;";
      host.appendChild(clone);
      document.body.appendChild(host);
      var h = Math.ceil(clone.getBoundingClientRect().height);
      var rail = clone.querySelector(".rail"), rb = rail ? rail.getBoundingClientRect() : { left: 0, width: vw };
      var crop = { x: Math.max(0, Math.floor(rb.left)), w: Math.min(vw, Math.ceil(rb.width)) };
      host.remove();
      var body = getComputedStyle(document.body);
      var xhtml = '<div xmlns="http://www.w3.org/1999/xhtml" class="' + pageClass + ' card-snap" style="width:' + vw + "px;margin:0;" +
        "background:" + body.backgroundColor + ";color:" + body.color + ";font-family:" + body.fontFamily.replace(/"/g, "'") +
        ";font-size:" + body.fontSize + ";line-height:" + body.lineHeight + '">' +
        "<style>" + CSS_TEXT.replace(/[<&]/g, function (c) { return c === "<" ? "&lt;" : "&amp;"; }) + "</style>" +
        new XMLSerializer().serializeToString(clone) + "</div>";
      var svg = '<svg xmlns="http://www.w3.org/2000/svg" width="' + vw + '" height="' + h + '" viewBox="0 0 ' + vw + " " + h + '">' +
        '<foreignObject x="0" y="0" width="100%" height="100%">' + xhtml + "</foreignObject></svg>";
      return new Promise(function (res, rej) {
        var img = new Image();
        img.onload = function () {
          var done = function () { res({ img: img, w: vw, h: h, crop: crop }); };
          if (img.decode) img.decode().then(done, done); else done();
        };
        img.onerror = function () { rej(new Error("the section could not be drawn")); };
        img.src = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(svg);
      });
    }
    function blobOf(cv) {
      return new Promise(function (res, rej) {
        try { cv.toBlob(function (b) { if (b) res(b); else rej(new Error("no image")); }, "image/png"); } catch (e) { rej(e); }
      });
    }
    function frame(c, cw, ch, fy, name) {
      c.fillStyle = C.forest; c.textBaseline = "alphabetic";
      fitText(c, kicker, BODY, 14, cw / 2 - CARD_PAD, 800); c.fillText(kicker, CARD_PAD, 36);
      c.textAlign = "right"; c.fillStyle = C.tomato; fitText(c, mark, DISPLAY, 26, cw / 2 - CARD_PAD, 800);
      c.fillText(mark, cw - CARD_PAD, 38); c.textAlign = "left";
      c.fillStyle = C.forest; c.fillRect(0, fy, cw, ch - fy);
      var whoLine = who(name);
      c.fillStyle = C.cream; fitText(c, whoLine, DISPLAY, 26, cw - 2 * CARD_PAD, 800); c.fillText(whoLine, CARD_PAD, fy + 40);
      var line = o.line || "";
      c.fillStyle = "#CDD6C8"; fitText(c, line, BODY, 13, cw - 2 * CARD_PAD, 800); c.fillText(line, CARD_PAD, fy + 68);
    }
    // A browser that will not export an SVG foreignObject drawing (Safari can
    // refuse it) still gets a card: the section's title, its numbers and its
    // bars, drawn on the canvas directly.
    function plain(sec, name) {
      var items = [];
      Array.prototype.forEach.call(sec.querySelectorAll("h3, .panel, .bar-row, [data-card-row]"), function (n) {
        if (n.closest(".share, .card-skip")) return;
        if (n.tagName === "H3") { items.push({ k: "h", t: n.textContent.trim() }); return; }
        // a row the page draws as a picture (a strip's times, a month's main work): its label and value
        if (n.hasAttribute("data-card-row")) { items.push({ k: "s", t: n.getAttribute("data-card-row"), v: n.getAttribute("data-card-value") || "" }); return; }
        if (n.classList.contains("bar-row")) {
          var f = n.querySelector(".bar-fill"), nm = n.querySelector(".name"), v = n.querySelector(".num");
          items.push({ k: "b", t: nm ? nm.textContent.trim() : "", v: v ? v.textContent.trim() : "", w: f ? (parseFloat(f.style.width) || 0) / 100 : 0,
                       c: f && f.style.backgroundColor });   // a bar's own colour (the Work key's muted rows stay muted)
          return;
        }
        var l = n.querySelector(".stat-label"), val = n.querySelector(".stat-value");
        if (l && val) items.push({ k: "s", t: l.textContent.trim(), v: val.textContent.trim() });
      });
      items = items.filter(function (it) { return it.t || it.v; }).slice(0, 36);
      var eb = sec.querySelector(".eyebrow"), h2 = sec.querySelector("h2, h1");
      var cw = 1080, x = 72, y0 = 56 + 64;
      var hgt = items.reduce(function (sum, it) { return sum + (it.k === "h" ? 64 : it.k === "b" ? 50 : 66); }, 0);
      var ch = y0 + 150 + hgt + 40 + CARD_FOOT + CARD_PAD;
      var cv = document.createElement("canvas"); cv.width = cw; cv.height = ch;
      var c = cv.getContext("2d");
      c.fillStyle = C.cream; c.fillRect(0, 0, cw, ch);
      var fy = ch - CARD_FOOT - CARD_PAD + 18;
      c.lineWidth = 4; c.strokeStyle = C.ink; c.strokeRect(CARD_PAD - 2, 54, cw - 2 * CARD_PAD + 4, fy - 54 - 16);
      c.fillStyle = C.forest; c.font = "800 18px " + BODY;
      c.fillText((eb ? eb.textContent.trim() : name).toUpperCase(), x, y0 + 20);
      c.fillStyle = C.ink; var ts = fitText(c, h2 ? h2.textContent.trim() : name, DISPLAY, 60, cw - 2 * x, 800);
      c.fillText(h2 ? h2.textContent.trim() : name, x, y0 + 30 + ts);
      var y = y0 + 150;
      items.forEach(function (it) {
        if (it.k === "h") { c.fillStyle = C.ink; fitText(c, it.t, DISPLAY, 30, cw - 2 * x, 800); c.fillText(it.t, x, y + 40); y += 64; return; }
        if (it.k === "b") {
          c.fillStyle = C.ink; fitText(c, it.t, BODY, 20, 330, 600); c.fillText(it.t, x, y + 30);
          c.strokeStyle = C.ink; c.lineWidth = 2; c.strokeRect(x + 340, y + 14, 400, 20);
          c.fillStyle = it.c || C.tomato; c.fillRect(x + 340, y + 14, Math.max(4, 400 * Math.min(1, it.w)), 20);
          c.textAlign = "right"; c.fillStyle = C.ink; fitText(c, it.v, BODY, 20, 150, 800); c.fillText(it.v, cw - x, y + 30); c.textAlign = "left";
          y += 50; return;
        }
        c.fillStyle = C.forest; fitText(c, it.t.toUpperCase(), BODY, 18, 420, 800); c.fillText(it.t.toUpperCase(), x, y + 40);
        c.textAlign = "right"; c.fillStyle = C.ink; fitText(c, it.v, DISPLAY, 34, cw - 2 * x - 440, 800); c.fillText(it.v, cw - x, y + 42); c.textAlign = "left";
        c.fillStyle = C.sand; c.fillRect(x, y + 58, cw - 2 * x, 2);
        y += 66;
      });
      frame(c, cw, ch, fy, name);
      return blobOf(cv);
    }
    function draw(sec, name) {
      if (forcePlain()) return plain(sec, name);
      return full(sec, name).catch(function () { return plain(sec, name); });
    }
    function full(sec, name) {
      return snap(sec).then(function (s) {
        var cw = s.crop.w + 2 * CARD_PAD, ch = CARD_HEAD + s.h + CARD_FOOT + CARD_PAD;
        var scale = Math.max(1, Math.min(2, MAX_PX / ch));
        var cv = document.createElement("canvas");
        cv.width = Math.round(cw * scale); cv.height = Math.round(ch * scale);
        var c = cv.getContext("2d");
        c.scale(scale, scale);
        c.fillStyle = C.cream; c.fillRect(0, 0, cw, ch);
        // header: the kicker and the mark
        c.fillStyle = C.forest; c.textBaseline = "alphabetic";
        fitText(c, kicker, BODY, 14, cw / 2 - CARD_PAD, 800); c.fillText(kicker, CARD_PAD, 36);
        c.textAlign = "right"; c.fillStyle = C.tomato; fitText(c, mark, DISPLAY, 26, cw / 2 - CARD_PAD, 800);
        c.fillText(mark, cw - CARD_PAD, 38); c.textAlign = "left";
        // the section, framed
        c.drawImage(s.img, s.crop.x, 0, s.crop.w, s.h, CARD_PAD, CARD_HEAD, s.crop.w, s.h);
        c.lineWidth = 4; c.strokeStyle = C.ink; c.strokeRect(CARD_PAD - 2, CARD_HEAD - 2, s.crop.w + 4, s.h + 4);
        // footer: whose it is, and where it comes from
        var fy = CARD_HEAD + s.h + 18;
        c.fillStyle = C.forest; c.fillRect(0, fy, cw, ch - fy);
        var whoLine = who(name);
        c.fillStyle = C.cream; fitText(c, whoLine, DISPLAY, 26, cw - 2 * CARD_PAD, 800); c.fillText(whoLine, CARD_PAD, fy + 40);
        var line = o.line || "";
        c.fillStyle = "#CDD6C8"; fitText(c, line, BODY, 13, cw - 2 * CARD_PAD, 800); c.fillText(line, CARD_PAD, fy + 68);
        return blobOf(cv);
      });
    }
    Array.prototype.forEach.call(document.querySelectorAll(o.sections || "main > section"), function (sec) {
      if (sec.matches(skip) || sec.querySelector(skip)) return;   // a section with its own image (a poster)
      var rail = sec.querySelector(".rail");
      if (!rail) return;
      var name = cardName(sec), key = slug(name), fileName = file(key);
      var bar = document.createElement("div");
      bar.className = "share";
      bar.setAttribute("data-card", key);
      bar.innerHTML = '<span class="share-label">Share this card</span>' +
        '<button type="button" class="share-btn" data-act="copy" aria-label="Copy the ' + esc(name) + ' card as an image">Copy</button>' +
        '<button type="button" class="share-btn" data-act="download" aria-label="Download the ' + esc(name) + ' card as PNG">Download</button>' +
        '<span class="share-status" role="status" aria-live="polite"></span>';
      rail.appendChild(bar);
      var status = bar.querySelector(".share-status");
      bar.querySelector('[data-act="download"]').addEventListener("click", function () {
        status.textContent = "Drawing…";
        draw(sec, name).then(function (b) {
          var a = document.createElement("a");
          a.href = URL.createObjectURL(b);
          a.download = fileName;
          document.body.appendChild(a); a.click(); a.remove();
          setTimeout(function () { URL.revokeObjectURL(a.href); }, 4000);
          status.textContent = "Downloaded " + fileName + ".";
        }).catch(function (e) { status.textContent = "Could not draw the card (" + (e && e.message ? e.message : "error") + ")."; });
      });
      bar.querySelector('[data-act="copy"]').addEventListener("click", function () {
        if (!navigator.clipboard || typeof window.ClipboardItem === "undefined") { status.textContent = "This browser cannot copy images; use Download instead."; return; }
        navigator.clipboard.write([new ClipboardItem({ "image/png": draw(sec, name) })])
          .then(function () { status.textContent = "Copied the " + name + " card as an image."; })
          .catch(function (e) { status.textContent = "Copy was blocked (" + (e && e.name ? e.name : "error") + "); use Download instead."; });
      });
    });
  }
  // ---- info toggles: method notes behind one tap per section ----------------
  // Every section but the skipped one (o.skip, a selector; by default one
  // marked data-no-card) gets one closed "How it's counted" toggle in its
  // head (or in its .info-slot). The head's description, every .how note in
  // the section (whoever drew it; one already inside a <details> stays where
  // it is) and every .info-note block move into it (Progressive disclosure),
  // so the page itself shows pictures and short labels. It is card-skip: share cards never show it. A panel that redraws
  // later (a measure toggle, a resize) has its new notes moved in too.
  function infoToggles(o) {
    o = o || {};
    var seq = 0, skip = o.skip || "[data-no-card]";
    function label(n) {
      var box = n.closest(".card, .panel, .ticket, .note");
      var h = box && box.querySelector("h3, .stat-label");
      return h ? h.textContent.trim() : "";
    }
    Array.prototype.forEach.call(document.querySelectorAll(o.sections || "main > section"), function (sec) {
      var rail = sec.querySelector(".rail");
      if (!rail) return;
      var finale = sec.matches(skip) || !!sec.querySelector(skip);
      var head = rail.querySelector(":scope > .section-head");
      var box = null, body = null, items = {}, texts = {};
      function ensure() {
        if (box) return;
        box = document.createElement("details");
        box.className = "info card-skip";
        box.innerHTML = '<summary><span class="info-i" aria-hidden="true">i</span><span>How it&#8217;s counted</span></summary><div class="info-body"></div>';
        body = box.querySelector(".info-body");
        var slot = head || rail.querySelector(".info-slot");
        (slot || rail).appendChild(box);
      }
      // A note's key is its source box and its place there, taken before any
      // note moves (moving one shifts its siblings' places): a redraw of that
      // box puts its new note at the same key and replaces the old one.
      function keyOf(node) {
        var src = node.parentNode, k = src.getAttribute("data-info-src");
        if (!k) { k = String(++seq); src.setAttribute("data-info-src", k); }
        return k + ":" + Array.prototype.indexOf.call(src.children, node);
      }
      function add(node, from, k) {
        var text = node.textContent.replace(/\s+/g, " ").trim();
        if (!text || texts[text]) { node.remove(); return; }   // the same note drawn again
        ensure();
        var item = items[k];
        if (item) delete texts[item.getAttribute("data-text")];   // a redraw replaced this note
        else { item = document.createElement("div"); item.className = "info-item"; body.appendChild(item); items[k] = item; }
        item.innerHTML = from ? '<div class="info-from">' + esc(from) + "</div>" : "";
        item.setAttribute("data-text", text);
        texts[text] = true;
        item.appendChild(node);
        var empty = body.querySelector(".info-empty");
        if (empty && empty !== item) empty.remove();
      }
      function gather() {
        var todo = [];
        if (head && !finale) Array.prototype.forEach.call(head.querySelectorAll(":scope > p"), function (p) { todo.push([p, ""]); });
        Array.prototype.forEach.call(sec.querySelectorAll(".info-note, .how"), function (n) {
          // A note already behind its own tap (a <details>, like a focus moment) stays there;
          // an .info-note block moves in whole, with no label.
          var block = n.classList.contains("info-note");
          if (block ? !n.closest("details.info") : !n.closest("details, .info-note")) todo.push([n, block ? "" : label(n)]);
        });
        todo.forEach(function (t) { t.push(keyOf(t[0])); });
        todo.forEach(function (t) { add(t[0], t[1], t[2]); });
        if (!finale && !box) {
          ensure();
          body.innerHTML = '<div class="info-item info-empty"><p>How each number here is computed is in the numbers file, under its &#8220;how&#8221;.</p></div>';
        }
      }
      gather();
      if (window.MutationObserver) new MutationObserver(gather).observe(sec, { childList: true, subtree: true });
    });
  }

  root.PmaiVisuals = {
    colors: C, series: SERIES, paperText: PAPER_TEXT, tones: TONES, palette: PALETTE, months: MON, svgns: SVGNS,
    fonts: { display: DISPLAY_FONT, canvasDisplay: DISPLAY, body: BODY },
    val: val, int: int, big: big, bnd: bnd, words: words, pct: pct, plural: plural, day: day, hour: hour, esc: esc,
    el: el, $: $, nodata: nodata, how: how, safe: safe, stat: stat, bars: bars, segButtons: segButtons, wireSeg: wireSeg,
    onWidth: onWidth, watchWidth: watchWidth,
    svgEl: svgEl, tip: tip, svgText: svgText, hatchLines: hatchLines, svgBars: svgBars, annular: annular,
    ring: ring, dial: dial, river: river, waffle: waffle, dotGrid: dotGrid, gridKey: gridKey, calendar: calendar,
    canvasKit: canvasKit, shareCards: shareCards, infoToggles: infoToggles
  };
})(window);
