/* 기상실황 모니터링 지도 (설계서 7장) — 외부 라이브러리 없이 SVG 로 그린다(폐쇄망).
 * 배경: 한반도 전체. 남한 = 통계청(KOSTAT) 2013 시도 경계, 북한 도 경계·주변국 땅·휴전선 = Natural Earth 1:10m
 *       (static/data/ne_korea_north.json, 공개 자료를 잘라 단순화).
 * 지점: 공군 비행장(작전영향 색상) + 북한 GTS 관측지점.
 * 레이어: 위성 · 레이더 · 지점 · 기온 라벨(가상 데이터) — 체크박스로 중첩.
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

  const SHORT = {"서울특별시": "서울", "부산광역시": "부산", "대구광역시": "대구", "인천광역시": "인천", "광주광역시": "광주",
    "대전광역시": "대전", "울산광역시": "울산", "세종특별자치시": "세종", "경기도": "경기", "강원도": "강원",
    "충청북도": "충북", "충청남도": "충남", "전라북도": "전북", "전라남도": "전남", "경상북도": "경북",
    "경상남도": "경남", "제주특별자치도": "제주",
    // 북한 도 (Natural Earth name_ko)
    "평안북도": "평북", "평안남도": "평남", "함경북도": "함북", "함경남도": "함남", "량강도": "량강", "자강도": "자강",
    "황해북도": "황북", "황해남도": "황남", "평양직할시": "평양", "라선특별시": "라선"};
  const SMALL = new Set(["서울", "부산", "대구", "인천", "광주", "대전", "울산", "세종", "평양", "라선"]);
  // 라벨을 도 경계 안쪽 보기 좋은 곳으로 옮긴다 (경도, 위도 차이)
  const NUDGE = {"경기": [0, -0.25], "충남": [-0.05, 0.1], "경남": [0, 0.08], "전남": [0.1, 0.15], "인천": [-0.2, 0],
    "평북": [0.25, 0], "황남": [0.1, 0], "함남": [-0.2, 0], "함북": [-0.25, -0.2], "북강원": [0.05, 0.05]};

  function el(name, attrs, parent) {
    const e = document.createElementNS(NS, name);
    for (const k in attrs) e.setAttribute(k, attrs[k]);
    (parent || svg).appendChild(e);
    return e;
  }
  const ring = (pts) => pts.map(p => `${px(p[0]).toFixed(1)},${py(p[1]).toFixed(1)}`).join(" ");

  // 지도 칸이 한반도보다 넓거나 길면 화면을 칸 모양에 맞춰 넓혀 꽉 채운다(옆에 빈 띠가 생기지 않게).
  // 그래서 바다·경위도 눈금은 한반도 범위보다 넉넉하게(OUTER) 그린다. 주변국 땅은 ne_korea_north.json 에 넓게 들어 있다.
  const OUTER = [W - 14, S - 8, E + 14, N + 8];
  el("rect", {x: px(OUTER[0]), y: py(OUTER[3]), width: px(OUTER[2]) - px(OUTER[0]), height: py(OUTER[1]) - py(OUTER[3]), class: "sea"});
  // 위성(흑백 적외)은 땅 아래에 깔고, 켜지면 땅 채움을 없애 해안선·경계선만 위에 남긴다(기상청 적외 영상처럼)
  const satLayer = el("g", {class: "sat-layer"});
  const gridLayer = el("g", {class: "grid-layer"});
  const lonLabels = [], latLabels = [];   // 확대·이동 때 화면 가장자리로 다시 붙인다
  for (let lon = Math.ceil(OUTER[0]); lon <= OUTER[2]; lon++) {
    el("line", {x1: px(lon), y1: py(OUTER[3]), x2: px(lon), y2: py(OUTER[1]), class: "grid"}, gridLayer);
    const t = el("text", {x: px(lon) + 3, y: py(S) - 4, class: "grid-label"}, gridLayer);
    t.textContent = `${lon}°E`; t.dataset.x = px(lon); lonLabels.push(t);
  }
  for (let lat = Math.ceil(OUTER[1]); lat <= OUTER[3]; lat++) {
    el("line", {x1: px(OUTER[0]), y1: py(lat), x2: px(OUTER[2]), y2: py(lat), class: "grid"}, gridLayer);
    const t = el("text", {x: 3, y: py(lat) - 3, class: "grid-label"}, gridLayer);
    t.textContent = `${lat}°N`; t.dataset.y = py(lat); latLabels.push(t);
  }
  const farLayer = el("g", {class: "far-layer"});      // 중국·러시아·일본 땅
  const provLayer = el("g", {class: "prov-layer"});    // 남한 시도 + 북한 도
  // 강수 모드: 지점 일강수를 내삽한 분포 영상. 한반도 땅(남한 시도 + 북한 도) 모양으로 자른다
  const landClip = el("clipPath", {id: "landClip"}, el("defs", {}));
  const fieldLayer = el("g", {class: "field-layer", "clip-path": "url(#landClip)"});
  const dmzLayer = el("g", {class: "dmz-layer"});      // 휴전선(군사분계선)
  const provLabels = el("g", {class: "prov-labels"});
  const ovLayer = el("g", {});
  const stLayer = el("g", {});
  const selRect = el("rect", {class: "aoi hidden"});

  const pathOf = (polys) => polys.map(poly => poly.map(r => "M" + ring(r).replace(/ /g, "L") + "Z").join("")).join("");
  function addProvince(polys, fullName, short, extraClass) {
    const d = pathOf(polys);
    el("path", {d, class: "prov" + (extraClass || "")}, provLayer)
      .appendChild(document.createElementNS(NS, "title")).textContent = fullName;
    el("path", {d}, landClip);
    // 라벨 위치: 가장 큰 외곽 링의 꼭짓점 평균
    const outer = polys.map(p => p[0]).sort((a, b) => b.length - a.length)[0];
    const cx = outer.reduce((s, p) => s + p[0], 0) / outer.length;
    const cy = outer.reduce((s, p) => s + p[1], 0) / outer.length;
    const nudge = NUDGE[short] || [0, 0];
    el("text", {x: px(cx + nudge[0]), y: py(cy + nudge[1]), class: "prov-label" + (SMALL.has(short) ? " sm" : ""),
      "text-anchor": "middle"}, provLabels).textContent = short;
  }

  // 남한: 통계청 시도 경계 (static/data/kostat_provinces_2013.json)
  fetch(URLS.provinces).then(r => r.json()).then(geo => {
    for (const f of geo.features) {
      const polys = f.geometry.type === "Polygon" ? [f.geometry.coordinates] : f.geometry.coordinates;
      addProvince(polys, f.properties.name, SHORT[f.properties.name] || f.properties.name);
    }
  }).catch(() => {});

  // 북한 도 경계 · 주변국 땅 · 휴전선 (static/data/ne_korea_north.json, Natural Earth 1:10m)
  fetch(URLS.north).then(r => r.json()).then(geo => {
    for (const f of geo.features) {
      const p = f.properties, g = f.geometry;
      if (p.kind === "far") {
        el("path", {d: pathOf(g.coordinates), class: "land-far"}, farLayer);
      } else if (p.kind === "nk") {
        const short = p.name_ko === "강원도" ? "북강원" : (SHORT[p.name_ko] || p.name_ko);
        addProvince(g.coordinates, `${p.name_ko} (북한)`, short, " nk");
      } else if (p.kind === "dmz") {
        for (const line of g.coordinates) el("polyline", {points: ring(line), class: "dmz"}, dmzLayer);
      }
    }
  }).catch(() => {});

  // ── 위성·레이더 겹치기: 인터넷 영상(NASA GIBS 히마와리 적외 · RainViewer 레이더)을 먼저 쓰고,
  //    인터넷 조회가 안 되면 서버에 있는 시연 영상(overlays JSON)으로 대신한다. 영상은 최신 1장이다(시간 슬라이더와 무관).
  const ovImages = {};
  const $ = (id) => document.getElementById(id);
  const ovRadar = $("ovRadar"), ovSat = $("ovSat"), ovSt = $("ovStations");
  const imageAt = (href, b, parent, attrs) => el("image", Object.assign({href, x: px(b[0]), y: py(b[3]),
    width: px(b[2]) - px(b[0]), height: py(b[1]) - py(b[3]), preserveAspectRatio: "none"}, attrs || {}), parent);
  function setLayer(key, box, label, node) {
    ovImages[key] = node;
    box.disabled = !node;
    const t = $(key === "radar" ? "ovRadarTime" : "ovSatTime");
    if (t) t.textContent = label;
  }
  function demoLayer(key, box) {
    const o = overlays[key];
    if (!o) return setLayer(key, box, "자료 없음", null);
    setLayer(key, box, `${o.time} ${o.stored ? "저장" : "시연"}`, imageAt(o.url, o.bbox, key === "satellite" ? satLayer : ovLayer,
      {opacity: key === "radar" ? 0.8 : (o.stored ? 1 : 0.55), class: "hidden"}));
  }
  fetch(URLS.overlays).then(r => r.json()).then(data => {
    const sat = data.satellite, radar = data.radar;   // 위성을 먼저(아래), 레이더를 위에 그린다
    if (sat) {
      // 흑백 적외(차가운 구름일수록 흰색) — 땅 아래(satLayer)에 깐다
      const img = imageAt(sat.url, sat.bbox, satLayer, {class: "hidden"});
      img.addEventListener("error", () => { $("ovSatTime").textContent = "불러오기 실패"; });
      setLayer("satellite", ovSat, sat.stored ? `${sat.time} 저장 영상` : `${sat.time} 적외`, img);
      ovSat.parentElement.title = `${sat.source} · ${sat.time} KST`;
    } else demoLayer("satellite", ovSat);
    if (radar) {
      const g = el("g", {class: "hidden", opacity: 0.85}, ovLayer);
      radar.tiles.forEach(t => imageAt(t.url, t.bbox, g));
      setLayer("radar", ovRadar, radar.demo ? `${radar.time} 시연` : `${radar.time} 레이더`, g);
      ovRadar.parentElement.title = `${radar.source} · ${radar.time} KST`;
    } else demoLayer("radar", ovRadar);
    syncLayers();
  }).catch(() => { demoLayer("satellite", ovSat); demoLayer("radar", ovRadar); syncLayers(); });
  function syncLayers() {
    if (ovImages.radar) ovImages.radar.classList.toggle("hidden", !ovRadar.checked);
    if (ovImages.satellite) ovImages.satellite.classList.toggle("hidden", !ovSat.checked);
    svg.classList.toggle("sat-on", !!ovImages.satellite && ovSat.checked);
    if (ovSt) stLayer.classList.toggle("hidden", !ovSt.checked);
    document.querySelectorAll(".map-layers label").forEach(l => l.classList.toggle("on", !!l.querySelector("input:checked")));
  }
  [ovRadar, ovSat, ovSt].forEach(c => c && (c.onchange = syncLayers));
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
  // ── 표출 요소(판정·날씨·기온·강수) ──────────────────────────────────
  // 기온 범주: 5℃ 간격. [하한, 색, 글자색] — 하한 이상이면 그 범주 (첫 칸은 그 아래 전부)
  const TEMP_BINS = [[-Infinity, "#5b2a86", "#fff"], [-10, "#3b4fc4", "#fff"], [-5, "#3d86e0", "#fff"], [0, "#5fb8ec", "#0b2540"],
    [5, "#4fc9a8", "#0b2d24"], [10, "#8ccf4b", "#1b2c06"], [15, "#f2d230", "#2d2400"], [20, "#f5a02b", "#2d1800"],
    [25, "#e8582e", "#fff"], [30, "#b81f3b", "#fff"]];
  // 일강수 범주(mm): 기상청 강수 색에 가깝게. 0.1mm 미만은 칠하지 않는다
  const RAIN_BINS = [[0.1, "#b8e6fb"], [1, "#6fc6f2"], [5, "#2f8fe0"], [10, "#22b45a"], [20, "#f2d22e"],
    [30, "#f59a23"], [50, "#e8462e"], [80, "#c22b9c"], [100, "#6a2bbf"]];
  // 풍속(kt = 해리/시) 범주 · 시정(SM = 법정마일) 범주 — 시정은 비행 범주(LIFR<1 · IFR 1~3 · MVFR 3~5 · VFR 5 이상)
  const WIND_BINS = [[0, "#ffffff", "#1d3557"], [10, "#dbeafe", "#1d3557"], [17, "#fde68a", "#3a2a00"], [25, "#f59a23", "#2d1800"], [34, "#d63a2f", "#fff"]];
  const WIND_LABEL = ["10kt 미만", "10 ~ 17kt", "17 ~ 25kt", "25 ~ 34kt", "34kt 이상"];
  const VIS_BINS = [[0, "#c23bd4", "#fff"], [1, "#d63a2f", "#fff"], [3, "#2f6fd0", "#fff"], [5, "#ffffff", "#1d3557"]];
  const VIS_LABEL = ["1SM 미만 (LIFR)", "1 ~ 3SM (IFR)", "3 ~ 5SM (MVFR)", "5SM 이상 (VFR)"];
  const binOf = (bins, v) => { let b = null; for (const x of bins) if (v >= x[0]) b = x; return b; };
  const tempBin = (t) => binOf(TEMP_BINS, t) || TEMP_BINS[0];
  const rainBin = (r) => binOf(RAIN_BINS, r);
  const ICONS = window.WxIcons || {};
  // 강수 모드 값: 시연(가상 집중호우)이 켜져 있으면 그 값, 아니면 지점 일강수
  const rainOf = (s) => (state && state.demo_severe && s.rain_demo !== null && s.rain_demo !== undefined) ? s.rain_demo : (s.wx ? s.wx.rain_day : null);
  const MODE_SRC = {grade: "판정: 합성 시연 데이터"};
  let mode = "grade";

  const scaleBox = $("mapScale"), gradeLegend = $("gradeLegend"), wxSrc = $("wxSrc");
  function drawScale() {
    // 지도 오른쪽 범례: 기온 범주 · 일강수 범주 (위에서 높은 값부터)
    if (mode === "temp") {
      const rows = [...TEMP_BINS].reverse().map((b, i, arr) => {
        const lab = b[0] === -Infinity ? `${arr[i - 1][0]} 미만` : (i === 0 ? `${b[0]} 이상` : `${b[0]} ~ ${arr[i - 1][0]}`);
        return `<li><i style="background:${b[1]}"></i>${lab}</li>`;
      }).join("");
      scaleBox.innerHTML = `<b>기온 <small>℃</small></b><ul>${rows}</ul>`;
    } else if (mode === "rain") {
      const rows = [...RAIN_BINS].reverse().map((b, i, arr) =>
        `<li><i style="background:${b[1]}"></i>${i === 0 ? `${b[0]} 이상` : `${b[0]} ~ ${arr[i - 1][0]}`}</li>`).join("");
      scaleBox.innerHTML = `<b>일강수 <small>mm</small></b><ul>${rows}</ul><p id="rainNote"></p>`;
    } else if (mode === "wind" || mode === "vis") {
      const [bins, labels] = mode === "wind" ? [WIND_BINS, WIND_LABEL] : [VIS_BINS, VIS_LABEL];
      const rows = bins.map((b, i) => `<li><i style="background:${b[1]}"></i>${labels[i]}</li>`).reverse().join("");
      scaleBox.innerHTML = mode === "wind"
        ? `<b>풍속 <small>kt (해리/시)</small></b><ul>${rows}</ul><p>화살표: 바람이 불어 가는 방향</p>`
        : `<b>시정 <small>SM (법정마일)</small></b><ul>${rows}</ul><p>1SM ≈ 1.6km</p>`;
    }
    scaleBox.classList.toggle("hidden", ["grade", "weather"].includes(mode));
    gradeLegend.classList.toggle("hidden", mode !== "grade");
    wxSrc.textContent = mode === "grade" ? MODE_SRC.grade
      : mode === "rain" && state && state.demo_severe ? `일강수: ${state.demo_severe}`
      : `${{weather: "날씨", temp: "기온", wind: "바람", vis: "시정", rain: "일강수"}[mode]}: ${state ? state.wx_source : ""}`;
    wxSrc.classList.toggle("demo-src", mode === "rain" && !!(state && state.demo_severe));
  }

  // 일강수 분포: 지점값을 역거리가중(IDW, 가까운 8곳 · 거듭제곱 3)으로 0.04° 격자에 내삽·외삽해 캔버스에 칠하고,
  // 한반도 땅 모양으로 자른다
  const FIELD_STEP = 0.04, NEAR = 8;
  function drawRainField() {
    fieldLayer.innerHTML = "";
    if (mode !== "rain" || !state) return;
    const pts = state.stations.map(s => [s.lon, s.lat, rainOf(s)]).filter(p => p[2] !== null && p[2] !== undefined);
    const note = $("rainNote");
    const wet = pts.filter(p => p[2] >= 0.1).length;
    if (note) note.textContent = !pts.length ? "자료 없음"
      : state.demo_severe ? `${state.demo_severe} · 지점 ${pts.length}곳 내삽`
      : wet ? `${state.date} 하루 합계 · 지점 ${pts.length}곳 내삽` : `${state.date} 강수 없음 (0.1mm 미만)`;
    if (!pts.length || !wet) return;
    const cols = Math.round((E - W) / FIELD_STEP), rows = Math.round((N - S) / FIELD_STEP);
    const cv = document.createElement("canvas");
    cv.width = cols; cv.height = rows;
    const ctx = cv.getContext("2d"), img = ctx.createImageData(cols, rows);
    const cosLat = Math.cos((S + N) / 2 * Math.PI / 180);
    const rgb = (hex) => [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16));
    const colors = RAIN_BINS.map(b => rgb(b[1]));
    for (let j = 0; j < rows; j++) {
      const lat = N - (j + 0.5) * FIELD_STEP;
      for (let i = 0; i < cols; i++) {
        const lon = W + (i + 0.5) * FIELD_STEP;
        // 가까운 지점 NEAR 곳만, 거듭제곱 3 — 먼 지점의 비가 맑은 지역까지 번지지 않게 한다
        const near = pts.map(p => { const dx = (lon - p[0]) * cosLat, dy = lat - p[1]; return [dx * dx + dy * dy, p[2]]; })
          .sort((a, b) => a[0] - b[0]).slice(0, NEAR);
        let v;
        if (near[0][0] < 1e-6) v = near[0][1];
        else { let num = 0, den = 0; for (const [d2, r] of near) { const w = 1 / (d2 * Math.sqrt(d2)); num += w * r; den += w; } v = num / den; }
        let k = -1;
        for (let b = 0; b < RAIN_BINS.length; b++) if (v >= RAIN_BINS[b][0]) k = b;
        if (k < 0) continue;
        const o = (j * cols + i) * 4, c = colors[k];
        img.data[o] = c[0]; img.data[o + 1] = c[1]; img.data[o + 2] = c[2]; img.data[o + 3] = 200;
      }
    }
    ctx.putImageData(img, 0, 0);
    imageAt(cv.toDataURL(), [W, S, E, N], fieldLayer, {class: "rain-field"});
  }

  function setMode(m, redraw) {
    mode = m;
    document.querySelectorAll(".map-mode button").forEach(x => {
      x.classList.toggle("on", x.dataset.mode === m); x.setAttribute("aria-pressed", x.dataset.mode === m ? "true" : "false");
    });
    svg.dataset.mode = m;
    if (redraw && state) { drawScale(); drawRainField(); draw(); }
  }
  document.querySelectorAll(".map-mode button").forEach(b => b.addEventListener("click", () => setMode(b.dataset.mode, true)));
  if (["weather", "temp", "wind", "vis", "rain"].includes(init.map)) setMode(init.map, false);   // ?map=weather|temp|wind|vis|rain 로 바로 열기

  async function load() {
    const r = await fetch(`${URLS.map}?hour=${hour.value}&mission=${missionSel.value}`);
    state = await r.json();
    hourLabel.textContent = hour.value === "0" ? `현재 (${state.time})` : `+${hour.value}h (${state.time})`;
    drawScale(); drawRainField(); draw();
  }

  // 날씨·기온·강수 모드의 지점 카드 (항공기상 누리집 지도처럼 흰 카드: 위 = 값/아이콘, 아래 = 지점 이름)
  function card(g, s, name) {
    const wx = s.wx || {};
    const CW = CARD_W, CH = CARD_H, top = -CH - 6;
    const has = (v) => v !== null && v !== undefined;
    el("title", {}, g).textContent = `${name} · ${wx.sky || "-"} · ${wx.temp ?? "-"}℃ · ${has(wx.wind_dir) ? wx.wind_dir + "° " : ""}${wx.wind_kt ?? "-"}kt`
      + ` · 시정 ${wx.vis_sm ?? "-"}SM · 일강수 ${wx.rain_day ?? "-"}mm`;
    el("circle", {r: 3, class: "card-pin"}, g);
    const c = el("g", {class: "wx-card", transform: `translate(${-CW / 2},${top})`}, g);
    let fill = "#ffffff", ink = "#1d3557";
    const paint = (b) => { if (b) { fill = b[1]; ink = b[2]; } };
    if (mode === "temp" && has(wx.temp)) paint(tempBin(wx.temp));
    if (mode === "wind" && has(wx.wind_kt)) paint(binOf(WIND_BINS, wx.wind_kt));
    if (mode === "vis" && has(wx.vis_sm)) paint(binOf(VIS_BINS, wx.vis_sm));
    el("rect", {width: CW, height: CH, rx: 7, class: "wx-card-box", fill}, c);
    if (mode === "weather") {
      const ic = el("g", {transform: `translate(${CW / 2 - 15},1) scale(.62)`}, c);
      ic.innerHTML = ICONS[wx.icon] || ICONS.unknown || "";
    } else if (mode === "wind") {
      // 화살표: 바람이 불어 가는 쪽(풍향 + 180°). 고요(0kt)면 원
      const a = el("g", {transform: `translate(14,16)`}, c);
      if (has(wx.wind_dir) && wx.wind_kt > 0) {
        el("path", {d: "M0 -8 L5 4 L0 1.5 L-5 4 Z", fill: ink, transform: `rotate(${(wx.wind_dir + 180) % 360})`}, a);
      } else el("circle", {r: 4, fill: "none", stroke: ink, "stroke-width": 1.6}, a);
      const t = el("text", {x: CW - 6, y: 22, "text-anchor": "end", class: "wx-card-val", fill: ink}, c);
      t.textContent = has(wx.wind_kt) ? wx.wind_kt : "-";
      el("tspan", {class: "wx-card-unit", dx: 1}, t).textContent = "kt";
    } else {
      const v = mode === "temp" ? wx.temp : mode === "vis" ? wx.vis_sm : rainOf(s);
      const txt = !has(v) ? "-" : mode === "temp" ? v.toFixed(1)
        : mode === "vis" ? (v >= 10 ? "10+" : v < 3 ? v.toFixed(1) : v.toFixed(0))
        : (v >= 10 ? v.toFixed(0) : v.toFixed(1));
      const t = el("text", {x: CW / 2, y: 22, "text-anchor": "middle", class: "wx-card-val", fill: ink}, c);
      t.textContent = txt;
      el("tspan", {class: "wx-card-unit", dx: 1}, t).textContent = {temp: "°", vis: "SM", rain: "mm"}[mode];
      if (mode === "rain" && v !== null && v !== undefined) {
        const rb = rainBin(v);
        el("rect", {x: 6, y: 26, width: CW - 12, height: 3, rx: 1.5, fill: rb ? rb[1] : "#e3e8ef"}, c);
      }
    }
    el("text", {x: CW / 2, y: CH - 6, "text-anchor": "middle", class: "wx-card-name", fill: ink}, c).textContent = name;
  }

  function draw() {
    stLayer.innerHTML = "";
    const warned = new Set(state.warnings.flatMap(w => w.stations));
    // 관측소를 먼저, 비행장(판정 색상)을 위에 그린다. 카드 모드는 북쪽부터 그려 남쪽 카드가 위에 온다
    const ordered = mode === "grade"
      ? [...state.stations].sort((a, b) => (a.airbase === b.airbase ? 0 : a.airbase ? 1 : -1))
      : [...state.stations].sort((a, b) => b.lat - a.lat);
    for (const s of ordered) {
      // 지점 표시는 확대해도 화면에서 같은 크기로 보이게 1/배율로 줄인다
      const g = el("g", {class: "st" + (s.code === selected ? " sel" : ""), "data-x": px(s.lon), "data-y": py(s.lat), "data-code": s.code,
        transform: `translate(${px(s.lon)},${py(s.lat)}) scale(${1 / zoomLevel()})`}, stLayer);
      const name = s.name.replace("(기상청)", "");
      if (mode === "grade") {
        if (warned.has(s.code)) el("circle", {r: 12, class: "warn-ring"}, g);
        el("circle", {r: s.airbase ? 7 : 5, class: s.airbase ? `g-${s.grade}` : (s.gts ? "g-GTS" : "g-OBS")}, g);
        el("text", {x: 11, y: 5.5, class: "st-label"}, g).textContent = name;
      } else {
        card(g, s, name);
      }
      g.addEventListener("click", (ev) => {
        ev.stopPropagation(); selected = s.code; draw(); showStation(s);
        // 오른쪽 관측·예보 카드가 이 지점의 인터넷 관측·3일 예보를 불러온다 (live.js)
        window.dispatchEvent(new CustomEvent("wx:station", {detail: {code: s.code, name: s.name}}));
      });
      g.addEventListener("mousedown", (ev) => ev.stopPropagation());
      g.addEventListener("pointerdown", (ev) => ev.stopPropagation());
    }
    declutter();
    const sel = state.stations.find(s => s.code === selected);
    if (sel) showStation(sel);
    else showSummary();
  }

  // 카드가 화면에서 겹치면 뒤에 놓일 카드를 핀(작은 점)으로 줄인다. 확대하면 다시 카드가 된다.
  // 우선순위: 선택한 지점 → 공군 비행장 → 그 밖의 지점(북한 GTS)
  const CARD_W = 62, CARD_H = 52, CARD_GAP = 2;
  function declutter() {
    if (mode === "grade" || !state) return;
    const k = svg.getScreenCTM() ? svg.getScreenCTM().a : 1;   // 화면 px / 지도 단위
    const u = k / zoomLevel();                                   // 카드 단위 → 화면 px (카드는 1/배율로 그린다)
    const groups = [...stLayer.children];
    const byCode = Object.fromEntries(state.stations.map(s => [s.code, s]));
    const rank = (g) => (g.dataset.code === selected ? 0 : byCode[g.dataset.code] && byCode[g.dataset.code].airbase ? 1 : 2);
    const placed = [];
    for (const g of groups.sort((a, b) => rank(a) - rank(b))) {
      const x = +g.dataset.x * k, y = +g.dataset.y * k;
      const box = [x - (CARD_W / 2 + CARD_GAP) * u, y - (CARD_H + 6 + CARD_GAP) * u, x + (CARD_W / 2 + CARD_GAP) * u, y - (6 - CARD_GAP) * u];
      const hit = placed.some(b => box[0] < b[2] && box[2] > b[0] && box[1] < b[3] && box[3] > b[1]);
      g.classList.toggle("compact", hit);
      if (!hit) placed.push(box);
    }
  }

  // 선택한 지점이 없을 때: 비행장 판정 요약 (지도 아래 남는 공간을 채운다). 행을 누르면 그 지점 상세.
  const SUM_ORDER = {NOGO: 0, LIMITED: 1, UNKNOWN: 2, GO: 3};
  function showSummary() {
    const bases = state.stations.filter(s => s.airbase)
      .sort((a, b) => (SUM_ORDER[a.grade] - SUM_ORDER[b.grade]) || a.name.localeCompare(b.name, "ko"));
    const count = {GO: 0, LIMITED: 0, NOGO: 0, UNKNOWN: 0};
    bases.forEach(s => { if (s.grade in count) count[s.grade] += 1; });
    const names = {GO: "가능", LIMITED: "제한", NOGO: "불가", UNKNOWN: "판단불가"};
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
      <h3>${esc(s.name)} <small class="muted">${esc(s.gts ? `북한 · WMO ${s.code.replace("GTS-", "")}` : (s.icao || s.code))}</small>
        ${s.airbase ? `<span class="pill g-${s.grade}">${esc(state.mission)} ${esc(s.grade_label)}</span>` : ""}</h3>
      <div class="muted small">${esc(s.source || "자료 없음")}${s.wx ? ` · 날씨 ${esc(s.wx.sky)} · 기온 ${fmt(s.wx.temp, "℃")} · 일강수 ${fmt(s.wx.rain_day, "mm")} (${esc(state.wx_source)})` : ""}</div>
      <table class="kv inline"><tr><th>바람</th><td>${fmt(v.wind_dir, "°")} / ${fmt(v.wind_speed_kt, "kt")}${v.gust_kt ? " G" + v.gust_kt : ""}</td>
      <th>시정</th><td>${fmt(v.visibility_m, "m")}</td></tr><tr><th>운고</th><td>${fmt(v.ceiling_ft, "ft")}</td>
      <th>강수</th><td>${fmt(v.precip_mm, "mm/h")}</td></tr></table>
      ${s.reasons.length ? `<ul class="reasons">${s.reasons.map(r => `<li>${esc(r)}</li>`).join("")}</ul>` : ""}
      <div class="btns"><a class="btn" href="${URLS.station.replace("CODE", encodeURIComponent(s.code))}">시계열</a>
      <a class="btn primary" href="${URLS.chat}?q=${q}">AI에게 묻기</a></div>`;
    $("stationPanel").querySelector(".sum-back").onclick = () => { selected = null; draw(); };
  }

  function svgPoint(ev) {
    const pt = svg.createSVGPoint();
    pt.x = ev.clientX; pt.y = ev.clientY;
    return pt.matrixTransform(svg.getScreenCTM().inverse());
  }

  // ── 확대·이동: viewBox 를 바꾼다. 휠(스크롤) = 커서 위치로 확대·축소, 드래그 = 이동,
  //    더블클릭 = 2배 확대, Shift+드래그 = 영역 분석(AOI), 전체보기 = 처음 범위로 복귀
  const BASE = {x: 0, y: 0, w: px(E), h: py(S)};   // 한반도 전체(MAP_BBOX)
  // 전체보기 = 한반도 전체가 다 들어가면서 지도 칸 모양(가로:세로)에 꼭 맞는 범위
  function fitFull() {
    const r = svg.getBoundingClientRect();
    const ratio = r.width && r.height ? r.width / r.height : BASE.w / BASE.h;
    if (ratio > BASE.w / BASE.h) {
      const w = BASE.h * ratio;
      return {x: BASE.x - (w - BASE.w) / 2, y: BASE.y, w, h: BASE.h};
    }
    const h = BASE.w / ratio;
    return {x: BASE.x, y: BASE.y - (h - BASE.h) / 2, w: BASE.w, h};
  }
  let FULL = fitFull();
  const MAX_ZOOM = 12;
  let view = {...FULL};
  function zoomLevel() { return FULL.w / view.w; }
  function applyView() {
    const z = zoomLevel();
    svg.setAttribute("viewBox", `${view.x} ${view.y} ${view.w} ${view.h}`);
    svg.style.setProperty("--z", z);
    for (const g of stLayer.children) g.setAttribute("transform", `translate(${g.dataset.x},${g.dataset.y}) scale(${1 / z})`);
    lonLabels.forEach(t => { t.setAttribute("x", +t.dataset.x + 3 / z); t.setAttribute("y", view.y + view.h - 4 / z); });
    latLabels.forEach(t => { t.setAttribute("x", view.x + 3 / z); t.setAttribute("y", +t.dataset.y - 3 / z); });
    svg.classList.toggle("zoomed", z > 1.001);
    if (typeof declutter === "function") declutter();
  }
  function setView(x, y, w) {
    w = Math.min(FULL.w, Math.max(FULL.w / MAX_ZOOM, w));
    const h = w * FULL.h / FULL.w;
    view = {x: Math.min(Math.max(x, FULL.x), FULL.x + FULL.w - w), y: Math.min(Math.max(y, FULL.y), FULL.y + FULL.h - h), w, h};
    applyView();
  }
  function zoomAt(cx, cy, k) {            // k > 1 확대, k < 1 축소. (cx, cy) 지점이 화면에서 제자리에 있게 한다
    const nw = Math.min(FULL.w, Math.max(FULL.w / MAX_ZOOM, view.w / k)), r = nw / view.w;
    setView(cx - (cx - view.x) * r, cy - (cy - view.y) * r, nw);
  }
  svg.addEventListener("wheel", (ev) => {
    const k = Math.exp(-ev.deltaY * 0.0015);
    if (k < 1 && zoomLevel() <= 1.001) return;   // 다 축소된 상태에서는 페이지 스크롤을 막지 않는다
    ev.preventDefault();
    const p = svgPoint(ev);
    zoomAt(p.x, p.y, k);
  }, {passive: false});
  svg.addEventListener("dblclick", (ev) => { const p = svgPoint(ev); zoomAt(p.x, p.y, 2); });
  let pan = null;
  svg.addEventListener("pointerdown", (ev) => {
    if (ev.button !== 0 || ev.shiftKey || ev.pointerType === "touch") return;   // 터치는 페이지 스크롤, Shift 는 영역 분석
    pan = {cx: ev.clientX, cy: ev.clientY, x: view.x, y: view.y, k: svg.getScreenCTM().a};
    svg.setPointerCapture(ev.pointerId);
    svg.classList.add("panning");
  });
  svg.addEventListener("pointermove", (ev) => {
    if (pan) setView(pan.x - (ev.clientX - pan.cx) / pan.k, pan.y - (ev.clientY - pan.cy) / pan.k, view.w);
  });
  const endPan = () => { pan = null; svg.classList.remove("panning"); };
  svg.addEventListener("pointerup", endPan);
  svg.addEventListener("pointercancel", endPan);
  const center = () => [view.x + view.w / 2, view.y + view.h / 2];
  if ($("zoomIn")) $("zoomIn").onclick = () => zoomAt(...center(), 1.6);
  if ($("zoomOut")) $("zoomOut").onclick = () => zoomAt(...center(), 1 / 1.6);
  if ($("zoomReset")) $("zoomReset").onclick = () => setView(FULL.x, FULL.y, FULL.w);
  // 지도 칸 크기가 바뀌면(창 크기·크게 보기) 전체보기 범위를 다시 맞추고, 보던 확대 배율과 가운데는 유지한다
  function refit() {
    const z = zoomLevel(), [cx, cy] = center();
    FULL = fitFull();
    if (z <= 1.001) setView(FULL.x, FULL.y, FULL.w);
    else { const w = FULL.w / z; setView(cx - w / 2, cy - (w * FULL.h / FULL.w) / 2, w); }
  }
  if (window.ResizeObserver) new ResizeObserver(refit).observe(svg);
  else window.addEventListener("resize", refit);
  setView(FULL.x, FULL.y, FULL.w);

  // Shift+드래그 → 영역(AOI) 질의
  let drag = null;
  svg.addEventListener("mousedown", (ev) => {
    if (!ev.shiftKey) return;
    drag = svgPoint(ev); selRect.classList.remove("hidden"); updateRect(drag);
  });
  svg.addEventListener("mousemove", (ev) => { if (drag) updateRect(svgPoint(ev)); });
  window.addEventListener("mouseup", async (ev) => {
    if (!drag) return;
    const p = svgPoint(ev), a = drag;
    drag = null;
    const tiny = 8 / zoomLevel();   // 화면에서 8px 미만으로 끌었으면 영역 선택으로 보지 않는다
    if (Math.abs(p.x - a.x) < tiny || Math.abs(p.y - a.y) < tiny) { selRect.classList.add("hidden"); return; }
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
