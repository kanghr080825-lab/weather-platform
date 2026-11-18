/* 예보 › 지도기반예보: 지점 표시를 바탕으로 위성·레이더 영상을 겹쳐 보는 전체화면 지도.
 * 처음 화면은 레이더 자료가 나오는 범위(extent) 전체에 맞춘다. 외부 라이브러리 없음(폐쇄망).
 * 바탕지도는 basemap.js (Natural Earth), 확대·이동은 mapzoom.js.
 */
(function () {
  "use strict";
  var BM = window.BASEMAP, svg = document.getElementById("mfMap"), stage = document.getElementById("mfStage");
  if (!BM || !svg) return;
  var cfg = JSON.parse(document.getElementById("mfCfg").textContent);
  var NS = "http://www.w3.org/2000/svg";
  var $ = function (id) { return document.getElementById(id); };
  var esc = function (s) { return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) { return {"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]; }); };

  // ── 좌표: 레이더 자료 범위 [서, 남, 동, 북] 을 화면 전체에 맞춘다 ──
  var ex = cfg.extent, W = ex[0], S = ex[1], E = ex[2], N = ex[3];
  var K = Math.cos(((S + N) / 2) * Math.PI / 180) * 100;
  var px = function (lon) { return (lon - W) * K; }, py = function (lat) { return (N - lat) * 100; };
  var VW = px(E), VH = py(S);
  svg.setAttribute("viewBox", "0 0 " + VW + " " + VH);
  svg.setAttribute("preserveAspectRatio", "xMidYMid meet");

  function el(name, attrs, parent) {
    var e = document.createElementNS(NS, name);
    for (var k in attrs) e.setAttribute(k, attrs[k]);
    (parent || svg).appendChild(e);
    return e;
  }
  function ringsPath(rings) {
    return rings.map(function (a) {
      var d = "";
      for (var i = 0; i < a.length; i += 2) d += (i ? "L" : "M") + px(a[i]).toFixed(1) + " " + py(a[i + 1]).toFixed(1);
      return d + "Z";
    }).join("");
  }

  // ── 바탕지도 (바다·육지·행정구역) ──
  var kr = BM.korea.concat(BM.islands.filter(function (i) { return i.kr; }).map(function (i) { return i.ring; }));
  var other = BM.islands.filter(function (i) { return !i.kr; }).map(function (i) { return i.ring; });
  // 위성 사진처럼 보이도록 바다 색, 얕은 바다띠, 지형 음영, 강, 격자를 그린다. 전부 오프라인 생성(외부 타일 없음).
  var defs = el("defs", {});
  function lg(id, stops) {
    var g = el("linearGradient", {id: id, x1: 0, y1: 0, x2: 0, y2: 1}, defs);
    stops.forEach(function (s) { el("stop", {offset: s[0], "stop-color": s[1]}, g); });
  }
  lg("mfSea", [[0, "#0b2f4b"], [.5, "#11496a"], [1, "#0c3852"]]);
  lg("mfLand", [[0, "#8e9568"], [.5, "#748f58"], [1, "#82935f"]]);
  lg("mfLandN", [[0, "#7c7f5c"], [1, "#68724f"]]);
  var fTerrain = el("filter", {id: "mfTerrain", "color-interpolation-filters": "sRGB"}, defs);
  el("feTurbulence", {type: "fractalNoise", baseFrequency: .05, numOctaves: 4, seed: 3, result: "n"}, fTerrain);
  el("feDiffuseLighting", {in: "n", surfaceScale: 2.6, diffuseConstant: 1.3, "lighting-color": "#ffffff", result: "lit"}, fTerrain);
  el("feDistantLight", {azimuth: 235, elevation: 48}, fTerrain.lastChild);
  el("feBlend", {in: "SourceGraphic", in2: "lit", mode: "multiply", result: "sh"}, fTerrain);
  el("feComposite", {in: "sh", in2: "SourceAlpha", operator: "in"}, fTerrain);
  var fShelf = el("filter", {id: "mfShelf", x: "-10%", y: "-10%", width: "120%", height: "120%"}, defs);
  el("feGaussianBlur", {stdDeviation: 3}, fShelf);
  var fWave = el("filter", {id: "mfWave", "color-interpolation-filters": "sRGB"}, defs);
  el("feTurbulence", {type: "fractalNoise", baseFrequency: .07, numOctaves: 3, seed: 9}, fWave);
  el("feColorMatrix", {type: "matrix", values: "0 0 0 0 .8  0 0 0 0 .92  0 0 0 0 1  0 0 0 .4 -.18"}, fWave);

  el("rect", {x: 0, y: 0, width: VW, height: VH, fill: "url(#mfSea)"});
  el("rect", {x: 0, y: 0, width: VW, height: VH, fill: "#fff", filter: "url(#mfWave)"});
  var shelf = el("g", {fill: "none", stroke: "#58b8cc", "stroke-width": 10, "stroke-opacity": .55, "stroke-linejoin": "round", filter: "url(#mfShelf)", "pointer-events": "none"});
  BM.neighbors.forEach(function (n) { el("path", {d: ringsPath(n.rings), "fill-rule": "evenodd"}, shelf); });
  el("path", {d: ringsPath(other), "fill-rule": "evenodd"}, shelf);
  el("path", {d: ringsPath(kr), "fill-rule": "evenodd"}, shelf);
  var land = el("g", {filter: "url(#mfTerrain)"});
  BM.neighbors.forEach(function (n) { el("path", {d: ringsPath(n.rings), fill: "url(#mfLandN)", "fill-rule": "evenodd"}, land); });
  el("path", {d: ringsPath(other), fill: "url(#mfLand)"}, land);
  el("path", {d: ringsPath(kr), fill: "url(#mfLand)", "fill-rule": "evenodd"}, land);
  var rivers = el("g", {fill: "none", stroke: "#8fd0e6", "stroke-width": .9, "stroke-opacity": .7, "stroke-linecap": "round", "pointer-events": "none"});
  BM.rivers.forEach(function (r) {
    var d = "";
    for (var i = 0; i + 1 < r.pts.length; i += 2) d += (i ? "L" : "M") + px(r.pts[i]).toFixed(1) + " " + py(r.pts[i + 1]).toFixed(1);
    el("path", {d: d}, rivers);
  });
  var grid = el("g", {stroke: "#ffffff", "stroke-opacity": .14, "stroke-width": .6, "pointer-events": "none"});
  for (var la = Math.ceil(S); la <= Math.floor(N); la++) el("line", {x1: 0, x2: VW, y1: py(la), y2: py(la)}, grid);
  for (var lo = Math.ceil(W); lo <= Math.floor(E); lo++) el("line", {x1: px(lo), x2: px(lo), y1: 0, y2: VH}, grid);
  var gl = el("g", {class: "mf-grid", "pointer-events": "none"});
  for (var la2 = Math.ceil(S); la2 <= Math.floor(N); la2++) el("text", {x: 4, y: py(la2) - 3, class: "mf-gl"}, gl).textContent = la2 + "°N";
  for (var lo2 = Math.ceil(W); lo2 <= Math.floor(E); lo2++) el("text", {x: px(lo2) + 3, y: VH - 4, class: "mf-gl"}, gl).textContent = lo2 + "°E";

  // 영상 층: 위성 → 레이더 (아래에서 위로)
  var satImg = el("image", {preserveAspectRatio: "none", class: "mf-img hidden"});
  var radImg = el("image", {preserveAspectRatio: "none", class: "mf-img hidden"});

  // 해안선·경계는 영상 위에 다시 그려 지리를 알아볼 수 있게 한다
  var geo = el("g", {fill: "none", "pointer-events": "none"});
  BM.neighbors.forEach(function (n) { el("path", {d: ringsPath(n.rings), stroke: "#d7d1bb", "stroke-width": .6, "stroke-opacity": .6, "fill-rule": "evenodd"}, geo); });
  BM.provinces.forEach(function (p) { el("path", {d: ringsPath(p.rings), stroke: "#f2efe2", "stroke-width": .5, "stroke-opacity": .5, "stroke-dasharray": "3 2", "fill-rule": "evenodd"}, geo); });
  el("path", {d: ringsPath(kr), stroke: "#e9f6fa", "stroke-width": 1.1, "stroke-opacity": .9, "fill-rule": "evenodd"}, geo);
  var pl = el("g", {class: "mf-prov", "pointer-events": "none"});  // 시·도 이름
  BM.provinces.forEach(function (p) { if (p.label) el("text", {x: px(p.label[0]), y: py(p.label[1]), class: "mf-pl"}, pl).textContent = p.name; });

  // 레이더 관측 범위: 바깥은 살짝 어둡게, 경계는 점선
  var extG = el("g", {"pointer-events": "none"});
  el("path", {d: "M-3000 -3000H" + (VW + 3000) + "V" + (VH + 3000) + "H-3000Z M0 0V" + VH + "H" + VW + "V0Z",
    fill: "rgba(35,55,75,.22)", "fill-rule": "evenodd"}, extG);
  el("rect", {x: 0, y: 0, width: VW, height: VH, fill: "none", stroke: "#e2463b", "stroke-width": 1.4, "stroke-dasharray": "7 4"}, extG);
  var extTag = el("text", {x: 0, y: 0, class: "mf-ext-tag"}, extG);
  extTag.textContent = "레이더 관측 범위";

  // ── 지점 ──
  var stG = el("g", {class: "mf-stations"});
  var selected = null, nodes = {};
  cfg.stations.forEach(function (s) {
    if (s.lon < W - 1 || s.lon > E + 1 || s.lat < S - 1 || s.lat > N + 1) return;
    var g = el("g", {class: "mf-st" + (s.airbase ? " af" : ""), tabindex: 0, role: "button", "aria-label": s.name + " 지점 정보"}, stG);
    el("circle", {cx: px(s.lon), cy: py(s.lat), r: 5, fill: "transparent"}, g);  // 누르기 쉽게 넓은 영역
    el("circle", {cx: px(s.lon), cy: py(s.lat), r: s.airbase ? 2.6 : 2, class: "dot"}, g);
    var t = el("text", {x: px(s.lon), y: py(s.lat), class: "nm"}, g);
    t.textContent = s.name;
    g.addEventListener("click", function () { select(s, g); });
    g.addEventListener("keydown", function (ev) { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); select(s, g); } });
    nodes[s.code] = g;
  });

  // ── 영상 시각표 (위성·레이더의 관측시각을 합쳐 하나의 슬라이더로) ──
  var layers = {rad: {data: cfg.radar, img: radImg, on: $("mfRad"), op: $("mfRadOp")},
                sat: {data: cfg.satellite, img: satImg, on: $("mfSat"), op: $("mfSatOp")}};
  var times = [];
  ["rad", "sat"].forEach(function (k) {
    layers[k].data.frames.forEach(function (f) { if (times.indexOf(f.t) < 0) times.push(f.t); });
  });
  times.sort();
  var kstOf = {};
  ["rad", "sat"].forEach(function (k) { layers[k].data.frames.forEach(function (f) { kstOf[f.t] = f.kst; }); });
  // 영상 미리 받아 두기(재생할 때 깜빡임 방지)
  ["rad", "sat"].forEach(function (k) { layers[k].data.frames.forEach(function (f) { var im = new Image(); im.src = f.url; }); });

  function frameAt(k, t) {  // t 이하에서 가장 가까운 영상
    var best = null;
    layers[k].data.frames.forEach(function (f) { if (f.t <= t && (!best || f.t > best.t)) best = f; });
    return best;
  }
  var idx = Math.max(0, times.length - 1);
  var slider = $("mfSlider"), timeLbl = $("mfTime");
  slider.max = Math.max(0, times.length - 1);
  slider.value = idx;
  slider.disabled = times.length < 2;

  function place(k, f) {
    var L = layers[k], b = L.data.bbox;
    if (!f || !b) { L.img.classList.add("hidden"); return; }
    L.img.setAttribute("x", px(b[0])); L.img.setAttribute("y", py(b[3]));
    L.img.setAttribute("width", px(b[2]) - px(b[0])); L.img.setAttribute("height", py(b[1]) - py(b[3]));
    L.img.setAttribute("href", f.url);
    L.img.setAttribute("opacity", L.op.value / 100);
    L.img.classList.toggle("hidden", !L.on.checked);
  }
  function show() {
    var t = times[idx];
    if (t === undefined) { timeLbl.textContent = "영상 없음"; return; }
    place("rad", frameAt("rad", t)); place("sat", frameAt("sat", t));
    timeLbl.textContent = kstOf[t] + " KST";
    slider.value = idx;
  }
  ["rad", "sat"].forEach(function (k) {
    layers[k].on.addEventListener("change", show);
    layers[k].op.addEventListener("input", function () { layers[k].img.setAttribute("opacity", layers[k].op.value / 100); });
  });
  // 처음에는 자료가 있는 영상만 켠다: 레이더를 기본으로, 위성은 사용자가 켠다
  layers.rad.on.checked = !layers.rad.on.disabled;
  show();

  slider.addEventListener("input", function () { idx = +slider.value; show(); });
  var timer = null, playBtn = $("mfPlay");
  var PLAY = playBtn.innerHTML;
  var STOP = '<svg viewBox="0 0 24 24" width="14" height="14"><rect x="6" y="5" width="4" height="14" fill="currentColor"/><rect x="14" y="5" width="4" height="14" fill="currentColor"/></svg>';
  function stop() { if (timer) clearInterval(timer); timer = null; playBtn.innerHTML = PLAY; playBtn.setAttribute("aria-label", "재생"); }
  playBtn.addEventListener("click", function () {
    if (timer) { stop(); return; }
    if (times.length < 2) return;
    if (idx >= times.length - 1) idx = 0;
    playBtn.innerHTML = STOP; playBtn.setAttribute("aria-label", "정지");
    timer = setInterval(function () { idx = (idx + 1) % times.length; show(); if (idx === times.length - 1) stop(); }, 700);
  });

  // ── 레이어 켜고 끄기 ──
  $("mfSt").addEventListener("change", function () { stG.style.display = this.checked ? "" : "none"; });
  $("mfNm").addEventListener("change", function () { stG.classList.toggle("no-names", !this.checked); pl.classList.toggle("no-names", !this.checked); });
  $("mfExt").addEventListener("change", function () { extG.style.display = this.checked ? "" : "none"; });

  // 안내 문구
  var notes = [];
  if (cfg.radar.frames.length) notes.push("레이더: " + esc(cfg.radar.product) + " (" + esc(cfg.radar.source) + ")");
  if (cfg.satellite.frames.length) notes.push("위성: " + esc(cfg.satellite.product) + " (" + esc(cfg.satellite.source) + ")");
  if (!notes.length) notes.push("표출할 위성·레이더 영상이 없어 지점 지도만 보입니다.");
  $("mfNote").innerHTML = notes.join("<br>") +
    '<div class="mf-legend" aria-label="레이더 강도"><i style="background:#a0d2ff"></i>10<i style="background:#3caa5a"></i>20<i style="background:#f0dc3c"></i>30<i style="background:#f08c28"></i>40<i style="background:#dc2828"></i>45dBZ~</div>' +
    '<div class="mf-hint">휠: 확대·축소 · 더블클릭: 확대 · 확대 후 드래그: 이동 · 지점 누르기: 상세</div>';

  // ── 지점 상세 카드 ──
  var card = $("mfStation");
  function fmt(v, u) { return v == null ? "-" : v + (u || ""); }
  function select(s, g) {
    if (selected) selected.classList.remove("on");
    selected = g; g.classList.add("on");
    stG.appendChild(g);  // 겹친 지점 중 선택한 것을 맨 위로
    card.classList.remove("hidden");
    card.innerHTML = '<button class="mf-x" type="button" aria-label="닫기">×</button><b>' + esc(s.name) + '</b> <small>' + esc(s.icao) + " · " + esc(s.branch) + "</small>" +
      '<div class="mf-st-body muted">불러오는 중…</div>';
    card.querySelector(".mf-x").addEventListener("click", function () { card.classList.add("hidden"); g.classList.remove("on"); selected = null; });
    fetch(window.MFURLS.station.replace("CODE", encodeURIComponent(s.code)), {credentials: "same-origin"})
      .then(function (r) { return r.json(); })
      .then(function (d) {
        if (selected !== g) return;
        var c = d.current, body = card.querySelector(".mf-st-body");
        body.classList.remove("muted");
        var links = (s.airbase ? '<a class="btn sm primary" href="' + window.MFURLS.baseFc + "?station=" + encodeURIComponent(s.code) + '">기지예보</a> ' : "") +
          '<a class="btn sm" href="' + window.MFURLS.obs.replace("CODE", encodeURIComponent(s.code)) + '">관측 상세</a>';
        body.innerHTML = (c
          ? '<div class="mf-obs"><span>' + esc(c.time) + " 관측</span>" +
            '<dl><div><dt>기온</dt><dd>' + fmt(c.temp, "℃") + "</dd></div>" +
            "<div><dt>바람</dt><dd>" + fmt(c.wind_dir, "°") + " " + fmt(c.wind_kt, "kt") + "</dd></div>" +
            "<div><dt>시정</dt><dd>" + fmt(c.vis, "m") + "</dd></div>" +
            "<div><dt>운고</dt><dd>" + fmt(c.cig, "ft") + "</dd></div></dl></div>"
          : '<p class="muted">관측 자료가 없습니다.</p>') +
          (d.warnings && d.warnings.length ? '<p class="mf-warn">' + d.warnings.map(function (w) { return esc(w.area + " " + w.kind + w.level); }).join(", ") + "</p>" : "") +
          '<div class="mf-links">' + links + "</div>";
      })
      .catch(function () { var b = card.querySelector(".mf-st-body"); if (b) b.textContent = "정보를 불러오지 못했습니다."; });
  }

  // ── 화면 크기: 머리글 아래 남은 화면 전체 ──
  function fit() {
    var top = stage.getBoundingClientRect().top + window.scrollY;
    stage.style.setProperty("--mf-top", Math.round(top) + "px");
  }
  fit(); window.addEventListener("resize", fit); window.addEventListener("load", fit);

  // 지점 이름·점은 지도를 얼마나 확대했든 화면에서 같은 크기로 읽히게 한다(--k = 지도 단위당 화면 픽셀의 역수)
  var zoom = 1;
  function scaleUI() {
    var r = svg.getBoundingClientRect();
    if (!r.width || !r.height) return;
    var perUnit = Math.min(r.width / VW, r.height / VH) * zoom;
    svg.style.setProperty("--k", (1 / perUnit).toFixed(4));
  }
  svg.addEventListener("mapzoom", function (ev) { zoom = ev.detail.zoom; scaleUI(); });
  window.addEventListener("resize", scaleUI); window.addEventListener("load", scaleUI);
  document.addEventListener("fullscreenchange", function () { setTimeout(scaleUI, 50); });
  scaleUI();
  $("mfFull").addEventListener("click", function () {
    if (document.fullscreenElement) document.exitFullscreen();
    else if (stage.requestFullscreen) stage.requestFullscreen();
  });

  if (window.MapZoom) window.MapZoom.attach(svg, {box: stage, width: VW, height: VH, max: 8, wheel: true});
})();
