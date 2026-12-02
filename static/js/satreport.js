/* 위성영상 분석 보고서: 보이는 프레임이 바뀌면(viewer.js 의 wx:frame) 그 시각의 보고서를 받아 그린다.
 * 보고서 계산은 서버(imagery/sat_report.py)가 같은 시각 히마와리 적외 영상으로 한다. 받은 보고서는 프레임별로 기억한다.
 */
(function () {
  const card = document.getElementById("satReport");
  const body = document.getElementById("satReportBody");
  if (!card || !body) return;
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
  const memo = new Map();
  let want = null, timer = null;
  const CAT = {"맑음": "clear", "구름조금": "partly", "구름많음": "mostly", "흐림": "overcast"};
  const delta = (d) => d === null || d === undefined ? "-" : (d > 0 ? `+${d}` : `${d}`) + "%p";

  function table(rows, trend) {
    return `<table class="grid-table small sr-table"><tr><th>지역</th><th>운량</th><th>중·상층운</th><th>상층운</th>${trend ? "<th>3시간 변화</th>" : ""}<th>판정</th></tr>${
      rows.map(r => `<tr><td>${esc(r.name)}</td><td><b>${r.cloud}%</b></td><td>${r.mid}%</td><td>${r.high}%</td>${
        trend ? `<td class="${r.delta3h > 0 ? "sr-up" : r.delta3h < 0 ? "sr-down" : ""}">${delta(r.delta3h)}</td>` : ""}<td><span class="sr-cat sr-${CAT[r.category] || "partly"}">${esc(r.category)}</span>${
        r.deep >= 1 ? ' <span class="sr-cat sr-deep" title="구름꼭대기 -50℃ 이하">대류운</span>' : ""}</td></tr>`).join("")}</table>`;
  }

  function render(rep) {
    if (!rep.available) {
      body.innerHTML = `<p class="muted">${esc((rep.errors || []).join(" ") || "분석할 수 없습니다.")}</p>`;
      return;
    }
    const m = rep.motion;
    const moveText = m ? (m.reliable ? `${esc(m.dir)}쪽으로 약 ${m.kt}kt` : "추정 불확실") : "자료 없음";
    const land = rep.regions.filter(r => r.kind === "land"), sea = rep.regions.filter(r => r.kind === "sea");
    body.innerHTML = `
      <p class="sr-when"><b>${esc(rep.time_kst)} KST</b> · 한반도 및 주변 해역</p>
      <div class="sr-kpis">
        <div><small>전역 운량</small><b>${rep.whole.cloud}%</b><span>${esc(rep.whole.category)}</span></div>
        <div><small>중·상층운</small><b>${rep.whole.mid}%</b><span>-20℃ 미만</span></div>
        <div><small>최저 구름꼭대기</small><b>${Math.round(rep.whole.min)}℃</b><span>가장 높은 구름</span></div>
        <div><small>구름대 이동</small><b>${m && m.reliable ? m.kt + "kt" : "-"}</b><span>${m && m.reliable ? esc(m.dir) + "쪽" : esc(moveText)}</span></div>
      </div>
      <h4>1. 개황</h4>
      <p class="sr-summary">${esc(rep.summary)}</p>
      <h4>2. 지역별 구름</h4>
      <p class="sr-sub">육상</p>${table(land, rep.trend)}
      <p class="sr-sub">해상</p>${table(sea, rep.trend)}
      <h4>3. 구름 이동</h4>
      <p>${m ? (m.reliable ? `최근 1시간 동안 구름대가 <b>${esc(m.dir)}쪽(${m.dir_deg}°)</b>으로 약 <b>${m.kt}kt</b> 움직였습니다.${
        m.check_3h ? ` 3시간 변화(${esc(m.check_3h.dir)}쪽 ${m.check_3h.kt}kt)와도 방향이 비슷합니다.` : ""}`
        : "구름이 생기고 사라지는 변화가 커서 이동 방향·속도를 믿을 만하게 잴 수 없습니다.") : "이전 영상을 받지 못해 이동을 계산하지 못했습니다."}</p>
      <h4>4. 작전 참고</h4>
      <ul class="sr-notes">${rep.notes.map(n => `<li>${esc(n)}</li>`).join("")}</ul>
      <p class="sr-src">분석 자료: ${esc(rep.source)} (${esc(rep.time_utc)}). 기준: ${esc(rep.thresholds)}. ${String(want).startsWith("ts:") ? "화면 영상과 같은 자료의 밝기온도로 계산한 자동 분석입니다." : "색을 온도로 바꿔 계산한 자동 분석이며, 화면의 천리안(GK2A) 영상과 같은 시각의 다른 위성 자료입니다."}</p>`;
    // 예보관 평가 👍/👎 (해석 개선·강화학습 자료)
    if (window.WxFeedback) WxFeedback.mount(body, {kind: "sat_report", ref: `sat:${rep.time_utc}`, summary: rep.summary + "\n" + rep.notes.join("\n")});
  }

  async function load(id) {
    want = id;
    if (memo.has(id)) { render(memo.get(id)); return; }
    body.classList.add("sr-loading");
    try {
      const q = String(id).startsWith("ts:") ? `ts=${String(id).slice(3)}` : `frame=${encodeURIComponent(id)}`;
      const r = await fetch(`${card.dataset.url}?${q}`);
      const rep = await r.json();
      memo.set(id, rep);
      if (want === id) render(rep);
    } catch (e) {
      if (want === id) body.innerHTML = `<p class="muted">분석 보고서를 불러오지 못했습니다. 잠시 뒤 다시 시도해 주세요.</p>`;
    } finally {
      if (want === id) body.classList.remove("sr-loading");
    }
  }

  // 재생 중에는 프레임이 빨리 바뀌므로 멈춘 프레임만 불러온다
  window.addEventListener("wx:frame", (ev) => {
    clearTimeout(timer);
    timer = setTimeout(() => load(ev.detail.id), 600);
  });
  const first = document.querySelector(".frame.on");
  if (first) load(first.dataset.id);
  else if (window.WX_LAST_FRAME) load(window.WX_LAST_FRAME);
})();
