/* 위성·레이더 프레임 애니메이션 */
(function () {
  const frames = [...document.querySelectorAll(".frame")];
  if (!frames.length) return;
  const slider = document.getElementById("frameSlider");
  const label = document.getElementById("frameTime");
  const show = (i) => { frames.forEach((f, j) => f.classList.toggle("on", j === Number(i))); label.textContent = frames[i].dataset.time; };
  slider.oninput = () => show(slider.value);
  show(slider.value);
  let timer = null;
  document.getElementById("playBtn").onclick = (ev) => {
    if (timer) { clearInterval(timer); timer = null; ev.target.textContent = "▶"; return; }
    ev.target.textContent = "■";
    timer = setInterval(() => { slider.value = (Number(slider.value) + 1) % frames.length; show(slider.value); }, 700);
  };
})();
