"""Inline CSS, JavaScript and page template for the offline dashboard (no external assets)."""

CSS = """
* { box-sizing: border-box }
body { margin: 0; font: 14px/1.45 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
  color: #16202a; background: #f2f5f8 }
.banner { position: sticky; top: 0; z-index: 10; background: #16243b; color: #f8fafc; font-weight: 600;
  font-size: 13px; letter-spacing: .015em; padding: 8px 16px; text-align: center;
  border-bottom: 3px solid #d97706 }
header { padding: 14px 20px 6px }
h1 { font-size: 21px; margin: 4px 0 8px; color: #0f172a }
h2 { font-size: 15px; margin: 0 0 8px; color: #0f172a }
h3 { font-size: 13px; margin: 12px 0 4px; color: #334155 }
.meta th { text-align: left; padding: 1px 12px 1px 0; color: #475569; font-weight: 600; vertical-align: top }
.meta td { padding: 1px 0; color: #1e293b }
.wrap { display: grid; grid-template-columns: minmax(0, 1fr) 355px; gap: 14px; padding: 10px 20px 20px }
.side { position: sticky; top: 46px; align-self: start; max-height: calc(100vh - 56px); overflow: auto }
.panel { background: #fff; border: 1px solid #dbe2ea; border-radius: 9px; padding: 13px 15px;
  margin-bottom: 14px; box-shadow: 0 1px 2px rgba(15, 23, 42, .04) }
.chart { width: 100%; height: auto; display: block; cursor: crosshair }
.plot { fill: #fbfcfd; stroke: #c9d0d6 }
.grid { stroke: #e6e9ec; stroke-width: 1 }
.axis { stroke: #888 }
.gap { stroke: #555; stroke-dasharray: 2 3 }
.yt { font-size: 11px; fill: #555; text-anchor: end }
.xt { font-size: 11px; fill: #555; text-anchor: middle }
.yl { font-size: 11px; fill: #333; text-anchor: middle }
.hl { font-size: 11px }
.nodata { font-size: 13px; fill: #999; text-anchor: middle }
.cursor { stroke: #0f172a; stroke-width: 1.6; stroke-dasharray: 3 2 }
.legend { display: flex; flex-wrap: wrap; gap: 4px 14px; font-size: 12px; color: #333; margin: 6px 0 2px 6px }
.legend span { display: inline-flex; align-items: center; gap: 5px }
.sw { display: inline-block; width: 20px; height: 0; border-top: 2.5px solid }
.sw.dashed { border-top-style: dashed }
.sw.band { height: 10px; border: 0; opacity: .6 }
.cards { display: grid; grid-template-columns: repeat(auto-fill, minmax(185px, 1fr)); gap: 9px }
.card { border: 1px solid #e1e6ec; border-radius: 7px; padding: 9px 11px; background: #fafbfd }
.kl { font-size: 12px; color: #475569; line-height: 1.3 }
.kv { font-size: 20px; font-weight: 700; margin-top: 3px; color: #0f172a; display: flex;
  align-items: baseline; flex-wrap: wrap; gap: 4px }
.ku { font-size: 12px; font-weight: 400; color: #64748b }
.kk { font-size: 10px; color: #94a3b8; font-family: ui-monospace, Menlo, monospace; margin-top: 2px }
.delta { font-size: 11px; font-weight: 700; padding: 1px 6px; border-radius: 9px; margin-left: auto }
.d-good { background: #dcfce7; color: #166534 }
.d-bad { background: #fee2e2; color: #991b1b }
.d-flat { background: #f1f5f9; color: #475569 }
.note { font-size: 11px; color: #8a5a00; margin-top: 2px }
.tbl { border-collapse: collapse; width: 100%; font-size: 12.5px }
.tbl th, .tbl td { border-bottom: 1px solid #eceff2; padding: 4px 6px; text-align: left }
.tbl .num, .ro td:last-child { text-align: right; font-variant-numeric: tabular-nums }
.muted { color: #5b6776; font-size: 12px; margin: 6px 0 0 }
.ctl { display: flex; gap: 6px; align-items: center }
#cursor { flex: 1 }
.chapters { display: flex; flex-wrap: wrap; gap: 5px; margin: 8px 0 2px }
.chap { font-size: 11.5px; padding: 2px 8px; border-radius: 12px; background: #f1f5f9;
  border: 1px solid #cbd5e1; color: #1e293b }
.chap:hover { background: #e2e8f0 }
.chap.active { background: #1e3a8a; color: #fff; border-color: #1e3a8a }
button { font: inherit; padding: 4px 10px; border: 1px solid #9aa5b1; border-radius: 5px; background: #fff;
  cursor: pointer }
.stamp { font-weight: 700; margin: 6px 0; color: #0f172a }
.evlist { list-style: none; padding: 0; margin: 8px 0 0; max-height: 420px; overflow: auto;
  font-size: 12.5px }
.ev { display: flex; gap: 8px; padding: 4px 2px; border-bottom: 1px solid #f0f2f4; cursor: pointer }
.ev.on { background: #fff4d6 }
.ts { white-space: nowrap; color: #555; font-variant-numeric: tabular-nums }
.badge { font-size: 10.5px; font-weight: 700; padding: 1px 6px; border-radius: 9px; white-space: nowrap;
  align-self: start }
.b-warn { background: #fde2e1; color: #9b1c1c }
.b-outage { background: #e5e7eb; color: #333 }
.b-heat { background: #fde8d7; color: #8a3b00 }
.b-action { background: #dbeafe; color: #1e3a8a }
.b-info { background: #eef2f6; color: #334 }
.ev-warn { fill: #c00000 }
.ev-outage { fill: #666 }
.ev-heat { fill: #e07b00 }
.ev-action { fill: #1f4e79 }
.ev-info { fill: #8aa }
.ev-bind { fill: #7c3aed }
.why { padding-left: 16px; margin: 4px 0; font-size: 12.5px }
.why li { margin: 3px 0 }
code { font-size: 11.5px }
footer { padding: 0 20px 24px; color: #555; font-size: 12px }
@media (max-width: 1100px) {
  .wrap { grid-template-columns: 1fr }
  .side { position: static; max-height: none }
}
"""

