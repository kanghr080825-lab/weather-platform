/* 레이다 화면: 남한·주변 지도 위에 인터넷 합성 레이더 프레임(서버가 경위도 격자로 이은 PNG)을 겹치고,
 * 슬라이더·재생으로 넘기며, 보이는 프레임의 레이다영상 분석 보고서(imagery/radar_live.py)를 오른쪽에 그린다.
 */
(function () {
  const frames = JSON.parse(document.getElementById("radarFrames").textContent);
  const [W, S, E, N] = JSON.parse(document.getElementById("radarBbox").textContent);
  const svg = document.getElementById("radarMap");
  if (!svg || !frames.length) return;
  const NS = "http://www.w3.org/2000/svg";
  const K = Math.cos((S + N) / 2 * Math.PI / 180) * 100;
  const px = (lon) => (lon - W) * K, py = (lat) => (N - lat) * 100;
  svg.setAttribute("viewBox", `0 0 ${px(E)} ${py(S)}`);
  const el = (name, attrs, parent) => {
    const e = document.createElementNS(NS, name);
    for (const k in attrs) e.setAttribute(k, attrs[k]);
    (parent || svg).appendChild(e);
    return e;
  };
  const ring = (pts) => pts.map(p => `${px(p[0]).toFixed(1)},${py(p[1]).toFixed(1)}`).join("L");
  const pathOf = (polys) => polys.map(poly => poly.map(r => "M" + ring(r) + "Z").join("")).join("");

  el("rect", {x: 0, y: 0, width: px(E), height: py(S), class: "r-sea"});
  // 기상청 실황 레이더 모양(시연): 관측 범위 밖은 회색, 관측소 반경 안은 흰 바탕, 에코는 해안선·경계선 아래에 깐다
  const kma = !!svg.closest(".kma");
  const sitesEl = document.getElementById("radarSites");
  if (kma && sitesEl) {
    const {range_km: R, sites} = JSON.parse(sitesEl.textContent);
    const cov = el("g", {class: "r-cover"});
    sites.forEach(([lon, lat]) => el("ellipse", {cx: px(lon), cy: py(lat),
      rx: R / (111.32 * Math.cos(lat * Math.PI / 180)) * K, ry: R / 110.57 * 100}, cov));
  }
  const echo = el("image", {x: 0, y: 0, width: px(E), height: py(S), preserveAspectRatio: "none", class: "r-echo"});
  const far = el("g", {}), prov = el("g", {}), dmz = el("g", {}), grid = el("g", {});
  if (!kma) svg.appendChild(echo);   // 인터넷 레이더는 예전처럼 지도 위에 겹친다
  for (let lon = Math.ceil(W); lon <= E; lon++) {
    el("line", {x1: px(lon), y1: 0, x2: px(lon), y2: py(S), class: "r-grid"}, grid);
    el("text", {x: px(lon) + 3, y: py(S) - 4, class: "r-grid-label"}, grid).textContent = `${lon}°E`;
  }
  for (let lat = Math.ceil(S); lat <= N; lat++) {
    el("line", {x1: 0, y1: py(lat), x2: px(E), y2: py(lat), class: "r-grid"}, grid);
    el("text", {x: 3, y: py(lat) - 3, class: "r-grid-label"}, grid).textContent = `${lat}°N`;
  }
  fetch(RADAR_URLS.north).then(r => r.json()).then(geo => geo.features.forEach(f => {
    const g = f.geometry, k = f.properties.kind;
    if (k === "far") el("path", {d: pathOf(g.coordinates), class: "r-far"}, far);
    else if (k === "nk") el("path", {d: pathOf(g.coordinates), class: "r-land"}, prov);
    else if (k === "dmz") g.coordinates.forEach(l => el("polyline", {points: ring(l).replace(/L/g, " "), class: "r-dmz"}, dmz));
  })).catch(() => {});
  fetch(RADAR_URLS.provinces).then(r => r.json()).then(geo => geo.features.forEach(f => {
    const polys = f.geometry.type === "Polygon" ? [f.geometry.coordinates] : f.geometry.coordinates;
    el("path", {d: pathOf(polys), class: "r-land"}, prov);
  })).catch(() => {});

  // ── 프레임 넘기기 (이미지는 미리 받아 두어 재생이 끊기지 않게) ──
  frames.forEach(f => { const img = new Image(); img.src = f.url; });
  const slider = document.getElementById("radarSlider"), label = document.getElementById("radarTime");
  let timer = null, reportTimer = null;
  function show(i) {
    const f = frames[i];
    echo.setAttribute("href", f.url);
    label.textContent = `${f.time_kst} KST`;
    const kt = document.getElementById("kmaTime");
    if (kt) kt.textContent = `${new Date(f.ts * 1000).getFullYear()}.${f.time_kst.replace("-", ".")}`;
    clearTimeout(reportTimer);
    reportTimer = setTimeout(() => loadReport(f.ts), 600);
  }
  slider.oninput = () => show(Number(slider.value));
  document.getElementById("radarPlay").onclick = (ev) => {
    if (timer) { clearInterval(timer); timer = null; ev.target.textContent = "▶"; return; }
    ev.target.textContent = "■";
    timer = setInterval(() => { slider.value = (Number(slider.value) + 1) % frames.length; show(Number(slider.value)); }, 700);
  };

  // ── 분석 보고서 ──
  const card = document.getElementById("radarReport"), body = document.getElementById("radarReportBody");
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
  const CAT = {"에코 없음": "clear", "약한 에코": "partly", "약한 비": "mostly", "다소 강한 에코": "overcast", "강한 에코": "deep"};
  const memo = new Map();
  let want = null;
  const d1 = (d) => d === null || d === undefined ? "-" : (d > 0 ? `+${d}` : `${d}`) + "%p";
  function table(rows, trend) {
    return `<table class="grid-table small sr-table"><tr><th>지역</th><th>에코 면적</th><th>30dBZ↑</th><th>40dBZ↑</th><th>최대</th>${
      trend ? "<th>1시간 변화</th>" : ""}<th>판정</th></tr>${rows.map(r => `<tr><td>${esc(r.name)}</td><td><b>${r.echo}%</b></td>
      <td>${r.moderate}%</td><td>${r.strong}%</td><td>${r.max === null ? "-" : r.max < 10 ? "10 미만" : r.max + "dBZ"}</td>${
      trend ? `<td class="${r.delta1h > 0 ? "sr-up" : r.delta1h < 0 ? "sr-down" : ""}">${d1(r.delta1h)}</td>` : ""}
      <td><span class="sr-cat sr-${CAT[r.category] || "partly"}">${esc(r.category)}</span></td></tr>`).join("")}</table>`;
  }
  function render(rep) {
    if (!rep.available) { body.innerHTML = `<p class="muted">${esc((rep.errors || []).join(" ") || "분석할 수 없습니다.")}</p>`; return; }
    const m = rep.motion, w = rep.whole;
    const land = rep.regions.filter(r => r.kind === "land"), sea = rep.regions.filter(r => r.kind === "sea");
    body.innerHTML = `
      <p class="sr-when"><b>${esc(rep.time_kst)} KST</b> · 남한 및 주변 해역</p>
      <div class="sr-kpis">
        <div><small>강수 에코 면적</small><b>${w.echo}%</b><span>${esc(w.category)}</span></div>
        <div><small>최대 반사도</small><b>${w.max === null ? "-" : w.max + "dBZ"}</b><span>${w.max !== null && w.max >= 10 ? "약 " + w.rate + "mm/h" : "강수 없음"}</span></div>
        <div><small>강한 에코(40dBZ↑)</small><b>${w.strong}%</b><span>뇌우·강한 비</span></div>
        <div><small>에코 이동</small><b>${m && m.reliable ? m.kt + "kt" : "-"}</b><span>${m && m.reliable ? esc(m.dir) + "쪽" : (m ? "추정 불확실" : "에코 적음")}</span></div>
      </div>
      <h4>1. 개황</h4><p class="sr-summary">${esc(rep.summary)}</p>
      <h4>2. 지역별 에코</h4>
      <p class="sr-sub">육상</p>${table(land, rep.trend)}
      <p class="sr-sub">해상</p>${table(sea, rep.trend)}
      <h4>3. 에코 이동</h4>
      <p>${m ? (m.reliable ? `최근 1시간 동안 에코가 <b>${esc(m.dir)}쪽(${m.dir_deg}°)</b>으로 약 <b>${m.kt}kt</b> 움직였습니다.`
        : "에코가 생기고 사라지는 변화가 커서 이동을 믿을 만하게 잴 수 없습니다.") : "에코가 적어 이동을 계산하지 않았습니다."}</p>
      <h4>4. 작전 참고</h4><ul class="sr-notes">${rep.notes.map(n => `<li>${esc(n)}</li>`).join("")}</ul>
      <p class="sr-src">분석 자료: ${esc(rep.source)}. 기준: ${esc(rep.thresholds)}. 화면 색을 반사도로 바꿔 계산한 자동 분석입니다.</p>`;
    if (window.WxFeedback) WxFeedback.mount(body, {kind: "radar_report", ref: `radar:${rep.ts}`, summary: rep.summary + "\n" + rep.notes.join("\n")});
  }
  async function loadReport(ts) {
    want = ts;
    if (memo.has(ts)) { render(memo.get(ts)); return; }
    body.classList.add("sr-loading");
    try {
      const rep = await (await fetch(`${card.dataset.url}?ts=${ts}`)).json();
      memo.set(ts, rep);
      if (want === ts) render(rep);
    } catch (e) {
      if (want === ts) body.innerHTML = `<p class="muted">분석 보고서를 불러오지 못했습니다. 잠시 뒤 다시 시도해 주세요.</p>`;
    } finally {
      if (want === ts) body.classList.remove("sr-loading");
    }
  }
  show(Number(slider.value));
})();
