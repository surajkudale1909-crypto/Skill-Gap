// Small SVG charts, drawn at the container's real width (text stays at its CSS size) with hover tooltips.
// Marks: thin bars with 4px rounded data-ends, 2px gaps between stacked segments, recessive grid.
import { el, sv, tip, untip, fmt } from "./core.js";

export const SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"];
export const STATUS_COLOR = { Strong: "var(--strong)", Weak: "var(--weak)", Unverified: "var(--unverified)", Missing: "var(--missing)" };
const SEQ = ["#cce3fd", "#b6d5f8", "#9dc8f7", "#84b9f3", "#6aabf1", "#519ced", "#338ced", "#257de0", "#2370cd", "#1b64be", "#1757ac", "#0f4a96", "#0e3d7e"];

function responsive(draw, { minWidth = 280 } = {}) {
  const box = el("div", { class: "chart" });
  let last = 0;
  const ro = new ResizeObserver((entries) => {
    const w = Math.max(minWidth, Math.floor(entries[0].contentRect.width));
    if (Math.abs(w - last) < 4) return;
    last = w;
    box.replaceChildren(draw(w));
  });
  ro.observe(box);
  return box;
}

function textWidth(s, px = 13) { return String(s).length * px * 0.56; }

function roundedBar(x, y, w, h, fill, { r = 4 } = {}) {
  const isVar = String(fill).startsWith("var(") || String(fill).startsWith("url(");
  // square at the baseline (left), rounded at the data end (right)
  w = Math.max(0, w); r = Math.min(r, w, h / 2);
  const d = `M${x},${y} H${x + w - r} Q${x + w},${y} ${x + w},${y + r} V${y + h - r} Q${x + w},${y + h} ${x + w - r},${y + h} H${x} Z`;
  return sv("path", isVar ? { d, style: `fill: ${fill}` } : { d, fill });
}

function hoverTarget(svgEl, x, y, w, h, lines) {
  const t = sv("rect", { x, y, width: Math.max(w, 8), height: h, fill: "transparent", tabindex: 0, "aria-label": lines.map((l) => l.textContent || l).join(", ") });
  t.addEventListener("mousemove", (e) => tip(e, lines));
  t.addEventListener("mouseleave", untip);
  t.addEventListener("focus", (e) => { const b = t.getBoundingClientRect(); tip({ clientX: b.right, clientY: b.top }, lines); });
  t.addEventListener("blur", untip);
  svgEl.append(t);
}

const line = (a, b) => [el("b", {}, a), b !== undefined ? el("br") : null, b !== undefined ? b : null];

/** Horizontal bars: rows [{label, value, tipText}] with optional fixed max. */
export function hbar(rows, { max, format = fmt.n0, color = SERIES[0], barH = 14, gap = 12, valueSuffix = "" } = {}) {
  return responsive((W) => {
    const labelW = Math.min(220, Math.max(...rows.map((r) => textWidth(r.label))) + 12);
    const valW = 46, plotW = W - labelW - valW;
    const m = max ?? Math.max(...rows.map((r) => r.value), 1);
    const H = rows.length * (barH + gap) + 6;
    const s = sv("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": rows.map((r) => `${r.label}: ${format(r.value)}${valueSuffix}`).join("; ") });
    rows.forEach((r, i) => {
      const y = i * (barH + gap) + 3;
      s.append(sv("text", { x: labelW - 10, y: y + barH - 2, "text-anchor": "end", class: "lbl" }, r.label));
      s.append(sv("rect", { x: labelW, y, width: plotW, height: barH, rx: 4, style: "fill: var(--sunken)" }));
      s.append(roundedBar(labelW, y, (plotW * r.value) / m, barH, r.color || color));
      s.append(sv("text", { x: labelW + plotW + 8, y: y + barH - 2, class: "val" }, format(r.value) + valueSuffix));
      hoverTarget(s, 0, y - gap / 2, W, barH + gap, line(r.label, r.tipText || `${format(r.value)}${valueSuffix}`));
    });
    return s;
  });
}

