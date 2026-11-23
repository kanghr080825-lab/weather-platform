/* 홈: 현재날씨·작전영향 지도 + 지점 상세(현재/일별/시간별) — 외부 라이브러리 없이 SVG (폐쇄망).
 * 운영 단계에서는 내부 타일 서버 + OpenLayers/CesiumJS 로 교체 (MAP_TILE_URL).
 * 기능: 날씨/작전영향 보기 전환, 시간 슬라이더, 레이더·위성 오버레이, 지점 검색·클릭,
 *       영역 드래그(AOI) 요약, 대화(AI 기상비서) 연동.
 */
(function () {
  const [W, S, E, N] = JSON.parse(document.getElementById("mapBbox").textContent);
  const init = JSON.parse(document.getElementById("mapInit").textContent);
  const overlays = JSON.parse(document.getElementById("overlays").textContent);
  const K = Math.cos((S + N) / 2 * Math.PI / 180) * 100;
  const px = (lon) => (lon - W) * K;
  const py = (lat) => (N - lat) * 100;
  const unx = (x) => x / K + W;
  const uny = (y) => N - y / 100;
  const VW = px(E), VH = py(S);
  const svg = document.getElementById("map");
  const NS = "http://www.w3.org/2000/svg";
  svg.setAttribute("preserveAspectRatio", "xMidYMid meet");
  const BM = window.BASEMAP;
  // 보이는 영역(카메라): 기본은 남한 중심(위도 32.8~38.9). 확대·축소·이동 가능.
  // view.u = 화면 1px 에 해당하는 지도 단위 → 기호·글자를 화면 기준 일정 크기로 그릴 때 곱한다.
  const HOME = {lon: 127.6, lat: 35.85, span: 6.1};
  const cam = {cx: px(HOME.lon), cy: py(HOME.lat), zoom: 1};
  const view = {x: 0, y: 0, w: VW, h: VH, u: 1};
  const LIM = {x0: px(BM.clip[0]), x1: px(BM.clip[2]), y0: py(BM.clip[3]), y1: py(BM.clip[1])};
  const ZMAX = 8;
  let zmin = 0.6;
  const clamp = (v, lo, hi) => lo > hi ? (lo + hi) / 2 : Math.min(hi, Math.max(lo, v));
  function fitView() {
    const r = svg.getBoundingClientRect();
    const aspect = r.width && r.height ? r.width / r.height : VW / VH;
    let h = HOME.span * 100, w = Math.max(h * aspect, (130.6 - 124.4) * K);
    if (w > h * aspect) h = w / aspect;
    zmin = Math.max(0.6, w / (LIM.x1 - LIM.x0), h / (LIM.y1 - LIM.y0));
    cam.zoom = clamp(cam.zoom, zmin, ZMAX);
    view.w = w / cam.zoom; view.h = h / cam.zoom;
    cam.cx = clamp(cam.cx, LIM.x0 + view.w / 2, LIM.x1 - view.w / 2);
    cam.cy = clamp(cam.cy, LIM.y0 + view.h / 2, LIM.y1 - view.h / 2);
    view.x = cam.cx - view.w / 2; view.y = cam.cy - view.h / 2;
    view.u = r.width ? view.w / r.width : 1;
    svg.setAttribute("viewBox", `${view.x} ${view.y} ${view.w} ${view.h}`);
  }
  function refresh() { fitView(); drawLabels(); updateScale(); if (state) draw(); }
  function zoomAt(factor, x, y) {
    const z = clamp(cam.zoom * factor, zmin, ZMAX), k = cam.zoom / z;
    if (x !== undefined) { cam.cx = x + (cam.cx - x) * k; cam.cy = y + (cam.cy - y) * k; }
    cam.zoom = z;
    refresh();
  }
  fitView();
  window.addEventListener("resize", refresh);

  const store = {
    get(k) { try { return localStorage.getItem(k); } catch (e) { return null; } },
    set(k, v) { try { localStorage.setItem(k, v); } catch (e) { /* 저장 불가 환경 */ } },
  };
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
  const num = (v, d = 1) => (v === null || v === undefined) ? null : Number(v.toFixed(d));
  const fmt = (v, u = "", d = 1) => v === null || v === undefined ? "-" : `${num(v, d)}${u}`;

  // ── 날씨 아이콘: wxicons.js (기지예보와 공용) ───────────
  const icon = window.WxIcon;
  const DIRS = ["북", "북북동", "북동", "동북동", "동", "동남동", "남동", "남남동", "남", "남남서", "남서", "서남서", "서", "서북서", "북서", "북북서"];
  const dirName = (d) => d === null || d === undefined ? "-" : DIRS[Math.round(d / 22.5) % 16];
  // 화살표는 바람이 불어가는 방향
  const arrow = (d) => d === null || d === undefined ? "" :
    `<svg class="arrow" viewBox="0 0 14 14" style="transform:rotate(${(d + 180) % 360}deg)"><path d="M7 1l4 9H8v3H6v-3H3z" fill="#3c4652"/></svg>`;
  const tempColor = (t) => t === null || t === undefined ? "#888" : t <= 0 ? "#2a72d6" : t < 25 ? "#222" : "#e2463b";

  // ── 지도 바탕 (basemap.js: Natural Earth 1:10m 에서 추출한 실제 해안선·시도 경계) ──
  function el(name, attrs, parent) {
    const e = document.createElementNS(NS, name);
    for (const k in attrs) e.setAttribute(k, attrs[k]);
    (parent || svg).appendChild(e);
    return e;
  }
  // [lon,lat,lon,lat…] → SVG 경로
  const ringPath = (a, close) => {
    let d = "";
    for (let i = 0; i < a.length; i += 2) d += (i ? "L" : "M") + px(a[i]).toFixed(2) + " " + py(a[i + 1]).toFixed(2);
    return d + (close ? "Z" : "");
  };
  const ringsPath = (rings) => rings.map(r => ringPath(r, true)).join("");

  const defs = el("defs", {});
  defs.innerHTML = `
    <radialGradient id="seaGrad" gradientUnits="userSpaceOnUse" cx="${px(127.6)}" cy="${py(36)}" r="${11 * 100}">
      <stop offset="0" stop-color="#d9ecf8"/><stop offset=".45" stop-color="#cbe3f4"/><stop offset="1" stop-color="#b3d3ec"/>
    </radialGradient>
    <filter id="landShadow" x="-5%" y="-5%" width="110%" height="110%">
      <feDropShadow dx="0" dy="1.2" stdDeviation="1.6" flood-color="#2c5a85" flood-opacity=".38"/>
    </filter>`;
  el("rect", {x: LIM.x0 - 400, y: LIM.y0 - 400, width: LIM.x1 - LIM.x0 + 800, height: LIM.y1 - LIM.y0 + 800, class: "sea"});
  // 경위도선(1°)
  const gridLayer = el("g", {class: "graticule"});
  for (let lon = Math.ceil(BM.clip[0]); lon <= BM.clip[2]; lon++) el("line", {x1: px(lon), y1: LIM.y0, x2: px(lon), y2: LIM.y1, class: lon % 5 ? "" : "major"}, gridLayer);
  for (let lat = Math.ceil(BM.clip[1]); lat <= BM.clip[3]; lat++) el("line", {x1: LIM.x0, y1: py(lat), x2: LIM.x1, y2: py(lat), class: lat % 5 ? "" : "major"}, gridLayer);

  const krIslands = BM.islands.filter(i => i.kr).map(i => i.ring), otherIslands = BM.islands.filter(i => !i.kr).map(i => i.ring);
  const allLand = ringsPath(BM.korea) + BM.neighbors.map(n => ringsPath(n.rings)).join("");
  // 연안 띠(얕은 바다 느낌): 육지 외곽을 굵고 옅은 선으로 먼저 깐다
  el("path", {d: allLand, class: "shore shore-2"});
  el("path", {d: allLand, class: "shore shore-1"});
  // 주변국
  for (const n of BM.neighbors) el("path", {d: ringsPath(n.rings), class: "nb nb-" + n.id, "fill-rule": "evenodd"});
  el("path", {d: ringsPath(otherIslands), class: "nb"});
  el("path", {d: ringsPath(BM.prk_provinces), class: "nb-admin"});
  // 대한민국: 그림자 + 시도별 면
  const krLayer = el("g", {filter: "url(#landShadow)"});
  el("path", {d: ringsPath(BM.korea) + ringsPath(krIslands), class: "kr-land", "fill-rule": "evenodd"}, krLayer);
  for (const p of BM.provinces) el("path", {d: ringsPath(p.rings), class: "prov", "fill-rule": "evenodd", "data-code": p.code});
  for (const r of BM.rivers) el("path", {d: ringPath(r.pts, false), class: "river" + (r.rank <= 7 ? " main" : "")});
  const ovLayer = el("g", {});
  for (const p of BM.provinces) el("path", {d: ringsPath(p.rings), class: "prov-line"});
  el("path", {d: ringsPath(BM.korea) + ringsPath(krIslands), class: "coast"});
  el("path", {d: ringPath(BM.mdl, false), class: "mdl-halo"});
  el("path", {d: ringPath(BM.mdl, false), class: "mdl"});
  const labelLayer = el("g", {class: "labels"});
  const stLayer = el("g", {});
  const selRect = el("rect", {class: "aoi hidden"});

  // ── 지명·경위도 글자 (화면 기준 일정 크기 → 보기 바뀔 때마다 다시 그림) ──
  const SEAS = [["서 해", 124.75, 36.35], ["동 해", 130.75, 38.05], ["남 해", 127.95, 33.72], ["대한해협", 129.55, 34.55, "sm"]];
  const COUNTRIES = [["북 한", 126.75, 39.75], ["중 국", 119.6, 36.4], ["일 본", 131.25, 33.05], ["러시아", 133.6, 44.3]];
  const PLACES = [["울릉도", 130.87, 37.5], ["독도", 131.87, 37.24], ["백령도", 124.7, 37.96], ["흑산도", 125.43, 34.68]];
  const METRO = new Set(["KR-11", "KR-26", "KR-27", "KR-28", "KR-29", "KR-30", "KR-31", "KR-50"]);
  function drawLabels() {
    labelLayer.innerHTML = "";
    const u = view.u;
    const inView = (x, y) => x > view.x && x < view.x + view.w && y > view.y && y < view.y + view.h;
    const text = (t, lon, lat, cls, size, dy = 0) => {
      const x = px(lon), y = py(lat);
      if (!inView(x, y)) return;
      const e = el("text", {x, y: y + dy * u, class: cls, "font-size": size * u, "stroke-width": 3 * u, "text-anchor": "middle"}, labelLayer);
      e.textContent = t;
    };
    for (const [t, lon, lat, sm] of SEAS) text(t, lon, lat, "lb-sea", sm ? 11 : 15);
    for (const [t, lon, lat] of COUNTRIES) text(t, lon, lat, "lb-country", 14);
    for (const p of BM.provinces) {
      if (METRO.has(p.code) && cam.zoom < 1.7) continue;
      text(p.name, p.label[0], p.label[1], "lb-prov" + (METRO.has(p.code) ? " metro" : ""), METRO.has(p.code) ? 10.5 : 12);
    }
    for (const [t, lon, lat] of PLACES) {
      const x = px(lon), y = py(lat);
      if (!inView(x, y)) continue;
      el("circle", {cx: x, cy: y, r: 1.8 * u, class: "lb-dot"}, labelLayer);
      text(t, lon, lat, "lb-place", 10.5, -6);
    }
    if (cam.zoom >= 1.4) for (const r of BM.rivers) {
      if (!r.name || r.pts.length < 40) continue;
      const m = Math.floor(r.pts.length / 4) * 2;
      text(r.name, r.pts[m], r.pts[m + 1], "lb-river", 10, -4);
    }
    // 경위도 눈금 글자: 왼쪽·아래 가장자리
    const step = cam.zoom >= 3 ? 1 : cam.zoom >= 0.9 ? 1 : 2;
    for (let lat = Math.ceil(uny(view.y + view.h) / step) * step; lat < uny(view.y); lat += step) {
      const y = py(lat);
      if (y < view.y + 48 * u || y > view.y + view.h - 40 * u) continue;
      el("text", {x: view.x + 6 * u, y: y - 3 * u, class: "lb-grid", "font-size": 10 * u, "stroke-width": 2.5 * u}, labelLayer).textContent = `${lat}°N`;
    }
    for (let lon = Math.ceil(unx(view.x) / step) * step; lon < unx(view.x + view.w); lon += step) {
      const x = px(lon);
      if (x < view.x + 150 * u || x > view.x + view.w - 150 * u) continue;
      el("text", {x: x + 3 * u, y: view.y + view.h - 6 * u, class: "lb-grid", "font-size": 10 * u, "stroke-width": 2.5 * u}, labelLayer).textContent = `${lon}°E`;
    }
  }

  // ── 축척 막대 ───────────────────────────────────────
  const scaleBar = document.getElementById("scaleBar"), scaleText = document.getElementById("scaleText");
  function updateScale() {
    if (!scaleBar) return;
    const kmPerPx = view.u * 1.1132;  // 지도 단위 100 = 위도 1° ≈ 111.32km
    const nice = [1, 2, 5, 10, 20, 50, 100, 200, 500].filter(k => k / kmPerPx <= 120).pop() || 1;
    scaleBar.style.width = `${nice / kmPerPx}px`;
    scaleText.textContent = `${nice}km`;
  }
  drawLabels();
  updateScale();

  const ovImages = {};
  for (const key of ["satellite", "radar"]) {
    const o = overlays[key];
    if (!o) continue;
    ovImages[key] = el("image", {href: o.url, x: px(o.bbox[0]), y: py(o.bbox[3]), width: px(o.bbox[2]) - px(o.bbox[0]),
      height: py(o.bbox[1]) - py(o.bbox[3]), preserveAspectRatio: "none", opacity: key === "radar" ? 0.85 : 0.6,
      class: "hidden"}, ovLayer);
  }
  const ovRadar = document.getElementById("ovRadar"), ovSat = document.getElementById("ovSat");
  function syncOverlays() {
    if (ovImages.radar) ovImages.radar.classList.toggle("hidden", !ovRadar.checked);
    if (ovImages.satellite) ovImages.satellite.classList.toggle("hidden", !ovSat.checked);
  }
  ovRadar.onchange = ovSat.onchange = syncOverlays;
  if (init.overlay === "radar") ovRadar.checked = true;
  if (init.overlay === "satellite") ovSat.checked = true;
  syncOverlays();

  // 지점 라벨(기온 말풍선·지점명) 표시 여부 — 끄면 지점은 점으로만 남아 눌러서 선택할 수 있다. 선택은 기억한다.
  const ovLabels = document.getElementById("ovLabels");
  ovLabels.checked = store.get("wx.labels") !== "0";
  ovLabels.onchange = () => { store.set("wx.labels", ovLabels.checked ? "1" : "0"); if (state) draw(); };

  // ── 상태 ────────────────────────────────────────────
  const missionSel = document.getElementById("mission");
  const hour = document.getElementById("hour");
  const hourLabel = document.getElementById("hourLabel");
  if (init.mission) missionSel.value = init.mission;
  else {
    const def = [...missionSel.options].find(o => o.textContent === "훈련비행");
    if (def) missionSel.value = def.value;
  }
  if (init.hour) hour.value = init.hour;
  let state = null, detail = null, step = 3;
  let mode = init.mode === "impact" ? "impact" : "weather";
  let selected = init.station || store.get("wx.station") || "K-59";

  async function load() {
    const r = await fetch(`${URLS.map}?hour=${hour.value}&mission=${missionSel.value}`);
    state = await r.json();
    hourLabel.textContent = hour.value === "0" ? `현재 (${state.time})` : `+${hour.value}시간 (${state.time})`;
    if (!state.stations.some(s => s.code === selected) && state.stations.length) selected = state.stations[0].code;
    draw();
  }

  // ── 지도 그리기 ────────────────────────────────────
  function legend() {
    document.getElementById("legend").innerHTML = mode === "weather"
      ? `<span class="dot bubble"></span>기온(℃)·지점 &nbsp;<span style="color:#e46e00">▢</span> 특보 관할`
      : `<span class="dot g-GO"></span>가<span class="dot g-LIMITED"></span>제한<span class="dot g-NOGO"></span>불가` +
        `<span class="dot g-UNKNOWN"></span>판단불가<span class="dot g-OBS"></span>관측소 · ${esc(state ? state.mission : "")}`;
  }

  function onPick(g, s) {
    g.addEventListener("click", (ev) => { ev.stopPropagation(); select(s.code); });
    g.addEventListener("mousedown", (ev) => ev.stopPropagation());
  }

  function draw() {
    stLayer.innerHTML = "";
    legend();
    const warned = new Set(state.warnings.flatMap(w => w.stations));
    if (mode === "impact") return drawImpact(warned);
    if (!ovLabels.checked) return drawDots(warned);
    // 날씨 보기: 지점별 말풍선, 겹치면 밀어내고 지시선으로 연결
    const u = view.u;  // 화면 1px = u 지도단위 → 말풍선은 화면 기준 일정 크기
    const visible = (s) => { const x = px(s.lon), y = py(s.lat); return x >= view.x && x <= view.x + view.w && y >= view.y && y <= view.y + view.h; };
    const items = state.stations.filter(visible).map(s => {
      const name = s.name.replace("(기상청)", "·기");
      const pw = Math.max(44, name.length * 10.5 + 12), ph = 34;
      return {s, name, pw, ph, w: pw * u, h: ph * u, ax: px(s.lon), ay: py(s.lat), x: px(s.lon), y: py(s.lat) - 22 * u};
    });
    for (let it = 0; it < 160; it++) {
      for (let i = 0; i < items.length; i++) for (let j = i + 1; j < items.length; j++) {
        const a = items[i], b = items[j];
        const ox = (a.w + b.w) / 2 + 3 * u - Math.abs(a.x - b.x), oy = (a.h + b.h) / 2 + 3 * u - Math.abs(a.y - b.y);
        if (ox > 0 && oy > 0) {
          if (ox < oy) { const d = (a.x < b.x ? -1 : 1) * ox / 2; a.x += d; b.x -= d; }
          else { const d = (a.y < b.y ? -1 : 1) * oy / 2; a.y += d; b.y -= d; }
        }
      }
      for (const a of items) {
        a.x += (a.ax - a.x) * 0.02; a.y += (a.ay - 22 * u - a.y) * 0.02;
        a.x = Math.min(view.x + view.w - a.w / 2 - 4 * u, Math.max(view.x + a.w / 2 + 4 * u, a.x));
        a.y = Math.min(view.y + view.h - a.h / 2 - 4 * u, Math.max(view.y + a.h / 2 + 40 * u, a.y));
      }
    }
    const lines = el("g", {}, stLayer);
    items.sort((a, b) => (a.s.code === selected) - (b.s.code === selected));
    for (const a of items) {
      const s = a.s, t = s.values ? s.values.temperature_c : null;
      if (Math.hypot(a.x - a.ax, a.y + a.h / 2 - a.ay) > 4 * u) el("line", {x1: a.ax, y1: a.ay, x2: a.x, y2: a.y, class: "leader"}, lines);
      el("circle", {cx: a.ax, cy: a.ay, r: 2.6 * u, class: "anchor"}, lines);
      const g = el("g", {class: "st bub" + (s.code === selected ? " sel" : "") + (warned.has(s.code) ? " warned" : ""),
        transform: `translate(${a.x},${a.y}) scale(${u})`, tabindex: 0, role: "button", "aria-label": `${s.name} ${t === null ? "자료 없음" : t + "도"}`}, stLayer);
      el("rect", {x: -a.pw / 2, y: -a.ph / 2, width: a.pw, height: a.ph, rx: 9}, g);
      el("text", {x: 0, y: -4, "text-anchor": "middle", class: "nm"}, g).textContent = a.name;
      const tt = el("text", {x: 0, y: 11, "text-anchor": "middle", class: "tp", fill: tempColor(t)}, g);
      tt.textContent = t === null || t === undefined ? "-" : `${num(t)}°`;
      onPick(g, s);
      g.addEventListener("keydown", (ev) => { if (ev.key === "Enter") select(s.code); });
    }
  }

  // 라벨을 끈 날씨 보기: 지점마다 점 하나(이름·기온은 마우스를 올리면 말풍선으로)
  function drawDots(warned) {
    for (const s of state.stations) {
      const x = px(s.lon), y = py(s.lat);
      if (x < view.x || x > view.x + view.w || y < view.y || y > view.y + view.h) continue;
      const t = s.values ? s.values.temperature_c : null;
      const g = el("g", {class: "st" + (s.code === selected ? " sel" : ""), transform: `translate(${x},${y}) scale(${view.u})`,
        tabindex: 0, role: "button", "aria-label": `${s.name} ${t === null || t === undefined ? "자료 없음" : t + "도"}`}, stLayer);
      if (warned.has(s.code)) el("circle", {r: 12, class: "warn-ring"}, g);
      el("circle", {r: 12, fill: "transparent"}, g);  // 눌러야 하는 영역을 넉넉하게
      el("circle", {r: s.code === selected ? 7 : 5.5, class: "mark g-OBS"}, g);
      el("title", {}, g).textContent = `${s.name} ${t === null || t === undefined ? "-" : num(t) + "°"}`;
      onPick(g, s);
      g.addEventListener("keydown", (ev) => { if (ev.key === "Enter") select(s.code); });
    }
  }

  function drawImpact(warned) {
    const ordered = [...state.stations].sort((a, b) => (a.airbase === b.airbase ? 0 : a.airbase ? 1 : -1));
    for (const s of ordered) {
      const g = el("g", {class: "st" + (s.code === selected ? " sel" : ""), transform: `translate(${px(s.lon)},${py(s.lat)}) scale(${view.u})`}, stLayer);
      if (warned.has(s.code)) el("circle", {r: 13, class: "warn-ring"}, g);
      el("circle", {r: s.airbase ? 8 : 5, class: "mark " + (s.airbase ? `g-${s.grade}` : "g-OBS")}, g);
      if (ovLabels.checked) el("text", {x: 11, y: 4, class: "st-label"}, g).textContent = s.name;
      onPick(g, s);
    }
  }

  // ── 지점 선택 → 상세 ───────────────────────────────
  // 선택한 지점의 기지예보 패널(서버가 만든 HTML 조각)을 같은 화면에 표출
  let bfSeq = 0;
  async function loadBaseForecast(code) {
    const box = document.getElementById("bfPanel"), my = ++bfSeq;
    if (!box) return;
    try {
      const r = await fetch(URLS.baseFc.replace("CODE", encodeURIComponent(code)));
      if (!r.ok) throw new Error(r.status);
      const html = await r.text();
      if (my !== bfSeq) return;  // 더 최근에 고른 지점이 있으면 버린다
      box.innerHTML = html;
      box.querySelectorAll(".wx[data-sky]").forEach(e => { e.innerHTML = window.WxIcon(e.dataset.sky, e.dataset.night === "1"); });
    } catch (e) {
      if (my === bfSeq) box.innerHTML = `<div class="now-empty">기지예보를 불러오지 못했습니다.</div>`;
    }
  }

  async function select(code) {
    selected = code;
    store.set("wx.station", code);
    // 선택 지점이 화면 밖이면 그 지점으로 지도를 옮긴다
    const st = state && state.stations.find(s => s.code === code);
    if (st) {
      const x = px(st.lon), y = py(st.lat), m = 30 * view.u;
      if (x < view.x + m || x > view.x + view.w - m || y < view.y + m || y > view.y + view.h - m) {
        cam.cx = x; cam.cy = y; fitView(); drawLabels(); updateScale();
      }
    }
    if (state) draw();
    loadBaseForecast(code);
    const r = await fetch(`${URLS.detail.replace("CODE", encodeURIComponent(code))}?mission=${missionSel.value}`);
    if (!r.ok) return;
    detail = await r.json();
    renderNow(); renderImpact(); renderDaily(); renderHourly();
  }

  function renderNow() {
    const d = detail, c = d.current, st = d.station;
    const warn = d.warnings.length
      ? `<div class="warn-box on">⚠ ${d.warnings.map(w => esc(`${w.area} ${w.kind}${w.level}`)).join(", ")} 발효 중</div>`
      : `<div class="warn-box">해당 지점에 발효 중인 특보가 없습니다.</div>`;
    const head = `<div class="now-head">
        <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><path d="M12 2a7 7 0 0 0-7 7c0 5 7 13 7 13s7-8 7-13a7 7 0 0 0-7-7z" fill="#1a73c9"/><circle cx="12" cy="9" r="2.6" fill="#fff"/></svg>
        <span class="loc">${esc(st.name)}<small>${esc(st.icao || st.code)} · ${esc(st.branch)}</small></span>
        <span class="upd">${esc(d.updated)} 현재</span></div>`;
    if (!c) {
      document.getElementById("nowPanel").innerHTML = head + `<div class="now-empty">관측 자료가 없습니다.</div>` + warn;
      return;
    }
    const age = c.age_min > 90 ? ` <span class="stale">· 최신 관측 아님(${c.age_min >= 1440 ? Math.floor(c.age_min / 1440) + "일" : Math.floor(c.age_min / 60) + "시간"} 전)</span>` : "";
    const vis = c.vis === null ? "-" : c.vis >= 10000 ? "10km 이상" : c.vis >= 1000 ? `${num(c.vis / 1000)}km` : `${c.vis}m`;
    document.getElementById("nowPanel").innerHTML = head + `
      <div class="now-main"><span class="ico">${icon(c.sky, c.night)}</span>
        <div><div class="now-temp">${fmt(c.temp)}<sup>℃</sup></div><div class="now-sky">${esc(c.sky_label)}${c.weather ? ` <small class="muted">(${esc(c.weather)})</small>` : ""}</div></div></div>
      <div class="now-src">관측 ${esc(c.time)} · ${esc(c.source)}${age}</div>
      <dl class="metrics">
        <div><dt>습도</dt><dd>${fmt(c.humidity, "%", 0)}</dd></div>
        <div><dt>바람</dt><dd>${dirName(c.wind_dir)} ${fmt(c.wind_kt, "kt", 0)}<small>${fmt(c.wind_ms, "m/s")}${c.gust_kt ? ` · 돌풍 ${c.gust_kt}kt` : ""}</small></dd></div>
        <div><dt>1시간강수량</dt><dd>${c.precip ? fmt(c.precip, "mm") : "-"}</dd></div>
        <div><dt>시정</dt><dd>${vis}</dd></div>
        <div><dt>운고</dt><dd>${fmt(c.cig, "ft", 0)}</dd></div>
        <div><dt>이슬점</dt><dd>${fmt(c.dewpoint, "℃")}</dd></div>
      </dl>
      <div class="sun-row">
        <span>${sunIco(true)}일출 <b>${esc(d.sun.rise)}</b></span><span>${sunIco(false)}일몰 <b>${esc(d.sun.set)}</b></span>
      </div>` + warn;
  }
  const sunIco = (up) => `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 18h18" stroke="#9aa5b1" stroke-width="2"/><path d="M6 18a6 6 0 0 1 12 0" fill="${up ? "#ffc21a" : "#f39c4a"}"/><path d="M12 ${up ? "9V4m-3 3l3-3 3 3" : "4v5m-3-3l3 3 3-3"}" stroke="#6e7781" stroke-width="1.6" fill="none"/></svg>`;

  function renderImpact() {
    const d = detail, st = d.station, box = document.getElementById("impactPanel");
    const hrs = hour.value === "0" ? "지금" : `앞으로 ${hour.value}시간 후`;
    const q = encodeURIComponent(`${hrs} ${st.name} ${d.mission} 가능한가?`);
    const links = `<div class="btns"><a class="btn" href="${URLS.station.replace("CODE", encodeURIComponent(st.code))}">관측 시계열</a>
      <a class="btn primary" href="${URLS.chat}?q=${q}">AI 기상비서에게 묻기</a></div>`;
    box.classList.remove("hidden");
    if (!st.airbase || !d.grade) {
      box.innerHTML = `<h3>작전영향</h3><p class="muted small">${st.airbase ? "판정할 관측 자료가 없습니다." : "관측소(비행장 아님) — 작전영향 판정 대상이 아닙니다."}</p>${links}`;
      return;
    }
    box.innerHTML = `<h3>작전영향 · ${esc(d.mission)}</h3>
      <div class="row"><span class="big-grade g-${d.grade.grade}">${esc(d.grade.label)}</span>
      <span class="muted small">최신 관측 기준 · 임계값 규칙 판정</span></div>
      ${d.grade.reasons.length ? `<ul class="reasons">${d.grade.reasons.map(r => `<li>${esc(r)}</li>`).join("")}</ul>` : ""}${links}`;
  }

  function renderDaily() {
    const d = detail;
    document.getElementById("dailyWho").textContent = d.station.name;
    document.getElementById("daily").innerHTML = d.daily.length ? d.daily.map(x => `
      <div class="day"><div><span class="d">${esc(x.label)}</span>${x.rel ? `<span class="rel">${x.rel}</span>` : ""}</div>
        <div class="halves"><span>오전${icon(x.am, false)}</span><span>오후${icon(x.pm, false)}</span></div>
        <div class="t"><span class="lo">${fmt(x.min, "°")}</span> / <span class="hi">${fmt(x.max, "°")}</span></div>
        <div class="pop">강수확률 ${x.pop}%</div>
        ${x.grade ? `<span class="pill g-${x.grade}" title="${esc(d.mission)} 최악 판정">${esc(d.mission)} ${esc(x.grade_label)}</span>` : ""}
      </div>`).join("") : `<div class="day muted">예보 자료가 없습니다.</div>`;
  }

  function renderHourly() {
    const d = detail, tbl = document.getElementById("hourly");
    document.getElementById("hourlyWho").textContent = d.station.name;
    const cols = d.hourly.filter(h => parseInt(h.hour, 10) % step === 0);
    if (!cols.length) { tbl.innerHTML = `<tr><td class="muted" style="width:auto;padding:16px">예보 자료가 없습니다.</td></tr>`; return; }
    const CW = 62, n = cols.length;
    let prev = null;
    const dateRow = cols.map(h => { const nd = h.date !== prev; prev = h.date; return `<td class="${nd ? "newday" : ""}">${nd ? `<span class="date-tag">${esc(h.date)}</span>` : ""}</td>`; }).join("");
    prev = null;
    const cls = cols.map(h => { const nd = h.date !== prev; prev = h.date; return nd ? ' class="newday"' : ""; });
    const row = (label, f, extra = "") => `<tr${extra}><th>${label}</th>${cols.map((h, i) => `<td${cls[i]}>${f(h)}</td>`).join("")}</tr>`;
    // 기온 꺾은선
    const temps = cols.map(h => h.temp);
    const valid = temps.filter(t => t !== null);
    const lo = Math.min(...valid), hi = Math.max(...valid), H = 70;
    const ty = (t) => hi === lo ? H / 2 : 18 + (hi - t) / (hi - lo) * (H - 30);
    const pts = cols.map((h, i) => h.temp === null ? null : [i * CW + CW / 2, ty(h.temp)]);
    const path = pts.filter(Boolean).map((p, i) => `${i ? "L" : "M"}${p[0]},${p[1]}`).join("");
    const tsvg = `<svg width="${n * CW}" height="${H}" aria-label="기온 변화">${path ? `<path class="tl" d="${path}"/>` : ""}` +
      pts.map((p, i) => p ? `<circle class="tp" cx="${p[0]}" cy="${p[1]}" r="3.5"/><text x="${p[0]}" y="${p[1] - 8}" fill="${tempColor(cols[i].temp)}">${num(cols[i].temp)}°</text>` : "").join("") + `</svg>`;
    const vis = (v) => v === null ? "-" : v >= 10000 ? "10+" : num(v / 1000);
    tbl.innerHTML = `<tr class="date-row"><th></th>${dateRow}</tr>` +
      row("시각", h => h.hour) +
      row("날씨", h => `<span title="${esc(h.sky_label)}">${icon(h.sky, h.night)}</span>`, ' class="ico-row"') +
      `<tr><th>기온(℃)</th><td class="temp-cell" colspan="${n}">${tsvg}</td></tr>` +
      row("강수확률", h => h.pop === null ? "-" : `${h.pop}%`) +
      row("강수량", h => h.precip ? `${num(h.precip)}mm` : "-") +
      row("바람", h => `${arrow(h.wind_dir)}<br>${fmt(h.wind_kt, "", 0)}<small class="muted">(${fmt(h.wind_ms)})</small>`) +
      row("시정(km)", h => vis(h.vis)) +
      row("운고(ft)", h => h.cig === null ? "-" : h.cig >= 20000 ? "-" : h.cig) +
      (d.station.airbase ? row(`작전영향`, h => h.grade ? `<span class="pill g-${h.grade}">${esc(h.grade_label)}</span>` : "-") : "");
  }

  document.querySelectorAll(".seg button").forEach(b => b.onclick = () => {
    step = Number(b.dataset.step);
    document.querySelectorAll(".seg button").forEach(x => x.classList.toggle("active", x === b));
    if (detail) renderHourly();
  });

  // ── 보기 전환·검색 ─────────────────────────────────
  document.querySelectorAll(".htab").forEach(b => b.onclick = () => {
    mode = b.dataset.mode;
    document.querySelectorAll(".htab").forEach(x => { x.classList.toggle("active", x === b); x.setAttribute("aria-selected", x === b); });
    if (state) draw();
  });
  // 운용 상태 전환: 전시는 작전영향 보기, 평시는 날씨 보기로 맞춘다
  window.addEventListener("opsmodechange", (e) => {
    const tab = document.querySelector(`.htab[data-mode="${e.detail === "war" ? "impact" : "weather"}"]`);
    if (tab && !tab.classList.contains("active")) tab.click();
  });
  const locInput = document.getElementById("locInput");
  function findStation(q) {
    q = q.trim().toLowerCase();
    if (!q || !state) return null;
    const list = state.stations;
    return list.find(s => s.name.toLowerCase() === q) || list.find(s => (s.icao || "").toLowerCase() === q) ||
      list.find(s => s.code.toLowerCase() === q) || list.find(s => s.name.toLowerCase().startsWith(q)) ||
      list.find(s => s.name.toLowerCase().includes(q));
  }
  document.getElementById("locForm").addEventListener("submit", (ev) => {
    ev.preventDefault();
    const s = findStation(locInput.value);
    if (s) { select(s.code); locInput.value = ""; locInput.placeholder = `${s.name} 선택됨 — 다른 지점 검색`; }
    else locInput.setCustomValidity("일치하는 지점이 없습니다."), locInput.reportValidity();
  });
  locInput.addEventListener("input", () => {
    locInput.setCustomValidity("");
    const opt = [...document.getElementById("stationList").options].find(o => o.value === locInput.value);
    if (opt) { select(opt.dataset.code); }
  });

  // ── 영역 드래그 → AOI 요약 ─────────────────────────
  let drag = null;
  function svgPoint(ev) {
    const pt = svg.createSVGPoint();
    pt.x = ev.clientX; pt.y = ev.clientY;
    return pt.matrixTransform(svg.getScreenCTM().inverse());
  }
  // 지도 이동: Shift+드래그 또는 가운데 버튼 드래그 / 확대: 버튼, 더블클릭, Ctrl+휠
  let pan = null;
  svg.addEventListener("mousedown", (ev) => {
    if (ev.shiftKey || ev.button === 1) {
      ev.preventDefault();
      pan = {x: ev.clientX, y: ev.clientY, cx: cam.cx, cy: cam.cy};
      svg.classList.add("panning");
      return;
    }
    if (ev.button !== 0) return;
    drag = svgPoint(ev); selRect.classList.remove("hidden"); updateRect(drag);
  });
  svg.addEventListener("mousemove", (ev) => {
    if (pan) {
      cam.cx = pan.cx - (ev.clientX - pan.x) * view.u; cam.cy = pan.cy - (ev.clientY - pan.y) * view.u;
      fitView(); drawLabels();
      return;
    }
    if (drag) updateRect(svgPoint(ev));
  });
  svg.addEventListener("wheel", (ev) => {
    if (!ev.ctrlKey) return;  // 페이지 스크롤을 가로채지 않도록 Ctrl 과 함께일 때만
    ev.preventDefault();
    const p = svgPoint(ev);
    zoomAt(ev.deltaY < 0 ? 1.25 : 0.8, p.x, p.y);
  }, {passive: false});
  svg.addEventListener("dblclick", (ev) => { const p = svgPoint(ev); zoomAt(1.6, p.x, p.y); });
  const bind = (id, fn) => { const b = document.getElementById(id); if (b) b.addEventListener("click", fn); };
  bind("zoomIn", () => zoomAt(1.5));
  bind("zoomOut", () => zoomAt(1 / 1.5));
  bind("zoomHome", () => { cam.zoom = 1; cam.cx = px(HOME.lon); cam.cy = py(HOME.lat); refresh(); });
  window.addEventListener("mouseup", async (ev) => {
    if (pan) { pan = null; svg.classList.remove("panning"); refresh(); return; }
    if (!drag) return;
    const p = svgPoint(ev), a = drag;
    drag = null;
    if (Math.abs(p.x - a.x) < 8 || Math.abs(p.y - a.y) < 8) { selRect.classList.add("hidden"); return; }
    const bbox = [unx(Math.min(a.x, p.x)), uny(Math.max(a.y, p.y)), unx(Math.max(a.x, p.x)), uny(Math.min(a.y, p.y))];
    const r = await fetch(`${URLS.aoi}?bbox=${bbox.map(x => x.toFixed(3)).join(",")}&mission=${missionSel.value}`);
    const data = await r.json();
    const panel = document.getElementById("aoiPanel");
    panel.classList.remove("hidden");
    const names = data.stations.map(s => s.name).join(", ");
    panel.innerHTML = `<h3>관심지역 요약 <small class="muted">${data.stations.length}개 지점 · ${esc(data.mission)} 향후 6시간</small></h3>` +
      (data.stations.length ? `<div class="table-scroll"><table class="grid-table small"><tr><th>지점</th><th>바람</th><th>시정</th><th>운고</th><th>6h 판정</th></tr>` +
        data.stations.map(s => `<tr><td>${esc(s.name)}</td><td>${esc(s.wind)}</td><td>${fmt(s.vis, "", 0)}</td><td>${fmt(s.cig, "", 0)}</td>
        <td><span class="pill g-${s.grade}">${esc(s.impact6h)}</span></td></tr>`).join("") + "</table></div>" +
        `<a class="btn primary" href="${URLS.chat}?q=${encodeURIComponent(names + " 향후 6시간 " + data.mission + " 가능한가?")}">이 지역 AI 분석</a>`
        : `<p class="muted">선택 영역에 지점이 없습니다.</p>`);
  });
  function updateRect(p) {
    const a = drag || p;
    selRect.setAttribute("x", Math.min(a.x, p.x)); selRect.setAttribute("y", Math.min(a.y, p.y));
    selRect.setAttribute("width", Math.abs(p.x - a.x)); selRect.setAttribute("height", Math.abs(p.y - a.y));
  }

  // ── 시간 슬라이더 재생 ─────────────────────────────
  let timer = null;
  const playBtn = document.getElementById("play");
  const PLAY = '<svg viewBox="0 0 24 24" width="14" height="14"><path d="M7 4l13 8-13 8z" fill="currentColor"/></svg>';
  const STOP = '<svg viewBox="0 0 24 24" width="14" height="14"><rect x="6" y="5" width="4" height="14" fill="currentColor"/><rect x="14" y="5" width="4" height="14" fill="currentColor"/></svg>';
  playBtn.onclick = () => {
    if (timer) { clearInterval(timer); timer = null; playBtn.innerHTML = PLAY; playBtn.setAttribute("aria-label", "재생"); return; }
    playBtn.innerHTML = STOP; playBtn.setAttribute("aria-label", "정지");
    timer = setInterval(() => { hour.value = (Number(hour.value) + 1) % 49; load(); }, 900);
  };
  hour.oninput = load;
  missionSel.onchange = () => { load(); select(selected); };

  load().then(() => select(selected));
})();
