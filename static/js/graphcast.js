/* AI기상모델(GraphCast) 영역 예보도: 항목·예보시각을 바꾸면 서버 JSON 을 받아 canvas 에 그린다. */
(function () {
  "use strict";

  var root = document.getElementById("gcMap");
  if (!root) return;

  var url = root.getAttribute("data-url");
  var varSel = document.getElementById("gcVar");
  var leadSel = document.getElementById("gcLead");
  var canvas = document.getElementById("gcCanvas");
  var info = document.getElementById("gcInfo");
  var legend = document.getElementById("gcLegend");
  var ctx = canvas.getContext("2d");
  var last = null;
  var seq = 0;
  var coast = null; // 해안선 (Natural Earth 50m, 동아시아 영역으로 줄인 자료)

  // 색 띠 (낮은 값 -> 높은 값)
  var RAMPS = {
    t2m_c: [[40, 70, 170], [90, 150, 220], [240, 245, 250], [250, 190, 90], [200, 40, 35]],
    msl_hpa: [[70, 40, 110], [60, 110, 190], [170, 220, 220], [250, 245, 200], [200, 110, 40]],
    wind_ms: [[255, 255, 255], [170, 215, 240], [80, 160, 210], [230, 170, 60], [170, 30, 60]],
    precip_mm: [[255, 255, 255], [180, 220, 250], [70, 140, 220], [40, 80, 170], [120, 40, 140]]
  };

  function rampColor(t, ramp) {
    var x = Math.max(0, Math.min(1, t)) * (ramp.length - 1);
    var i = Math.min(ramp.length - 2, Math.floor(x));
    var f = x - i;
    var a = ramp[i];
    var b = ramp[i + 1];
    return [
      Math.round(a[0] + (b[0] - a[0]) * f),
      Math.round(a[1] + (b[1] - a[1]) * f),
      Math.round(a[2] + (b[2] - a[2]) * f)
    ];
  }

  function rgb(c) {
    return "rgb(" + c[0] + "," + c[1] + "," + c[2] + ")";
  }

  function drawLegend(d, ramp) {
    legend.textContent = "";
    var bar = document.createElement("div");
    bar.className = "gc-bar";
    var stops = ramp.map(function (c, i) {
      return rgb(c) + " " + Math.round((i / (ramp.length - 1)) * 100) + "%";
    });
    bar.style.background = "linear-gradient(to right," + stops.join(",") + ")";
    var lo = document.createElement("span");
    lo.textContent = d.range[0] + " " + d.unit;
    var hi = document.createElement("span");
    hi.textContent = d.range[1] + " " + d.unit;
    hi.className = "gc-hi";
    legend.appendChild(lo);
    legend.appendChild(bar);
    legend.appendChild(hi);
  }

  function draw(d) {
    last = d;
    var ny = d.lat.length;
    var nx = d.lon.length;
    if (!ny || !nx || d.values.length !== ny * nx) {
      info.textContent = "격자 자료 형식이 맞지 않습니다.";
      return;
    }
    var latMax = Math.max.apply(null, d.lat);
    var latMin = Math.min.apply(null, d.lat);
    var lonMin = Math.min.apply(null, d.lon);
    var lonMax = Math.max.apply(null, d.lon);
    var stepLat = ny > 1 ? (latMax - latMin) / (ny - 1) : 0.25;
    var stepLon = nx > 1 ? (lonMax - lonMin) / (nx - 1) : 0.25;

    // 가로 세로 비율: 위도 1도와 경도 1도의 길이가 다르므로 중위도(37도) 기준으로 보정한다.
    var aspect = ((latMax - latMin) + stepLat) / (((lonMax - lonMin) + stepLon) * Math.cos(37 * Math.PI / 180));
    var dpr = window.devicePixelRatio || 1;
    var W = Math.min(root.clientWidth - 24, 760);
    var H = Math.round(W * aspect);
    canvas.style.width = W + "px";
    canvas.style.height = H + "px";
    canvas.width = Math.round(W * dpr);
    canvas.height = Math.round(H * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, W, H);

    var pxLon = W / ((lonMax - lonMin) + stepLon);
    var pxLat = H / ((latMax - latMin) + stepLat);
    function X(lon) { return (lon - (lonMin - stepLon / 2)) * pxLon; }
    function Y(lat) { return (latMax + stepLat / 2 - lat) * pxLat; }

    var ramp = RAMPS[d.var] || RAMPS.t2m_c;
    var span = d.range[1] - d.range[0];
    var cw = pxLon * stepLon;
    var ch = pxLat * stepLat;
    for (var i = 0; i < ny; i++) {
      for (var j = 0; j < nx; j++) {
        var v = d.values[i * nx + j];
        ctx.fillStyle = v === null ? "#d5dbe3" : rgb(rampColor((v - d.range[0]) / span, ramp));
        ctx.fillRect(X(d.lon[j]) - cw / 2, Y(d.lat[i]) - ch / 2, cw + 0.6, ch + 0.6);
      }
    }

    // 해안선 (영역 격자 위에 얇은 선으로)
    if (coast) {
      ctx.lineWidth = 1;
      ctx.strokeStyle = "rgba(25,35,50,0.8)";
      ctx.beginPath();
      coast.lines.forEach(function (line) {
        line.forEach(function (p, k) {
          if (k === 0) ctx.moveTo(X(p[0]), Y(p[1]));
          else ctx.lineTo(X(p[0]), Y(p[1]));
        });
      });
      ctx.stroke();
    }

    // 지점 표시
    ctx.font = "12px 'Malgun Gothic', 'Noto Sans KR', sans-serif";
    ctx.textBaseline = "middle";
    d.stations.forEach(function (s) {
      var x = X(s.lon);
      var y = Y(s.lat);
      ctx.beginPath();
      ctx.arc(x, y, 4, 0, Math.PI * 2);
      ctx.fillStyle = "#ffffff";
      ctx.fill();
      ctx.lineWidth = 1.5;
      ctx.strokeStyle = "#1b2a3a";
      ctx.stroke();
    });

    drawLegend(d, ramp);
    info.textContent = d.label + " · 초기 " + d.init + " · 예보 +" + d.lead + "h (" + d.valid + ")";
  }

  function load() {
    var token = ++seq;
    var query = "?var=" + encodeURIComponent(varSel.value) + "&lead=" + encodeURIComponent(leadSel.value);
    info.textContent = "영역 자료를 불러오는 중입니다...";
    fetch(url + query, { credentials: "same-origin", headers: { Accept: "application/json" } })
      .then(function (res) { return res.json().then(function (body) { return { ok: res.ok, body: body }; }); })
      .then(function (r) {
        if (token !== seq) return;
        if (!r.body.ready) {
          info.textContent = r.body.message || "자료가 아직 없습니다.";
          return;
        }
        draw(r.body);
      })
      .catch(function () {
        if (token === seq) info.textContent = "자료를 불러오지 못했습니다. 잠시 뒤 다시 시도하세요.";
      });
  }

  var coastUrl = root.getAttribute("data-coast");
  if (coastUrl) {
    fetch(coastUrl, { credentials: "same-origin" })
      .then(function (res) { return res.json(); })
      .then(function (data) {
        coast = data;
        if (last) draw(last);
      })
      .catch(function () { /* 해안선이 없어도 영역도는 그린다 */ });
  }

  varSel.addEventListener("change", load);
  leadSel.addEventListener("change", load);
  var resizeTimer = null;
  window.addEventListener("resize", function () {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(function () { if (last) draw(last); }, 150);
  });
  load();
})();