/** Grouped horizontal bars: categories × series. Missing values take no space, so groups stay compact. */
export function groupedHbar(categories, series, { max = 100, format = fmt.n0 } = {}) {
  const present = series.filter((se) => se.values.some((v) => v !== null && v !== undefined));
  const wrap = el("div", {}, legend(present.map((s) => ({ name: s.name, color: s.color }))));
  wrap.append(responsive((W) => {
    const labelW = Math.min(230, Math.max(...categories.map((c) => textWidth(c))) + 12);
    const bh = 12, inner = 3, groupGap = 18, valW = 40, plotW = W - labelW - valW;
    const groups = categories.map((c, i) => present.map((se) => ({ se, v: se.values[i], i })).filter((x) => x.v !== null && x.v !== undefined));
    const heights = groups.map((g) => Math.max(1, g.length) * (bh + inner) - inner);
    const H = heights.reduce((a, h) => a + h + groupGap, 0);
    const s = sv("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": "Grouped bar chart" });
    let y0 = 0;
    categories.forEach((c, i) => {
      const gh = heights[i];
      s.append(sv("text", { x: labelW - 10, y: y0 + gh / 2 + 4.5, "text-anchor": "end", class: "lbl" }, c));
      groups[i].forEach(({ se, v }, j) => {
        const y = y0 + j * (bh + inner);
        s.append(roundedBar(labelW, y, (plotW * v) / max, bh, se.color));
        s.append(sv("text", { x: labelW + (plotW * v) / max + 6, y: y + bh - 1.5, class: "val", "font-size": 11.5 }, format(v)));
        hoverTarget(s, labelW, y, plotW, bh + inner, line(`${c} · ${se.name}`, format(v) + (se.extra ? se.extra[i] : "")));
      });
      y0 += gh + groupGap;
    });
    return s;
  }));
  return wrap;
}

/** 100% stacked horizontal bars with 2px surface gaps. rows [{label, parts:{key:value}}]. */
export function stacked(rows, keys, colors, { format = (v) => `${Math.round(v)}%` } = {}) {
  const wrap = el("div", {}, legend(keys.map((k) => ({ name: k, color: colors[k] }))));
  wrap.append(responsive((W) => {
    const labelW = Math.min(230, Math.max(...rows.map((r) => textWidth(r.label))) + 12);
    const bh = 16, gap = 12, plotW = W - labelW - 4;
    const H = rows.length * (bh + gap);
    const s = sv("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": "Stacked bar chart" });
    rows.forEach((r, i) => {
      const y = i * (bh + gap);
      s.append(sv("text", { x: labelW - 10, y: y + bh - 3, "text-anchor": "end", class: "lbl" }, r.label));
      const total = keys.reduce((a, k) => a + (r.parts[k] || 0), 0) || 1;
      let x = labelW;
      keys.forEach((k) => {
        const v = r.parts[k] || 0, w = (plotW * v) / total;
        if (w <= 0) return;
        s.append(sv("rect", { x, y, width: Math.max(0, w - 2), height: bh, rx: 3, style: `fill: ${colors[k]}` }));
        if (w > 34) s.append(sv("text", { x: x + 6, y: y + bh - 4.5, "font-size": 11.5, style: `fill: ${k === "Weak" ? "#1f2937" : "#fff"}; font-weight: 600` }, format(v)));
        hoverTarget(s, x, y, w, bh, line(`${r.label} · ${k}`, format(v)));
        x += w;
      });
    });
    return s;
  }));
  return wrap;
}

/** Heatmap as a CSS grid; sequential blue ramp, value printed in each cell. */
export function heatmap(rows, cols, values, { format = fmt.n0, suffix = "%" } = {}) {
  const g = el("div", { class: "heat", style: { gridTemplateColumns: `minmax(130px, 1.5fr) repeat(${cols.length}, minmax(60px, 1fr))` }, role: "table" });
  g.append(el("div", { role: "columnheader" }));
  cols.forEach((c) => g.append(el("div", { class: "hh", role: "columnheader" }, c)));
  rows.forEach((r, i) => {
    g.append(el("div", { class: "hr", role: "rowheader" }, r));
    cols.forEach((c, j) => {
      const v = values[i][j];
      if (v === null || v === undefined) { g.append(el("div", { class: "hc", style: { background: "var(--sunken)", color: "var(--text-3)" }, role: "cell" }, "—")); return; }
      const idx = Math.min(SEQ.length - 1, Math.round((v / 100) * (SEQ.length - 1)));
      const cell = el("div", { class: "hc", role: "cell", tabindex: 0, style: { background: SEQ[idx], color: idx >= 7 ? "#fff" : "#172033" } }, format(v) + suffix);
      cell.addEventListener("mousemove", (e) => tip(e, line(`${r} · ${c}`, `${format(v)}${suffix} of required skills met`)));
      cell.addEventListener("mouseleave", untip);
      g.append(cell);
    });
  });
  return g;
}