# Vanilla JS replay cursor. All file-derived text is inserted with textContent, never innerHTML.
JS = """
(function () {
  var D = JSON.parse(document.getElementById('dtg-data').textContent);
  var n = D.t.length, slider = document.getElementById('cursor'), btn = document.getElementById('play');
  var speedBtn = document.getElementById('speed'), chapWrap = document.getElementById('chapters');
  var timer = null, speed = 1, charts = document.querySelectorAll('svg.chart');
  var PLAY = '\\u25B6 play', PAUSE = '\\u23F8 pause';
  function fmt(v, d) { return v === null || v === undefined ? 'n/a' : Number(v).toFixed(d); }
  function row(tbl, a, b) {
    var tr = document.createElement('tr'), x = document.createElement('td'), y = document.createElement('td');
    x.textContent = a; y.textContent = b; tr.appendChild(x); tr.appendChild(y); tbl.appendChild(tr);
  }
  function item(ul, label, text, cls) {
    var li = document.createElement('li');
    if (cls) { li.className = cls; }
    if (label) { var b = document.createElement('b'); b.textContent = label + ': '; li.appendChild(b); }
    li.appendChild(document.createTextNode(text)); ul.appendChild(li);
  }
  function set(i) {
    i = Math.max(0, Math.min(n - 1, i | 0)); slider.value = i;
    charts.forEach(function (s) {
      var l = +s.dataset.l, r = +s.dataset.r, m = +s.dataset.n;
      var x = m > 1 ? l + (r - l) * i / (m - 1) : (l + r) / 2, c = s.querySelector('.cursor');
      if (c) { c.setAttribute('x1', x); c.setAttribute('x2', x); }
    });
    document.getElementById('stamp').textContent = D.t[i] + '  (step ' + (i + 1) + ' of ' + n + ')';
    var tb = document.getElementById('readout'); tb.textContent = '';
    D.num.forEach(function (c) { row(tb, c.label + ' [' + c.unit + ']', fmt(c.v[i], c.dec)); });
    D.txt.forEach(function (c) { row(tb, c.label, c.v[i] === null ? 'n/a' : c.v[i]); });
    var ul = document.getElementById('whycards'); ul.textContent = '';
    var ev = D.ev[String(i)] || [];
    if (!ev.length) { item(ul, '', 'none', 'muted'); }
    ev.forEach(function (e) { item(ul, e[0], e[1], ''); });
    document.querySelectorAll('.ev').forEach(function (el) {
      el.classList.toggle('on', +el.dataset.step === i);
    });
    if (chapWrap) {
      chapWrap.querySelectorAll('.chap').forEach(function (el) {
        el.classList.toggle('active', +el.dataset.step === i);
      });
    }
  }
  function stop() { clearInterval(timer); timer = null; btn.textContent = PLAY; }
  function startPlay() {
    if (+slider.value >= n - 1) { set(0); }
    btn.textContent = PAUSE;
    var delay = Math.max(30, 8000 / (n * speed));
    timer = setInterval(function () {
      var i = +slider.value + 1;
      if (i >= n) { stop(); return; }
      set(i);
    }, delay);
  }
  if (chapWrap && D.chapters && D.chapters.length) {
    D.chapters.forEach(function (ch) {
      var b = document.createElement('button');
      b.type = 'button';
      b.className = 'chap';
      b.dataset.step = String(ch.step);
      b.textContent = ch.label;
      b.addEventListener('click', function () { stop(); set(ch.step); });
      chapWrap.appendChild(b);
    });
  }
  charts.forEach(function (s) {
    s.addEventListener('click', function (ev) {
      var rect = s.getBoundingClientRect();
      if (!rect.width) { return; }
      var vb = s.viewBox.baseVal;
      var vx = (ev.clientX - rect.left) * (vb.width / rect.width);
      var l = +s.dataset.l, r = +s.dataset.r, m = +s.dataset.n;
      if (m <= 1 || r <= l) { return; }
      var frac = Math.max(0, Math.min(1, (vx - l) / (r - l)));
      stop();
      set(Math.round(frac * (m - 1)));
    });
  });
  slider.addEventListener('input', function () { set(+slider.value); });
  document.querySelectorAll('.ev').forEach(function (el) {
    el.addEventListener('click', function () { stop(); set(+el.dataset.step); });
  });
  if (speedBtn) {
    speedBtn.addEventListener('click', function () {
      speed = speed === 1 ? 2 : (speed === 2 ? 4 : 1);
      speedBtn.textContent = speed + 'x';
      if (timer) { stop(); startPlay(); }
    });
  }
  document.addEventListener('keydown', function (ev) {
    var tag = ev.target && ev.target.tagName ? ev.target.tagName.toLowerCase() : '';
    if (tag === 'input' || tag === 'textarea' || tag === 'select') { return; }
    if (ev.key === 'ArrowLeft') { ev.preventDefault(); stop(); set(+slider.value - 1); }
    else if (ev.key === 'ArrowRight') { ev.preventDefault(); stop(); set(+slider.value + 1); }
  });
  btn.addEventListener('click', function () {
    if (timer) { stop(); return; }
    startPlay();
  });
  set(D.start);
})();
"""

PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title}</title><style>{css}</style></head><body>
<div class="banner" id="synthetic-banner">{banner}</div>
<header><h1>{h1}</h1><table class="meta">{head}</table></header>
<div class="wrap"><main>{main}</main><aside class="side">{side}</aside></div>
<footer>{foot}</footer>
<script type="application/json" id="dtg-data">{data}</script>
<script>{js}</script>
</body></html>
"""
