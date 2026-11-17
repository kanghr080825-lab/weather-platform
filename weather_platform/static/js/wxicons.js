/* 날씨 아이콘(48×48 SVG, 외부 이미지 없음): window.WxIcon(키, 밤여부) → SVG 문자열.
 * 키: clear partly cloudy overcast rain snow thunder fog. 홈 지도(map.js)와 기지예보가 함께 쓴다.
 */
(function () {
  const CLOUD = "M13 38h23a8 8 0 0 0 .6-16 11 11 0 0 0-21.2 2.6A6.8 6.8 0 0 0 13 38z";
  const sun = (cx, cy, r) => {
    let rays = "";
    for (let i = 0; i < 8; i++) {
      const a = i * Math.PI / 4, r1 = r + 3, r2 = r + 7;
      rays += `<line x1="${cx + r1 * Math.cos(a)}" y1="${cy + r1 * Math.sin(a)}" x2="${cx + r2 * Math.cos(a)}" y2="${cy + r2 * Math.sin(a)}"/>`;
    }
    return `<g stroke="#ffb300" stroke-width="2.4" stroke-linecap="round">${rays}</g><circle cx="${cx}" cy="${cy}" r="${r}" fill="#ffc21a"/>`;
  };
  const moon = (cx, cy, r) => `<path d="M${cx + r * .3} ${cy - r}a${r} ${r} 0 1 0 ${r * .75} ${r * 1.45}A${r * .8} ${r * .8} 0 0 1 ${cx + r * .3} ${cy - r}z" fill="#f5c84c"/>`;
  const cloud = (fill, stroke, t = "") => `<path d="${CLOUD}" fill="${fill}" stroke="${stroke}" stroke-width="1.6" transform="${t}"/>`;
  window.WxIcon = function (key, night) {
    const orb = (cx, cy, r) => night ? moon(cx, cy, r) : sun(cx, cy, r);
    let body;
    switch (key) {
      case "clear": body = night ? moon(22, 24, 12) : sun(24, 24, 9); break;
      case "partly": body = orb(17, 16, 7) + cloud("#f4f7fa", "#a9b4c0", "translate(4 4) scale(.85)"); break;
      case "cloudy": body = orb(15, 14, 6.5) + cloud("#dfe5ec", "#97a3b0"); break;
      case "overcast": body = cloud("#c3ccd6", "#8a96a3", "translate(-6 -7) scale(.85)") + cloud("#a9b4c0", "#7d8996", "translate(4 0) scale(.92)"); break;
      case "rain": body = cloud("#b8c2cd", "#7d8996", "translate(0 -6)") +
        `<g stroke="#2a72d6" stroke-width="2.4" stroke-linecap="round"><line x1="17" y1="37" x2="15" y2="43"/><line x1="25" y1="37" x2="23" y2="43"/><line x1="33" y1="37" x2="31" y2="43"/></g>`; break;
      case "snow": body = cloud("#d3dae2", "#8a96a3", "translate(0 -6)") +
        `<g fill="#5b9bd5"><circle cx="16" cy="40" r="2.2"/><circle cx="24" cy="43" r="2.2"/><circle cx="32" cy="40" r="2.2"/></g>`; break;
      case "thunder": body = cloud("#8e99a6", "#5f6b78", "translate(0 -6)") + `<path d="M25 30l-6 9h5l-3 8 9-11h-5l3-6z" fill="#ffb300"/>`; break;
      case "fog": body = cloud("#dfe5ec", "#a9b4c0", "translate(0 -8)") +
        `<g stroke="#9aa5b1" stroke-width="2.4" stroke-linecap="round"><line x1="10" y1="36" x2="38" y2="36"/><line x1="14" y1="42" x2="34" y2="42"/></g>`; break;
      default: body = cloud("#dfe5ec", "#97a3b0");
    }
    return `<svg viewBox="0 0 48 48" aria-hidden="true">${body}</svg>`;
  };
})();
