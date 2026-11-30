/* 비행기지 작전기상 지도: 휠 확대·축소, 드래그 이동, 전체보기 복귀. 외부 라이브러리 없이 SVG viewBox 만 바꾼다. */
(function () {
  const svg = document.getElementById("abMap");
  if (!svg) return;
  const [HX, HY, HW, HH] = svg.getAttribute("viewBox").trim().split(/\s+/).map(Number);
  const MIN_W = HW / 6;  // 최대 6배 확대
  const view = { x: HX, y: HY, w: HW, h: HH };
  const clamp = (v, lo, hi) => Math.min(Math.max(v, lo), hi);
  const marks = [...svg.querySelectorAll(".ab-pt")].map((g) => {
    const circle = g.querySelector("circle");
    const text = g.querySelector("text");
    return { circle, text, cx: +circle.getAttribute("cx"), cy: +circle.getAttribute("cy") };
  });

  // 표시 크기는 화면 기준으로 유지: 점·글자 크기를 현재 배율에 맞춰 viewBox 단위로 다시 계산한다.
  function render() {
    view.x = clamp(view.x, HX, HX + HW - view.w);
    view.y = clamp(view.y, HY, HY + HH - view.h);
    svg.setAttribute("viewBox", `${view.x} ${view.y} ${view.w} ${view.h}`);
    const pxPerUnit = (svg.getBoundingClientRect().width / view.w) || 1;
    for (const m of marks) {
      m.circle.setAttribute("r", (6 / pxPerUnit).toFixed(2));
      m.text.setAttribute("font-size", (11 / pxPerUnit).toFixed(2));
      m.text.setAttribute("x", (m.cx + 9 / pxPerUnit).toFixed(2));
      m.text.setAttribute("y", (m.cy + 4 / pxPerUnit).toFixed(2));
    }
  }

  svg.addEventListener("wheel", (ev) => {
    ev.preventDefault();
    const r = svg.getBoundingClientRect();
    const fx = (ev.clientX - r.left) / r.width;   // 커서 아래 지점이 제자리에 머물게
    const fy = (ev.clientY - r.top) / r.height;
    const k = ev.deltaY < 0 ? 0.8 : 1.25;
    const nw = clamp(view.w * k, MIN_W, HW);
    const nh = nw * HH / HW;
    view.x += (view.w - nw) * fx;
    view.y += (view.h - nh) * fy;
    view.w = nw;
    view.h = nh;
    render();
  }, { passive: false });

  let drag = null;
  svg.addEventListener("pointerdown", (ev) => {
    drag = { x: ev.clientX, y: ev.clientY, vx: view.x, vy: view.y };
    svg.setPointerCapture(ev.pointerId);
    svg.classList.add("grabbing");
  });
  svg.addEventListener("pointermove", (ev) => {
    if (!drag) return;
    const r = svg.getBoundingClientRect();
    view.x = drag.vx - (ev.clientX - drag.x) * view.w / r.width;
    view.y = drag.vy - (ev.clientY - drag.y) * view.h / r.height;
    render();
  });
  const endDrag = () => { drag = null; svg.classList.remove("grabbing"); };
  svg.addEventListener("pointerup", endDrag);
  svg.addEventListener("pointercancel", endDrag);

  const reset = document.getElementById("abReset");
  if (reset) {
    reset.addEventListener("click", () => {
      Object.assign(view, { x: HX, y: HY, w: HW, h: HH });
      render();
    });
  }
  window.addEventListener("resize", render);
  render();
})();
