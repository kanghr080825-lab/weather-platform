/* 기지예보: 기지 선택 지도(실제 해안선, 기지 이름 누르면 이동)와 날씨 아이콘 삽입. 외부 라이브러리 없음. */
(function () {
  // 날씨 아이콘
  document.querySelectorAll(".wx[data-sky]").forEach(function (e) {
    e.innerHTML = window.WxIcon(e.dataset.sky, e.dataset.night === "1");
  });

  var BM = window.BASEMAP, svg = document.getElementById("bfMap");
  if (!BM || !svg) return;
  var stations = JSON.parse(document.getElementById("bfStations").textContent);
  var selected = new URLSearchParams(location.search).get("station") || (document.getElementById("bfStation") || {}).value;
  var NS = "http://www.w3.org/2000/svg";
  var W = 124.5, E = 129.9, S = 33.0, N = 38.7, K = Math.cos(36 * Math.PI / 180) * 100;
  var px = function (lon) { return (lon - W) * K; }, py = function (lat) { return (N - lat) * 100; };
  var VW = px(E), VH = py(S);
  svg.setAttribute("viewBox", "0 0 " + VW + " " + VH);
  svg.setAttribute("preserveAspectRatio", "xMidYMid meet");
  if (window.MapZoom) window.MapZoom.attach(svg, {width: VW, height: VH, max: 5});  // 확대·축소·이동

  function el(name, attrs, parent) {
    var e = document.createElementNS(NS, name);
    for (var k in attrs) e.setAttribute(k, attrs[k]);
    (parent || svg).appendChild(e);
    return e;
  }
  function path(rings) {
    return rings.map(function (a) {
      var d = "";
      for (var i = 0; i < a.length; i += 2) d += (i ? "L" : "M") + px(a[i]).toFixed(1) + " " + py(a[i + 1]).toFixed(1);
      return d + "Z";
    }).join("");
  }
  var kr = BM.korea.concat(BM.islands.filter(function (i) { return i.kr; }).map(function (i) { return i.ring; }));
  el("rect", {x: -50, y: -50, width: VW + 100, height: VH + 100, fill: "#cfe4f3"});
  BM.neighbors.forEach(function (n) { el("path", {d: path(n.rings), fill: "#e4e1d8", stroke: "#b3ad9f", "stroke-width": .8, "fill-rule": "evenodd"}); });
  el("path", {d: path(kr), fill: "#f3efdf", stroke: "#5f7f9c", "stroke-width": 1, "fill-rule": "evenodd"});
  BM.provinces.forEach(function (p) { el("path", {d: path(p.rings), fill: "none", stroke: "#b9b19b", "stroke-width": .6, "stroke-dasharray": "4 2"}); });

  // 기지 이름표: 겹치면 서로 밀어내고 지시선으로 연결
  var items = stations.map(function (s) {
    return {s: s, ax: px(s.lon), ay: py(s.lat), w: s.name.length * 15 + 12, h: 22, x: px(s.lon), y: py(s.lat) - 16};
  });
  for (var it = 0; it < 200; it++) {
    for (var i = 0; i < items.length; i++) for (var j = i + 1; j < items.length; j++) {
      var a = items[i], b = items[j];
      var ox = (a.w + b.w) / 2 + 2 - Math.abs(a.x - b.x), oy = (a.h + b.h) / 2 + 2 - Math.abs(a.y - b.y);
      if (ox > 0 && oy > 0) {
        if (ox < oy) { var d = (a.x < b.x ? -1 : 1) * ox / 2; a.x += d; b.x -= d; }
        else { var e2 = (a.y < b.y ? -1 : 1) * oy / 2; a.y += e2; b.y -= e2; }
      }
    }
    items.forEach(function (a) {
      a.x += (a.ax - a.x) * .03; a.y += (a.ay - 16 - a.y) * .03;
      a.x = Math.min(VW - a.w / 2 - 2, Math.max(a.w / 2 + 2, a.x));
      a.y = Math.min(VH - a.h / 2 - 2, Math.max(a.h / 2 + 2, a.y));
    });
  }
  items.sort(function (p, q) { return (p.s.code === selected) - (q.s.code === selected); });
  items.forEach(function (i) {
    if (Math.hypot(i.x - i.ax, i.y + i.h / 2 - i.ay) > 8) el("line", {x1: i.ax, y1: i.ay, x2: i.x, y2: i.y + i.h / 2, stroke: "#6b7783", "stroke-width": .8});
  });
  items.forEach(function (i) {
    var on = i.s.code === selected;
    var a = el("a", {href: "?station=" + encodeURIComponent(i.s.code), "aria-label": i.s.name + " 기지 예보 보기",
      "aria-current": on ? "true" : "false", class: "bf-st" + (on ? " on" : "")});
    el("circle", {cx: i.ax, cy: i.ay, r: on ? 5 : 3.5, class: "dot"}, a);
    el("rect", {x: i.x - i.w / 2, y: i.y - i.h / 2, width: i.w, height: i.h, rx: 5, class: "tag"}, a);
    el("text", {x: i.x, y: i.y + 5.5, "text-anchor": "middle", class: "nm"}, a).textContent = i.s.name;
  });
})();
