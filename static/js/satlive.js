/* 위성 화면: 흑백 적외 프레임(서버가 경위도 격자로 만든 PNG)을 깔고 해안선·시도 경계·경위도선을 위에 그린다.
 * 슬라이더·재생으로 넘기고, 보이는 프레임 시각을 wx:frame 으로 알려 위성영상 분석 보고서(satreport.js)를 바꾼다.
 */
(function () {
  const frames = JSON.parse(document.getElementById("satFrames").textContent);
  const [W, S, E, N] = JSON.parse(document.getElementById("satBbox").textContent);
  const svg = document.getElementById("satMap");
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
  const ring = (pts) => pts.map(p => `${px(p[0]).toFixed(1)},${py(p[1]).toFixed(1)}`).join(" ");
  const pathOf = (polys) => polys.map(poly => poly.map(r => "M" + ring(r) + "Z").join("")).join("");

  el("rect", {x: 0, y: 0, width: px(E), height: py(S), class: "s-bg"});
  const img = el("image", {x: 0, y: 0, width: px(E), height: py(S), preserveAspectRatio: "none", class: "s-ir"});
  const coast = el("g", {class: "s-coast"}), prov = el("g", {class: "s-prov"}), grid = el("g", {class: "s-grid"});
  for (let lon = Math.ceil(W / 5) * 5; lon <= E; lon += 5) {
    el("line", {x1: px(lon), y1: 0, x2: px(lon), y2: py(S)}, grid);
    el("text", {x: px(lon) + 3, y: py(S) - 4}, grid).textContent = `${lon}°E`;
  }
  for (let lat = Math.ceil(S / 5) * 5; lat <= N; lat += 5) {
    el("line", {x1: 0, y1: py(lat), x2: px(E), y2: py(lat)}, grid);
    el("text", {x: 3, y: py(lat) - 3}, grid).textContent = `${lat}°N`;
  }
  fetch(SAT_URLS.coast).then(r => r.json()).then(geo => geo.lines.forEach(line => {
    if (line.some(([lo, la]) => lo >= W - 1 && lo <= E + 1 && la >= S - 1 && la <= N + 1))
      el("polyline", {points: ring(line)}, coast);
  })).catch(() => {});
  fetch(SAT_URLS.provinces).then(r => r.json()).then(geo => geo.features.forEach(f => {
    const polys = f.geometry.type === "Polygon" ? [f.geometry.coordinates] : f.geometry.coordinates;
    el("path", {d: pathOf(polys)}, prov);
  })).catch(() => {});
  fetch(SAT_URLS.north).then(r => r.json()).then(geo => geo.features.forEach(f => {
    const g = f.geometry, k = f.properties.kind;
    if (k === "nk") el("path", {d: pathOf(g.coordinates)}, prov);
    else if (k === "dmz") g.coordinates.forEach(l => el("polyline", {points: ring(l), class: "s-dmz"}, prov));
  })).catch(() => {});

  // ── 프레임 넘기기 (미리 받아 두어 재생이 끊기지 않게) ──
  frames.forEach(f => { const im = new Image(); im.src = f.url; });
  const slider = document.getElementById("satSlider"), label = document.getElementById("satTime");
  const stamp = document.getElementById("satStamp");
  let timer = null;
  function show(i) {
    const f = frames[i];
    img.setAttribute("href", f.url);
    label.textContent = `${f.time_kst} KST`;
    stamp.textContent = `${new Date(f.ts * 1000).getFullYear()}.${f.time_kst.replace("-", ".")} KST`;
    window.WX_LAST_FRAME = `ts:${f.ts}`;   // 보고서 스크립트가 늦게 읽혀도 첫 프레임을 알 수 있게
    window.dispatchEvent(new CustomEvent("wx:frame", {detail: {id: `ts:${f.ts}`, time: f.time_kst}}));
  }
  slider.oninput = () => show(Number(slider.value));
  document.getElementById("satPlay").onclick = (ev) => {
    if (timer) { clearInterval(timer); timer = null; ev.target.textContent = "▶"; return; }
    ev.target.textContent = "■";
    timer = setInterval(() => { slider.value = (Number(slider.value) + 1) % frames.length; show(Number(slider.value)); }, 700);
  };
  show(Number(slider.value));
})();