/** Step line for the readiness journey. points [{step, label, readiness, event}] */
export function journeyLine(points) {
  return responsive((W) => {
    const H = 190, L = 34, R = 14, T = 14, B = 28;
    const ys = points.map((p) => p.readiness);
    const lo = Math.max(0, Math.floor((Math.min(...ys) - 5) / 10) * 10), hi = Math.min(100, Math.ceil((Math.max(...ys) + 5) / 10) * 10);
    const x = (i) => L + (points.length === 1 ? 0 : (i * (W - L - R)) / (points.length - 1));
    const y = (v) => T + ((hi - v) * (H - T - B)) / (hi - lo || 1);
    const s = sv("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": points.map((p) => `${p.label}: ${fmt.n0(p.readiness)}`).join("; ") });
    for (let v = lo; v <= hi; v += 10) {
      s.append(sv("line", { x1: L, x2: W - R, y1: y(v), y2: y(v), style: "stroke: var(--border)" }));
      s.append(sv("text", { x: L - 8, y: y(v) + 4, "text-anchor": "end", "font-size": 11.5 }, v));
    }
    s.append(sv("path", { d: points.map((p, i) => `${i ? "L" : "M"}${x(i)},${y(p.readiness)}`).join(" "), fill: "none", stroke: "#257de0", "stroke-width": 2 }));
    points.forEach((p, i) => {
      const c = p.event === "pass" ? "#0aac23" : p.event === "fail" ? "#dc3c3d" : "#172033";
      s.append(sv("circle", { cx: x(i), cy: y(p.readiness), r: 5.5, fill: c, style: "stroke: var(--surface)", "stroke-width": 2.5 }));
      s.append(sv("text", { x: x(i), y: H - 8, "text-anchor": "middle", "font-size": 11.5 }, i === 0 ? "Start" : i));
      hoverTarget(s, x(i) - 14, T, 28, H - T - B, line(p.label, `Readiness ${fmt.n0(p.readiness)}`));
    });
    return s;
  });
}

/** Gantt-style roadmap. steps [{order, action, skill, start, end, why}] */
export function gantt(steps, colors) {
  return responsive((W) => {
    const labelW = Math.min(260, Math.max(...steps.map((s) => textWidth(`${s.order}. ${s.skill}`))) + 16);
    const bh = 16, gap = 10, T = 4, B = 26, plotW = W - labelW - 10;
    const end = Math.max(...steps.map((s) => s.end), 1);
    const H = T + steps.length * (bh + gap) + B;
    const sx = (v) => labelW + (v * plotW) / end;
    const s = sv("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": "Roadmap timeline" });
    const tickStep = end > 24 ? 4 : end > 10 ? 2 : 1;
    for (let t = 0; t <= end; t += tickStep) {
      s.append(sv("line", { x1: sx(t), x2: sx(t), y1: T, y2: H - B + 4, style: "stroke: var(--border)" }));
      s.append(sv("text", { x: sx(t), y: H - 6, "text-anchor": "middle", "font-size": 11.5 }, t === 0 ? "Week 0" : t));
    }
    steps.forEach((st, i) => {
      const y = T + i * (bh + gap);
      s.append(sv("text", { x: labelW - 10, y: y + bh - 3, "text-anchor": "end", class: "lbl" }, `${st.order}. ${st.skill}`));
      s.append(sv("rect", { x: sx(st.start), y, width: Math.max(3, sx(st.end) - sx(st.start) - 2), height: bh, rx: 3, fill: colors[st.action] }));
      hoverTarget(s, sx(st.start), y, sx(st.end) - sx(st.start), bh, line(`${st.action}: ${st.skill}`, `Weeks ${st.start}–${st.end}. ${st.why}`));
    });
    return s;
  });
}

