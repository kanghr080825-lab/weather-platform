// 운용 상태 스위치: 왼쪽 평시, 오른쪽 전시. 고른 상태는 이 브라우저에 기억하고,
// 바뀔 때마다 opsmodechange 이벤트를 보내 지도 같은 화면 요소가 맞춰 다시 그리게 한다.
(function () {
  const KEY = "wx.mode";
  const root = document.documentElement;
  const sw = document.getElementById("modeSwitch");
  if (!sw) return;

  function setMode(mode) {
    root.dataset.mode = mode;
    sw.setAttribute("aria-checked", mode === "war" ? "true" : "false");
    try { localStorage.setItem(KEY, mode); } catch (e) { /* 저장 불가 환경: 이번 화면에서만 유지 */ }
    window.dispatchEvent(new CustomEvent("opsmodechange", { detail: mode }));
  }

  sw.setAttribute("aria-checked", root.dataset.mode === "war" ? "true" : "false");
  sw.addEventListener("click", () => setMode(root.dataset.mode === "war" ? "peace" : "war"));

  // 지도 스크립트(map.js)는 이 파일 뒤에 실행되므로, 화면이 다 준비된 뒤 전시 상태를 한 번 알린다
  document.addEventListener("DOMContentLoaded", () => {
    if (root.dataset.mode === "war") window.dispatchEvent(new CustomEvent("opsmodechange", { detail: "war" }));
  });
})();
