/* 반응형 차트: 서버가 만든 <div class="rchart" data-rchart="종류" data-spec="JSON"> 을 칸의 실제 너비에 맞춰 SVG 로 그린다.
 * 글자 크기는 CSS px 그대로 유지하고, 눈금·범례·라벨 개수와 배치(지도 옆·아래, 범례 줄바꿈)는 너비에 따라 정한다.
 * 칸 크기가 바뀌거나(창 크기, 카드 펼치기) 나중에 삽입된 차트(<template> 복제, 차트 선택)도 다시 그린다.
 * 종류: bar·multi·line(시계열) · map(지도) · rose(바람장미) · range(기온 범위) · grid(히트맵·시간표)
 *       stacked(세로 누적 막대) · hbars(가로 누적 막대) · xbars(측풍) · scatter(산점도) · dial(풍향 다이얼) */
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
  const rad = (d) => (d * Math.PI) / 180;

  // 텍스트 요소 (x, y 는 기준선 위치)
  function T(x, y, text, cls, anchor, fill) {
    let a = ` x="${r(x)}" y="${r(y)}"`;
    if (cls) a += ` class="${cls}"`;
    if (anchor) a += ` text-anchor="${anchor}"`;
    if (fill) a += ` fill="${fill}"`;
    return `<text${a}>${esc(text)}</text>`;
  }
  const svg = (W, H, body, cls = "dchart") =>
    `<svg class="${cls}" viewBox="0 0 ${r(W)} ${r(H)}" role="img">${body}</svg>`;

  function range(vals, zero = true) {
    const xs = vals.filter((v) => v != null);
    if (!xs.length) return [0, 1];
    const lo = Math.min(...xs), hi = Math.max(...xs);
    const nice = (v) => {
      if (v <= 0) return 1;
      const k = Math.pow(10, Math.floor(Math.log10(v)));
      return [1, 2, 2.5, 5, 10].map((m) => m * k).find((x) => x >= v);
    };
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

  // 긴 글을 최대 폭(px)에 맞춰 줄바꿈한다 (한글은 10px, 그 밖은 약 5.5px 로 어림)
  function wrapLines(text, maxW) {
    const lines = [];
    let line = "", w = 0;
    for (const ch of String(text)) {
      const cw = ch.charCodeAt(0) > 255 ? 10 : 5.5;
      if (w + cw > maxW && line) { lines.push(line); line = ""; w = 0; }
      line += ch;
      w += cw;
    }
    if (line) lines.push(line);
    return lines;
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
    let out = "";
    rows.forEach((rw, ri) => {
      const dy = ri * 16;
      let x = (W - rw.reduce((a, [, w]) => a + w, 0)) / 2;
      rw.forEach(([[name, color, kind], w]) => {
        out += kind === "bar"
          ? `<rect x="${r(x)}" y="${6 + dy}" width="10" height="10" rx="5" fill="${color}"/>`
          : `<line x1="${r(x - 3)}" y1="${11 + dy}" x2="${r(x + 13)}" y2="${11 + dy}" stroke="${color}" stroke-width="2"/>`
            + `<circle cx="${r(x + 5)}" cy="${11 + dy}" r="3" fill="${color}"/>`;
        out += T(x + 18, 15 + dy, name, "lg");
        x += w;
      });
    });
    return { svg: out, rows: Math.max(1, rows.length) };
  }

  // ── 막대·선 (시계열) ──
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
               T(left - 6, y + 4, fmt(v), "tk", "end"));
    }
    s.bars.forEach((v, i) => {
      const cx = left + slot * (i + 0.5);
      if (v != null) {
        const bw = Math.min(slot * 0.62, 46);
        out.push(`<rect x="${r(cx - bw / 2)}" y="${r(by(v))}" width="${r(bw)}" height="${r(by(b0) - by(v))}" `
                 + `fill="${s.barColor}" rx="2"><title>${esc(s.labels[i])}: ${fmt(v)}</title></rect>`);
        if (s.barValues && slot >= 30) out.push(T(cx, by(v) - 4, fmt(v), "vl", "middle"));
      }
    });
    labelIndexes(n, slot, pw).forEach((i) => out.push(T(left + slot * (i + 0.5), H - 8, s.labels[i], "tk", "middle")));
    (s.marks || []).forEach(([i, text, color]) => {
      if (i >= 0 && i < n && s.bars[i] != null) {
        const cx = left + slot * (i + 0.5), y = by(s.bars[i]);
        out.push(`<rect x="${r(cx - slot * 0.4)}" y="${r(y)}" width="${r(slot * 0.8)}" height="${r(by(b0) - y)}" `
                 + `fill="none" stroke="${color}" stroke-width="1.5" rx="2"/>`
                 + T(cx, y - 5, text, "mk", "middle", color));
      }
    });
    if (hasLine) {
      const [l0, l1] = range(s.line, false);
      const ly = (v) => by(v, l0, l1);
      for (let i = 0; i < 3; i++) {
        const v = l0 + (l1 - l0) * i / 2;
        out.push(T(W - right + 6, ly(v) + 4, fmt(v), "tk"));
      }
      const pts = s.line.map((v, i) => (v == null ? null : [left + slot * (i + 0.5), ly(v), v])).filter(Boolean);
      if (pts.length) {
        out.push(`<polyline fill="none" stroke="${s.lineColor}" stroke-width="2" `
                 + `points="${pts.map(([x, y]) => `${r(x)},${r(y)}`).join(" ")}"/>`);
        pts.forEach(([x, y]) => out.push(`<circle cx="${r(x)}" cy="${r(y)}" r="3" fill="${s.lineColor}"/>`));
        const [x, y, v] = pts[pts.length - 1];
        out.push(T(x, y - 8, fmt(v), "vl strong", "middle"));
      }
    }
    return svg(W, H, out.join(""));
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
    const [lo, hi] = range(allVals.concat(bandVals), !!s.zero);
    const xy = (i, v) => [left + pw * i / (n - 1), top + ph * (hi - v) / ((hi - lo) || 1)];
    const out = [lg.svg];

    if (s.band) {
      const [b0, b1, name, color] = s.band;
      const y0 = xy(0, Math.min(Math.max(b1, lo), hi))[1], y1 = xy(0, Math.max(Math.min(b0, hi), lo))[1];
      out.push(`<rect x="${left}" y="${r(y0)}" width="${pw}" height="${r(y1 - y0)}" fill="${color}" opacity=".16"/>`,
               T(W - right - 4, y1 - 4, name, "mk", "end", color));
    }
    for (let i = 0; i < 3; i++) {
      const v = lo + (hi - lo) * i / 2, y = r(xy(0, v)[1]);
      out.push(`<line x1="${left}" y1="${y}" x2="${W - right}" y2="${y}" class="gl"/>`,
               T(left - 6, y + 4, fmt(v), "tk", "end"));
    }
    labelIndexes(n, pw / (n - 1), pw).forEach((i) =>
      out.push(T(xy(i, lo)[0], H - 8, s.labels[i], "tk", "middle")));
    s.series.forEach(({ color, values }) => {
      const pts = values.map((v, i) => (v == null ? null : [...xy(i, v), v])).filter(Boolean);
      if (!pts.length) return;
      out.push(`<polyline fill="none" stroke="${color}" stroke-width="2" `
               + `points="${pts.map(([x, y]) => `${r(x)},${r(y)}`).join(" ")}"/>`);
      pts.forEach(([x, y]) => out.push(`<circle cx="${r(x)}" cy="${r(y)}" r="2.5" fill="${color}"/>`));
      if (s.endLabels) {
        const [x, y, v] = pts[pts.length - 1];
        out.push(T(x, y - 7, fmt(v), "vl strong", "middle"));
      }
    });
    return svg(W, H, out.join(""));
  }

  // 한 줄 시계열 (시각 라벨은 서버가 정해 준 시작·끝 문자열)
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
      + T(left, 15, s.title, "chart-title")
      + `<line x1="${left}" y1="${top}" x2="${left}" y2="${H - bottom}" class="axis"/>`
      + `<line x1="${left}" y1="${H - bottom}" x2="${W - right}" y2="${H - bottom}" class="axis"/>`
      + T(left - 4, top + 4, fmtG(vmax), "tick", "end")
      + T(left - 4, H - bottom, fmtG(vmin), "tick", "end")
      + T(left, H - 8, s.t0, "tick")
      + T(W - right, H - 8, s.t1, "tick", "end")
      + `${lines}</svg>`;
  }

  // ── 지도 요소 (지도 단위 좌표) ──
  function prim(p) {
    if (p.k === "c") {
      return `<circle cx="${p.x}" cy="${p.y}" r="${p.r}"${p.fill ? ` fill="${p.fill}"` : ""}`
        + `${p.cls ? ` class="${p.cls}"` : ""}${p.fo != null ? ` fill-opacity="${p.fo}"` : ""}`
        + `${p.stroke ? ` stroke="${p.stroke}"` : ""}/>`;
    }
    if (p.k === "t") return T(p.x, p.y, p.text, p.cls, p.anchor, p.fill);
    if (p.k === "l") {
      return `<line x1="${p.x1}" y1="${p.y1}" x2="${p.x2}" y2="${p.y2}" stroke="${p.stroke}" stroke-width="${p.sw}"`
        + `${p.cap ? ` stroke-linecap="${p.cap}"` : ""}/>`;
    }
    if (p.k === "p") return `<polygon points="${p.pts.map((q) => q.join(",")).join(" ")}" fill="${p.fill}"/>`;
    return "";
  }

  // 지도: 지도 단위로 그린 뒤 칸 너비에 맞춰 확대한다. 옆 범례는 넓으면 오른쪽, 좁으면 지도 아래에 둔다.
  function mapChart(s, W) {
    const SIDE_W = 170;
    const wide = W >= 420;
    const mapPx = wide ? Math.min(s.W * 1.5, W - SIDE_W - 14) : Math.min(W, s.W * 1.5);
    const k = mapPx / s.W, mapH = s.H * k;
    const sx = wide ? mapPx + 14 : 0, sw = wide ? SIDE_W : W;
    let y = (wide ? 0 : mapH + 14) + 18;
    const out = [];
    s.side.legend.forEach(([color, label]) => {
      out.push(`<rect x="${r(sx)}" y="${r(y - 9)}" width="11" height="11" rx="3" fill="${color}"/>`, T(sx + 17, y, label, "vm-lg"));
      y += 17;
    });
    y += 10;
    out.push(T(sx, y, s.side.title, "vm-st"));
    y += 6;
    s.side.rows.forEach(([name, val]) => {
      y += 18;
      out.push(`<line x1="${r(sx)}" y1="${r(y + 6)}" x2="${r(sx + sw - 4)}" y2="${r(y + 6)}" class="gl"/>`,
               T(sx, y, name, "vm-row"), T(sx + sw - 6, y, val, "vm-val", "end"));
    });
    const sideBottom = y + 10;
    const H = wide ? Math.max(mapH, sideBottom) : sideBottom;
    const marks = s.marks.map((m) => `<g><title>${esc(m.title)}</title>${m.items.map(prim).join("")}</g>`).join("");
    const map = `<g transform="scale(${k.toFixed(4)})"><rect class="vm-sea" width="${s.W}" height="${s.H}" rx="6"/>`
      + `<use href="#kr-base" width="${s.W}" height="${s.H}"/>${marks}</g>`;
    return svg(W, H, map + out.join(""));
  }

  // 바람장미: 넓으면 원 왼쪽·범례 오른쪽, 좁으면 원 위·범례 아래
  function rose(s, W) {
    const wide = W >= 340;
    const R = wide ? 98 : Math.min(98, W / 2 - 26);
    const cx = wide ? 120 : W / 2, cy = wide ? 118 : R + 26;
    const out = [];
    for (let i = 1; i <= 4; i++) {
      const rr = R * i / 4;
      out.push(`<circle cx="${r(cx)}" cy="${r(cy)}" r="${r(rr)}" class="gl" fill="none"/>`,
               T(cx + 3, cy - rr + 10, `${fmtG(s.fmax * i / 4)}%`, "tk"));
    }
    [["N", 0], ["E", 90], ["S", 180], ["W", 270]].forEach(([lab, ang]) => {
      const a = rad(ang);
      out.push(T(cx + Math.sin(a) * (R + 10), cy - Math.cos(a) * (R + 10) + 4, lab, "vl strong", "middle"));
    });
    const wedge = (a, r0, r1, w = 9) => {
      const a0 = rad(a - w), a1 = rad(a + w);
      const p = (aa, rr) => `${r(cx + Math.sin(aa) * rr)},${r(cy - Math.cos(aa) * rr)}`;
      return `M${p(a0, r0)} L${p(a0, r1)} A${r(r1)},${r(r1)} 0 0 1 ${p(a1, r1)} L${p(a1, r0)} A${r(r0)},${r(r0)} 0 0 0 ${p(a0, r0)}Z`;
    };
    s.freq.forEach((sec, i) => {
      let r0 = 0;
      sec.forEach((f, k) => {
        if (f <= 0) return;
        const r1 = r0 + R * f / s.fmax;
        out.push(`<path d="${wedge(i * 22.5, Math.max(r0, 0.5), r1)}" fill="${s.legend[k][0]}" stroke="var(--panel)" stroke-width=".6">`
                 + `<title>${fmtG(i * 22.5)}° ${esc(s.titles[k])} ${f.toFixed(1)}%</title></path>`);
        r0 = r1;
      });
    });
    const lx = wide ? 250 : 16;
    const ly = wide ? 40 : cy + R + 30;
    s.legend.forEach(([color, label], k) => {
      out.push(`<rect x="${lx}" y="${ly + k * 20}" width="12" height="12" rx="3" fill="${color}"/>`,
               T(lx + 18, ly + 10 + k * 20, label, "lg"));
    });
    // 범례가 많으면(풍속 구간 6개) 아래 글을 그만큼 내린다
    const legH = s.legend.length * 20 + 8;
    const iy = wide ? Math.max(128, ly + legH + 8) : ly + Math.max(68, legH + 8);
    if (s.runway != null) {
      const a = rad(s.runway), dx = Math.sin(a) * R, dy = Math.cos(a) * R;
      out.push(`<line x1="${r(cx - dx)}" y1="${r(cy + dy)}" x2="${r(cx + dx)}" y2="${r(cy - dy)}" `
               + `stroke="var(--ink)" stroke-width="3" opacity=".75"/>`);
    }
    out.push(T(lx, iy, "주풍향", "lg"), T(lx, iy + 20, s.dom, "vl strong big"), T(lx, iy + 46, s.calmLabel || "무풍(1kt 미만)", "lg"),
             T(lx, iy + 64, `${s.calm.toFixed(1)}%`, "vl strong"), T(lx, iy + 86, s.foot || `관측 ${s.total}건 · 24시간`, "tk"));
    return svg(W, wide ? Math.max(236, iy + 92) : iy + 92, out.join(""));
  }

  // 지점별 기온 범위 (24시간 최저·최고·현재)
  function rangeChart(s, W) {
    const left = 74, right = 14, top = 24, rh = 14;
    const H = top + rh * s.rows.length + 22;
    const X = (v) => left + (W - left - right) * (v - s.lo) / (s.hi - s.lo);
    const out = [T(left, 13, "● 최저 ● 최고 │ 현재 (24시간, 북→남)", "lg")];
    const step = Math.max(1, Math.floor((s.hi - s.lo) / 5));
    for (let t = s.lo; t <= s.hi; t += step) {
      out.push(`<line x1="${r(X(t))}" y1="${top - 4}" x2="${r(X(t))}" y2="${r(H - 20)}" class="gl"/>`,
               T(X(t), H - 6, `${t}°`, "tk", "middle"));
    }
    s.rows.forEach(([name, mn, mxv, cur], i) => {
      const y = top + rh * i + 6;
      out.push(T(left - 6, y + 4, name, "tk", "end"),
        `<line x1="${r(X(mn))}" y1="${r(y)}" x2="${r(X(mxv))}" y2="${r(y)}" stroke="var(--flow-line)" stroke-width="4" stroke-linecap="round"/>`,
        `<circle cx="${r(X(mn))}" cy="${r(y)}" r="4" fill="#3b6fd8"><title>최저 ${fmtG(mn)}℃</title></circle>`,
        `<circle cx="${r(X(mxv))}" cy="${r(y)}" r="4" fill="#e2574c"><title>최고 ${fmtG(mxv)}℃</title></circle>`,
        `<line x1="${r(X(cur))}" y1="${r(y - 5)}" x2="${r(X(cur))}" y2="${r(y + 5)}" stroke="var(--ink)" stroke-width="2"><title>현재 ${fmtG(cur)}℃</title></line>`);
    });
    return svg(W, H, out.join(""));
  }

  // 격자(히트맵·작전가능 시간표): 행 = 지점·기지, 열 = 시각, 칸마다 색
  function gridChart(s, W) {
    const nR = s.rows.length, nC = s.cols.length;
    const left = s.rowLabelW || 70, ch = s.ch || 12, colEvery = s.colEvery || 3;
    const hasTop = !!(s.top && s.top.length), hasBottom = !!(s.bottom && s.bottom.length);
    const top = hasTop ? 30 : 8;
    const cw = (W - left - 6) / nC;
    const gb = top + ch * nR;
    const H = hasBottom ? gb + 42 : gb + 22;
    const out = [];
    if (hasTop) out.push(legend(s.top, W).svg);
    s.rows.forEach((name, i) => out.push(T(left - 5, top + ch * i + ch - 3, name, "tk", "end")));
    s.cells.forEach(([ri, ci, color, title]) => {
      out.push(`<rect x="${r(left + ci * cw)}" y="${r(top + ch * ri)}" width="${r(cw - 0.8)}" height="${r(ch - 0.8)}" `
               + `rx="1.5" fill="${color}"><title>${esc(title)}</title></rect>`);
    });
    (s.dayLines || []).forEach((c) => {
      const x = r(left + c * cw);
      out.push(`<line x1="${x}" y1="${top - 2}" x2="${x}" y2="${r(gb + 4)}" stroke="var(--ink)" stroke-dasharray="2 2"/>`);
    });
    s.cols.forEach((lab, c) => { if (c % colEvery === 0) out.push(T(left + c * cw + cw / 2, gb + 14, lab, "tk", "middle")); });
    if (hasBottom) {
      s.bottom.forEach(([color, label], i) => {
        out.push(`<rect x="${r(left + i * 50)}" y="${gb + 20}" width="50" height="8" fill="${color}"/>`,
                 T(left + i * 50, gb + 38, label, "tk"));
      });
    }
    return svg(W, H, out.join(""));
  }

  // 세로 누적 막대 (비행범주·작전영향 추이): 막대마다 아래→위 순서의 구간
  function stackedChart(s, W) {
    const H = s.h, left = s.left || 34, right = 10, top = 34, bottom = 26;
    const pw = W - left - right, ph = H - top - bottom;
    const n = s.labels.length, slot = pw / n;
    const out = [legend(s.legend, W).svg];
    s.yTicks.forEach(([v, lab]) => {
      const y = top + ph * (1 - v / s.yMax);
      out.push(`<line x1="${left}" y1="${r(y)}" x2="${W - right}" y2="${r(y)}" class="gl"/>`, T(left - 5, y + 4, lab, "tk", "end"));
    });
    s.bars.forEach((segs, i) => {
      let y = top + ph;
      segs.forEach((g) => {
        const hgt = ph * g.v / s.yMax;
        y -= hgt;
        out.push(`<rect x="${r(left + slot * i + 1)}" y="${r(y)}" width="${r(slot - 2)}" height="${r(hgt)}" fill="${g.color}">`
                 + `<title>${esc(g.title)}</title></rect>`);
      });
    });
    s.labels.forEach((lab, i) => {
      if (i % s.labelEvery === 0 || (s.lastLabel && i === n - 1)) out.push(T(left + slot * (i + 0.5), H - 8, lab, "tk", "middle"));
    });
    return svg(W, H, out.join(""));
  }

  // 가로 누적 막대 (제한 요인·임무별·기지별 가능 시간): scale 'fraction' 은 한 행 전체가 100%
  function hbars(s, W) {
    const left = s.labelW, pw = W - left - s.padR, rh = s.rh, bh = s.bh;
    const out = [];
    if (s.legend && s.legend.length) out.push(legend(s.legend, W).svg);
    s.rows.forEach((row, i) => {
      const y = s.top + rh * i;
      const total = s.scale === "fraction" ? row.segs.reduce((a, g) => a + g.v, 0) : s.vmax;
      let x = left;
      out.push(T(left - 6, y + s.labelDy, row.label, s.labelCls, "end"));
      row.segs.forEach((g) => {
        if (!g.v) return;
        const w = pw * g.v / total;
        out.push(`<rect x="${r(x)}" y="${r(y + s.by)}" width="${r(w)}" height="${bh}" fill="${g.color}" rx="2">`
                 + `<title>${esc(g.title)}</title></rect>`);
        if (s.segText && g.text && w > 14) out.push(T(x + w / 2, y + s.by + bh / 2 + 4, g.text, "vm-in", "middle"));
        x += w;
      });
      if (row.end) out.push(T(s.endMode === "bar" ? x + 5 : left + pw + 5, y + s.endDy, row.end, s.endCls));
    });
    let H = s.h;
    if (s.foot) {  // 주석은 칸 너비에 맞춰 여러 줄로 접는다
      const lines = wrapLines(s.foot, W - left - 4);
      const y0 = s.h - 6;
      lines.forEach((ln, i) => out.push(T(left, y0 + i * 13, ln, "tk")));
      H = y0 + (lines.length - 1) * 13 + 6;
    }
    return svg(W, H, out.join(""));
  }

  // 측풍: 기지별 측풍 막대와 제한·불가 기준선
  function xbars(s, W) {
    const left = s.left, top = s.top, rh = s.rh, vmax = s.vmax, n = s.rows.length;
    const X = (v) => left + (W - left - 16) * v / vmax;
    const out = [legend(s.legend, W).svg];
    s.rows.forEach((row, i) => {
      const y = top + rh * i;
      out.push(T(left - 5, y + 10, row.label, s.labelCls, "end"));
      out.push(`<rect x="${r(left)}" y="${r(y + 2)}" width="${r(X(row.v) - left)}" height="${s.barH}" rx="2" fill="${row.color}">`
               + `<title>${esc(row.title)}</title></rect>`);
      out.push(T(X(row.v) + 3, y + 10, fmtG(row.v), "tk"));
      if (row.lim) {
        row.lim.forEach((lv, j) => out.push(`<line x1="${r(X(lv))}" y1="${y}" x2="${r(X(lv))}" y2="${y + 13}" `
                                            + `stroke="${s.limColors[j]}" stroke-width="2"/>`));
      }
    });
    const yb = top + rh * n + 14;
    s.ticks.forEach((v) => out.push(T(X(v), yb, `${v}kt`, "tk", "middle")));
    return svg(W, yb + 6, out.join(""));
  }

  // 시정·운고 산점도: 판정 구역 음영 + 기지 점
  function scatter(s, W) {
    const left = 44, right = 12, top = 14, bottom = 32, H = s.h;
    const pw = W - left - right, ph = H - top - bottom;
    const X = (km) => left + pw * km / s.xmax;
    const Y = (ft) => top + ph * (1 - ft / s.ymax);
    const out = [];
    s.bands.forEach((b) => out.push(`<rect x="${r(X(b.x0))}" y="${r(Y(b.y1))}" width="${r(X(b.x1) - X(b.x0))}" `
                                    + `height="${r(Y(b.y0) - Y(b.y1))}" fill="${b.color}" opacity="${b.op}"/>`));
    s.bandLabels.forEach((b) => out.push(T(X(b.x) - 3, top + 12, b.text, "mk", "end", b.color)));
    s.xTicks.forEach(([km, lab]) => out.push(`<line x1="${r(X(km))}" y1="${top}" x2="${r(X(km))}" y2="${r(top + ph)}" class="gl"/>`,
                                             T(X(km), H - 16, lab, "tk", "middle")));
    s.yTicks.forEach(([ft, lab]) => out.push(`<line x1="${left}" y1="${r(Y(ft))}" x2="${r(left + pw)}" y2="${r(Y(ft))}" class="gl"/>`,
                                             T(left - 5, Y(ft) + 4, lab, "tk", "end")));
    out.push(T(left + pw / 2, H - 3, s.xTitle, "lg", "middle"));
    const cy = top + ph / 2;
    out.push(`<text x="10" y="${r(cy)}" transform="rotate(-90 10 ${r(cy)})" text-anchor="middle" class="lg">${esc(s.yTitle)}</text>`);
    s.points.forEach((p) => {
      const x = X(p.x), y = Y(p.y);
      out.push(`<g><title>${esc(p.title)}</title><circle cx="${r(x)}" cy="${r(y)}" r="${p.r}" fill="${p.color}" class="vm-dot"/>`
               + T(x - 9, y + 3, p.label, "tk", "end") + `</g>`);
    });
    return svg(W, H, out.join(""));
  }

  // 풍향·풍속 다이얼 (AMOS): 정사각형이라 칸 너비에 맞춰 최대 280px 까지 키운다
  function dial(s, W) {
    const c = 120, rr = c - 26;
    const at = (len, deg) => [c + len * Math.sin(rad(deg)), c - len * Math.cos(rad(deg))];
    const out = [`<circle cx="${c}" cy="${c}" r="${rr}" class="dial-ring"/>`,
                 `<circle cx="${c}" cy="${c}" r="${r(rr * 0.36)}" class="dial-core"/>`];
    for (let deg = 0; deg < 360; deg += 10) {
      const [x1, y1] = at(rr, deg), [x2, y2] = at(rr - (deg % 30 === 0 ? 9 : 4), deg);
      out.push(`<line x1="${r(x1)}" y1="${r(y1)}" x2="${r(x2)}" y2="${r(y2)}" class="dial-tick"/>`);
    }
    const names = { 0: "N", 90: "E", 180: "S", 270: "W" };
    for (let deg = 0; deg < 360; deg += 30) {
      const [x, y] = at(rr + 14, deg);
      out.push(T(x, y + 4, names[deg] || String(deg).padStart(3, "0"), "dial-label", "middle"));
    }
    s.runways.forEach((axis) => {
      const [x1, y1] = at(rr * 0.95, axis), [x2, y2] = at(rr * 0.95, axis + 180);
      out.push(`<line x1="${r(x1)}" y1="${r(y1)}" x2="${r(x2)}" y2="${r(y2)}" class="dial-runway"/>`);
    });
    if (s.dir != null && s.speed) {
      // 화살촉: 바람이 불어오는 방향(dir) 쪽으로 날개를 편다
      const [sx, sy] = at(rr * 0.98, s.dir), [ex, ey] = at(rr * 0.45, s.dir);
      const wing = (deg) => {
        const rd = rad(deg);
        return `${r(ex + 13 * Math.sin(rd))},${r(ey - 13 * Math.cos(rd))}`;
      };
      out.push(`<line x1="${r(sx)}" y1="${r(sy)}" x2="${r(ex)}" y2="${r(ey)}" class="dial-arrow"/>`,
               `<polygon points="${r(ex)},${r(ey)} ${wing(s.dir + 25)} ${wing(s.dir - 25)}" class="dial-head"/>`);
    }
    const dirTxt = s.dir == null ? "VRB" : `${String(s.dir).padStart(3, "0")} DEG`;
    const spdTxt = !s.speed ? "CALM" : `${fmtG(s.speed)} knot`;
    out.push(T(c, c - 2, dirTxt, "dial-value", "middle"), T(c, c + 16, spdTxt, "dial-sub", "middle"));
    return `<svg class="dial" viewBox="0 0 240 240" role="img" aria-label="풍향 풍속" `
      + `style="width:100%;max-width:280px;height:auto;display:block;margin:0 auto">${out.join("")}</svg>`;
  }

  const RENDER = {
    bar: barLine, multi: multiLine, line: lineChart,
    map: mapChart, rose, range: rangeChart, grid: gridChart,
    stacked: stackedChart, hbars, xbars, scatter, dial,
  };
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
    const html = fn(spec, w);
    if (html) el.innerHTML = html;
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
