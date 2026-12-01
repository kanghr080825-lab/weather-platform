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

  // 날씨 아이콘 (SVG, 48×48): static/js/wxicons.js 를 지도(map.js)와 같이 쓴다
  const ICONS = window.WxIcons || {unknown: ""};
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
      // 운고: METAR 값이 있으면 그대로, 모델·시연은 하층운량·기온-이슬점으로 추정한 값(추정 표시). 구름이 없으면 '없음'
      const cig = o.cig_ft ? `${Number(o.cig_ft).toLocaleString()}ft${o.cig_est && !isObs ? "<small> 추정</small>" : ""}` : "없음";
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
    // 5일 예보: 오전·오후 아이콘(그 시간대 가장 궂은 날씨)과 오전·오후 강수확률, 최저/최고 기온
    const pop = (v) => v === null || v === undefined ? "-" : `${Math.round(v)}%`;
    // 한 줄에 하루: 날짜 | 오전(아이콘·강수확률) | 오후 | 최저/최고. 오전·오후 머리글은 맨 위에 한 번만
    const half = (lab, w, p) => `<div class="fc-half">${icon(w[1], `${lab} ${w[0]}`)}
      <span class="fc-pop${p >= 60 ? " hi" : p >= 30 ? " mid" : ""}" title="${lab} 강수확률">${pop(p)}</span></div>`;
    html += d.days.length ? `<div class="fc-days fc5">
        <div class="fc5-head"><span></span><span>오전</span><span>오후</span><span>최저 / 최고</span></div>${d.days.map(day => `
        <div class="fc-day fc5-row">
          <div class="fc-name"><b>${esc(day.name)}</b><small>${esc(day.date)}</small></div>
          ${half("오전", day.am, day.am_pop)}${half("오후", day.pm, day.pm_pop)}
          <div class="fc-temp"><span class="t-min">${num(day.min, 1)}°</span> / <span class="t-max">${num(day.max, 1)}°</span></div>
        </div>`).join("")}</div>` : `<p class="muted small">예보 자료 없음</p>`;
    box.innerHTML = html;   // 출처·자료 종류는 카드 꼬리표(실시간 관측·모델 추정·시연 자료)에 마우스를 올리면 보인다
    // 관측 시각·지점 번호 같은 세부 내용은 꼬리표에 마우스를 올리면 보인다
    const id = d.gts ? `WMO ${d.wmo}` : (d.icao || d.code);
    if (d.demo) { setTag("시연 자료", "is-model", `${d.name} · 인터넷 조회가 안 되어 시연 자료로 채웠습니다`); return; }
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
