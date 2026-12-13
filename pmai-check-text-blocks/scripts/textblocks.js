// Visible text blocks on a rendered page, measured in the browser.
//
// textBlocks(limit) groups every visible word by the box that lays it out:
// the nearest ancestor element whose display is not "inline" (an inline-block,
// a flex or grid item, a paragraph, a table cell), or, inside SVG, the <text>
// element. Inline markup (strong, em, a, span) adds to its paragraph's count.
// A word is visible when its text node has a rendered box: text inside a
// closed <details>, display:none, visibility:hidden or a zero-size box does
// not count. A block over `limit` words is a text block.
//
// Returns {limit, blocks, max, over}: the number of visible blocks, the
// largest one, and every block over the limit, each as
// {words, tag, cls, text} with the first 80 characters of its text.
function textBlocks(limit) {
  limit = limit || 25;
  var WORD = /[\p{L}\p{N}]/u;
  function container(node) {
    var e = node.parentElement;
    if (!e) return null;
    if (e.closest("svg")) return e.closest("text") || e;
    while (e && e !== document.body) {
      var d = getComputedStyle(e).display;
      if (d !== "inline" && d !== "contents") return e;
      e = e.parentElement;
    }
    return e;
  }
  function visible(node, box) {
    var r = document.createRange();
    r.selectNodeContents(node);
    var rects = r.getClientRects();
    var shown = false;
    for (var i = 0; i < rects.length; i++) if (rects[i].width > 1 && rects[i].height > 1) { shown = true; break; }
    if (!shown) return false;
    if (box.checkVisibility && !box.checkVisibility({ opacityProperty: true, visibilityProperty: true })) return false;
    return true;
  }
  var counts = new Map(), texts = new Map();
  var walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (var n = walker.nextNode(); n; n = walker.nextNode()) {
    var t = n.nodeValue;
    if (!t || !t.trim()) continue;
    var tag = n.parentElement && n.parentElement.tagName.toLowerCase();
    if (tag === "script" || tag === "style" || tag === "title" || tag === "noscript") continue;
    var box = container(n);
    if (!box || !visible(n, box)) continue;
    var w = t.trim().split(/\s+/).filter(function (x) { return WORD.test(x); }).length;
    if (!w) continue;
    counts.set(box, (counts.get(box) || 0) + w);
    texts.set(box, (texts.get(box) || "") + " " + t.trim());
  }
  var out = { limit: limit, blocks: counts.size, max: null, over: [] };
  counts.forEach(function (w, box) {
    var item = { words: w, tag: box.tagName.toLowerCase(), cls: String(box.getAttribute("class") || ""),
                 text: texts.get(box).replace(/\s+/g, " ").trim().slice(0, 80) };
    if (!out.max || w > out.max.words) out.max = item;
    if (w > limit) out.over.push(item);
  });
  out.over.sort(function (a, b) { return b.words - a.words; });
  return out;
}
if (typeof module !== "undefined") module.exports = { textBlocks: textBlocks };