/** Vertical bars with percent values. rows [{label, value, n}] */
export function vbar(rows, { color = SERIES[0] } = {}) {
  return responsive((W) => {
    const H = 220, T = 22, B = 44, L = 8;
    const bw = Math.min(70, (W - L * 2) / rows.length - 24);
    const s = sv("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": rows.map((r) => `${r.label}: ${fmt.pct(r.value)}`).join("; ") });
    s.append(sv("line", { x1: 0, x2: W, y1: H - B, y2: H - B, style: "stroke: var(--border-strong)" }));
    rows.forEach((r, i) => {
      const cx = L + ((i + 0.5) * (W - 2 * L)) / rows.length;
      const h = (H - T - B) * r.value;
      s.append(sv("path", { d: `M${cx - bw / 2},${H - B} V${H - B - h + 4} Q${cx - bw / 2},${H - B - h} ${cx - bw / 2 + 4},${H - B - h} H${cx + bw / 2 - 4} Q${cx + bw / 2},${H - B - h} ${cx + bw / 2},${H - B - h + 4} V${H - B} Z`, fill: color }));
      s.append(sv("text", { x: cx, y: H - B - h - 6, "text-anchor": "middle", class: "val" }, fmt.pct(r.value)));
      const cut = r.label.indexOf(" (");
      const [l1, l2] = cut > 0 ? [r.label.slice(0, cut), r.label.slice(cut + 1)] : [r.label, ""];
      s.append(sv("text", { x: cx, y: H - B + 17, "text-anchor": "middle", "font-size": 12 }, l1));
      s.append(sv("text", { x: cx, y: H - B + 32, "text-anchor": "middle", "font-size": 11.5 }, l2));
      hoverTarget(s, cx - bw / 2 - 6, T, bw + 12, H - T - B, line(r.label, `${fmt.pct(r.value)} passed (${r.n} checks)`));
    });
    return s;
  });
}

export function legend(items) {
  return el("div", { class: "legend" }, items.map((it) => el("span", {}, el("i", { style: { background: it.color } }), it.name)));
}

let gid = 0;
/** Radial readiness gauge: 270° arc, value arc in brand gradient, a tick at the placement-ready line, ghost arcs for projections. */
export function gauge(value, { threshold = 60, ghosts = [], size = 260, dark = true, label = "readiness" } = {}) {
  const id = `g${++gid}`, cx = size / 2, cy = size / 2, r = size / 2 - 18, sw = 16;
  const a0 = 135, span = 270;
  const pt = (deg, rr = r) => [cx + rr * Math.cos((deg * Math.PI) / 180), cy + rr * Math.sin((deg * Math.PI) / 180)];
  const arc = (v0, v1, rr = r) => { const s0 = a0 + (span * v0) / 100, s1 = a0 + (span * v1) / 100; const [x0, y0] = pt(s0, rr), [x1, y1] = pt(s1, rr);
    return `M${x0},${y0} A${rr},${rr} 0 ${s1 - s0 > 180 ? 1 : 0} 1 ${x1},${y1}`; };
  const s = sv("svg", { viewBox: `0 0 ${size} ${size}`, width: size, height: size, class: "gauge", role: "img", "aria-label": `${label} ${Math.round(value)} out of 100` },
    sv("defs", {}, sv("linearGradient", { id, x1: "0", y1: "1", x2: "1", y2: "0" },
      sv("stop", { offset: "0", "stop-color": "#a78bfa" }), sv("stop", { offset: "0.55", "stop-color": "#818cf8" }), sv("stop", { offset: "1", "stop-color": "#38bdf8" }))),
    sv("path", { d: arc(0, 100), fill: "none", stroke: dark ? "rgba(255,255,255,.12)" : "var(--sunken)", "stroke-width": sw, "stroke-linecap": "round" }));
  const ghostSorted = [...ghosts].sort((a, b) => b.v - a.v);
  ghostSorted.forEach((g, i) => s.append(sv("path", { d: arc(0, Math.min(100, g.v)), fill: "none", stroke: dark ? `rgba(125, 211, 252, ${0.22 + i * 0.14})` : "var(--data-light)",
    "stroke-width": sw, "stroke-linecap": "round", "stroke-dasharray": "2 5" })));
  const main = sv("path", { d: arc(0, Math.max(0.5, value)), fill: "none", stroke: `url(#${id})`, "stroke-width": sw, "stroke-linecap": "round", class: "gauge-arc" });
  s.append(main);
  const [tx0, ty0] = pt(a0 + (span * threshold) / 100, r - sw / 2 - 4), [tx1, ty1] = pt(a0 + (span * threshold) / 100, r + sw / 2 + 4);
  s.append(sv("line", { x1: tx0, y1: ty0, x2: tx1, y2: ty1, stroke: dark ? "#fff" : "var(--text)", "stroke-width": 2.5, "stroke-linecap": "round" }));
  const [lx, ly] = pt(a0 + (span * threshold) / 100, r + sw + 6);
  s.append(sv("text", { x: lx, y: ly, "text-anchor": "middle", style: `fill: ${dark ? "rgba(255,255,255,.75)" : "var(--text-3)"}; font-size: 11px` }, threshold));
  s.append(sv("text", { x: cx, y: cy + 12, "text-anchor": "middle", class: "gauge-num", style: `fill: ${dark ? "#fff" : "var(--text)"}; font-size: ${size * 0.27}px; font-weight: 800; font-stretch: 80%` }, Math.round(value)));
  s.append(sv("text", { x: cx, y: cy + 38, "text-anchor": "middle", style: `fill: ${dark ? "rgba(255,255,255,.7)" : "var(--text-3)"}; font-size: 13px` }, `of 100 ${label}`));
  // animate the arc on first draw
  if (!matchMedia("(prefers-reduced-motion: reduce)").matches) {
    requestAnimationFrame(() => { try { const L = main.getTotalLength(); main.style.strokeDasharray = `${L}`; main.style.strokeDashoffset = `${L}`;
      main.getBoundingClientRect(); main.style.transition = "stroke-dashoffset 1.1s cubic-bezier(.2,.8,.2,1)"; main.style.strokeDashoffset = "0"; } catch (e) { /* not rendered yet */ } });
  }
  return s;
}

