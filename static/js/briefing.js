/* 일일 기상 브리핑 편집기.
 * - 칸 편집: 칸을 눌러 고치면 서버에 저장되고, 자동값과 다르면 노란 밑줄(수정 표시)이 생긴다. ↺ 로 자동값 복원.
 * - 배경(1쪽): 업로드, 끌어서 옮기기, 크기 조정 슬라이더, 기본 배경으로 되돌리기.
 * - 그리기: 펜·직선·화살표·사각형·타원·글자·지우개. 쪽마다 실행 취소/다시 실행, 자동 저장.
 * 좌표는 쪽의 논리 크기(960×600) 기준으로 저장해서, 화면 크기가 바뀌어도 그림이 같은 자리에 남는다. */
(function () {
  "use strict";

  const meta = JSON.parse(document.getElementById("bfMeta").textContent);
  const drawings = JSON.parse(document.getElementById("bfDrawings").textContent) || {};
  const PW = meta.pageW, PH = meta.pageH;
  const base = meta.base;               // 예: /briefing/5/
  const editable = !!meta.editable;
  const deck = document.getElementById("bfDeck");
  const zoomSel = document.getElementById("bfZoom");
  const NS = "http://www.w3.org/2000/svg";
  const CLS = { "가능": "imp-go", "가": "imp-go", "제한": "imp-lim", "불가": "imp-nogo" };

  const $ = (id) => document.getElementById(id);
  const csrf = () => document.querySelector("[name=csrfmiddlewaretoken]").value;

  async function post(url, data, isForm) {
    const opt = { method: "POST", headers: { "X-CSRFToken": csrf() }, credentials: "same-origin" };
    if (isForm) {
      opt.body = data;
    } else {
      opt.headers["Content-Type"] = "application/json";
      opt.body = JSON.stringify(data || {});
    }
    const res = await fetch(url, opt);
    const body = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(body.error || ("요청에 실패했습니다 (" + res.status + ")"));
    return body;
  }

  function setSave(text) {
    const s = $("bfSave");
    if (s) s.textContent = text;
  }

  // ── 쪽 맞춤 (확대 배율 반영) ──
  function fit() {
    const zoom = parseFloat(zoomSel.value) || 1;
    const avail = Math.max(280, deck.clientWidth - 16);
    const s = Math.min(1, avail / PW) * zoom;
    document.querySelectorAll(".slide").forEach((el) => el.style.setProperty("--s", s));
  }
  function currentScale() {
    const el = document.querySelector(".slide");
    return parseFloat(getComputedStyle(el).getPropertyValue("--s")) || 1;
  }
  zoomSel.addEventListener("change", fit);
  window.addEventListener("resize", fit);
  fit();

  // ── 현재 쪽 (도구·배경 조작 대상) ──
  let activePage = 1;
  function setActive(no) {
    activePage = no;
    const label = $("bfPageNo");
    if (label) label.textContent = no;
    deck.querySelectorAll(".slide-wrap").forEach((w) => w.classList.toggle("active", +w.dataset.page === no));
    document.querySelectorAll(".bf-chip[data-page]").forEach((c) => c.classList.toggle("on", +c.dataset.page === no));
  }
  document.querySelectorAll(".bf-chip[data-page]").forEach((c) => {
    c.addEventListener("click", () => setActive(+c.dataset.page));
  });
  deck.querySelectorAll(".slide-wrap").forEach((w) => {
    w.addEventListener("pointerdown", () => setActive(+w.dataset.page));
  });

  // ── 칸 편집 ──
  function refreshCls(span) {
    if (!span.dataset.key || !span.dataset.key.endsWith(".impact")) return;
    span.classList.remove("imp-go", "imp-lim", "imp-nogo", "imp-unk");
    span.classList.add(CLS[span.textContent.trim()] || "imp-unk");
  }

  if (editable) {
    deck.addEventListener("focusin", (e) => {
      const el = e.target.closest(".fld[contenteditable=true]");
      if (el) el.dataset.before = el.textContent;
    });
    deck.addEventListener("keydown", (e) => {
      const el = e.target.closest(".fld[contenteditable=true]");
      if (!el) return;
      if (e.key === "Enter") { e.preventDefault(); el.blur(); }
      if (e.key === "Escape") { el.textContent = el.dataset.before || ""; el.blur(); }
    });
    deck.addEventListener("paste", (e) => {
      if (!e.target.closest(".fld")) return;
      e.preventDefault();
      document.execCommand("insertText", false, e.clipboardData.getData("text/plain"));
    });
    deck.addEventListener("focusout", async (e) => {
      const el = e.target.closest(".fld[contenteditable=true]");
      if (!el) return;
      const value = el.textContent.replace(/\s+/g, " ").trim();
      if (value === (el.dataset.before || "").trim()) return;
      setSave("저장 중…");
      try {
        const r = await post(base + "field/", { key: el.dataset.key, value: value });
        el.textContent = r.value;
        el.classList.toggle("ovr", r.ovr);
        refreshCls(el);
        setSave("저장됨");
      } catch (err) {
        el.textContent = el.dataset.before || "";
        alert(err.message);
        setSave("저장 실패");
      }
    });
    deck.addEventListener("click", async (e) => {
      const btn = e.target.closest(".rst");
      if (!btn) return;
      e.preventDefault();
      e.stopPropagation();
      const span = deck.querySelector('.fld[data-key="' + btn.dataset.key + '"]');
      try {
        const r = await post(base + "field/reset/", { key: btn.dataset.key });
        if (span) {
          span.textContent = r.value;
          span.classList.remove("ovr");
          refreshCls(span);
        }
        setSave("자동값으로 되돌림");
      } catch (err) {
        alert(err.message);
      }
    });
  }

  // ── 배경 (1쪽) ──
  const bg = $("bfBg"), bgImg = $("bfBgImg");
  const defaultSrc = bg ? bg.dataset.default : "";
  function applyBg(t) {
    if (!bg) return;
    bg.dataset.x = t.x;
    bg.dataset.y = t.y;
    bg.dataset.s = t.scale;
    if (bg.classList.contains("custom")) {
      bgImg.style.transform = "translate(" + t.x + "px, " + t.y + "px) scale(" + t.scale + ")";
    } else {
      bgImg.style.transform = "";
    }
    const sc = $("bfScale");
    if (sc) {
      sc.value = t.scale;
      $("bfScaleOut").textContent = Math.round(t.scale * 100) + "%";
    }
  }
  function curTransform() {
    return { x: parseFloat(bg.dataset.x) || 0, y: parseFloat(bg.dataset.y) || 0, scale: parseFloat(bg.dataset.s) || 1 };
  }
  if (bg) {
    applyBg(curTransform());
    if (editable) {
      let drag = null;
      bgImg.addEventListener("pointerdown", (e) => {
        if (!bg.classList.contains("custom") || tool !== "select") return;
        drag = { x: e.clientX, y: e.clientY, t: curTransform() };
        bgImg.setPointerCapture(e.pointerId);
        e.preventDefault();
      });
      bgImg.addEventListener("pointermove", (e) => {
        if (!drag) return;
        const s = currentScale();
        const t = { x: drag.t.x + (e.clientX - drag.x) / s, y: drag.t.y + (e.clientY - drag.y) / s, scale: drag.t.scale };
        applyBg(t);
      });
      const endDrag = async () => {
        if (!drag) return;
        drag = null;
        setSave("배경 위치 저장 중…");
        try {
          const r = await post(base + "cover/transform/", curTransform());
          applyBg(r.transform);
          setSave("배경 위치 저장됨");
        } catch (err) {
          alert(err.message);
        }
      };
      bgImg.addEventListener("pointerup", endDrag);
      bgImg.addEventListener("pointercancel", endDrag);

      $("bfScale").addEventListener("input", (e) => {
        const t = curTransform();
        t.scale = parseFloat(e.target.value);
        applyBg(t);
      });
      $("bfScale").addEventListener("change", async () => {
        setSave("배경 크기 저장 중…");
        try {
          const r = await post(base + "cover/transform/", curTransform());
          applyBg(r.transform);
          setSave("배경 크기 저장됨");
        } catch (err) {
          alert(err.message);
        }
      });

      $("bfFile").addEventListener("change", async (e) => {
        const f = e.target.files[0];
        if (!f) return;
        const fd = new FormData();
        fd.append("image", f);
        setSave("배경 업로드 중…");
        try {
          const r = await post(base + "cover/", fd, true);
          bg.classList.add("custom");
          bgImg.src = r.url + "?t=" + Date.now();
          applyBg(r.transform);
          setSave("배경 업로드됨");
        } catch (err) {
          alert(err.message);
          setSave("업로드 실패");
        } finally {
          e.target.value = "";
        }
      });

      $("bfCoverReset").addEventListener("click", async () => {
        try {
          await post(base + "cover/reset/");
          bg.classList.remove("custom");
          bgImg.src = defaultSrc;
          applyBg({ x: 0, y: 0, scale: 1 });
          setSave("기본 배경으로 되돌림");
        } catch (err) {
          alert(err.message);
        }
      });
    }
  }

  // ── 그리기 ──
  const pages = {};       // 쪽 번호 → 개체 목록
  const undoStack = {}, redoStack = {}, saveTimers = {};
  for (let no = 1; no <= 5; no++) {
    pages[no] = Array.isArray(drawings[String(no)]) ? drawings[String(no)] : [];
    undoStack[no] = [];
    redoStack[no] = [];
  }

  let tool = "select";
  const toolBtns = document.querySelectorAll(".tool[data-tool]");
  function setTool(t) {
    tool = t;
    toolBtns.forEach((b) => b.classList.toggle("on", b.dataset.tool === t));
    deck.querySelectorAll(".slide-inner").forEach((si) => si.classList.toggle("drawing", t !== "select"));
  }
  toolBtns.forEach((b) => b.addEventListener("click", () => setTool(b.dataset.tool)));
  setTool("select");

  // 속성 묶기: 두 객체를 합쳐 새 객체를 돌려준다
  function attrs(a, b) {
    return Object.assign({}, a, b);
  }
  // 요소를 만들고 속성을 넣는다
  function make(name, obj) {
    const el = document.createElementNS(NS, name);
    Object.keys(obj).forEach((k) => el.setAttribute(k, obj[k]));
    return el;
  }
  function arrowHead(o) {
    const a = Math.atan2(o.y2 - o.y1, o.x2 - o.x1);
    const L = 10 + o.sw * 2;
    const p = (ang) => (o.x2 - L * Math.cos(a + ang)).toFixed(1) + "," + (o.y2 - L * Math.sin(a + ang)).toFixed(1);
    return o.x2.toFixed(1) + "," + o.y2.toFixed(1) + " " + p(-0.45) + " " + p(0.45);
  }
  function drawObj(o, i) {
    const common = { "data-i": i, stroke: o.c, "stroke-width": o.sw, fill: "none", "stroke-linecap": "round", "stroke-linejoin": "round" };
    if (o.t === "pen") return make("path", attrs(common, { d: "M" + o.pts.map((p) => p.join(" ")).join(" L") }));
    if (o.t === "line") return make("line", attrs(common, { x1: o.x1, y1: o.y1, x2: o.x2, y2: o.y2 }));
    if (o.t === "arrow") {
      const g = make("g", { "data-i": i });
      g.appendChild(make("line", attrs(common, { x1: o.x1, y1: o.y1, x2: o.x2, y2: o.y2 })));
      g.appendChild(make("polygon", { points: arrowHead(o), fill: o.c, "data-i": i }));
      return g;
    }
    if (o.t === "rect") return make("rect", attrs(common, { x: o.x, y: o.y, width: o.rw, height: o.rh }));
    if (o.t === "ell") return make("ellipse", attrs(common, { cx: o.cx, cy: o.cy, rx: o.rx, ry: o.ry }));
    if (o.t === "text") {
      const t = make("text", { x: o.x, y: o.y, "data-i": i, fill: o.c, "font-size": o.z, "font-weight": 700 });
      t.textContent = o.s;
      return t;
    }
    return null;
  }
  function renderPage(no) {
    const svg = deck.querySelector('svg.draw[data-page="' + no + '"]');
    if (!svg) return;
    svg.replaceChildren();
    pages[no].forEach((o, i) => {
      const node = drawObj(o, i);
      if (node) svg.appendChild(node);
    });
  }
  for (let no = 1; no <= 5; no++) renderPage(no);

  function pushUndo(no) {
    undoStack[no].push(JSON.stringify(pages[no]));
    if (undoStack[no].length > 200) undoStack[no].shift();
    redoStack[no] = [];
  }
  function scheduleSave(no) {
    clearTimeout(saveTimers[no]);
    setSave("저장 대기…");
    saveTimers[no] = setTimeout(async () => {
      try {
        await post(base + "drawing/" + no + "/", { objects: pages[no] });
        setSave("저장됨");
      } catch (err) {
        setSave("저장 실패");
        alert(err.message);
      }
    }, 500);
  }
  function undo(no) {
    if (!undoStack[no].length) return setSave("되돌릴 것이 없습니다");
    redoStack[no].push(JSON.stringify(pages[no]));
    pages[no] = JSON.parse(undoStack[no].pop());
    renderPage(no);
    scheduleSave(no);
  }
  function redo(no) {
    if (!redoStack[no].length) return setSave("다시 할 것이 없습니다");
    undoStack[no].push(JSON.stringify(pages[no]));
    pages[no] = JSON.parse(redoStack[no].pop());
    renderPage(no);
    scheduleSave(no);
  }

  function style() {
    const width = parseFloat($("bfWidth") ? $("bfWidth").value : 4) || 4;
    const color = $("bfColor") ? $("bfColor").value : "#e2574c";
    return { c: color, sw: width };
  }
  function toLogical(svg, e) {
    const r = svg.getBoundingClientRect();
    return [(e.clientX - r.left) * PW / r.width, (e.clientY - r.top) * PH / r.height];
  }

  let drag = null;
  function previewFor(d) {
    const st = style();
    const [x1, y1] = d.start, [x2, y2] = d.cur;
    if (d.kind === "pen") return make("path", attrs({ fill: "none", stroke: st.c, "stroke-width": st.sw, "stroke-linecap": "round", "stroke-linejoin": "round", class: "prev" }, { d: "M" + d.pts.map((p) => p.join(" ")).join(" L") }));
    const o = { t: d.kind, x1, y1, x2, y2, c: st.c, sw: st.sw };
    if (d.kind === "line" || d.kind === "arrow") {
      const node = drawObj(o, -1);
      node.setAttribute("class", "prev");
      return node;
    }
    if (d.kind === "rect") return make("rect", { x: Math.min(x1, x2), y: Math.min(y1, y2), width: Math.abs(x2 - x1), height: Math.abs(y2 - y1), fill: "none", stroke: st.c, "stroke-width": st.sw, class: "prev" });
    if (d.kind === "ell") return make("ellipse", { cx: (x1 + x2) / 2, cy: (y1 + y2) / 2, rx: Math.abs(x2 - x1) / 2, ry: Math.abs(y2 - y1) / 2, fill: "none", stroke: st.c, "stroke-width": st.sw, class: "prev" });
    return null;
  }
  function commit(d) {
    const st = style();
    const [x1, y1] = d.start, [x2, y2] = d.cur;
    let obj = null;
    if (d.kind === "pen" && d.pts.length >= 2) obj = { t: "pen", pts: d.pts, c: st.c, sw: st.sw };
    if (d.kind === "line" || d.kind === "arrow") {
      if (Math.hypot(x2 - x1, y2 - y1) >= 2) obj = { t: d.kind, x1, y1, x2, y2, c: st.c, sw: st.sw };
    }
    if (d.kind === "rect" && Math.abs(x2 - x1) + Math.abs(y2 - y1) >= 2) {
      obj = { t: "rect", x: Math.min(x1, x2), y: Math.min(y1, y2), rw: Math.abs(x2 - x1), rh: Math.abs(y2 - y1), c: st.c, sw: st.sw };
    }
    if (d.kind === "ell" && Math.abs(x2 - x1) + Math.abs(y2 - y1) >= 2) {
      obj = { t: "ell", cx: (x1 + x2) / 2, cy: (y1 + y2) / 2, rx: Math.abs(x2 - x1) / 2, ry: Math.abs(y2 - y1) / 2, c: st.c, sw: st.sw };
    }
    if (obj) {
      pushUndo(d.no);
      pages[d.no].push(obj);
      renderPage(d.no);
      scheduleSave(d.no);
    }
  }

  function openTextInput(no, p, svg) {
    const host = svg.parentElement;
    const size = parseFloat($("bfFont") ? $("bfFont").value : 24) || 24;
    const st = style();
    const input = document.createElement("input");
    input.type = "text";
    input.className = "text-input";
    input.maxLength = 200;
    input.style.left = p[0] + "px";
    input.style.top = p[1] + "px";
    input.style.fontSize = size + "px";
    input.style.color = st.c;
    host.appendChild(input);
    input.focus();
    let closed = false;
    const done = (keep) => {
      if (closed) return;  // 제거하면서 blur 가 다시 불리는 것을 막는다
      closed = true;
      const text = input.value.trim();
      input.remove();
      if (keep && text) {
        pushUndo(no);
        pages[no].push({ t: "text", x: p[0], y: p[1] + size * 0.85, s: text, z: size, c: st.c });
        renderPage(no);
        scheduleSave(no);
      }
    };
    input.addEventListener("keydown", (e) => {
      if (e.key === "Enter") { e.preventDefault(); done(true); }
      if (e.key === "Escape") { e.preventDefault(); done(false); }
    });
    input.addEventListener("blur", () => done(true));
  }

  if (editable) {
    deck.querySelectorAll("svg.draw").forEach((svg) => {
      svg.addEventListener("pointerdown", (e) => {
        if (tool === "select") return;
        const no = +svg.dataset.page;
        setActive(no);
        const p = toLogical(svg, e);
        if (tool === "text") { openTextInput(no, p, svg); return; }
        if (tool === "eraser") {
          drag = { no, svg, kind: "eraser", pushed: false };
          svg.setPointerCapture(e.pointerId);
          eraseAt(e, svg);
          return;
        }
        drag = { no, svg, kind: tool, start: p, cur: p, pts: [p] };
        svg.setPointerCapture(e.pointerId);
        const prev = previewFor(drag);
        if (prev) svg.appendChild(prev);
      });
      svg.addEventListener("pointermove", (e) => {
        if (!drag || drag.svg !== svg) return;
        if (drag.kind === "eraser") { eraseAt(e, svg); return; }
        drag.cur = toLogical(svg, e);
        if (drag.kind === "pen") {
          const last = drag.pts[drag.pts.length - 1];
          if (Math.hypot(drag.cur[0] - last[0], drag.cur[1] - last[1]) > 1.2) drag.pts.push(drag.cur);
        }
        svg.querySelectorAll(".prev").forEach((n) => n.remove());
        const prev = previewFor(drag);
        if (prev) svg.appendChild(prev);
      });
      const finish = (e) => {
        if (!drag || drag.svg !== svg) return;
        if (drag.kind !== "eraser") {
          svg.querySelectorAll(".prev").forEach((n) => n.remove());
          commit(drag);
        }
        drag = null;
      };
      svg.addEventListener("pointerup", finish);
      svg.addEventListener("pointercancel", finish);
    });
  }

  // 점에서 선분까지의 거리
  function segDist(px, py, x1, y1, x2, y2) {
    const dx = x2 - x1, dy = y2 - y1;
    const len2 = dx * dx + dy * dy;
    const t = len2 ? Math.max(0, Math.min(1, ((px - x1) * dx + (py - y1) * dy) / len2)) : 0;
    return Math.hypot(px - (x1 + t * dx), py - (y1 + t * dy));
  }
  // 지우개: 저장된 좌표로 맞혀 본다 (선이 얇아도, 화면 크기가 달라도 같게 동작)
  function hitIndex(no, p, tol) {
    const list = pages[no];
    for (let i = list.length - 1; i >= 0; i--) {
      const o = list[i];
      const slack = tol + (o.sw || 0) / 2;
      let d = Infinity;
      if (o.t === "pen") {
        for (let k = 1; k < o.pts.length; k++) {
          d = Math.min(d, segDist(p[0], p[1], o.pts[k - 1][0], o.pts[k - 1][1], o.pts[k][0], o.pts[k][1]));
        }
      } else if (o.t === "line" || o.t === "arrow") {
        d = segDist(p[0], p[1], o.x1, o.y1, o.x2, o.y2);
      } else if (o.t === "rect") {
        const x2 = o.x + o.rw, y2 = o.y + o.rh;
        d = Math.min(
          segDist(p[0], p[1], o.x, o.y, x2, o.y), segDist(p[0], p[1], x2, o.y, x2, y2),
          segDist(p[0], p[1], x2, y2, o.x, y2), segDist(p[0], p[1], o.x, y2, o.x, o.y));
      } else if (o.t === "ell") {
        if (o.rx > 0 && o.ry > 0) {
          const r = Math.hypot((p[0] - o.cx) / o.rx, (p[1] - o.cy) / o.ry);
          d = Math.abs(r - 1) * Math.min(o.rx, o.ry);
        }
      } else if (o.t === "text") {
        const w = o.s.length * o.z * 0.6;
        if (p[0] >= o.x && p[0] <= o.x + w && p[1] >= o.y - o.z && p[1] <= o.y + o.z * 0.3) d = 0;
      }
      if (d <= slack) return i;
    }
    return -1;
  }
  function eraseAt(e, svg) {
    const no = drag.no;
    const i = hitIndex(no, toLogical(svg, e), 10);
    if (i < 0) return;
    if (!drag.pushed) { pushUndo(no); drag.pushed = true; }
    pages[no].splice(i, 1);
    renderPage(no);
    scheduleSave(no);
  }

  // ── 버튼·단축키 ──
  if (editable) {
    $("bfUndo").addEventListener("click", () => undo(activePage));
    $("bfRedo").addEventListener("click", () => redo(activePage));
    $("bfClear").addEventListener("click", () => {
      if (!pages[activePage].length) return;
      if (!confirm(activePage + "쪽의 그림을 모두 지울까요? 실행 취소로 되돌릴 수 있습니다.")) return;
      pushUndo(activePage);
      pages[activePage] = [];
      renderPage(activePage);
      scheduleSave(activePage);
    });
    $("bfWidth").addEventListener("input", (e) => { $("bfWidthOut").textContent = e.target.value; });
    const KEYS = { v: "select", p: "pen", l: "line", a: "arrow", r: "rect", e: "ell", t: "text", x: "eraser" };
    document.addEventListener("keydown", (e) => {
      const typing = e.target.closest && e.target.closest("input, textarea, [contenteditable=true], select");
      if (e.ctrlKey || e.metaKey) {
        if (typing) return;
        if (e.key.toLowerCase() === "z" && !e.shiftKey) { e.preventDefault(); undo(activePage); }
        if (e.key.toLowerCase() === "y" || (e.key.toLowerCase() === "z" && e.shiftKey)) { e.preventDefault(); redo(activePage); }
        return;
      }
      if (typing || e.altKey) return;
      const t = KEYS[e.key.toLowerCase()];
      if (t) setTool(t);
    });
  }
  $("bfPrint").addEventListener("click", () => window.print());
})();
