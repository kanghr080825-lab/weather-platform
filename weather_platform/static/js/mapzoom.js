/* 지도(SVG) 확대·축소·이동 공용 모듈. 외부 라이브러리 없음(폐쇄망).
 *
 *   MapZoom.attach(svg, {box, width, height, max})
 *     svg    : viewBox 가 "0 0 width height" 로 그려진 지도
 *     box    : 버튼을 얹을 위치 기준 요소(기본: svg 의 부모)
 *     max    : 최대 배율(기본 6)
 *     wheel  : true 면 휠만으로도 확대·축소(기본은 Ctrl+휠만. Ctrl+휠은 브라우저 화면 확대와 겹치므로 기본값 유지)
 *
 * 조작: +/− 버튼, 처음 범위(⌂) 버튼, Ctrl+휠(페이지 스크롤과 구분), 더블클릭 확대, 드래그 이동,
 *       키보드(+ − 방향키, 0 은 처음 범위로 — 지도에 포커스가 있을 때).
 * 화면비는 유지하므로 높이가 viewBox 비율로 정해지는 지도도 크기가 변하지 않는다.
 */
(function () {
  var NS = "http://www.w3.org/2000/svg";

  function attach(svg, opts) {
    opts = opts || {};
    var VW = opts.width, VH = opts.height, MAX = opts.max || 6;
    var box = opts.box || svg.parentNode;
    var cam = {x: 0, y: 0, z: 1};
    var dragged = false;
    var plainWheel = !!opts.wheel;

    function clamp(v, lo, hi) { return Math.min(hi, Math.max(lo, v)); }

    function apply() {
      var w = VW / cam.z, h = VH / cam.z;
      cam.x = clamp(cam.x, 0, VW - w);
      cam.y = clamp(cam.y, 0, VH - h);
      svg.setAttribute("viewBox", cam.x + " " + cam.y + " " + w + " " + h);
      box.classList.toggle("is-zoomed", cam.z > 1.001);
      svg.dispatchEvent(new CustomEvent("mapzoom", {detail: {zoom: cam.z}}));  // 글자·점 크기를 맞추려는 화면용
      if (btnIn) btnIn.disabled = cam.z >= MAX - 0.001;
      if (btnOut) btnOut.disabled = cam.z <= 1.001;
    }

    // 화면 좌표 → 지도 좌표
    function toSvg(cx, cy) {
      var m = svg.getScreenCTM();
      if (!m) return {x: cam.x + VW / cam.z / 2, y: cam.y + VH / cam.z / 2};
      var p = svg.createSVGPoint();
      p.x = cx; p.y = cy;
      p = p.matrixTransform(m.inverse());
      return {x: p.x, y: p.y};
    }

    // 배율을 바꾸되 (x, y) 지점이 화면에서 제자리에 있도록 한다. 좌표를 안 주면 화면 가운데 기준.
    function zoomAt(factor, x, y) {
      var z = clamp(cam.z * factor, 1, MAX);
      if (z === cam.z) return;
      if (x === undefined) { x = cam.x + VW / cam.z / 2; y = cam.y + VH / cam.z / 2; }
      var fx = (x - cam.x) / (VW / cam.z), fy = (y - cam.y) / (VH / cam.z);
      cam.z = z;
      cam.x = x - fx * (VW / z);
      cam.y = y - fy * (VH / z);
      apply();
    }

    function home() { cam.x = 0; cam.y = 0; cam.z = 1; apply(); }

    // ── 버튼 ──
    var bar = document.createElement("div");
    bar.className = "map-zoom mz-corner";
    bar.setAttribute("role", "group");
    bar.setAttribute("aria-label", "지도 확대·축소");
    function button(label, title, html, fn) {
      var b = document.createElement("button");
      b.type = "button"; b.title = title; b.setAttribute("aria-label", label); b.innerHTML = html;
      b.addEventListener("click", fn);
      bar.appendChild(b);
      return b;
    }
    var btnIn = button("확대", "확대 (Ctrl+휠, 더블클릭)", "+", function () { zoomAt(1.5); });
    var btnOut = button("축소", "축소", "−", function () { zoomAt(1 / 1.5); });
    button("처음 범위로", "처음 범위로",
      '<svg viewBox="0 0 24 24" width="15" height="15" aria-hidden="true"><path d="M4 11l8-7 8 7v9h-5v-6H9v6H4z" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"/></svg>', home);
    box.appendChild(bar);

    // ── 휠·더블클릭 ──
    svg.addEventListener("wheel", function (ev) {
      if (!ev.ctrlKey && !plainWheel) return;  // 기본: 그냥 휠은 페이지 스크롤에 쓴다
      var dy = ev.deltaMode === 1 ? ev.deltaY * 16 : ev.deltaY;  // 줄 단위 휠(Firefox) 보정
      // 휠만 쓸 때 더 확대(축소)할 수 없는 쪽이면 페이지 스크롤에 맡긴다
      if (!ev.ctrlKey && ((dy < 0 && cam.z >= MAX - 0.001) || (dy > 0 && cam.z <= 1.001))) return;
      ev.preventDefault();
      if (!dy) return;
      var p = toSvg(ev.clientX, ev.clientY);
      zoomAt(Math.exp(-dy * 0.0025), p.x, p.y);  // 휠 한 칸 약 ±25%, 트랙패드의 작은 움직임도 부드럽게
    }, {passive: false});
    svg.addEventListener("dblclick", function (ev) {
      ev.preventDefault();
      var p = toSvg(ev.clientX, ev.clientY);
      zoomAt(1.6, p.x, p.y);
    });

    // ── 드래그 이동 (확대했을 때만). 4px 넘게 움직이면 끌기로 보고, 그때 생기는 클릭은 막는다 ──
    var drag = null;
    svg.addEventListener("pointerdown", function (ev) {
      if (ev.button !== 0 || cam.z <= 1.001) return;
      drag = {id: ev.pointerId, sx: ev.clientX, sy: ev.clientY, cx: cam.x, cy: cam.y, moved: false};
    });
    svg.addEventListener("pointermove", function (ev) {
      if (!drag || ev.pointerId !== drag.id) return;
      var dx = ev.clientX - drag.sx, dy = ev.clientY - drag.sy;
      if (!drag.moved) {
        if (Math.hypot(dx, dy) < 4) return;
        drag.moved = true;
        try { svg.setPointerCapture(ev.pointerId); } catch (e) { /* 무시 */ }
        svg.classList.add("is-panning");
      }
      var r = svg.getBoundingClientRect(), w = VW / cam.z, h = VH / cam.z;
      var scale = Math.max(w / r.width, h / r.height);  // preserveAspectRatio=meet: 큰 쪽 비율 기준
      cam.x = drag.cx - dx * scale;
      cam.y = drag.cy - dy * scale;
      apply();
    });
    function endDrag(ev) {
      if (!drag || ev.pointerId !== drag.id) return;
      dragged = drag.moved;
      drag = null;
      svg.classList.remove("is-panning");
      if (dragged) setTimeout(function () { dragged = false; }, 0);
    }
    svg.addEventListener("pointerup", endDrag);
    svg.addEventListener("pointercancel", endDrag);
    svg.addEventListener("click", function (ev) {
      if (dragged) { ev.preventDefault(); ev.stopPropagation(); }
    }, true);

    // ── 키보드 ──
    svg.setAttribute("tabindex", svg.getAttribute("tabindex") || "0");
    svg.addEventListener("keydown", function (ev) {
      if (ev.target !== svg) return;
      var step = VW / cam.z * 0.15, k = ev.key, used = true;
      if (k === "+" || k === "=") zoomAt(1.5);
      else if (k === "-" || k === "_") zoomAt(1 / 1.5);
      else if (k === "0") home();
      else if (k === "ArrowLeft") { cam.x -= step; apply(); }
      else if (k === "ArrowRight") { cam.x += step; apply(); }
      else if (k === "ArrowUp") { cam.y -= step; apply(); }
      else if (k === "ArrowDown") { cam.y += step; apply(); }
      else used = false;
      if (used) ev.preventDefault();
    });

    apply();
    return {zoomAt: zoomAt, home: home, camera: cam};
  }

  window.MapZoom = {attach: attach};
})();
