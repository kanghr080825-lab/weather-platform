/* 기상분석 › 데이터분석: 항공기상관측 통계를 한반도 지도에 그라데이션(거리가중 보간)·라벨로 표출.
 * 외부 라이브러리 없이 SVG + canvas (폐쇄망). 바탕지도는 basemap.js (Natural Earth).
 */
(function () {
  const BM = window.BASEMAP;
  const cfg = JSON.parse(document.getElementById("anCfg").textContent);
  const API = "/climate/analysis/api/";
  const NS = "http://www.w3.org/2000/svg";
  const svg = document.getElementById("map");

  // ── 좌표 ────────────────────────────────────────────
  const W = 124.2, E = 131.2, S = 32.9, N = 38.9;
  const COSLAT = Math.cos(35.9 * Math.PI / 180), K = COSLAT * 100;
  const px = (lon) => (lon - W) * K, py = (lat) => (N - lat) * 100;
  const VW = px(E), VH = py(S);
  svg.setAttribute("viewBox", `0 0 ${VW} ${VH}`);
  svg.setAttribute("preserveAspectRatio", "xMidYMid meet");
  if (window.MapZoom) window.MapZoom.attach(svg, {width: VW, height: VH, max: 6});  // 확대·축소·이동

  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
  function el(name, attrs, parent) {
    const e = document.createElementNS(NS, name);
    for (const k in attrs) e.setAttribute(k, attrs[k]);
    (parent || svg).appendChild(e);
    return e;
  }
  const ringPath = (a, close) => {
    let d = "";
    for (let i = 0; i < a.length; i += 2) d += (i ? "L" : "M") + px(a[i]).toFixed(2) + " " + py(a[i + 1]).toFixed(2);
    return d + (close ? "Z" : "");
  };
  const ringsPath = (rings) => rings.map(r => ringPath(r, true)).join("");

  // ── 바탕지도 ────────────────────────────────────────
  const krRings = BM.korea.concat(BM.islands.filter(i => i.kr).map(i => i.ring));
  const krPath = ringsPath(krRings);
  const defs = el("defs", {});
  defs.innerHTML = `
    <radialGradient id="seaGrad" gradientUnits="userSpaceOnUse" cx="${px(127.6)}" cy="${py(36)}" r="${11 * 100}">
      <stop offset="0" stop-color="#d9ecf8"/><stop offset=".45" stop-color="#cbe3f4"/><stop offset="1" stop-color="#b3d3ec"/>
    </radialGradient>
    <filter id="landShadow" x="-5%" y="-5%" width="110%" height="110%">
      <feDropShadow dx="0" dy="1.2" stdDeviation="1.6" flood-color="#2c5a85" flood-opacity=".38"/>
    </filter>
    <clipPath id="krClip"><path d="${krPath}" clip-rule="evenodd"/></clipPath>`;
  el("rect", {x: -400, y: -400, width: VW + 800, height: VH + 800, class: "sea"});
  const grid = el("g", {class: "graticule"});
  for (let lon = Math.ceil(W); lon <= E; lon++) el("line", {x1: px(lon), y1: -400, x2: px(lon), y2: VH + 400, class: lon % 5 ? "" : "major"}, grid);
  for (let lat = Math.ceil(S); lat <= N; lat++) el("line", {x1: -400, y1: py(lat), x2: VW + 400, y2: py(lat), class: lat % 5 ? "" : "major"}, grid);
  const allLand = ringsPath(BM.korea) + BM.neighbors.map(n => ringsPath(n.rings)).join("");
  el("path", {d: allLand, class: "shore shore-2"});
  el("path", {d: allLand, class: "shore shore-1"});
  for (const n of BM.neighbors) el("path", {d: ringsPath(n.rings), class: "nb nb-" + n.id, "fill-rule": "evenodd"});
  el("path", {d: ringsPath(BM.islands.filter(i => !i.kr).map(i => i.ring)), class: "nb"});
  const kr = el("g", {filter: "url(#landShadow)"});
  el("path", {d: krPath, class: "kr-land", "fill-rule": "evenodd"}, kr);
  for (const p of BM.provinces) el("path", {d: ringsPath(p.rings), class: "prov", "fill-rule": "evenodd", "data-code": p.code});
  const gradLayer = el("g", {"clip-path": "url(#krClip)"});
  const gradImg = el("image", {x: 0, y: 0, width: VW, height: VH, preserveAspectRatio: "none", class: "an-grad hidden"}, gradLayer);
  for (const p of BM.provinces) el("path", {d: ringsPath(p.rings), class: "prov-line"});
  el("path", {d: krPath, class: "coast"});
  el("path", {d: ringPath(BM.mdl, false), class: "mdl-halo"});
  el("path", {d: ringPath(BM.mdl, false), class: "mdl"});
  const labelLayer = el("g", {class: "labels"});
  for (const [t, lon, lat, size] of [["서 해", 124.7, 36.3, 13], ["동 해", 130.5, 38.2, 13], ["남 해", 127.9, 33.3, 13], ["북 한", 126.9, 38.65, 12], ["일 본", 130.9, 33.2, 11]]) {
    el("text", {x: px(lon), y: py(lat), class: t === "북 한" || t === "일 본" ? "lb-country" : "lb-sea", "font-size": size, "text-anchor": "middle", "stroke-width": 3}, labelLayer).textContent = t;
  }
  const pts = el("g", {});

  // ── 색 ─────────────────────────────────────────────
  const hex = (h) => [1, 3, 5].map(i => parseInt(h.slice(i, i + 2), 16));
  const PAL = {
    temp: [[0, "#2b3a9e"], [.2, "#3a8fd9"], [.4, "#7fd1c0"], [.55, "#f7f3a1"], [.75, "#f5a742"], [1, "#c8372d"]],
    humid: [[0, "#f2e6b8"], [.5, "#7fc8d8"], [1, "#1b4f9c"]],
    wind: [[0, "#f4f8fc"], [.4, "#9ecae1"], [.7, "#6a51a3"], [1, "#3f007d"]],
    vis: [[0, "#c8372d"], [.35, "#f5a742"], [.6, "#f7f3a1"], [1, "#2e9d5b"]],
    pres: [[0, "#3a6fc4"], [.5, "#f4f4f4"], [1, "#c8372d"]],
    rain: [[0, "#f4f8fc"], [.2, "#a6dcf5"], [.5, "#3a8fd9"], [.8, "#6a3fc2"], [1, "#b3258f"]],
  };
  function colorAt(pal, t) {
    t = Math.max(0, Math.min(1, t));
    const s = PAL[pal];
    for (let i = 1; i < s.length; i++) {
      if (t <= s[i][0]) {
        const a = hex(s[i - 1][1]), b = hex(s[i][1]), u = (t - s[i - 1][0]) / (s[i][0] - s[i - 1][0]);
        return a.map((v, k) => Math.round(v + (b[k] - v) * u));
      }
    }
    return hex(s[s.length - 1][1]);
  }
  const css = (c) => `rgb(${c[0]},${c[1]},${c[2]})`;
  const lum = (c) => (0.299 * c[0] + 0.587 * c[1] + 0.114 * c[2]) / 255;

  // 눈금이 깔끔하게 떨어지는 값 범위
  function niceDomain(lo, hi) {
    if (!(hi > lo)) { const pad = Math.max(1, Math.abs(lo) * 0.1); lo -= pad; hi += pad; }
    const raw = (hi - lo) / 5, mag = Math.pow(10, Math.floor(Math.log10(raw)));
    const step = [1, 2, 2.5, 5, 10].map(m => m * mag).find(s => s >= raw);
    return {lo: Math.floor(lo / step) * step, hi: Math.ceil(hi / step) * step, step};
  }

  // ── 상태·입력 ──────────────────────────────────────
  const addDays = (iso, n) => { const d = new Date(iso + "T00:00:00Z"); d.setUTCDate(d.getUTCDate() + n); return d.toISOString().slice(0, 10); };
  const form = {
    element: $("anElement"), stat: $("anStat"), date: $("anDate"), month: $("anMonth"), start: $("anStart"), end: $("anEnd"),
    optGrad: $("optGrad"), optVal: $("optVal"), optName: $("optName"),
  };
  form.date.value = cfg.last; form.month.value = cfg.last.slice(0, 7);
  form.start.value = addDays(cfg.last, -6); form.end.value = cfg.last;
  form.date.max = form.start.max = form.end.max = addDays(cfg.last, 366);

  let mode = "day", data = null, selected = null, seq = 0;
  const modeInputs = document.querySelectorAll("input[name=mode]");

  function fillStats() {
    // 요소를 바꾸면 그 요소의 기본 통계(기온=평균, 강수량=합계, 돌풍=최대)로 맞춘다
    const e = cfg.elements[form.element.value];
    form.stat.innerHTML = e.stats.map(s => `<option value="${s}">${cfg.statLabels[s]}</option>`).join("");
    form.stat.value = e.defaultStat;
  }
  function setMode(m) {
    mode = m;
    modeInputs.forEach(r => { r.checked = r.value === m; r.parentElement.classList.toggle("on", r.checked); });
    document.querySelectorAll(".an-period").forEach(p => { p.hidden = p.dataset.for !== m; });
  }
  function query() {
    const q = new URLSearchParams({element: form.element.value, stat: form.stat.value, mode});
    if (mode === "day") q.set("date", form.date.value);
    if (mode === "month") q.set("month", form.month.value);
    if (mode === "range") { q.set("start", form.start.value); q.set("end", form.end.value); }
    document.querySelectorAll("input[name=group]:checked").forEach(c => q.append("group", c.value));
    return q;
  }

  // ── 조회 ────────────────────────────────────────────
  async function run() {
    const my = ++seq, err = $("anErr");
    err.classList.add("hidden");
    $("anTitle").textContent = "불러오는 중…";
    let res, body;
    try {
      res = await fetch(API + "?" + query());
      body = await res.json();
    } catch (e) { body = {error: "서버에 연결하지 못했습니다."}; res = {ok: false}; }
    if (my !== seq) return;
    if (!res.ok) { err.textContent = body.error || "조회에 실패했습니다."; err.classList.remove("hidden"); $("anTitle").textContent = "조회 실패"; return; }
    data = body;
    if (selected && !data.stations.some(s => s.code === selected)) { selected = null; $("anSeriesBox").classList.add("hidden"); }
    render();
    if (selected) loadSeries(selected);
  }

  // ── 그리기 ──────────────────────────────────────────
  const fmt = (v) => v === null || v === undefined ? "-" : Number(v).toFixed(data.decimals);
  let dom = null;
  function render() {
    const have = data.stations.filter(s => s.value !== null);
    const hasAny = have.length > 0;
    $("anTitle").innerHTML = `<b>${esc(data.label)}</b> ${esc(data.stat_label)} <span>(${esc(data.unit)})</span> · ${esc(data.period)}` +
      ` <small>${have.length}/${data.stations.length}개 지점</small>`;
    $("anEmpty").classList.toggle("hidden", hasAny);
    dom = hasAny ? niceDomain(Math.min(...have.map(s => s.value)), Math.max(...have.map(s => s.value))) : null;
    drawGradient(have);
    drawPoints();
    drawLegend();
    drawSummary();
    drawTable();
  }

  const color = (v) => colorAt(data.palette, (v - dom.lo) / (dom.hi - dom.lo));

  function drawGradient(have) {
    const on = form.optGrad.checked && have.length > 0;
    gradImg.classList.toggle("hidden", !on);
    if (!on) return;
    const cw = 300, ch = Math.round(cw * VH / VW);
    const cv = document.createElement("canvas");
    cv.width = cw; cv.height = ch;
    const ctx = cv.getContext("2d"), im = ctx.createImageData(cw, ch);
    const eps = 0.05;  // 보간 완만도(°²): 클수록 부드럽다
    const P = have.map(s => ({x: s.lon * COSLAT, y: s.lat, v: s.value}));
    for (let j = 0; j < ch; j++) {
      const lat = N - (j + .5) / ch * (N - S);
      for (let i = 0; i < cw; i++) {
        const lon = W + (i + .5) / cw * (E - W), x = lon * COSLAT;
        let sw = 0, sv = 0;
        for (const p of P) { const dx = x - p.x, dy = lat - p.y, w = 1 / (dx * dx + dy * dy + eps); sw += w; sv += w * p.v; }
        const c = color(sv / sw), o = (j * cw + i) * 4;
        im.data[o] = c[0]; im.data[o + 1] = c[1]; im.data[o + 2] = c[2]; im.data[o + 3] = 225;
      }
    }
    ctx.putImageData(im, 0, 0);
    gradImg.setAttribute("href", cv.toDataURL("image/png"));
  }

  function drawPoints() {
    pts.innerHTML = "";
    const showVal = form.optVal.checked, showName = form.optName.checked, grad = form.optGrad.checked;
    const items = data.stations.map(s => {
      const hasV = s.value !== null;
      const w = Math.max(showVal && hasV ? fmt(s.value).length * 7.4 + 12 : 0, showName ? s.name.length * 9.5 + 6 : 0, 26);
      const h = (showVal && hasV ? 17 : 0) + (showName ? 13 : 0) || 0;
      return {s, hasV, w, h: h || 0, ax: px(s.lon), ay: py(s.lat), x: px(s.lon), y: py(s.lat) - 16};
    });
    const lab = items.filter(i => i.h > 0);
    for (let it = 0; it < 200; it++) {
      for (let a = 0; a < lab.length; a++) for (let b = a + 1; b < lab.length; b++) {
        const A = lab[a], B = lab[b];
        const ox = (A.w + B.w) / 2 + 2 - Math.abs(A.x - B.x), oy = (A.h + B.h) / 2 + 2 - Math.abs(A.y - B.y);
        if (ox > 0 && oy > 0) {
          if (ox < oy) { const d = (A.x < B.x ? -1 : 1) * ox / 2; A.x += d; B.x -= d; }
          else { const d = (A.y < B.y ? -1 : 1) * oy / 2; A.y += d; B.y -= d; }
        }
      }
      for (const A of lab) {
        A.x += (A.ax - A.x) * 0.03; A.y += (A.ay - 16 - A.y) * 0.03;
        A.x = Math.min(VW - A.w / 2 - 3, Math.max(A.w / 2 + 3, A.x));
        A.y = Math.min(VH - A.h / 2 - 3, Math.max(A.h / 2 + 3, A.y));
      }
    }
    const lines = el("g", {}, pts);
    for (const i of lab) if (Math.hypot(i.x - i.ax, i.y + i.h / 2 - i.ay) > 6) el("line", {x1: i.ax, y1: i.ay, x2: i.x, y2: i.y + i.h / 2, class: "an-leader"}, lines);
    for (const i of items) {
      const s = i.s, c = i.hasV ? color(s.value) : [190, 196, 204];
      const g = el("g", {class: "an-st" + (s.code === selected ? " sel" : ""), tabindex: 0, role: "button",
        "aria-label": `${s.name} ${i.hasV ? fmt(s.value) + data.unit : "자료 없음"}`}, pts);
      el("circle", {cx: i.ax, cy: i.ay, r: grad ? 3.4 : 5.5, fill: css(c), class: "an-dot"}, g);
      if (i.h > 0) {
        const t = el("g", {transform: `translate(${i.x},${i.y})`}, g);
        let y = -i.h / 2;
        if (showVal && i.hasV) {
          el("rect", {x: -i.w / 2, y, width: i.w, height: 16, rx: 8, fill: css(c), class: "an-pill"}, t);
          el("text", {x: 0, y: y + 12, "text-anchor": "middle", class: "an-val", fill: lum(c) > 0.62 ? "#1d2733" : "#fff"}, t).textContent = fmt(s.value);
          y += 17;
        }
        if (showName) el("text", {x: 0, y: y + 10, "text-anchor": "middle", class: "an-nm"}, t).textContent = s.name;
      }
      g.addEventListener("click", () => select(s.code));
      g.addEventListener("keydown", (ev) => { if (ev.key === "Enter") select(s.code); });
    }
  }

  function drawLegend() {
    const bar = $("anBar");
    if (!dom) { bar.innerHTML = ""; return; }
    const stops = Array.from({length: 12}, (_, k) => css(colorAt(data.palette, k / 11))).join(",");
    const ticks = [];
    for (let v = dom.lo; v <= dom.hi + dom.step / 2; v += dom.step) ticks.push(v);
    const dec = dom.step < 1 ? (dom.step < 0.1 ? 2 : 1) : 0;
    bar.innerHTML = `<div class="an-bar-t">${esc(data.label)} ${esc(data.stat_label)} (${esc(data.unit)})</div>` +
      `<div class="an-bar-g" style="background:linear-gradient(to right,${stops})"></div>` +
      `<div class="an-bar-n">${ticks.map(v => `<span>${v.toFixed(Math.max(dec, data.decimals > 0 && dom.step < 1 ? dec : 0))}</span>`).join("")}</div>`;
  }

  function drawSummary() {
    const s = data.summary, box = $("anSummary");
    if (!s) { box.innerHTML = `<div class="an-card"><em>-</em><span>자료 없음</span></div>`; return; }
    const card = (k, name, v) => `<div class="an-card"><em>${k}</em><b>${esc(v)}</b><span>${esc(name)}</span></div>`;
    box.innerHTML = card("최고", s.max.name, `${fmt(s.max.value)}${data.unit}`) + card("최저", s.min.name, `${fmt(s.min.value)}${data.unit}`) +
      card("지점 평균", `${s.stations}개 지점`, `${fmt(s.mean)}${data.unit}`) + card("사용 자료", `${data.days}일 범위`, `${s.records.toLocaleString()}건`);
  }

  function drawTable() {
    const rows = [...data.stations].sort((a, b) => (b.value ?? -Infinity) - (a.value ?? -Infinity));
    const GL = {AF: "공군기지", CIVIL: "민간공항", KMA: "기상청"};
    const have = rows.filter(r => r.value !== null), span = dom ? dom.hi - dom.lo : 1;
    $("anTable").innerHTML = `<thead><tr><th>순위</th><th style="text-align:left">지점</th><th>구분</th><th>${esc(data.label)} ${esc(data.stat_label)}(${esc(data.unit)})</th><th>분포</th><th>자료수</th></tr></thead><tbody>` +
      rows.map((r, k) => {
        const hv = r.value !== null, pct = hv ? Math.round((r.value - dom.lo) / span * 100) : 0;
        return `<tr data-code="${esc(r.code)}" class="${r.code === selected ? "today" : ""}"><td>${hv ? k + 1 : "-"}</td><td style="text-align:left">${esc(r.name)}${r.icao ? ` <small class="muted">${esc(r.icao)}</small>` : ""}</td>` +
          `<td>${GL[r.branch] || ""}</td><td><b>${fmt(r.value)}</b></td><td class="an-meter">${hv ? `<span style="width:${pct}%;background:${css(color(r.value))}"></span>` : ""}</td><td>${r.count.toLocaleString()}</td></tr>`;
      }).join("") + `</tbody>`;
    $("anTable").querySelectorAll("tbody tr").forEach(tr => tr.addEventListener("click", () => select(tr.dataset.code)));
  }

  // ── 지점 선택 → 일별 변화 ───────────────────────────
  function select(code) {
    selected = selected === code ? null : code;
    if (data) { drawPoints(); drawTable(); }
    if (selected) loadSeries(selected); else $("anSeriesBox").classList.add("hidden");
  }
  async function loadSeries(code) {
    const q = query(); q.set("station", code);
    const box = $("anSeriesBox"), out = $("anSeries");
    box.classList.remove("hidden");
    out.innerHTML = `<p class="muted small">불러오는 중…</p>`;
    let body;
    try { const r = await fetch(API + "series/?" + q); body = await r.json(); if (!r.ok) throw 0; } catch (e) { out.innerHTML = `<p class="muted small">일별 자료를 불러오지 못했습니다.</p>`; return; }
    if (selected !== code) return;
    $("anSeriesTitle").textContent = `${body.station} · 일별 ${body.label} ${body.stat_label}(${body.unit})`;
    out.innerHTML = seriesSvg(body);
  }
  function seriesSvg(b) {
    const s = b.series, vals = s.filter(d => d.value !== null);
    if (!vals.length) return `<p class="muted small">선택한 기간에 이 지점의 자료가 없습니다.</p>`;
    const d = (v) => Number(v).toFixed(b.decimals);
    const bars = ["합계", "자료수"].includes(b.stat_label);
    let lo = Math.min(...vals.map(x => x.value)), hi = Math.max(...vals.map(x => x.value));
    if (bars) lo = Math.min(0, lo);
    if (hi === lo) hi = lo + 1;
    const L = 36, R = 8, T = 10, B = 22, Wd = 320, H = 150, iw = Wd - L - R, ih = H - T - B;
    const x = (i) => L + (s.length === 1 ? iw / 2 : i / (s.length - 1) * iw), y = (v) => T + (hi - v) / (hi - lo) * ih;
    let g = `<line class="ax" x1="${L}" y1="${T}" x2="${L}" y2="${T + ih}"/><line class="ax" x1="${L}" y1="${T + ih}" x2="${Wd - R}" y2="${T + ih}"/>` +
      `<text class="yl" x="${L - 4}" y="${T + 4}" text-anchor="end">${d(hi)}</text><text class="yl" x="${L - 4}" y="${T + ih}" text-anchor="end">${d(lo)}</text>` +
      `<text class="xl" x="${L}" y="${H - 6}" text-anchor="start">${s[0].date.slice(5).replace("-", ".")}</text><text class="xl" x="${Wd - R}" y="${H - 6}" text-anchor="end">${s[s.length - 1].date.slice(5).replace("-", ".")}</text>`;
    if (bars) {
      const bw = Math.max(1.5, Math.min(14, iw / s.length * 0.7));
      g += s.map((p, i) => p.value === null ? "" : `<rect class="bar" x="${x(i) - bw / 2}" y="${y(Math.max(p.value, 0))}" width="${bw}" height="${Math.max(1, Math.abs(y(p.value) - y(0)))}"><title>${p.date} ${d(p.value)}${b.unit}</title></rect>`).join("");
    } else {
      let path = "", pen = false;
      s.forEach((p, i) => { if (p.value === null) { pen = false; return; } path += `${pen ? "L" : "M"}${x(i).toFixed(1)},${y(p.value).toFixed(1)}`; pen = true; });
      g += `<path class="ln" d="${path}"/>` + s.map((p, i) => p.value === null ? "" : `<circle class="pt" cx="${x(i).toFixed(1)}" cy="${y(p.value).toFixed(1)}" r="${s.length > 45 ? 1.4 : 3}"><title>${p.date} ${d(p.value)}${b.unit}</title></circle>`).join("");
    }
    return `<svg viewBox="0 0 ${Wd} ${H}" class="an-chart" role="img" aria-label="일별 변화">${g}</svg>` +
      `<p class="muted small">자료가 있는 ${vals.length}일 중 최고 ${d(Math.max(...vals.map(v => v.value)))}${b.unit}, 최저 ${d(Math.min(...vals.map(v => v.value)))}${b.unit}</p>`;
  }

  // ── CSV ─────────────────────────────────────────────
  $("anCsv").addEventListener("click", () => {
    if (!data) return;
    const q = (v) => `"${String(v).replace(/"/g, '""')}"`;
    const lines = [["지점", "코드", "ICAO", "구분", `${data.label} ${data.stat_label}(${data.unit})`, "자료수", "위도", "경도"].map(q).join(",")];
    for (const s of data.stations) lines.push([q(s.name), q(s.code), q(s.icao || ""), q(s.branch), s.value ?? "", s.count, s.lat, s.lon].join(","));
    const blob = new Blob(["﻿" + lines.join("\r\n")], {type: "text/csv;charset=utf-8"});
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `analysis_${data.element}_${data.stat}_${data.start}_${data.end}.csv`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  });

  // ── 이벤트 ──────────────────────────────────────────
  let timer = null;
  const later = () => { clearTimeout(timer); timer = setTimeout(run, 150); };
  form.element.addEventListener("change", () => { fillStats(); later(); });
  form.stat.addEventListener("change", later);
  modeInputs.forEach(r => r.addEventListener("change", () => { setMode(r.value); later(); }));
  [form.date, form.month, form.start, form.end].forEach(i => i.addEventListener("change", later));
  document.querySelectorAll("input[name=group]").forEach(c => c.addEventListener("change", later));
  [form.optGrad, form.optVal, form.optName].forEach(c => c.addEventListener("change", () => { if (data) { drawGradient(data.stations.filter(s => s.value !== null)); drawPoints(); } }));
  $("anRun").addEventListener("click", run);
  document.querySelectorAll("[data-quick]").forEach(b => b.addEventListener("click", () => {
    const k = b.dataset.quick;
    if (k === "last") { setMode("day"); form.date.value = cfg.last; }
    else if (k === "month") { const base = mode === "range" ? form.end.value : form.date.value; setMode("month"); form.month.value = (base || cfg.last).slice(0, 7); }
    else { setMode("range"); form.end.value = cfg.last; form.start.value = addDays(cfg.last, -(Number(k) - 1)); }
    later();
  }));

  fillStats();
  setMode("day");
  run();
})();
