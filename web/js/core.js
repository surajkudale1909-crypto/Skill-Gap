// Shared helpers: DOM builder (text is always set as text, never parsed as HTML), API client, tooltip, toast.

export function el(tag, attrs = {}, ...children) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") n.className = v;
    else if (k === "style" && typeof v === "object") Object.assign(n.style, v);
    else if (k.startsWith("on") && typeof v === "function") n.addEventListener(k.slice(2), v);
    else if (k === "dataset") Object.assign(n.dataset, v);
    else n.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat(Infinity)) {
    if (c === null || c === undefined || c === false) continue;
    n.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return n;
}

export const svgNS = "http://www.w3.org/2000/svg";
export function sv(tag, attrs = {}, ...children) {
  const n = document.createElementNS(svgNS, tag);
  for (const [k, v] of Object.entries(attrs)) if (v !== null && v !== undefined) n.setAttribute(k, v);
  for (const c of children.flat()) if (c !== null && c !== undefined) n.append(c instanceof Node ? c : document.createTextNode(String(c)));
  return n;
}

export async function api(path, { method = "GET", body, form } = {}) {
  const opt = { method, headers: {} };
  if (form) { opt.body = form; }
  else if (body !== undefined) { opt.body = JSON.stringify(body); opt.headers["Content-Type"] = "application/json"; }
  const r = await fetch(path, opt);
  const ct = r.headers.get("content-type") || "";
  const data = ct.includes("json") ? await r.json() : await r.text();
  if (!r.ok) throw new Error((data && data.detail) || `Request failed (${r.status})`);
  return data;
}

export const fmt = {
  n0: (x) => (x === null || x === undefined ? "—" : Math.round(x).toString()),
  n1: (x) => (x === null || x === undefined ? "—" : (+x).toFixed(1)),
  n2: (x) => (x === null || x === undefined ? "—" : (+x).toFixed(2)),
  pct: (x) => (x === null || x === undefined ? "—" : `${Math.round(x * 100)}%`),
  signed: (x, d = 0) => `${x >= 0 ? "+" : "−"}${Math.abs(x).toFixed(d)}`,
};

export const STATUS = {
  Missing:    { verb: "Learn",      def: "No sign of this skill yet." },
  Weak:       { verb: "Strengthen", def: "Shown, but below the level the role expects." },
  Unverified: { verb: "Prove",      def: "You list it, but nothing shows it yet." },
  Strong:     { verb: "Keep",       def: "Shown at the level the role expects." },
};
export function statusTag(s) {
  return el("span", { class: `status s-${s}` }, el("i", { "aria-hidden": "true" }), s);
}
export function card(title, opts = {}, ...body) {
  const { sub, right, icon: ic } = opts;
  return el("section", { class: "card" + (opts.class ? " " + opts.class : "") },
    title ? el("div", { class: "card-head" }, ic ? iconFn(ic, 18) : null, el("h3", {}, title), el("span", { class: "spacer" }), right || null) : null,
    sub ? el("p", { class: "card-sub" }, sub) : null, body);
}

// ---- tooltip (one shared element) ----
let tipEl;
export function tip(evt, html) {
  if (!tipEl) { tipEl = el("div", { class: "tip", role: "tooltip" }); document.body.append(tipEl); }
  tipEl.replaceChildren(...html);
  tipEl.hidden = false;
  const pad = 14, w = tipEl.offsetWidth, h = tipEl.offsetHeight;
  let x = evt.clientX + pad, y = evt.clientY + pad;
  if (x + w > innerWidth - 8) x = evt.clientX - w - pad;
  if (y + h > innerHeight - 8) y = evt.clientY - h - pad;
  tipEl.style.left = `${x}px`; tipEl.style.top = `${y}px`;
}
export function untip() { if (tipEl) tipEl.hidden = true; }

export function toast(msg) {
  const t = el("div", { class: "toast", role: "status" }, msg);
  document.body.append(t);
  setTimeout(() => t.remove(), 3200);
}

export function download(name, text, type = "text/plain") {
  const url = URL.createObjectURL(new Blob([text], { type }));
  const a = el("a", { href: url, download: name });
  document.body.append(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}

export function table(cols, rows, { maxHeight } = {}) {
  const head = el("tr", {}, cols.map((c) => el("th", { class: c.num ? "num" : "", scope: "col" }, c.label)));
  const body = rows.map((r) => el("tr", {}, cols.map((c) => {
    const v = c.render ? c.render(r) : r[c.key];
    return el("td", { class: c.num ? "num" : "" }, v instanceof Node ? v : (v === null || v === undefined ? "—" : String(v)));
  })));
  const t = el("table", {}, el("thead", {}, head), el("tbody", {}, body));
  return el("div", { class: "table-wrap" + (maxHeight ? " scroll-y" : ""), style: maxHeight ? { maxHeight: `${maxHeight}px` } : null }, t);
}

const ICON_TONES = { target: "", shield: "t-green", zap: "t-violet", trophy: "t-amber", alert: "t-red", layers: "t-sky", user: "", chart: "t-sky", check: "t-green",
  clock: "t-amber", building: "", book: "t-sky", search: "t-violet", sparkle: "t-violet", graduation: "", calendar: "t-sky", file: "", x: "t-red" };
export function stat(label, value, delta, { help, tone, icon: ic } = {}) {
  let d = null;
  if (delta !== undefined && delta !== null) {
    const t = tone || (typeof delta === "number" ? (delta >= 0 ? "up" : "down") : "neutral");
    d = el("div", { class: `d ${t}` }, typeof delta === "number" ? fmt.signed(delta, 1) : delta);
  }
  return el("div", { class: "stat", title: help || null }, el("div", { class: "l" }, label), el("div", { class: "v", style: typeof value === "string" && value.length > 12 ? { fontSize: "20px", lineHeight: "1.25" } : null }, value),
    ic ? el("div", { class: `i ${ICON_TONES[ic] || ""}` }, iconFn(ic, 19)) : null, d);
}
let iconFn = () => null;
export function useIcons(fn) { iconFn = fn; }

export function loading(msg = "Loading…") { return el("div", { class: "loading", role: "status" }, msg); }
export function errorNote(e) { return el("div", { class: "note warn", role: "alert" }, e.message || String(e)); }

/** Wrap evidence text in a highlighter mark (the one place the highlighter colour is used). */
export function hl(text) { return el("mark", { class: "hl" }, String(text).replace(/^[\s\-–•*·]+/, "")); }

export function step(no, title, intro, ...body) {
  return el("section", { class: "step", "aria-labelledby": `step-${no}` },
    el("div", { class: "step-head" }, el("span", { class: "step-no", "aria-hidden": "true" }, no), el("h2", { id: `step-${no}` }, title)),
    intro ? el("p", { class: "step-intro" }, intro) : null,
    el("div", { class: "step-body" }, body));
}
