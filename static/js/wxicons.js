/* 날씨 아이콘 (SVG 48×48 안쪽 그림). 키는 서버(core/live_weather.py WMO·SKY_ICON, dashboard.virtual_weather)와 같다.
 * 관측·예보 카드(live.js)와 지도 날씨 모드(map.js)가 같이 쓴다. 밤(18~06시)에는 '-night' 키(달)를 쓴다. */
(function () {
  const SUN = `<circle cx="24" cy="24" r="8.5" fill="#f6b40e"/><g stroke="#f6b40e" stroke-width="3" stroke-linecap="round">
    <path d="M24 6v5M24 37v5M6 24h5M37 24h5M11.3 11.3l3.5 3.5M33.2 33.2l3.5 3.5M11.3 36.7l3.5-3.5M33.2 14.8l3.5-3.5"/></g>`;
  const SUN_SM = `<g transform="translate(-5 -6) scale(.78)">${SUN}</g>`;
  const MOON = `<path d="M30.5 9.5A15 15 0 1 0 38.5 33 12 12 0 0 1 30.5 9.5z" fill="#f6c21a" stroke="#e0a800" stroke-width="1.2" stroke-linejoin="round"/>`;
  const MOON_SM = `<g transform="translate(-6 -7) scale(.8)">${MOON}</g>`;
  const CLOUD = (y, fill, stroke) => `<path transform="translate(0 ${y})" d="M15 36h20a7.5 7.5 0 0 0 .6-15A10.5 10.5 0 0 0 15.4 19 8.5 8.5 0 0 0 15 36z"
    fill="${fill}" stroke="${stroke}" stroke-width="2" stroke-linejoin="round"/>`;
  const W_CLOUD = CLOUD(0, "#ffffff", "#8b9bb0"), G_CLOUD = CLOUD(-4, "#d7dee8", "#8b9bb0");
  window.WxIcons = {
    clear: SUN,
    mostly: SUN_SM + CLOUD(4, "#ffffff", "#8b9bb0"),
    partly: SUN_SM + W_CLOUD,
    "clear-night": MOON,
    "mostly-night": MOON_SM + CLOUD(4, "#ffffff", "#8b9bb0"),
    "partly-night": MOON_SM + W_CLOUD,
    cloudy: `<g transform="translate(6 -6) scale(.8)">${CLOUD(0, "#c9d2de", "#8b9bb0")}</g>` + W_CLOUD,
    overcast: `<g transform="translate(6 -6) scale(.8)">${CLOUD(0, "#aab6c5", "#7d8ea4")}</g>` + CLOUD(0, "#c3ccd8", "#7d8ea4"),
    fog: `<g stroke="#8b9bb0" stroke-width="3" stroke-linecap="round"><path d="M9 18h30M6 25h36M9 32h30M13 39h22"/></g>`,
    drizzle: G_CLOUD + `<g stroke="#2f7fe0" stroke-width="2.5" stroke-linecap="round"><path d="M19 37l-1 3M27 37l-1 3"/></g>`,
    rain: G_CLOUD + `<g stroke="#2f7fe0" stroke-width="3" stroke-linecap="round"><path d="M17 36l-2 6M24 36l-2 6M31 36l-2 6"/></g>`,
    snow: G_CLOUD + `<g fill="#5aa0f0"><circle cx="17" cy="39" r="2.2"/><circle cx="24" cy="42" r="2.2"/><circle cx="31" cy="39" r="2.2"/></g>`,
    thunder: CLOUD(-4, "#9aa8ba", "#6f8097") + `<path d="M25 30l-6 9h5l-2 7 8-10h-5l3-6z" fill="#f6b40e" stroke="#d99400" stroke-width="1"/>`,
    unknown: `<circle cx="24" cy="24" r="10" fill="none" stroke="#8b9bb0" stroke-width="2.5" stroke-dasharray="3 3"/>`,
  };
})();