/** Donut of parts [{name, value, color}] with a centre label. */
export function donut(parts, { size = 170, center = "", sub = "" } = {}) {
  const total = parts.reduce((a, p) => a + p.value, 0) || 1, r = size / 2 - 12, cx = size / 2, cy = size / 2, sw = 20;
  const s = sv("svg", { viewBox: `0 0 ${size} ${size}`, width: size, height: size, role: "img", "aria-label": parts.map((p) => `${p.name} ${p.value}`).join(", ") });
  s.append(sv("circle", { cx, cy, r, fill: "none", style: "stroke: var(--sunken)", "stroke-width": sw }));
  let a = -90;
  const C = 2 * Math.PI * r;
  parts.forEach((p) => {
    if (!p.value) return;
    const frac = p.value / total, gap = parts.filter((x) => x.value).length > 1 ? 3 : 0;
    const c = sv("circle", { cx, cy, r, fill: "none", "stroke-width": sw, style: `stroke: ${p.color}`, "stroke-dasharray": `${Math.max(0, frac * C - gap)} ${C}`,
      transform: `rotate(${a} ${cx} ${cy})` });
    c.addEventListener("mousemove", (e) => tip(e, line(p.name, `${p.value} (${Math.round(frac * 100)}%)`)));
    c.addEventListener("mouseleave", untip);
    s.append(c);
    a += frac * 360;
  });
  s.append(sv("text", { x: cx, y: cy + 6, "text-anchor": "middle", style: `fill: var(--text); font-size: 28px; font-weight: 800; font-family: var(--display); font-stretch: 85%` }, center));
  s.append(sv("text", { x: cx, y: cy + 24, "text-anchor": "middle", style: "fill: var(--text-3); font-size: 11.5px" }, sub));
  const lg = el("div", { class: "donut-legend" }, parts.map((p) => el("div", {}, el("i", { style: { background: p.color } }), p.name, el("b", {}, p.value))));
  return el("div", { class: "donut-wrap" }, s, lg);
}

/** Radar (spider) chart of 0..100 values per axis. */
export function radar(axes, values, { size = 270 } = {}) {
  return responsive((W) => {
    const S = Math.min(W, size + 200), cx = S / 2, cy = size / 2 + 10, r = size / 2 - 30, n = axes.length;
    const p = (i, v) => { const a = -Math.PI / 2 + (i * 2 * Math.PI) / n; return [cx + (r * v / 100) * Math.cos(a), cy + (r * v / 100) * Math.sin(a)]; };
    const s = sv("svg", { viewBox: `0 0 ${S} ${size + 20}`, width: S, height: size + 20, style: `max-width: ${S}px; margin: 0 auto`, role: "img", "aria-label": axes.map((a, i) => `${a} ${Math.round(values[i])}%`).join(", ") });
    const id = `rg${++gid}`;
    s.append(sv("defs", {}, sv("linearGradient", { id, x1: 0, y1: 0, x2: 1, y2: 1 }, sv("stop", { offset: 0, "stop-color": "#818cf8", "stop-opacity": 0.55 }), sv("stop", { offset: 1, "stop-color": "#38bdf8", "stop-opacity": 0.35 }))));
    [25, 50, 75, 100].forEach((lv) => s.append(sv("polygon", { points: axes.map((_, i) => p(i, lv).join(",")).join(" "), fill: "none", style: "stroke: var(--border)" })));
    axes.forEach((a, i) => {
      const [x, y] = p(i, 100); s.append(sv("line", { x1: cx, y1: cy, x2: x, y2: y, style: "stroke: var(--border)" }));
      const [lx, ly] = p(i, 118); const anchor = Math.abs(lx - cx) < 8 ? "middle" : lx > cx ? "start" : "end";
      s.append(sv("text", { x: lx, y: ly + 4, "text-anchor": anchor, class: "lbl", "font-size": 11.5 }, a));
    });
    s.append(sv("polygon", { points: values.map((v, i) => p(i, Math.max(3, v)).join(",")).join(" "), fill: `url(#${id})`, stroke: "#6366f1", "stroke-width": 2, "stroke-linejoin": "round" }));
    values.forEach((v, i) => { const [x, y] = p(i, Math.max(3, v)); const c = sv("circle", { cx: x, cy: y, r: 4.5, fill: "#6366f1", style: "stroke: var(--surface)", "stroke-width": 2 });
      s.append(c); hoverTarget(s, x - 10, y - 10, 20, 20, line(axes[i], `${Math.round(v)}% of this area's importance met`)); });
    return s;
  });
}

