/* 기상실황 모니터링: 오른쪽 관측·예보 카드에 인터넷 관측(METAR)과 3일 예보(Open-Meteo)를 채운다.
 * - 처음에는 카드의 기본 지점(data-code), 지도에서 지점을 누르면(map.js 의 wx:station 이벤트) 그 지점을 불러온다.
 * - 그 비행장이 낸 METAR 만 '관측'으로 보인다. 없으면 '관측 자료 없음'을 밝히고 Open-Meteo 현재값을 '모델 추정'으로 보인다.
 * - 인터넷 조회가 안 되면 서버의 시연 자료를 그대로 두고 '인터넷 조회 실패'를 표시한다.
 */
(function () {
  const card = document.getElementById("obsCard");
  const box = document.getElementById("obsLive");
  if (!card || !box || !window.URLS || !URLS.live) return;
  const tag = document.getElementById("obsSrc");
  const firstCode = card.dataset.code;
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
  const num = (v, d) => {
    if (v === null || v === undefined || v === "") return "-";
    const n = Number(v);
    return (Math.abs(n) < 0.5 * Math.pow(10, -d) ? 0 : n).toFixed(d);   // -0.0 → 0.0
  };
  const vis = (m) => m === null || m === undefined ? "-" : (m >= 10000 ? "10km+" : `${m.toLocaleString()}m`);

  // 날씨 아이콘 (SVG, 48×48). 키는 서버(core/live_weather.py)의 WMO·SKY_ICON 과 같다
  const SUN = `<circle cx="24" cy="24" r="8.5" fill="#f6b40e"/><g stroke="#f6b40e" stroke-width="3" stroke-linecap="round">
    <path d="M24 6v5M24 37v5M6 24h5M37 24h5M11.3 11.3l3.5 3.5M33.2 33.2l3.5 3.5M11.3 36.7l3.5-3.5M33.2 14.8l3.5-3.5"/></g>`;
  const SUN_SM = `<g transform="translate(-5 -6) scale(.78)">${SUN}</g>`;
  const CLOUD = (y, fill, stroke) => `<path transform="translate(0 ${y})" d="M15 36h20a7.5 7.5 0 0 0 .6-15A10.5 10.5 0 0 0 15.4 19 8.5 8.5 0 0 0 15 36z"
    fill="${fill}" stroke="${stroke}" stroke-width="2" stroke-linejoin="round"/>`;
  const W_CLOUD = CLOUD(0, "#ffffff", "#8b9bb0"), G_CLOUD = CLOUD(-4, "#d7dee8", "#8b9bb0");
  const ICONS = {
    clear: SUN,
    mostly: SUN_SM + CLOUD(4, "#ffffff", "#8b9bb0"),
    partly: SUN_SM + W_CLOUD,
    cloudy: `<g transform="translate(6 -6) scale(.8)">${CLOUD(0, "#c9d2de", "#8b9bb0")}</g>` + W_CLOUD,
    overcast: `<g transform="translate(6 -6) scale(.8)">${CLOUD(0, "#aab6c5", "#7d8ea4")}</g>` + CLOUD(0, "#c3ccd8", "#7d8ea4"),
    fog: `<g stroke="#8b9bb0" stroke-width="3" stroke-linecap="round"><path d="M9 18h30M6 25h36M9 32h30M13 39h22"/></g>`,
    drizzle: G_CLOUD + `<g stroke="#2f7fe0" stroke-width="2.5" stroke-linecap="round"><path d="M19 37l-1 3M27 37l-1 3"/></g>`,
    rain: G_CLOUD + `<g stroke="#2f7fe0" stroke-width="3" stroke-linecap="round"><path d="M17 36l-2 6M24 36l-2 6M31 36l-2 6"/></g>`,
    snow: G_CLOUD + `<g fill="#5aa0f0"><circle cx="17" cy="39" r="2.2"/><circle cx="24" cy="42" r="2.2"/><circle cx="31" cy="39" r="2.2"/></g>`,
    thunder: CLOUD(-4, "#9aa8ba", "#6f8097") + `<path d="M25 30l-6 9h5l-2 7 8-10h-5l3-6z" fill="#f6b40e" stroke="#d99400" stroke-width="1"/>`,
    unknown: `<circle cx="24" cy="24" r="10" fill="none" stroke="#8b9bb0" stroke-width="2.5" stroke-dasharray="3 3"/>`,
  };
  const icon = (key, label, cls) => `<svg class="wx-ico ${cls || ""}" viewBox="0 0 48 48" role="img" aria-label="${esc(label)}"><title>${esc(label)}</title>${ICONS[key] || ICONS.unknown}</svg>`;

  function setTag(text, kind, title) {
    tag.hidden = false;
    tag.textContent = text;
    tag.title = title || "";
    tag.className = `tag live-tag ${kind}`;
  }

  function render(d) {
    const o = d.obs || d.model;
    const isObs = !!d.obs;
    let html;
    if (o) {
      const cig = o.cig_ft ? `${Number(o.cig_ft).toLocaleString()}ft` : (isObs ? "없음" : "-");
      html = `
        <div class="obs-now">${icon(o.icon, o.sky, "big")}
          <div><b class="obs-temp">${num(o.temp, 1)}<small>℃</small></b><span class="obs-sky">${esc(o.sky)}</span></div></div>
        <div class="obs-grid">
          <div><small>바람</small><b>${esc(o.wind)}</b></div>
          <div><small>시정</small><b>${vis(o.vis_m)}</b></div>
          <div><small>운고</small><b>${cig}</b></div>
          <div><small>습도</small><b>${num(o.hum, 0)}%</b></div>
          <div><small>이슬점</small><b>${num(o.dew, 1)}℃</b></div>
          <div><small>QNH</small><b>${o.qnh ? o.qnh + " hPa" : "-"}</b></div>
        </div>`;
    } else {
      html = `<p class="obs-meta">관측 자료 없음</p>`;
    }
    // 3일 예보: 오전·오후 아이콘(그 시간대 가장 궂은 날씨)과 최저/최고 기온만 보인다
    html += d.days.length ? `<div class="fc-days">${d.days.map(day => `
        <div class="fc-day live">
          <div class="fc-name"><b>${esc(day.name)}</b><small>${esc(day.date)}</small></div>
          <div class="fc-sky">${icon(day.am[1], "오전 " + day.am[0])}${icon(day.pm[1], "오후 " + day.pm[0])}</div>
          <div class="fc-temp"><span class="t-min">${num(day.min, 1)}°</span> / <span class="t-max">${num(day.max, 1)}°</span></div>
        </div>`).join("")}</div>` : `<p class="muted small">예보 자료 없음</p>`;
    html += `<p class="live-src">출처: ${isObs ? "METAR · Open-Meteo" : "Open-Meteo"}</p>`;
    box.innerHTML = html;
    // 관측 시각·지점 번호 같은 세부 내용은 꼬리표에 마우스를 올리면 보인다
    const id = d.gts ? `WMO ${d.wmo}` : (d.icao || d.code);
    setTag(isObs ? "실시간 관측" : "모델 추정", isObs ? "is-obs" : "is-model", isObs
      ? `${d.name} · ${id} · METAR 관측 ${o.time}${o.raw ? "\n" + o.raw : ""}`
      : `${d.name} · ${id} · 공개 관측 자료 없음. Open-Meteo 모델 현재 추정값 ${o ? o.time : ""}`);
  }

  // 카드의 상세 이동·More·AI 해석·지점 선택을 고른 지점에 맞춘다
  function retarget(d) {
    const detail = card.dataset.detail.replace("CODE", encodeURIComponent(d.code));
    card.dataset.href = detail;
    card.title = `클릭하면 ${d.name} 관측·예보 상세`;
    const more = card.querySelector(".dcard-head .more");
    if (more) more.href = detail;
    const ai = card.querySelector(".dcard-head .ai");
    if (ai) {
      const u = new URL(ai.getAttribute("href"), location.href);
      u.searchParams.set("q", `${d.name} 지금 관측과 3일 예보 요약해줘`);
      ai.setAttribute("href", u.pathname + u.search);
    }
    // 지점 목록(남한/북한 탭)에 없는 지점이면 '지도 선택' 임시 항목으로 보여 준다 (값이 비어 있어 제출되지 않는다)
    const sel = card.querySelector(".base-pick select");
    if (sel) {
      sel.querySelectorAll("option[data-map-pick]").forEach(o => o.remove());
      if ([...sel.options].some(o => o.value === d.code)) sel.value = d.code;
      else {
        const o = new Option(d.name, "", true, true);
        o.dataset.mapPick = "1"; o.disabled = true;
        sel.prepend(o);
      }
    }
  }

  let seq = 0;
  async function load(code, name) {
    const my = ++seq;
    box.classList.add("loading");
    try {
      const r = await fetch(`${URLS.live}?code=${encodeURIComponent(code)}`);
      if (!r.ok) throw new Error(String(r.status));
      const d = await r.json();
      if (my !== seq) return;
      if (!d.obs && !d.model && !(d.days || []).length) throw new Error((d.errors || []).join(", ") || "자료 없음");
      render(d);
      retarget(d);
    } catch (e) {
      if (my !== seq) return;
      if (code === firstCode) {
        setTag("인터넷 조회 실패 · 시연 자료", "is-fail");   // 서버가 그린 시연 자료를 그대로 둔다
      } else {
        box.innerHTML = `<p class="obs-meta"><b>${esc(name || code)}</b> · 인터넷 조회 실패. 잠시 뒤 지점을 다시 눌러 주세요.</p>`;
        setTag("인터넷 조회 실패", "is-fail");
      }
    } finally {
      if (my === seq) box.classList.remove("loading");
    }
  }

  window.addEventListener("wx:station", (ev) => load(ev.detail.code, ev.detail.name));
  if (firstCode) load(firstCode);
})();
