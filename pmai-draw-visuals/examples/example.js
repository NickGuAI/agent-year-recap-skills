/* The example page: every visual in pmai-draw-visuals, drawn from made-up data. */
(function () {
  "use strict";
  var V = window.PmaiVisuals, C = V.colors, D = JSON.parse(document.getElementById("page-data").textContent);
  var total = D.cups.reduce(function (s, x) { return s + x; }, 0);
  V.$("title").innerHTML = 'A <span class="hl">' + V.esc(D.year) + "</span> of tea";

  // Every number beside its own shape: the year's cups over its months, the refills as a ring.
  // One focal figure: the year's cups; the refill share is smaller.
  V.safe("p-figures", function () {
    var box = V.$("p-figures");
    box.innerHTML = '<div class="card span2">' + V.stat("Cups in the year", V.int(total)) + '<div class="fig-bars"></div></div>' +
      '<div class="card span2">' + V.stat("Cups refilled", V.pct(D.refill_rate, 0), null, "small") + '<div class="fig-ring"></div></div>' +
      V.how("Cups: every cup sold in the year. Refills: the share of cups refilled at the table.");
    box.querySelector(".fig-bars").appendChild(V.svgBars(D.cups, D.months, { aria: "cups by month", every: 3 }));
    box.querySelector(".fig-ring").appendChild(V.ring(D.refill_rate, { label: V.pct(D.refill_rate, 0) + " of cups refilled" }));
  });
  V.safe("p-bars", function () {
    var box = V.$("p-bars");
    box.innerHTML = "<h3>Cups each month</h3>" + V.how("January's till roll is partly lost, so it is hatched.");
    box.appendChild(V.svgBars(D.cups, D.months, { aria: "cups by month", hatched: D.partial }));
  });
  var bands = D.teas.map(function (t, i) { return { name: t.name, color: t.muted ? "#D6CCBA" : V.series[i], v: t.v, muted: !!t.muted }; });
  V.safe("p-river", function () {
    var box = V.$("p-river");
    box.innerHTML = '<h3>Each tea, month by month</h3><div class="river-box"></div>';
    var holder = box.querySelector(".river-box");
    V.onWidth(holder, function (w) {
      holder.innerHTML = "";
      holder.appendChild(V.river(bands.map(function (b) { return { name: b.name, color: b.color, v: b.v, muted: b.muted }; }), D.months,
        { width: w, unit: "cups", measure: "cups", hatch: D.partial, label: "cups by month and tea" }));
    });
  });
  V.safe("p-waffle", function () {
    var groups = bands.map(function (b) { return { name: b.name, color: b.color, muted: b.muted, value: b.v.reduce(function (s, x) { return s + x; }, 0) }; });
    var box = V.$("p-waffle");
    box.innerHTML = "<h3>Share of the year</h3>";
    box.appendChild(V.waffle(groups, 300, { label: "share of cups by tea" }));
  });
  V.safe("p-list", function () {
    V.$("p-list").innerHTML = "<h3>Cups by tea</h3>" + V.bars(bands.map(function (b) {
      var n = b.v.reduce(function (s, x) { return s + x; }, 0);
      return { name: b.name, value: n, label: V.int(n), color: b.color };
    }));
  });
  V.safe("p-dial", function () {
    var box = V.$("p-dial");
    box.innerHTML = "<h3>Cups by hour</h3>";
    box.appendChild(V.dial(D.hours.map(function (n, h) {
      return { name: V.hour(h), value: n, tip: V.hour(h) + ": " + V.plural(n, "cup"), parts: [{ value: n, color: C.tomato }] };
    }), { label: "cups by hour of the day" }));
  });
  V.safe("p-ring", function () {
    var box = V.$("p-ring");
    box.innerHTML = "<h3>Rainy days in June</h3>" +
      V.dotGrid("dot", D.rainy_days.of, D.rainy_days.on, 10, [C.forest, C.paper, C.ink], [D.rainy_days.on + " rainy days", "dry days"]) +
      V.gridKey([[C.forest, "Rain", true], [C.paper, "Dry", true]], ["Rainy days in June", D.rainy_days.on + " of " + D.rainy_days.of]);
  });
  V.safe("p-cal", function () {
    var box = V.$("p-cal"), days = [], t = Date.parse(D.window.from + "T00:00:00Z"), end = Date.parse(D.window.to + "T00:00:00Z");
    for (var i = 0; t <= end; t += 864e5, i++) {
      var iso = new Date(t).toISOString().slice(0, 10), m = +iso.slice(5, 7) - 1;
      days.push([iso, Math.round(D.cups[m] / 30 * (0.6 + 0.8 * ((i * 37) % 11) / 10))]);
    }
    var marks = {}; marks[D.best_day.date] = true;
    box.innerHTML = '<div class="legend" id="cal-key"></div>';
    box.insertBefore(V.calendar(days, { year: D.year, from: D.window.from, to: D.window.to, width: 900, unit: "cups", marks: marks,
      legend: V.$("cal-key"), markLabel: "Best day" }), box.firstChild);
  });
  V.safe("poster", function () {
    var cv = V.$("poster"), K = V.canvasKit(cv.getContext("2d"));
    K.ctx.fillStyle = C.forest; K.ctx.fillRect(0, 0, 1080, 420);
    K.river(bands, 60, 40, 960, 160, ["Green"]);
    K.ticket("Best day", V.day(D.best_day.date).label + ", " + D.best_day.cups + " cups", 60, 250, 620, 130, {}, function (cx, cy, s, o) {
      K.shape({ kind: "bars", v: D.cups }, cx - s / 2, cy - s / 2, s, s, o);
    });
    K.dial(880, 315, 34, 70, D.hours.map(function (n, h) { return { name: V.hour(h), value: n, parts: [{ value: n, color: C.tomato }] }; }), { labels: C.cream });
  });
  try { V.infoToggles(); } catch (e) { if (window.console) console.warn("info toggles: " + e.message); }
  try {
    V.shareCards({ kicker: "EXAMPLE", mark: D.year, who: function (name) { return "Tea shop " + D.year + " · " + name; },
      line: "PMAI DOPAMINE · MADE-UP NUMBERS", file: function (key) { return "tea-" + D.year + "-" + key + ".png"; } });
  } catch (e) { if (window.console) console.warn("share cards: " + e.message); }
})();
