/* 관측 상황판 차트 선택: 각 칸(.viz-slot)의 "차트 ▾" 를 눌러 카탈로그(<template id="viz-…">)에서 고른다.
 * 고른 차트는 칸별로 브라우저에 기억(localStorage)하고, 기억이 없으면 칸의 기본 차트를 쓴다. */
(function () {
  const slots = [...document.querySelectorAll(".viz-slot")];
  const tpls = [...document.querySelectorAll("template[id^='viz-']")];
  if (!slots.length || !tpls.length) return;
  const key = (slot) => "wx-viz-" + slot.dataset.slot;
  const load = (slot) => { try { return localStorage.getItem(key(slot)); } catch (e) { return null; } };
  const save = (slot, id) => { try { localStorage.setItem(key(slot), id); } catch (e) {} };

  function show(slot, id) {
    let t = document.getElementById("viz-" + id);
    if (!t || (t.dataset.cat || "wx") !== (slot.dataset.cat || "wx")) t = document.getElementById("viz-" + slot.dataset.default);
    if (!t) return;
    slot.dataset.current = t.id.slice(4);
    slot.querySelector(".viz-body").replaceChildren(t.content.cloneNode(true));
    slot.querySelector(".viz-title").textContent = t.dataset.title;
    slot.querySelector(".viz-tag").textContent = t.dataset.tag ? `[${t.dataset.tag}]` : "";
    slot.querySelector(".viz-ai").href = t.dataset.ai;
    slot.querySelector(".viz-more").href = t.dataset.more;
    slot.classList.toggle("is-map", t.content.querySelector(".vmap-host") !== null);
    window.dispatchEvent(new Event('weather-viz-change'));
  }
  slots.forEach(s => show(s, load(s) || s.dataset.default));

  // 선택 메뉴 (하나를 공유)
  const menu = document.createElement("div");
  menu.className = "viz-menu hidden";
  menu.setAttribute("role", "menu");
  document.body.appendChild(menu);
  let owner = null;

  function openMenu(slot, btn) {
    owner = slot;
    const used = new Map(slots.filter(s => s !== slot).map(s => [s.dataset.current, true]));
    const groups = {};
    const cat = slot.dataset.cat || "wx";  // wx = 기상 차트, ops = 작전영향 판단자료
    tpls.filter(t => (t.dataset.cat || "wx") === cat)
      .forEach(t => (groups[t.dataset.kind] = groups[t.dataset.kind] || []).push(t));
    menu.innerHTML = Object.entries(groups).map(([kind, list]) => `
      <div class="vm-group"><div class="vm-kind"><span class="vm-kind-dot" aria-hidden="true"></span>${kind}</div>
      ${list.map(t => {
        const id = t.id.slice(4);
        return `<button type="button" role="menuitem" data-id="${id}" class="${id === slot.dataset.current ? "on" : ""}">
          ${t.dataset.title}${used.has(id) ? '<i title="다른 칸에 표시 중">●</i>' : ""}<small>${t.dataset.tag || ""}</small></button>`;
      }).join("")}</div>`).join("") +
      `<div class="vm-foot"><button type="button" data-reset="1">기본 차트로</button></div>`;
    menu.classList.remove("hidden");
    const r = btn.getBoundingClientRect();
    const w = menu.offsetWidth, h = menu.offsetHeight;
    let left = Math.min(r.left, window.innerWidth - w - 10);
    let top = r.bottom + 6;
    if (top + h > window.innerHeight - 10) top = Math.max(10, r.top - h - 6);
    menu.style.left = Math.max(10, left) + "px";
    menu.style.top = top + "px";
    menu.querySelector("button.on, button")?.focus();
  }
  function closeMenu() { menu.classList.add("hidden"); owner = null; }

  menu.addEventListener("click", (ev) => {
    const b = ev.target.closest("button");
    if (!b || !owner) return;
    const id = b.dataset.reset ? owner.dataset.default : b.dataset.id;
    show(owner, id);
    save(owner, id);
    closeMenu();
  });
  slots.forEach(s => s.querySelector(".viz-pick").addEventListener("click", (ev) => {
    ev.stopPropagation();
    if (owner === s) return closeMenu();
    openMenu(s, ev.currentTarget);
  }));
  document.addEventListener("click", (ev) => { if (owner && !menu.contains(ev.target)) closeMenu(); });
  document.addEventListener("keydown", (ev) => { if (ev.key === "Escape" && owner) { ev.stopImmediatePropagation(); closeMenu(); } }, true);
  window.addEventListener("resize", closeMenu);
  window.addEventListener("scroll", (ev) => { if (owner && !menu.contains(ev.target)) closeMenu(); }, true);
})();
