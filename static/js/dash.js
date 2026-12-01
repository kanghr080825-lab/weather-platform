/* 관측 상황판: 카드(구역)를 클릭하면 크게 보기. Esc·배경·✕ 로 닫는다. (관측·예보 카드는 상세 페이지로 이동)
 * 지도 카드는 지도 클릭이 지점 선택이므로 ⤢ 버튼으로만 연다. */
(function () {
  // 크게 보기·닫기 아이콘 (텍스트 기호 대신 선 아이콘)
  const ICON = {
    expand: '<svg class="ico" viewBox="0 0 24 24" aria-hidden="true" focusable="false" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M15 3h6v6"/><path d="M9 21H3v-6"/><path d="M21 3l-7 7"/><path d="M3 21l7-7"/></svg>',
    close: '<svg class="ico" viewBox="0 0 24 24" aria-hidden="true" focusable="false" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="M18 6 6 18"/><path d="M6 6l12 12"/></svg>',
  };
  const BACK_ICON = '<svg class="ico" viewBox="0 0 24 24" aria-hidden="true" focusable="false" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M19 12H5"/><path d="m11 6-6 6 6 6"/></svg>';
  const cards = document.querySelectorAll(".dash .dcard");
  const INTERACTIVE = "a, button, input, select, label, summary, textarea, #map, .map-info";
  let open = null, holder = null, backdrop = null, backBtn = null, pushed = false;

  // 크게 보기를 닫는다. fromHistory: 브라우저 뒤로 가기로 닫힐 때(기록을 다시 건드리지 않음)
  function close(fromHistory) {
    if (!open) return;
    open.classList.remove("expanded");
    holder.replaceWith(open);
    backdrop.remove();
    if (backBtn) backBtn.remove();
    document.body.classList.remove("dash-modal");
    const btn = open.querySelector(".xbtn");
    btn.innerHTML = ICON.expand; btn.title = "크게 보기"; btn.setAttribute("aria-label", "크게 보기");
    const was = open;
    open = holder = backdrop = backBtn = null;
    if (pushed && fromHistory !== true) { pushed = false; history.back(); } else { pushed = false; }
    was.querySelector(".xbtn").focus();
  }

  function expand(card) {
    if (open === card) return close();
    if (open) close(true);
    holder = document.createElement("div");
    holder.className = card.className + " dcard-ph";
    holder.style.height = card.offsetHeight + "px";
    card.replaceWith(holder);
    document.body.appendChild(card);          // 그리드 밖으로 꺼내 고정 배치
    backdrop = document.createElement("div");
    backdrop.className = "dash-backdrop";
    backdrop.addEventListener("click", () => close());
    document.body.insertBefore(backdrop, card);
    card.classList.add("expanded");
    document.body.classList.add("dash-modal");
    // 왼쪽 위 '상황판으로' 버튼: 크게 보기에서 원래 화면으로 돌아간다
    const head = card.querySelector(".dcard-head, .map-head");
    backBtn = document.createElement("button");
    backBtn.type = "button"; backBtn.className = "xback";
    backBtn.innerHTML = BACK_ICON + "<span>상황판으로</span>";
    backBtn.title = "상황판으로 돌아가기 (Esc)";
    backBtn.addEventListener("click", (ev) => { ev.stopPropagation(); close(); });
    if (head) head.insertBefore(backBtn, head.firstChild);
    const btn = card.querySelector(".xbtn");
    btn.innerHTML = ICON.close; btn.title = "닫기 (Esc)"; btn.setAttribute("aria-label", "닫기");
    // 브라우저 '뒤로'를 눌러도 페이지를 떠나지 않고 크게 보기만 닫히도록 기록을 하나 남긴다
    if (!pushed) { try { history.pushState({ dashExpanded: true }, ""); pushed = true; } catch (e) { pushed = false; } }
    backBtn.focus();
    open = card;
  }
  window.addEventListener("popstate", () => { if (open) close(true); });

  cards.forEach(card => {
    const head = card.querySelector(".dcard-head, .map-head");
    if (!head) return;
    const btn = document.createElement("button");
    btn.type = "button"; btn.className = "xbtn"; btn.innerHTML = ICON.expand;
    btn.title = "크게 보기"; btn.setAttribute("aria-label", "크게 보기");
    btn.addEventListener("click", (ev) => { ev.stopPropagation(); expand(card); });
    head.appendChild(btn);
    if (card.classList.contains("dash-map")) return;
    // data-href 가 있는 카드(관측·예보)는 클릭 시 상세 페이지로 이동, 나머지는 크게 보기
    if (!card.dataset.href) card.classList.add("zoomable");
    card.addEventListener("click", (ev) => {
      if (card.classList.contains("expanded") || ev.target.closest(INTERACTIVE)) return;
      if (card.dataset.href) location.href = card.dataset.href;
      else expand(card);
    });
  });
  document.addEventListener("keydown", (ev) => { if (ev.key === "Escape") close(); });
})();
