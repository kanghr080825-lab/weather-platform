/* 관측 상황판 지도 (설계서 7장) — 외부 라이브러리 없이 SVG 로 그린다(폐쇄망).
 * 배경: 통계청(KOSTAT) 2013 시도 행정경계 GeoJSON(static/data, 내장) + 북측 개략 해안선.
 * 레이어: 위성 · 레이더 · 지점(작전영향 색상) · 기온 라벨(가상 데이터) — 체크박스로 중첩.
 * 기능: 시간 슬라이더, 지점 클릭, 영역 드래그(AOI) 질의, 대화 연동.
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
  const svg = document.getElementById("map");
  const NS = "http://www.w3.org/2000/svg";
  svg.setAttribute("viewBox", `0 0 ${px(E)} ${py(S)}`);

  // 북측: 개략 해안선(시연용 근사 — 실제 경계 아님). 남측은 통계청 행정경계로 그린다.
  const NORTH = [[124.4,40.1],[125.2,39.6],[125.4,38.9],[124.8,38.2],[125.3,37.7],[126.1,37.75],
    [126.6,37.75],[127.0,38.0],[127.6,38.3],[128.3,38.6],[128.37,38.62],
    [128.35,38.6],[127.9,39.0],[127.45,39.2],[127.6,39.8],[128.5,40.1],[129.0,40.5],[129.7,40.9],[129.8,41.5],
    [130.7,42.3],[130.0,42.9],[129.0,42.4],[128.0,42.0],[126.9,41.8],[126.0,41.0]];
  const DMZ = [[126.6,37.75],[127.0,38.0],[127.6,38.3],[128.3,38.6],[128.37,38.62]];
  const SHORT = {"서울특별시": "서울", "부산광역시": "부산", "대구광역시": "대구", "인천광역시": "인천", "광주광역시": "광주",
    "대전광역시": "대전", "울산광역시": "울산", "세종특별자치시": "세종", "경기도": "경기", "강원도": "강원",
    "충청북도": "충북", "충청남도": "충남", "전라북도": "전북", "전라남도": "전남", "경상북도": "경북",
    "경상남도": "경남", "제주특별자치도": "제주"};
  const SMALL = new Set(["서울", "부산", "대구", "인천", "광주", "대전", "울산", "세종"]);

  function el(name, attrs, parent) {
    const e = document.createElementNS(NS, name);
    for (const k in attrs) e.setAttribute(k, attrs[k]);
    (parent || svg).appendChild(e);
    return e;
  }
  const ring = (pts) => pts.map(p => `${px(p[0]).toFixed(1)},${py(p[1]).toFixed(1)}`).join(" ");

  el("rect", {x: 0, y: 0, width: px(E), height: py(S), class: "sea"});
  const gridLayer = el("g", {class: "grid-layer"});
  for (let lon = Math.ceil(W); lon <= E; lon++) {
    el("line", {x1: px(lon), y1: 0, x2: px(lon), y2: py(S), class: "grid"}, gridLayer);
    el("text", {x: px(lon) + 3, y: py(S) - 4, class: "grid-label"}, gridLayer).textContent = `${lon}°E`;
  }
  for (let lat = Math.ceil(S); lat <= N; lat++) {
    el("line", {x1: 0, y1: py(lat), x2: px(E), y2: py(lat), class: "grid"}, gridLayer);
    el("text", {x: 3, y: py(lat) - 3, class: "grid-label"}, gridLayer).textContent = `${lat}°N`;
  }
  el("polygon", {points: ring(NORTH), class: "land-far"});
  const provLayer = el("g", {class: "prov-layer"});
  const provLabels = el("g", {class: "prov-labels"});
  el("polyline", {points: ring(DMZ), class: "dmz"});
  const ovLayer = el("g", {});
  const stLayer = el("g", {});
  const selRect = el("rect", {class: "aoi hidden"});

  // 통계청 시도 경계 (static/data/kostat_provinces_2013.json)
  fetch(URLS.provinces).then(r => r.json()).then(geo => {
    for (const f of geo.features) {
      const polys = f.geometry.type === "Polygon" ? [f.geometry.coordinates] : f.geometry.coordinates;
      const d = polys.map(poly => poly.map(r => "M" + ring(r).replace(/ /g, "L") + "Z").join("")).join("");
      const name = SHORT[f.properties.name] || f.properties.name;
      el("path", {d, class: "prov"}, provLayer).appendChild(document.createElementNS(NS, "title")).textContent = f.properties.name;
      // 라벨 위치: 가장 큰 외곽 링의 꼭짓점 평균
      const outer = polys.map(p => p[0]).sort((a, b) => b.length - a.length)[0];
      const cx = outer.reduce((s, p) => s + p[0], 0) / outer.length;
      const cy = outer.reduce((s, p) => s + p[1], 0) / outer.length;
      const nudge = {"경기": [0, -0.25], "충남": [-0.05, 0.1], "경남": [0, 0.08], "전남": [0.1, 0.15], "인천": [-0.2, 0]}[name] || [0, 0];
      el("text", {x: px(cx + nudge[0]), y: py(cy + nudge[1]), class: "prov-label" + (SMALL.has(name) ? " sm" : ""),
        "text-anchor": "middle"}, provLabels).textContent = name;
    }
  }).catch(() => {});

  const ovImages = {};
  for (const key of ["satellite", "radar"]) {
    const o = overlays[key];
    if (!o) continue;
    ovImages[key] = el("image", {href: o.url, x: px(o.bbox[0]), y: py(o.bbox[3]), width: px(o.bbox[2]) - px(o.bbox[0]),
      height: py(o.bbox[1]) - py(o.bbox[3]), preserveAspectRatio: "none", opacity: key === "radar" ? 0.8 : 0.55,
      class: "hidden"}, ovLayer);
  }
  const $ = (id) => document.getElementById(id);
  const ovRadar = $("ovRadar"), ovSat = $("ovSat"), ovSt = $("ovStations"), ovTemp = $("ovTemp");
  function syncLayers() {
    if (ovImages.radar) ovImages.radar.classList.toggle("hidden", !ovRadar.checked);
    if (ovImages.satellite) ovImages.satellite.classList.toggle("hidden", !ovSat.checked);
    if (ovSt) stLayer.classList.toggle("hidden", !ovSt.checked);
    if (ovTemp) svg.classList.toggle("no-temp", !ovTemp.checked);
    document.querySelectorAll(".map-layers label").forEach(l => l.classList.toggle("on", !!l.querySelector("input:checked")));
  }
  [ovRadar, ovSat, ovSt, ovTemp].forEach(c => c && (c.onchange = syncLayers));
  if (init.overlay === "radar") ovRadar.checked = true;
  if (init.overlay === "satellite") ovSat.checked = true;
  syncLayers();

  const missionSel = $("mission");
  const hour = $("hour");
  const hourLabel = $("hourLabel");
  if (init.mission) missionSel.value = init.mission;
  else {
    const def = [...missionSel.options].find(o => o.textContent === "훈련비행");
    if (def) missionSel.value = def.value;
  }
  if (init.hour) hour.value = init.hour;
  let state = null, selected = init.station || null;

  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
  const fmt = (v, u) => v === null || v === undefined ? "결측" : `${v}${u || ""}`;
  // 기온 색상: 0℃ 이하 파랑 → 10℃ 초록 → 20℃ 이상 빨강
  function tempColor(t) {
    const stops = [[-5, [59, 111, 216]], [5, [47, 182, 163]], [12, [94, 176, 64]], [18, [240, 169, 46]], [25, [226, 87, 76]]];
    if (t <= stops[0][0]) return `rgb(${stops[0][1]})`;
    for (let i = 1; i < stops.length; i++) {
      if (t <= stops[i][0]) {
        const [t0, c0] = stops[i - 1], [t1, c1] = stops[i], k = (t - t0) / (t1 - t0);
        return `rgb(${c0.map((c, j) => Math.round(c + (c1[j] - c) * k))})`;
      }
    }
    return `rgb(${stops[stops.length - 1][1]})`;
  }

  async function load() {
    const r = await fetch(`${URLS.map}?hour=${hour.value}&mission=${missionSel.value}`);
    state = await r.json();
    hourLabel.textContent = hour.value === "0" ? `현재 (${state.time})` : `+${hour.value}h (${state.time})`;
    draw();
  }

  function draw() {
    stLayer.innerHTML = "";
    const warned = new Set(state.warnings.flatMap(w => w.stations));
    // 관측소를 먼저, 비행장(판정 색상)을 위에 그린다
    const ordered = [...state.stations].sort((a, b) => (a.airbase === b.airbase ? 0 : a.airbase ? 1 : -1));
    for (const s of ordered) {
      const g = el("g", {class: "st" + (s.code === selected ? " sel" : ""), transform: `translate(${px(s.lon)},${py(s.lat)})`}, stLayer);
      if (warned.has(s.code)) el("circle", {r: 12, class: "warn-ring"}, g);
      el("circle", {r: s.airbase ? 7 : 4.5, class: s.airbase ? `g-${s.grade}` : "g-OBS"}, g);
      const name = s.name.replace("(기상청)", "");
      el("text", {x: 10, y: -2, class: "st-label"}, g).textContent = name;
      if (s.vtemp !== null && s.vtemp !== undefined) {
        const t = `${s.vtemp.toFixed(1)}°`;
        const tg = el("g", {class: "temp-tag", transform: "translate(10,3)"}, g);
        el("rect", {x: 0, y: 0, width: t.length * 6.4 + 6, height: 13, rx: 3, fill: tempColor(s.vtemp)}, tg);
        el("text", {x: 3.5, y: 10, class: "temp-text"}, tg).textContent = t;
      }
      g.addEventListener("click", (ev) => { ev.stopPropagation(); selected = s.code; draw(); showStation(s); });
      g.addEventListener("mousedown", (ev) => ev.stopPropagation());
    }
    const sel = state.stations.find(s => s.code === selected);
    if (sel) showStation(sel);
    else showSummary();
  }

  // 선택한 지점이 없을 때: 비행장 판정 요약 (지도 아래 남는 공간을 채운다). 행을 누르면 그 지점 상세.
  const SUM_ORDER = {NOGO: 0, LIMITED: 1, UNKNOWN: 2, GO: 3};
  function showSummary() {
    const bases = state.stations.filter(s => s.airbase)
      .sort((a, b) => (SUM_ORDER[a.grade] - SUM_ORDER[b.grade]) || a.name.localeCompare(b.name, "ko"));
    const count = {GO: 0, LIMITED: 0, NOGO: 0, UNKNOWN: 0};
    bases.forEach(s => { if (s.grade in count) count[s.grade] += 1; });
    const names = {GO: "가", LIMITED: "제한", NOGO: "불가", UNKNOWN: "판단불가"};
    const badges = ["NOGO", "LIMITED", "UNKNOWN", "GO"]
      .map(g => `<span class="pill g-${g}">${names[g]} ${count[g]}</span>`).join("");
    const rows = bases.map(s => {
      const v = s.values || {};
      return `<tr class="sum-row" data-code="${esc(s.code)}"><td>${esc(s.name)}</td>
        <td><span class="pill g-${s.grade}">${esc(s.grade_label)}</span></td>
        <td>${fmt(v.visibility_m, "m")}</td><td>${fmt(v.wind_speed_kt, "kt")}</td><td>${fmt(v.ceiling_ft, "ft")}</td></tr>`;
    }).join("");
    $("stationPanel").innerHTML = `
      <h3>기지 판정 요약 <small class="muted">${esc(state.mission)} · ${hour.value === "0" ? "지금" : "+" + hour.value + "시간"}</small></h3>
      <div class="sum-count">${badges}</div>
      <table class="grid-table small sum-table"><tr><th>기지</th><th>판정</th><th>시정</th><th>풍속</th><th>운고</th></tr>${rows}</table>`;
    $("stationPanel").querySelectorAll(".sum-row").forEach(tr =>
      tr.addEventListener("click", () => { selected = tr.dataset.code; draw(); }));
  }

  function showStation(s) {
    const v = s.values || {};
    const q = encodeURIComponent(`${hour.value === "0" ? "지금" : "앞으로 " + hour.value + "시간 후"} ${s.name} ${state.mission} 가능한가?`);
    $("stationPanel").innerHTML = `
      <button type="button" class="linkbtn sum-back">← 기지 판정 요약</button>
      <h3>${esc(s.name)} <small class="muted">${esc(s.icao || s.code)}</small>
        ${s.airbase ? `<span class="pill g-${s.grade}">${esc(state.mission)} ${esc(s.grade_label)}</span>` : ""}</h3>
      <div class="muted small">${esc(s.source || "자료 없음")} · 라벨 기온 ${s.vtemp}°(가상)</div>
      <table class="kv inline"><tr><th>바람</th><td>${fmt(v.wind_dir, "°")} / ${fmt(v.wind_speed_kt, "kt")}${v.gust_kt ? " G" + v.gust_kt : ""}</td>
      <th>시정</th><td>${fmt(v.visibility_m, "m")}</td></tr><tr><th>운고</th><td>${fmt(v.ceiling_ft, "ft")}</td>
      <th>강수</th><td>${fmt(v.precip_mm, "mm/h")}</td></tr></table>
      ${s.reasons.length ? `<ul class="reasons">${s.reasons.map(r => `<li>${esc(r)}</li>`).join("")}</ul>` : ""}
      <div class="btns"><a class="btn" href="${URLS.station.replace("CODE", encodeURIComponent(s.code))}">시계열</a>
      <a class="btn primary" href="${URLS.chat}?q=${q}">AI에게 묻기</a></div>`;
    $("stationPanel").querySelector(".sum-back").onclick = () => { selected = null; draw(); };
  }

  // 영역 드래그 → AOI 질의
  let drag = null;
  function svgPoint(ev) {
    const pt = svg.createSVGPoint();
    pt.x = ev.clientX; pt.y = ev.clientY;
    return pt.matrixTransform(svg.getScreenCTM().inverse());
  }
  svg.addEventListener("mousedown", (ev) => { drag = svgPoint(ev); selRect.classList.remove("hidden"); updateRect(drag); });
  svg.addEventListener("mousemove", (ev) => { if (drag) updateRect(svgPoint(ev)); });
  window.addEventListener("mouseup", async (ev) => {
    if (!drag) return;
    const p = svgPoint(ev), a = drag;
    drag = null;
    if (Math.abs(p.x - a.x) < 8 || Math.abs(p.y - a.y) < 8) { selRect.classList.add("hidden"); return; }
    const bbox = [unx(Math.min(a.x, p.x)), uny(Math.max(a.y, p.y)), unx(Math.max(a.x, p.x)), uny(Math.min(a.y, p.y))];
    const r = await fetch(`${URLS.aoi}?bbox=${bbox.map(x => x.toFixed(3)).join(",")}&mission=${missionSel.value}`);
    const data = await r.json();
    const panel = $("aoiPanel");
    panel.classList.remove("hidden");
    const names = data.stations.map(s => s.name).join(", ");
    panel.innerHTML = `<h3>관심지역 요약 <small class="muted">${data.stations.length}개 지점 · ${esc(data.mission)} 향후 6시간</small></h3>` +
      (data.stations.length ? `<table class="grid-table small"><tr><th>지점</th><th>바람</th><th>시정</th><th>운고</th><th>6h 판정</th></tr>` +
        data.stations.map(s => `<tr><td>${esc(s.name)}</td><td>${esc(s.wind)}</td><td>${fmt(s.vis)}</td><td>${fmt(s.cig)}</td>
        <td><span class="pill g-${s.grade}">${esc(s.impact6h)}</span></td></tr>`).join("") + "</table>" +
        `<a class="btn primary" href="${URLS.chat}?q=${encodeURIComponent(names + " 향후 6시간 " + data.mission + " 가능한가?")}">이 지역 AI 분석</a>`
        : `<p class="muted">선택 영역에 지점이 없습니다.</p>`);
  });
  function updateRect(p) {
    const a = drag || p;
    selRect.setAttribute("x", Math.min(a.x, p.x)); selRect.setAttribute("y", Math.min(a.y, p.y));
    selRect.setAttribute("width", Math.abs(p.x - a.x)); selRect.setAttribute("height", Math.abs(p.y - a.y));
  }

  // 시간 슬라이더 재생
  let timer = null;
  $("play").onclick = (ev) => {
    if (timer) { clearInterval(timer); timer = null; ev.target.textContent = "▶ 재생"; return; }
    ev.target.textContent = "■ 정지";
    timer = setInterval(() => { hour.value = (Number(hour.value) + 1) % 49; load(); }, 900);
  };
  hour.oninput = load;
  missionSel.onchange = load;
  load();
})();
