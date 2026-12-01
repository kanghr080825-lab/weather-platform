/* 기상GPT 대화형 화면.
 * - 질문을 assistant:api_chat 으로 보내고, 서버가 한 줄씩(NDJSON) 보내는 이벤트로 답변을 그린다.
 *   route(문서/기상) → sources(근거) → delta(답변 조각)… → done(저장 번호·신뢰도)  /  기상: message → done
 * - 대화 내용은 이 탭의 sessionStorage 에 남겨 새로고침해도 이어진다. 이전 대화 몇 개를 함께 보내 후속 질문을 이해한다.
 * - 답변의 [1] 같은 근거 번호는 작은 동그라미 링크로 바꾸고, 근거·표·세부 내용은 접어 둔다.
 */
(function () {
  const log = document.getElementById("chatLog");
  const form = document.getElementById("gptForm");
  const input = document.getElementById("gptInput");
  const sendBtn = document.getElementById("gptSend");
  const hero = document.getElementById("gptHero");
  if (!log || !form) return;
  const csrf = form.querySelector("[name=csrfmiddlewaretoken]").value;
  const conf = JSON.parse(document.getElementById("confLabel").textContent);
  const initialQ = JSON.parse(document.getElementById("gptInitial").textContent || '""');
  const STORE = "wx-gpt-thread-v1";
  const GRADE = {"가": "GO", "제한": "LIMITED", "불가": "NOGO", "판단불가": "UNKNOWN"};
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
  let thread = [];          // [{role, content, sources?, message?, done?}]
  let busy = null;          // 진행 중인 요청의 AbortController

  // ── 저장 ──
  function save() {
    try { sessionStorage.setItem(STORE, JSON.stringify(thread.slice(-30))); } catch (e) { /* 저장 못 해도 화면은 그대로 */ }
  }
  function load() {
    try { return JSON.parse(sessionStorage.getItem(STORE) || "[]"); } catch (e) { return []; }
  }

  // ── 짧은 마크다운(목록·굵게·제목·코드·표) + 근거 번호 ──
  function inline(s, sources) {
    return s.replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
      .replace(/`([^`]+)`/g, "<code>$1</code>")
      .replace(/\[(\d{1,2})\]/g, (m, n) => {
        const src = (sources || [])[Number(n) - 1];
        if (!src) return "";
        return `<sup class="cite"><a href="${esc(src.url)}" target="_blank" rel="noopener" title="${esc(src.title)}${src.page ? " · " + src.page + "쪽" : ""}">${n}</a></sup>`;
      });
  }
  function md(text, sources) {
    const out = [];
    let list = null, para = [], table = [];
    const flushPara = () => { if (para.length) { out.push(`<p>${inline(para.join("<br>"), sources)}</p>`); para = []; } };
    const flushList = () => { if (list) { out.push(`<${list.tag}>${list.items.map(i => `<li>${inline(i, sources)}</li>`).join("")}</${list.tag}>`); list = null; } };
    const flushTable = () => {
      if (!table.length) return;
      const rows = table.filter(r => !/^\|?\s*:?-{2,}/.test(r)).map(r => r.replace(/^\||\|$/g, "").split("|").map(c => c.trim()));
      out.push(`<div class="gpt-tbl"><table class="grid-table small"><tr>${rows[0].map(c => `<th>${inline(c, sources)}</th>`).join("")}</tr>${
        rows.slice(1).map(r => `<tr>${r.map(c => `<td>${inline(c, sources)}</td>`).join("")}</tr>`).join("")}</table></div>`);
      table = [];
    };
    for (const raw of esc(text).replace(/\r/g, "").split("\n")) {
      const line = raw.replace(/\s+$/, "");
      let m;
      if (/^\s*\|.*\|\s*$/.test(line)) { flushPara(); flushList(); table.push(line.trim()); continue; }
      flushTable();
      if ((m = line.match(/^\s*(?:[-*•])\s+(.*)$/))) {
        flushPara();
        if (!list || list.tag !== "ul") { flushList(); list = {tag: "ul", items: []}; }
        list.items.push(m[1]);
      } else if ((m = line.match(/^\s*\d+[.)]\s+(.*)$/))) {
        flushPara();
        if (!list || list.tag !== "ol") { flushList(); list = {tag: "ol", items: []}; }
        list.items.push(m[1]);
      } else if ((m = line.match(/^#{1,4}\s+(.*)$/))) {
        flushPara(); flushList(); out.push(`<h4>${inline(m[1], sources)}</h4>`);
      } else if (!line.trim()) {
        flushPara(); flushList();
      } else {
        flushList(); para.push(line.trim());
      }
    }
    flushTable(); flushPara(); flushList();
    return out.join("");
  }

  // ── 말풍선 ──
  function scrollDown() { window.scrollTo({top: document.body.scrollHeight, behavior: "smooth"}); }
  function userBubble(text) {
    const div = document.createElement("div");
    div.className = "gpt-msg user";
    div.textContent = text;
    log.appendChild(div);
    return div;
  }
  function aiBubble() {
    const div = document.createElement("div");
    div.className = "gpt-msg ai";
    div.innerHTML = `<div class="gpt-avatar" aria-hidden="true">AI</div>
      <div class="gpt-main"><div class="gpt-body"><span class="gpt-typing" aria-label="답변 준비 중"><i></i><i></i><i></i></span></div>
      <div class="gpt-extra"></div></div>`;
    log.appendChild(div);
    return div;
  }

  function sourcesBlock(sources) {
    if (!sources || !sources.length) return "";
    return `<details class="gpt-sources"><summary>근거 문서 ${sources.length}건</summary><ol>${sources.map(s => `
      <li><a href="${esc(s.url)}" target="_blank" rel="noopener">${esc(s.title)}${s.page ? ` · ${esc(s.page)}쪽` : ""}</a>
      ${s.snippet ? `<p>${esc(s.snippet)}</p>` : ""}</li>`).join("")}</ol></details>`;
  }
  function evidenceBlock(ev) {
    if (!ev || !ev.length) return "";
    return `<details class="gpt-sources"><summary>근거 자료 ${ev.length}건</summary><ol>${ev.map(e => `
      <li><a href="${esc(e.url || "#")}">${esc(e.kind)} · ${esc(e.title)}</a> <span class="muted">${esc(e.time)}</span></li>`).join("")}</ol></details>`;
  }
  function tablesBlock(tables) {
    return (tables || []).map(t => `<details class="gpt-table"><summary>표 · ${esc(t.title)}</summary>
      <div class="gpt-tbl"><table class="grid-table small"><tr>${t.headers.map(h => `<th>${esc(h)}</th>`).join("")}</tr>
      ${t.rows.map(r => `<tr>${r.map(c => GRADE[c] ? `<td><span class="pill g-${GRADE[c]}">${esc(c)}</span></td>` : `<td>${esc(c)}</td>`).join("")}</tr>`).join("")}
      </table></div></details>`).join("");
  }
  // 기상 질문(오케스트레이터) 답변: '■ 요약' 줄은 목록으로, '- 세부' 줄은 접고, '※ 확인 필요' 는 작은 안내로
  function weatherHtml(content) {
    const sections = [];
    const docMark = "\n\n■ 문서 근거\n";
    if (content.startsWith("■ 기상자료\n") && content.includes(docMark)) {
      const i = content.indexOf(docMark);
      sections.push(["기상자료", content.slice("■ 기상자료\n".length, i)], ["문서 근거", content.slice(i + docMark.length)]);
    } else sections.push(["", content]);
    return sections.map(([title, body]) => {
      const heads = [], details = [], notes = [], rest = [];
      body.split("\n").forEach(l => {
        if (l.startsWith("■ ")) heads.push(l.slice(2));
        else if (/^\s+- /.test(l)) details.push(l.replace(/^\s+- /, ""));
        else if (l.startsWith("※")) notes.push(l);
        else if (l.trim()) rest.push(l);
      });
      return `${title ? `<h4>${esc(title)}</h4>` : ""}
        ${rest.length ? md(rest.join("\n")) : ""}
        ${heads.length ? `<ul>${heads.map(h => `<li>${esc(h)}</li>`).join("")}</ul>` : ""}
        ${details.length ? `<details class="gpt-detail"><summary>세부 내용 ${details.length}건</summary><ul>${details.map(d => `<li>${esc(d)}</li>`).join("")}</ul></details>` : ""}
        ${notes.map(n => `<p class="gpt-note">${esc(n)}</p>`).join("")}`;
    }).join("");
  }

  function metaLine(info) {
    if (!info) return "";
    const sec = info.elapsed_ms ? `${(info.elapsed_ms / 1000).toFixed(1)}초` : "";
    return `<div class="gpt-meta"><span class="badge conf-${esc(info.confidence)}">신뢰도 ${esc(conf[info.confidence] || info.confidence || "-")}</span>
      <span class="badge unreviewed">예보관 미검토</span><span>${esc(info.backend || "")}${sec ? " · " + sec : ""}</span>
      ${info.id ? `<button type="button" class="linkbtn review-btn" data-id="${info.id}">예보관 검토 요청</button>` : ""}
      <button type="button" class="linkbtn copy-btn">복사</button></div>`;
  }

  // 저장된 대화 항목 하나를 그린다 (복원·완료 때 공통)
  function paint(div, item) {
    const body = div.querySelector(".gpt-body"), extra = div.querySelector(".gpt-extra");
    if (item.message) {
      const m = item.message;
      body.innerHTML = weatherHtml(m.content || "");
      extra.innerHTML = tablesBlock(m.tables) + evidenceBlock(m.evidence) +
        `<div class="gpt-links">${m.map_link ? `<a class="btn" href="${esc(m.map_link)}">지도에서 보기</a>` : ""}${
          m.draft_link ? `<a class="btn" href="${esc(m.draft_link)}">보고서 초안 열기</a>` : ""}</div>` + metaLine(item.done);
    } else {
      body.innerHTML = md(item.content || "", item.sources) || (item.error ? "" : `<p class="muted">답변이 비어 있습니다.</p>`);
      extra.innerHTML = sourcesBlock(item.sources) + metaLine(item.done);
    }
    if (item.error) body.innerHTML += `<p class="gpt-err">${esc(item.error)} <button type="button" class="linkbtn retry-btn">다시 묻기</button></p>`;
  }

  function setBusy(on) {
    sendBtn.classList.toggle("stop", on);
    sendBtn.setAttribute("aria-label", on ? "답변 멈추기" : "보내기");
    sendBtn.innerHTML = on ? '<span class="gpt-stop-ico"></span>' : sendIcon;
  }
  const sendIcon = sendBtn.innerHTML;

  async function ask(q) {
    q = q.trim();
    if (!q || busy) return;
    if (hero) hero.hidden = true;
    const history = thread.filter(t => !t.error).slice(-6).map(t => ({role: t.role,
      content: t.role === "assistant" ? (t.message ? t.message.content : t.content) : t.content}));
    thread.push({role: "user", content: q});
    userBubble(q);
    const item = {role: "assistant", content: "", sources: [], q};
    thread.push(item);
    const div = aiBubble();
    const body = div.querySelector(".gpt-body");
    scrollDown();
    busy = new AbortController();
    setBusy(true);
    let raf = 0;
    const repaint = () => { raf = 0; body.innerHTML = md(item.content, item.sources) + '<span class="gpt-cursor"></span>'; };
    try {
      const r = await fetch(URLS.chat, {method: "POST", signal: busy.signal,
        headers: {"Content-Type": "application/json", "X-CSRFToken": csrf},
        body: JSON.stringify({question: q, history})});
      if (!r.ok || !r.body) {
        let msg = r.statusText;
        try { msg = (await r.json()).error || msg; } catch (e) { /* 본문 없음 */ }
        throw new Error(msg || "요청 실패");
      }
      const reader = r.body.getReader(), dec = new TextDecoder();
      let buf = "";
      for (;;) {
        const {value, done} = await reader.read();
        if (done) break;
        buf += dec.decode(value, {stream: true});
        let nl;
        while ((nl = buf.indexOf("\n")) >= 0) {
          const line = buf.slice(0, nl).trim();
          buf = buf.slice(nl + 1);
          if (!line) continue;
          const ev = JSON.parse(line);
          if (ev.t === "sources") item.sources = ev.items;
          else if (ev.t === "delta") { item.content += ev.text; if (!raf) raf = requestAnimationFrame(repaint); }
          else if (ev.t === "message") item.message = ev.message;
          else if (ev.t === "done") item.done = ev;
          else if (ev.t === "error") item.error = ev.message;
        }
      }
    } catch (e) {
      item.error = e.name === "AbortError" ? "답변을 멈췄습니다." : `답변을 불러오지 못했습니다 (${e.message}).`;
    } finally {
      if (raf) cancelAnimationFrame(raf);
      busy = null;
      setBusy(false);
      paint(div, item);
      save();
      input.focus();
    }
  }

  // ── 입력·버튼 ──
  function autoSize() { input.style.height = "auto"; input.style.height = Math.min(input.scrollHeight, 200) + "px"; }
  input.addEventListener("input", autoSize);
  input.addEventListener("keydown", (ev) => {
    if (ev.key === "Enter" && !ev.shiftKey && !ev.isComposing) { ev.preventDefault(); form.requestSubmit(); }
  });
  form.addEventListener("submit", (ev) => {
    ev.preventDefault();
    if (busy) { busy.abort(); return; }
    const q = input.value;
    input.value = ""; autoSize();
    ask(q);
  });
  document.querySelectorAll(".gpt-ex").forEach(b => b.addEventListener("click", () => ask(b.textContent)));
  document.getElementById("gptNew").addEventListener("click", () => {
    if (busy) busy.abort();
    thread = []; save();
    log.querySelectorAll(".gpt-msg").forEach(n => n.remove());
    if (hero) hero.hidden = false;
    input.focus();
  });
  log.addEventListener("click", async (ev) => {
    const review = ev.target.closest(".review-btn");
    if (review) {
      review.disabled = true;
      const r = await fetch(URLS.review.replace(/0$/, review.dataset.id), {method: "POST", headers: {"X-CSRFToken": csrf}});
      const data = await r.json();
      review.outerHTML = `<a class="linkbtn" href="${esc(data.url)}">검토 요청됨 → 보기</a>`;
      return;
    }
    const copy = ev.target.closest(".copy-btn");
    if (copy) {
      const text = copy.closest(".gpt-main").querySelector(".gpt-body").innerText;
      try { await navigator.clipboard.writeText(text); copy.textContent = "복사됨"; } catch (e) { copy.textContent = "복사 실패"; }
      return;
    }
    const retry = ev.target.closest(".retry-btn");
    if (retry) {
      const idx = [...log.querySelectorAll(".gpt-msg.ai")].indexOf(retry.closest(".gpt-msg"));
      const failed = thread.filter(t => t.role === "assistant")[idx];
      if (failed && failed.q) ask(failed.q);
    }
  });

  // ── 시작: 주소에 질문이 있으면 새 대화로 바로 묻고, 없으면 이 탭의 이전 대화를 이어서 보여 준다 ──
  if (initialQ) {
    thread = [];
    save();
    history.replaceState(null, "", URLS.search + "?ask=1");   // 새로고침 때 같은 질문을 다시 보내지 않게
    ask(initialQ);
  } else {
    thread = load();
    if (thread.length && hero) hero.hidden = true;
    thread.forEach(t => {
      if (t.role === "user") userBubble(t.content);
      else paint(aiBubble(), t);
    });
    input.focus();
  }
})();