/** Projection: stepped area from now through each next action. points [{label, value}] */
export function projection(points, { threshold = 60 } = {}) {
  return responsive((W) => {
    const H = 230, L = 34, R = 18, T = 18, B = 46;
    const x = (i) => L + (i * (W - L - R)) / Math.max(1, points.length - 1);
    const y = (v) => T + ((100 - v) * (H - T - B)) / 100;
    const id = `pg${++gid}`;
    const s = sv("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": points.map((p) => `${p.label}: ${Math.round(p.value)}`).join("; ") },
      sv("defs", {}, sv("linearGradient", { id, x1: 0, y1: 0, x2: 0, y2: 1 }, sv("stop", { offset: 0, "stop-color": "#6366f1", "stop-opacity": 0.35 }), sv("stop", { offset: 1, "stop-color": "#6366f1", "stop-opacity": 0 }))));
    [0, 25, 50, 75, 100].forEach((v) => { s.append(sv("line", { x1: L, x2: W - R, y1: y(v), y2: y(v), style: "stroke: var(--border)" })); s.append(sv("text", { x: L - 8, y: y(v) + 4, "text-anchor": "end", "font-size": 11 }, v)); });
    s.append(sv("line", { x1: L, x2: W - R, y1: y(threshold), y2: y(threshold), stroke: "#22c55e", "stroke-width": 1.5, "stroke-dasharray": "5 4" }));
    s.append(sv("text", { x: W - R, y: y(threshold) - 6, "text-anchor": "end", style: "fill: var(--good); font-size: 11px; font-weight: 600" }, "placement-ready"));
    const d = points.map((p, i) => `${i ? "L" : "M"}${x(i)},${y(p.value)}`).join(" ");
    s.append(sv("path", { d: `${d} L${x(points.length - 1)},${y(0)} L${x(0)},${y(0)} Z`, fill: `url(#${id})` }));
    s.append(sv("path", { d, fill: "none", stroke: "#6366f1", "stroke-width": 2.5, "stroke-linejoin": "round" }));
    points.forEach((p, i) => {
      s.append(sv("circle", { cx: x(i), cy: y(p.value), r: 6, fill: i === 0 ? "var(--text)" : "#6366f1", style: `fill: ${i === 0 ? "var(--text)" : "#6366f1"}; stroke: var(--surface)`, "stroke-width": 3 }));
      s.append(sv("text", { x: x(i), y: y(p.value) - 12, "text-anchor": i === points.length - 1 ? "end" : i === 0 ? "start" : "middle", style: "fill: var(--text); font-size: 13px; font-weight: 700" }, Math.round(p.value)));
      const words = p.label.split(" "), mid = Math.ceil(words.length / 2);
      const anchor = i === points.length - 1 ? "end" : i === 0 ? "start" : "middle";
      s.append(sv("text", { x: x(i), y: H - 24, "text-anchor": anchor, "font-size": 11.5 }, words.slice(0, mid).join(" ")));
      s.append(sv("text", { x: x(i), y: H - 9, "text-anchor": anchor, "font-size": 11.5 }, words.slice(mid).join(" ")));
      hoverTarget(s, x(i) - 16, T, 32, H - T - B, line(p.label, `Readiness ${Math.round(p.value)}`));
    });
    return s;
  });
}
