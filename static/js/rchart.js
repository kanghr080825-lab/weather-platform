/* 반응형 차트: 서버가 만든 <div class="rchart" data-rchart data-spec="…"> 을 칸의 실제 너비에 맞춰 SVG 로 그린다.
 * viewBox 를 실제 픽셀 크기와 같게 잡아 글자 크기(10~11px)가 항상 그대로 읽히게 하고,
 * 눈금·범례·가로 라벨의 개수는 너비에 따라 다시 정한다. 칸 크기가 바뀌거나(창 크기, 카드 펼치기)
 * 나중에 삽입된 차트(<template> 복제 등)도 자동으로 다시 그린다.
 * 그리는 규칙은 core/charts.py 의 이전 SVG 함수와 같다. */
(function () {
  "use strict";

  const MIN_W = 60;   // 이보다 좁으면(숨김 상태) 그리지 않는다
  const LABEL_W = 58; // 가로축 라벨 하나가 차지하는 최소 폭(px)

  const r = (x) => Math.round(x * 10) / 10;
  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[c]));
  // 눈금 숫자: 100 이상은 천 단위 쉼표 정수, 그 밖은 소수 한 자리(끝의 0 제거)
  const fmt = (v) => (Math.abs(v) >= 100 ? Math.round(v).toLocaleString("en-US")
                                         : v.toFixed(1).replace(/\.?0+$/, ""));
  const fmtG = (v) => String(Number(v.toPrecision(6)));

  // 축 최댓값을 1·2·2.5·5×10^k 로 올림
  function nice(v) {
    if (v <= 0) return 1;
    const k = Math.pow(10, Math.floor(Math.log10(v)));
    return [1, 2, 2.5, 5, 10].map((m) => m * k).find((x) => x >= v);
  }

  function range(vals, zero = true) {
    const xs = vals.filter((v) => v != null);
    if (!xs.length) return [0, 1];
    const lo = Math.min(...xs), hi = Math.max(...xs);
    if (zero && lo >= 0) return [0, nice(hi * 1.15)];
    const pad = (hi - lo) * 0.25 || 1;
    return [Math.floor(lo - pad), Math.ceil(hi + pad)];
  }

  // 가로축 라벨을 찍을 자료 번호: 칸 너비가 좁을수록 건너뛰고, 마지막 라벨과 겹치는 앞 라벨은 뺀다
  // perIdx: 자료 한 칸의 가로 폭(px), pw: 그림 영역 폭(px)
  function labelIndexes(n, perIdx, pw) {
    const maxLabels = Math.max(2, Math.floor(pw / LABEL_W));
    const st = Math.max(1, Math.ceil(n / maxLabels));
    const idx = [];
    for (let i = 0; i < n; i += st) idx.push(i);
    if (idx[idx.length - 1] !== n - 1) idx.push(n - 1);
    if (idx.length > 1 && (idx[idx.length - 1] - idx[idx.length - 2]) * perIdx < LABEL_W) {
      idx.splice(idx.length - 2, 1);
    }
    return idx;
  }

  // 범례: items = [[이름, 색, 'bar'|'line']]. 너비가 모자라면 여러 줄로 나눈다.
  function legend(items, W) {
    const widths = items.map(([name]) => String(name).length * 11 + 26);
    const rows = [];
    let row = [], rowW = 0;
    items.forEach((item, i) => {
      if (row.length && rowW + widths[i] > W - 16) { rows.push(row); row = []; rowW = 0; }
      row.push([item, widths[i]]);
      rowW += widths[i];
    });
    if (row.length) rows.push(row);
    let svg = "";
    rows.forEach((rw, ri) => {
      const dy = ri * 16;
      let x = (W - rw.reduce((a, [, w]) => a + w, 0)) / 2;
      rw.forEach(([[name, color, kind], w]) => {
        svg += kind === "bar"
          ? `<rect x="${r(x)}" y="${6 + dy}" width="10" height="10" rx="5" fill="${color}"/>`
          : `<line x1="${r(x - 3)}" y1="${11 + dy}" x2="${r(x + 13)}" y2="${11 + dy}" stroke="${color}" stroke-width="2"/>`
            + `<circle cx="${r(x + 5)}" cy="${11 + dy}" r="3" fill="${color}"/>`;
        svg += `<text x="${r(x + 18)}" y="${15 + dy}" class="lg">${esc(name)}</text>`;
        x += w;
      });
    });
    return { svg, rows: Math.max(1, rows.length) };
  }

  // 막대(왼쪽 축) + 선(오른쪽 축) 혼합 차트
  function barLine(s, W) {
    const n = s.labels.length, H = s.h, hasLine = !!s.line;
    const items = [[s.barName, s.barColor, "bar"]];
    if (hasLine) items.push([s.lineName, s.lineColor, "line"]);
    const lg = legend(items, W);
    const left = 40, right = hasLine ? 40 : 12, top = 34 + (lg.rows - 1) * 16, bottom = 26;
    const pw = W - left - right, ph = H - top - bottom;
    const [b0, b1] = range(s.bars);
    const slot = pw / n;
    const by = (v, lo = b0, hi = b1) => top + ph * (hi - v) / ((hi - lo) || 1);
    const out = [lg.svg];

    for (let i = 0; i < 3; i++) {
      const v = b0 + (b1 - b0) * i / 2, y = r(by(v));
      out.push(`<line x1="${left}" y1="${y}" x2="${W - right}" y2="${y}" class="gl"/>`,
               `<text x="${left - 6}" y="${r(y + 4)}" text-anchor="end" class="tk">${fmt(v)}</text>`);
    }

    s.bars.forEach((v, i) => {
      const cx = left + slot * (i + 0.5);
      if (v != null) {
        const bw = Math.min(slot * 0.62, 46);
        out.push(`<rect x="${r(cx - bw / 2)}" y="${r(by(v))}" width="${r(bw)}" height="${r(by(b0) - by(v))}" `
                 + `fill="${s.barColor}" rx="2"><title>${esc(s.labels[i])}: ${fmt(v)}</title></rect>`);
        if (s.barValues && slot >= 30) {
          out.push(`<text x="${r(cx)}" y="${r(by(v) - 4)}" text-anchor="middle" class="vl">${fmt(v)}</text>`);
        }
      }
    });
    labelIndexes(n, slot, pw).forEach((i) => {
      out.push(`<text x="${r(left + slot * (i + 0.5))}" y="${H - 8}" text-anchor="middle" class="tk">${esc(s.labels[i])}</text>`);
    });

    (s.marks || []).forEach(([i, text, color]) => {
      if (i >= 0 && i < n && s.bars[i] != null) {
        const cx = left + slot * (i + 0.5), y = by(s.bars[i]);
        out.push(`<rect x="${r(cx - slot * 0.4)}" y="${r(y)}" width="${r(slot * 0.8)}" height="${r(by(b0) - y)}" `
                 + `fill="none" stroke="${color}" stroke-width="1.5" rx="2"/>`
                 + `<text x="${r(cx)}" y="${r(y - 5)}" text-anchor="middle" class="mk" fill="${color}">${esc(text)}</text>`);
      }
    });

    if (hasLine) {
      const [l0, l1] = range(s.line, false);
      const ly = (v) => by(v, l0, l1);
      for (let i = 0; i < 3; i++) {
        const v = l0 + (l1 - l0) * i / 2;
        out.push(`<text x="${W - right + 6}" y="${r(ly(v) + 4)}" class="tk">${fmt(v)}</text>`);
      }
      const pts = s.line.map((v, i) => (v == null ? null : [left + slot * (i + 0.5), ly(v), v])).filter(Boolean);
      if (pts.length) {
        out.push(`<polyline fill="none" stroke="${s.lineColor}" stroke-width="2" `
                 + `points="${pts.map(([x, y]) => `${r(x)},${r(y)}`).join(" ")}"/>`);
        pts.forEach(([x, y]) => out.push(`<circle cx="${r(x)}" cy="${r(y)}" r="3" fill="${s.lineColor}"/>`));
        const [x, y, v] = pts[pts.length - 1];
        out.push(`<text x="${r(x)}" y="${r(y - 8)}" text-anchor="middle" class="vl strong">${fmt(v)}</text>`);
      }
    }
    return `<svg class="dchart" viewBox="0 0 ${W} ${H}" role="img">${out.join("")}</svg>`;
  }

  // 여러 계열 선 그래프 (+ 위험 구간 음영)
  function multiLine(s, W) {
    const n = s.labels.length;
    if (n < 2) return "";
    const H = s.h;
    const lg = legend(s.series.map((x) => [x.name, x.color, "line"]), W);
    const left = 40, right = 30, top = 34 + (lg.rows - 1) * 16, bottom = 26;
    const pw = W - left - right, ph = H - top - bottom;
    const allVals = s.series.flatMap((x) => x.values).filter((v) => v != null);
    const bandVals = s.band ? [s.band[0], s.band[1]] : [];
    const [lo, hi] = range(allVals.concat(bandVals), false);
    const xy = (i, v) => [left + pw * i / (n - 1), top + ph * (hi - v) / ((hi - lo) || 1)];
    const out = [lg.svg];

    if (s.band) {
      const [b0, b1, name, color] = s.band;
      const y0 = xy(0, Math.min(Math.max(b1, lo), hi))[1], y1 = xy(0, Math.max(Math.min(b0, hi), lo))[1];
      out.push(`<rect x="${left}" y="${r(y0)}" width="${pw}" height="${r(y1 - y0)}" fill="${color}" opacity=".16"/>`,
               `<text x="${W - right - 4}" y="${r(y1 - 4)}" text-anchor="end" class="mk" fill="${color}">${esc(name)}</text>`);
    }

    for (let i = 0; i < 3; i++) {
      const v = lo + (hi - lo) * i / 2, y = r(xy(0, v)[1]);
      out.push(`<line x1="${left}" y1="${y}" x2="${W - right}" y2="${y}" class="gl"/>`,
               `<text x="${left - 6}" y="${r(y + 4)}" text-anchor="end" class="tk">${fmt(v)}</text>`);
    }

    labelIndexes(n, pw / (n - 1), pw).forEach((i) => {
      out.push(`<text x="${r(xy(i, lo)[0])}" y="${H - 8}" text-anchor="middle" class="tk">${esc(s.labels[i])}</text>`);
    });

    s.series.forEach(({ color, values }) => {
      const pts = values.map((v, i) => (v == null ? null : [...xy(i, v), v])).filter(Boolean);
      if (!pts.length) return;
      out.push(`<polyline fill="none" stroke="${color}" stroke-width="2" `
               + `points="${pts.map(([x, y]) => `${r(x)},${r(y)}`).join(" ")}"/>`);
      pts.forEach(([x, y]) => out.push(`<circle cx="${r(x)}" cy="${r(y)}" r="2.5" fill="${color}"/>`));
      if (s.endLabels) {
        const [x, y, v] = pts[pts.length - 1];
        out.push(`<text x="${r(x)}" y="${r(y - 7)}" text-anchor="middle" class="vl strong">${fmt(v)}</text>`);
      }
    });
    return `<svg class="dchart" viewBox="0 0 ${W} ${H}" role="img">${out.join("")}</svg>`;
  }

  // 한 줄 시계열 차트 (시각 라벨은 서버가 정해 준 시작·끝 문자열)
  function lineChart(s, W) {
    const n = s.values.length, H = s.h;
    const vals = s.values.filter((v) => v != null);
    let vmin = Math.min(...vals), vmax = Math.max(...vals);
    if (vmax === vmin) { vmin -= 1; vmax += 1; }
    const left = 46, right = 12, top = 24, bottom = 26;
    const x = (i) => left + (W - left - right) * i / Math.max(n - 1, 1);
    const y = (v) => top + (H - top - bottom) * (vmax - v) / (vmax - vmin);

    const segs = [];
    let cur = [];
    s.values.forEach((v, i) => {
      if (v == null) { if (cur.length) segs.push(cur); cur = []; } else cur.push(`${r(x(i))},${r(y(v))}`);
    });
    if (cur.length) segs.push(cur);
    const lines = segs.map((sg) => `<polyline fill="none" stroke="${s.color}" stroke-width="2" points="${sg.join(" ")}"/>`).join("");
    return `<svg class="chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(s.title)}">`
      + `<text x="${left}" y="15" class="chart-title">${esc(s.title)}</text>`
      + `<line x1="${left}" y1="${top}" x2="${left}" y2="${H - bottom}" class="axis"/>`
      + `<line x1="${left}" y1="${H - bottom}" x2="${W - right}" y2="${H - bottom}" class="axis"/>`
      + `<text x="${left - 4}" y="${top + 4}" text-anchor="end" class="tick">${fmtG(vmax)}</text>`
      + `<text x="${left - 4}" y="${H - bottom}" text-anchor="end" class="tick">${fmtG(vmin)}</text>`
      + `<text x="${left}" y="${H - 8}" class="tick">${esc(s.t0)}</text>`
      + `<text x="${W - right}" y="${H - 8}" text-anchor="end" class="tick">${esc(s.t1)}</text>`
      + `${lines}</svg>`;
  }

  const RENDER = { bar: barLine, multi: multiLine, line: lineChart };
  const specs = new WeakMap();
  const drawnWidth = new WeakMap();
  const pending = new Set();

  function draw(el) {
    const w = Math.floor(el.clientWidth);
    if (w < MIN_W || drawnWidth.get(el) === w) return;
    const fn = RENDER[el.dataset.rchart];
    if (!fn) return;
    let spec = specs.get(el);
    if (!spec) {
      try { spec = JSON.parse(el.dataset.spec); } catch (e) { return; }
      specs.set(el, spec);
    }
    el.innerHTML = fn(spec, w);
    drawnWidth.set(el, w);
  }

  // ResizeObserver 콜백 안에서 바로 그리면 "loop completed" 경고가 나므로 뒤로 미룬다.
  // (requestAnimationFrame 은 배경 탭에서 멈추므로 setTimeout 을 쓴다)
  function schedule(el) {
    if (pending.has(el)) return;
    pending.add(el);
    setTimeout(() => { pending.delete(el); draw(el); }, 0);
  }

  // 칸 크기 변화(창 크기, 카드 펼치기)는 ResizeObserver 로 본다.
  const ro = "ResizeObserver" in window
    ? new ResizeObserver((entries) => entries.forEach((e) => schedule(e.target)))
    : null;

  // 새로 들어온 차트(페이지 로드, <template> 복제, 카드 이동)는 바로 그린다.
  // clientWidth 를 읽으면 배치가 확정되므로 프레임을 기다릴 필요가 없다.
  function observe(node) {
    if (!(node instanceof Element)) return;
    const els = node.matches("[data-rchart]") ? [node] : [];
    node.querySelectorAll("[data-rchart]").forEach((el) => els.push(el));
    els.forEach((el) => { draw(el); if (ro) ro.observe(el); });
  }
  observe(document.body);
  new MutationObserver((list) => list.forEach((m) => m.addedNodes.forEach(observe)))
    .observe(document.body, { childList: true, subtree: true });

  if (!ro) {  // ResizeObserver 가 없는 브라우저: 창 크기가 바뀔 때 다시 그린다
    let timer = null;
    window.addEventListener("resize", () => {
      clearTimeout(timer);
      timer = setTimeout(() => document.querySelectorAll("[data-rchart]").forEach(draw), 120);
    });
  }
})();
