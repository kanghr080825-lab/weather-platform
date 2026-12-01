/* AI기상모델(GraphCast) 예보 해석 보고서: 항목·예보시각을 바꾸면 graphcast:interp 에서 받아 오른쪽에 그린다. */
(function () {
  const card = document.getElementById("gcReport"), body = document.getElementById("gcReportBody");
  const varSel = document.getElementById("gcVar"), leadSel = document.getElementById("gcLead");
  if (!card || !body || !varSel || !leadSel) return;
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
  const memo = new Map();
  let want = "";
  const num = (v) => v === null || v === undefined ? "-" : Number(v).toFixed(1);
  const delta = (v, u) => v === null || v === undefined ? "-" : `${v > 0 ? "+" : ""}${Number(v).toFixed(1)}${u}`;

  function table(rows, r) {
    return `<table class="grid-table small sr-table"><tr><th>지역</th><th>평균</th><th>최저</th><th>최고</th>${r.has_delta ? "<th>24시간 변화</th>" : ""}</tr>${
      rows.map(x => `<tr><td>${esc(x.name)}</td><td><b>${num(x.mean)}</b></td><td>${num(x.min)}</td><td>${num(x.max)}</td>${
        r.has_delta ? `<td class="${x.delta24 > 0 ? "sr-up" : x.delta24 < 0 ? "sr-down" : ""}">${delta(x.delta24, "")}</td>` : ""}</tr>`).join("")}</table>`;
  }
  function render(r) {
    if (!r.available) { body.innerHTML = `<p class="muted">${esc((r.errors || []).join(" "))}</p>`; return; }
    const land = r.regions.filter(x => x.kind === "land"), sea = r.regions.filter(x => x.kind === "sea");
    body.innerHTML = `
      <p class="sr-when"><b>${esc(r.valid)}</b> · +${r.lead}시간 · 초기 ${esc(r.init)}</p>
      <div class="sr-kpis">
        <div><small>항목</small><b style="font-size:16px">${esc(r.label)}</b><span>${esc(r.unit)}</span></div>
        <div><small>한반도 평균</small><b>${num(r.whole && r.whole.mean)}</b><span>${esc(r.unit)}</span></div>
        <div><small>최저</small><b>${num(r.whole && r.whole.min)}</b><span>${esc(r.unit)}</span></div>
        <div><small>최고</small><b>${num(r.whole && r.whole.max)}</b><span>${esc(r.unit)}</span></div>
      </div>
      <h4>1. 예보 개황</h4><p class="sr-summary">${esc(r.summary)}</p>
      <h4>2. 지역별 ${esc(r.label)} (${esc(r.unit)})</h4>
      <p class="sr-sub">육상</p>${table(land, r)}
      <p class="sr-sub">해상</p>${table(sea, r)}
      <h4>3. 작전 참고</h4><ul class="sr-notes">${r.notes.map(n => `<li>${esc(n)}</li>`).join("")}</ul>
      <p class="sr-src">분석 자료: ${esc(r.source)}. 네 항목(기온·해면기압·풍속·6시간 강수)을 함께 계산해 만든 자동 해석입니다.</p>`;
    if (window.WxFeedback) WxFeedback.mount(body, {kind: "graphcast_report", ref: r.ref, summary: r.summary + "\n" + r.notes.join("\n")});
  }
  async function load() {
    const key = `${varSel.value}:${leadSel.value}`;
    want = key;
    if (memo.has(key)) { render(memo.get(key)); return; }
    body.classList.add("sr-loading");
    try {
      const res = await fetch(`${card.dataset.url}?var=${encodeURIComponent(varSel.value)}&lead=${encodeURIComponent(leadSel.value)}`,
        {credentials: "same-origin"});
      const r = await res.json();
      memo.set(key, r);
      if (want === key) render(r);
    } catch (e) {
      if (want === key) body.innerHTML = `<p class="muted">해석을 불러오지 못했습니다.</p>`;
    } finally {
      if (want === key) body.classList.remove("sr-loading");
    }
  }
  varSel.addEventListener("change", load);
  leadSel.addEventListener("change", load);
  load();
})();
