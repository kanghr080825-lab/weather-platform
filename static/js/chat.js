/* 대화형 UI (설계서 6.4): 근거 카드, 실행 로그 펼치기, 지도 보기, 검토 요청, 보고서 링크 */
(function () {
  const log = document.getElementById("chatLog");
  const form = document.getElementById("askForm");
  const input = document.getElementById("question");
  const btn = document.getElementById("sendBtn");
  const conf = JSON.parse(document.getElementById("confLabel").textContent);
  const csrf = form.querySelector("[name=csrfmiddlewaretoken]").value;
  const knowledgeResult = log.hasAttribute("data-knowledge-result");
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
  const GRADE = {"가능": "GO", "가": "GO", "제한": "LIMITED", "불가": "NOGO", "판단불가": "UNKNOWN"};

  function bubble(m) {
    const div = document.createElement("div");
    div.className = `msg msg-${m.role}`;
    if (m.role === "user") {
      div.innerHTML = `<div class="msg-body">${esc(m.content)}</div>`;
    } else {
      const tables = (m.tables || []).map(t => `<details class="tbl" open><summary>${esc(t.title)}</summary>
        <table class="grid-table small"><tr>${t.headers.map(h => `<th>${esc(h)}</th>`).join("")}</tr>
        ${t.rows.map(r => `<tr>${r.map(c => GRADE[c] ? `<td><span class="pill g-${GRADE[c]}">${esc(c)}</span></td>` : `<td>${esc(c)}</td>`).join("")}</tr>`).join("")}
        </table></details>`).join("");
      const sources = m.evidence || [];
      const evidenceLinks = (kind) => sources.map((e, i) => {
        if (kind && (e.kind === "PDF") !== (kind === "pdf")) return "";
        return `<a class="ev-card" href="${esc(e.url || "#")}" title="${esc(e.detail)}">
        <span class="ev-no">${i + 1}</span><span class="ev-kind">${esc(e.kind)}</span>
        <span class="ev-title">${esc(e.title)}</span><span class="ev-time">${esc(e.time)}</span></a>`;
      }).join("");
      function answerPart(text, title = "", table = "", links = "") {
        return `<div class="answer-part">
          ${title ? `<h3>${esc(title)}</h3>` : ""}
          <div class="msg-body pre">${esc(text)}</div>
          ${table}
          ${links ? `<div class="ev-list"><div class="muted small">${title ? "출처" : `근거 자료 ${sources.length}건`}</div>${links}</div>` : ""}
        </div>`;
      }
      const documentMarker = "\n\n■ 문서 근거\n";
      const weatherMarker = "■ 기상자료\n";
      const boundary = m.content.indexOf(documentMarker);
      const answer = knowledgeResult && m.content.startsWith(weatherMarker) && boundary !== -1
        ? answerPart(m.content.slice(weatherMarker.length, boundary), "기상자료", tables, evidenceLinks("weather"))
          + answerPart(m.content.slice(boundary + documentMarker.length), "문서 근거", "", evidenceLinks("pdf"))
        : answerPart(m.content, "", tables, evidenceLinks());
      const trace = (m.trace || []).map(t => `<li><b>${esc(t.step)}</b> <span class="muted">${t.ms}ms</span>
        <code>${esc(JSON.stringify(t.detail))}</code></li>`).join("");
      div.innerHTML = `
        <div class="msg-meta"><span class="badge conf-${esc(m.confidence)}">신뢰도 ${esc(conf[m.confidence] || m.confidence)}</span>
          <span class="badge unreviewed">예보관 미검토</span><span class="muted small">${esc(m.backend)} · ${m.elapsed_ms ?? "-"}ms</span></div>
        ${answer}
        <details class="trace"><summary>에이전트 수행 단계 (${(m.trace || []).length})</summary><ol>${trace}</ol></details>
        <div class="btns">
          ${m.map_link ? `<a class="btn" href="${esc(m.map_link)}">지도 보기</a>` : ""}
          ${m.draft_link ? `<a class="btn" href="${esc(m.draft_link)}">보고서 초안 열기</a>` : ""}
          ${m.id ? `<button class="btn review-btn" data-id="${m.id}">예보관 검토 요청</button>` : ""}
        </div>`;
    }
    log.appendChild(div);
    // 예보관 평가 👍/👎: 저장된 AI 답변(번호가 있는 것)마다 붙인다 (static/js/feedback.js)
    if (m.role !== "user" && m.id && window.WxFeedback) WxFeedback.mount(div, {kind: "answer", ref: `msg:${m.id}`, summary: m.content});
    log.scrollTop = log.scrollHeight;
    return div;
  }

  async function ask(q) {
    if (!knowledgeResult) bubble({role: "user", content: q});
    const wait = document.createElement("div");
    wait.className = "msg msg-assistant waiting";
    wait.textContent = "질의 분석 → 에이전트 실행 중…";
    log.appendChild(wait);
    btn.disabled = true;
    try {
      const headers = {"Content-Type": "application/json", "X-CSRFToken": csrf};
      if (knowledgeResult) headers.Accept = "application/x-ndjson";
      const r = await fetch(URLS.ask, {method: "POST", headers,
        body: JSON.stringify({question: q})});
      const data = r.ok && r.headers.get("Content-Type")?.includes("application/x-ndjson")
        ? await readAnswer(r.body, wait) : await r.json();
      wait.remove();
      if (!r.ok) throw new Error(data.error || r.statusText);
      bubble(data);
    } catch (e) {
      wait.remove();
      bubble({role: "assistant", content: "오류: " + e.message, confidence: "low", backend: "error", evidence: [], trace: []});
    } finally {
      btn.disabled = false;
    }
  }

  async function readAnswer(body, wait) {
    const reader = body.getReader();
    const decoder = new TextDecoder();
    let pending = "";
    let preview = "";
    try {
      while (true) {
        const {value, done} = await reader.read();
        if (done) break;
        pending += decoder.decode(value, {stream: true});
        const lines = pending.split("\n");
        pending = lines.pop();
        for (const line of lines) {
          if (!line.trim()) continue;
          const {event, data} = JSON.parse(line);
          if (event === "result") return data;
          if (event === "delta") {
            preview += data;
            wait.classList.remove("waiting");
            wait.classList.add("msg-body", "pre");
            wait.textContent = preview;
            log.scrollTop = log.scrollHeight;
          }
        }
      }
      throw new Error("답변 연결이 완료 전에 끊겼습니다. 다시 질문해 주세요.");
    } finally {
      reader.releaseLock();
    }
  }

  log.addEventListener("click", async (ev) => {
    const b = ev.target.closest(".review-btn");
    if (!b) return;
    b.disabled = true;
    const r = await fetch(URLS.review.replace(/0$/, b.dataset.id), {method: "POST", headers: {"X-CSRFToken": csrf}});
    const data = await r.json();
    b.outerHTML = `<a class="btn primary" href="${esc(data.url)}">검토 요청됨 → 보기</a>`;
  });
  form.addEventListener("submit", (ev) => {
    ev.preventDefault();
    const q = input.value.trim();
    if (!q) return;
    input.value = "";
    ask(q);
  });
  input.addEventListener("keydown", (ev) => { if (ev.key === "Enter" && !ev.shiftKey) { ev.preventDefault(); form.requestSubmit(); } });
  document.querySelectorAll(".chip").forEach(c => c.onclick = () => ask(c.textContent));
  const initialMessages = document.getElementById("initialMessages");
  if (initialMessages) JSON.parse(initialMessages.textContent).forEach(bubble);
  if (window.AUTO_ASK && input.value.trim()) { const q = input.value.trim(); input.value = ""; ask(q); }
})();
