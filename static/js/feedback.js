/* AI 해석 평가 부품: 예보관이 해석마다 👍 좋아요 / 👎 나빠요를 누른다 (core:api_feedback 에 저장).
 * 사용: WxFeedback.mount(넣을 요소, {kind: "sat_report", ref: "고유 키", summary: "평가 당시 해석 문장"})
 * 같은 버튼을 다시 누르면 평가를 취소한다. 모인 평가는 관리 화면(AI 해석 평가)에서 보고 해석 개선·강화학습 자료로 쓴다.
 */
window.WxFeedback = (function () {
  const URL_ = document.querySelector('meta[name="wx-feedback-url"]')?.content;
  const token = () => document.querySelector('meta[name="csrf-token"]')?.content || "";
  const THUMB = (down) => `<svg viewBox="0 0 24 24" aria-hidden="true" class="fb-ico${down ? " down" : ""}"><path d="M7 10v11H3V10h4zm2 11h8.3a2 2 0 0 0 2-1.6l1.4-7A2 2 0 0 0 18.7 10H14l.7-4.4A2 2 0 0 0 12.8 3L9 10v11z" fill="currentColor"/></svg>`;

  function paint(box, s) {
    box.querySelectorAll("button").forEach(b => {
      const r = Number(b.dataset.rating);
      b.setAttribute("aria-pressed", String(s.mine === r));
      b.querySelector("span").textContent = r === 1 ? s.up : s.down;
    });
  }

  function mount(host, opts) {
    if (!host || !URL_ || !opts || !opts.kind || !opts.ref) return;
    let box = host.querySelector(":scope > .wx-feedback");
    if (!box) {
      box = document.createElement("div");
      box.className = "wx-feedback";
      box.innerHTML = `<span class="fb-q">이 해석이 맞나요?</span>
        <button type="button" data-rating="1" aria-pressed="false" title="좋아요 — 해석이 정확합니다">${THUMB(false)}<span>0</span></button>
        <button type="button" data-rating="-1" aria-pressed="false" title="나빠요 — 해석이 틀리거나 부족합니다">${THUMB(true)}<span>0</span></button>
        <small class="fb-note">예보관 평가는 AI 해석 개선(강화학습)에 쓰입니다</small>`;
      host.appendChild(box);
    }
    box.dataset.kind = opts.kind;
    box.dataset.ref = opts.ref;
    const q = `?kind=${encodeURIComponent(opts.kind)}&ref=${encodeURIComponent(opts.ref)}`;
    fetch(URL_ + q, {credentials: "same-origin"}).then(r => r.json()).then(s => { if (box.dataset.ref === opts.ref) paint(box, s); }).catch(() => {});
    box.querySelectorAll("button").forEach(b => {
      b.onclick = async () => {
        const r = Number(b.dataset.rating);
        const rating = b.getAttribute("aria-pressed") === "true" ? 0 : r;     // 같은 버튼 다시 누르면 취소
        box.classList.add("busy");
        try {
          const res = await fetch(URL_, {method: "POST", credentials: "same-origin",
            headers: {"Content-Type": "application/json", "X-CSRFToken": token()},
            body: JSON.stringify({kind: opts.kind, ref: opts.ref, rating, summary: (opts.summary || "").slice(0, 4000)})});
          if (res.ok) paint(box, await res.json());
        } finally {
          box.classList.remove("busy");
        }
      };
    });
  }
  return {mount};
})();
