import { el, api, fmt, STATUS, statusTag, table, stat, card, loading, errorNote, hl, toast, download } from "./core.js";
import { icon } from "./icons.js";
import { hbar, journeyLine, gantt, gauge, donut, radar, projection, STATUS_COLOR } from "./charts.js";
import { setTopbar } from "./app.js";

const S = {
  source: "demo", key: null, roleMode: "role", roleId: null, jdText: "", jdTitle: "", hours: 8,
  tab: "overview", profile: null, analysis: null, startReadiness: null,
  whatif: new Set(), whatifResult: null,
};
let META, root;

const ACTION_COLOR = { Learn: "#4f46e5", Strengthen: "#f2a600", Demonstrate: "#9d87ff", Prerequisite: "#93c5fd" };
const STATUS_ICON = { Missing: ["book", "t-red"], Weak: ["arrowUp", "t-amber"], Unverified: ["shield", "t-violet"], Strong: ["check", "t-green"] };
const roleSpec = () => (S.roleMode === "jd" ? { jd_text: S.jdText, jd_title: S.jdTitle || "This job posting" } : { role_id: S.roleId });
const reduce = () => matchMedia("(prefers-reduced-motion: reduce)").matches;
const persona = () => META.personas.find((p) => p.id === S.key);
const BRANCH = { CSE: "Computer Science", ECE: "Electronics & Communication", MECH: "Mechanical", CIVIL: "Civil" };

export async function renderStudent(container, meta) {
  META = meta; root = container;
  if (!S.key) {
    const def = meta.personas.find((p) => p.id === "S-0009") || meta.personas[0];
    Object.assign(S, { key: def.id, roleId: def.target_role, jdText: meta.sample_jds[def.target_role] });
  }
  drawTopbar();
  root.replaceChildren(skeleton());
  await loadAll();
}

function drawTopbar() {
  const sel = el("select", { "aria-label": "Student", onchange: (e) => {
    if (e.target.value === "__upload") { S.source = "upload"; S.tab = "overview"; drawUpload(); return; }
    const p = META.personas.find((x) => x.id === e.target.value);
    Object.assign(S, { source: "demo", key: p.id, roleId: p.target_role, roleMode: "role", jdText: META.sample_jds[p.target_role], whatif: new Set(), analysis: null, startReadiness: null, tab: "overview" });
    root.replaceChildren(skeleton()); loadAll();
  } }, [el("option", { value: "__upload" }, "Upload my own documents…"),
    ...META.personas.map((p) => el("option", { value: p.id, selected: p.id === S.key && S.source === "demo" ? "" : null }, `${p.id} · ${p.branch} · ${p.target_title}`))]);
  if (S.source === "upload" && !S.key?.startsWith("You")) sel.value = "__upload";
  const initials = S.key && S.key.startsWith("You") ? "ME" : (S.key || "").replace("S-", "").slice(-2);
  setTopbar(el("div", { class: "switcher" }, el("div", { class: "avatar", "aria-hidden": "true" }, initials), sel));
}

function skeleton() {
  return el("div", { class: "stack", "aria-busy": "true" }, el("div", { class: "skeleton", style: { height: "300px", borderRadius: "18px" } }),
    el("div", { class: "grid g-4" }, [1, 2, 3, 4].map(() => el("div", { class: "skeleton", style: { height: "104px" } }))), el("span", { class: "sr-only" }, "Loading"));
}

async function loadAll() {
  try {
    S.profile = await api(`/api/students/${encodeURIComponent(S.key)}/profile`);
    if (!S.roleId) S.roleId = S.profile.target_role || S.profile.fits[0].role_id;
    await loadAnalysis();
    draw();
  } catch (e) { root.replaceChildren(errorNote(e)); }
}

async function loadAnalysis() {
  S.analysis = await api(`/api/students/${encodeURIComponent(S.key)}/analysis`, { method: "POST", body: { ...roleSpec(), hours_per_week: S.hours } });
  S.startReadiness = S.analysis.checks.journey[0]?.readiness ?? S.analysis.readiness;
  S.whatifResult = null;
  if (S.whatif.size) S.whatifResult = await api(`/api/students/${encodeURIComponent(S.key)}/whatif`, { method: "POST", body: { ...roleSpec(), project_ids: [...S.whatif] } });
}

async function refresh() {
  const y = scrollY;
  try { await loadAnalysis(); S.profile = await api(`/api/students/${encodeURIComponent(S.key)}/profile`); draw(); scrollTo(0, y); }
  catch (e) { toast(e.message); }
}

// ---------------------------------------------------------------- page
function draw() {
  drawTopbar();
  const a = S.analysis;
  const tabs = [["overview", "Overview", "grid"], ["gaps", "Skill gaps", "layers", a.rows.length - a.counts.Strong], ["prove", "Prove it", "shield", a.checks.candidates.length],
    ["plan", "Plan", "calendar", a.roadmap.length], ["evidence", "Evidence", "file", S.profile.skills.length]];
  const body = { overview, gaps: gapsTab, prove: proveTab, plan: planTab, evidence: evidenceTab }[S.tab]();
  root.replaceChildren(
    roleBar(),
    el("div", { class: "tabs", role: "tablist" }, tabs.map(([id, label, ic, n]) => el("button", { role: "tab", "aria-selected": String(S.tab === id),
      onclick: () => { S.tab = id; draw(); } }, icon(ic, 16), label, n !== undefined ? el("span", { class: "count" }, n) : null))),
    body);
}

function roleBar() {
  const a = S.analysis;
  const modeSeg = el("div", { class: "seg", role: "group", "aria-label": "Compare against" },
    el("button", { "aria-pressed": String(S.roleMode === "role"), onclick: () => { S.roleMode = "role"; S.whatif = new Set(); refresh(); } }, "Typical role"),
    el("button", { "aria-pressed": String(S.roleMode === "jd"), onclick: () => { S.roleMode = "jd"; S.whatif = new Set(); refresh(); } }, "A job posting"));
  const roleSel = el("select", { "aria-label": "Target role", onchange: (e) => { S.roleId = e.target.value; S.whatif = new Set(); refresh(); } },
    META.roles.map((x) => el("option", { value: x.id, selected: x.id === S.roleId ? "" : null }, x.title)));
  const p = persona();
  const who = S.key.startsWith("You") ? "Your documents" : `${S.key} · ${BRANCH[p?.branch] || p?.branch} student`;
  const head = el("div", { class: "page-head" },
    el("div", {}, el("h1", {}, S.roleMode === "jd" ? a.role.title : `${a.role.title} readiness`),
      el("p", { class: "lede" }, `${who}. ${S.roleMode === "jd" ? `${a.role.jd_skills.length} skills found in the posting.` : `Compared with ${a.role.n_jds} real-world-style job descriptions.`}`)),
    el("div", { class: "row" }, modeSeg, S.roleMode === "role" ? roleSel : null));
  if (S.roleMode !== "jd") return head;
  const t = el("textarea", { rows: 6, "aria-label": "Job posting" }, S.jdText);
  const ti = el("input", { type: "text", value: S.jdTitle, placeholder: "Job title, e.g. Graduate Analyst at Acme" });
  return el("div", {}, head, card("Compare with a specific job posting", { icon: "briefcase", sub: "Required skills weigh 1.0 and preferred ones 0.6. The expected level comes from wording like “strong” or “familiarity with”." },
    el("div", { class: "grid g-7-5" }, el("div", {}, t),
      el("div", { class: "stack" }, el("label", { class: "field" }, "Job title", ti),
        el("div", {}, el("button", { class: "btn primary", onclick: () => { S.jdText = t.value; S.jdTitle = ti.value; refresh(); } }, icon("search", 16), "Analyse this posting")),
        el("div", { class: "chips" }, a.role.jd_skills.map((s) => el("span", { class: "chip", title: s.required ? "Required" : "Preferred" }, s.required ? icon("check", 12) : null, s.skill)))))),
    el("div", { style: { height: "22px" } }));
}

// ---------------------------------------------------------------- overview
function overview() {
  const a = S.analysis, pr = a.projection, r = a.readiness, th = META.ready_threshold;
  const gapToReady = Math.max(0, th - r);
  const quick = a.checks.candidates.filter((c) => c.gain > 0).sort((x, y) => y.gain - x.gain);
  const first = a.checks.candidates.filter((c) => c.status === "Unverified").sort((x, y) => (y.gain || 0) - (x.gain || 0))[0] || quick[0];
  const passed = a.checks.journey.filter((j) => j.event === "pass").length, taken = a.checks.journey.length - 1;
  const msg = r >= th ? `You're past the placement-ready line. The projects below push you toward the top of the range.`
    : pr.n_unverified && pr.after_checks >= th ? `You're ${Math.ceil(gapToReady)} points from placement-ready. Proving the ${pr.n_unverified} skills you already list could get you there.`
    : `You're ${Math.ceil(gapToReady)} points from placement-ready. Your plan below shows the fastest route.`;
  const hero = el("section", { class: "hero", "aria-label": "Readiness summary" },
    el("div", { style: { display: "grid", placeItems: "center" } }, gauge(r, { threshold: th, ghosts: [{ v: pr.after_checks }, { v: pr.after_projects }], size: 270 })),
    el("div", {},
      el("span", { class: "eyebrow" }, icon("sparkle", 14), S.startReadiness !== null && r > S.startReadiness + 0.4 ? `Up ${fmt.n0(r - S.startReadiness)} points from your documents alone` : "Evidence-based readiness"),
      el("h1", {}, r >= th ? "Placement-ready, with room to grow" : "Here's your route to placement-ready"),
      el("p", {}, msg),
      el("div", { class: "hero-steps" },
        el("div", { class: "hero-step now" }, el("b", {}, fmt.n0(r)), el("span", {}, "Now")),
        pr.n_unverified ? el("div", { class: "hero-step c" }, el("b", {}, fmt.n0(pr.after_checks)), el("span", {}, `Prove ${pr.n_unverified} listed ${pr.n_unverified === 1 ? "skill" : "skills"}`)) : null,
        a.projects.length ? el("div", { class: "hero-step p" }, el("b", {}, fmt.n0(pr.after_projects)), el("span", {}, `+ ${a.projects.length} recommended ${a.projects.length === 1 ? "project" : "projects"}`)) : null),
      el("div", { class: "row" },
        first ? el("button", { class: "btn light", onclick: () => startCheck(first.skill_id) }, icon("zap", 16), `Prove ${first.skill} now`, first.gain ? ` (+${fmt.n0(first.gain)})` : "") : null,
        el("button", { class: "btn", onclick: () => { S.tab = "plan"; draw(); } }, "See my plan", icon("arrowRight", 16)))));

  const kpis = el("div", { class: "grid g-4", style: { margin: "20px 0" } },
    stat("Readiness", el("span", {}, fmt.n0(r), el("small", { class: "muted", style: { fontSize: "15px" } }, " / 100")), r - (S.startReadiness ?? r) ? r - S.startReadiness : `${fmt.n0(gapToReady)} to placement-ready`, { icon: "target", tone: r - (S.startReadiness ?? r) ? "up" : "neutral" }),
    stat("Skills backed by evidence", `${S.profile.verified} / ${S.profile.skills.length}`, `${S.profile.skills.length - S.profile.verified} are claims only`, { icon: "shield" }),
    stat("Gaps to close", a.rows.length - a.counts.Strong, `${a.counts.Unverified} can be proved in minutes`, { icon: "layers" }),
    stat("Skill checks passed", `${passed} / ${taken}`, taken ? `${taken - passed} not passed` : "None taken yet", { icon: "trophy" }));

  const donutCard = card("Where you stand on the role's skills", { icon: "grid", sub: `${a.rows.length} skills this role asks for` },
    donut(["Strong", "Weak", "Unverified", "Missing"].map((s) => ({ name: `${STATUS[s].verb} · ${s}`, value: a.counts[s], color: STATUS_COLOR[s] })), { center: a.counts.Strong, sub: "met" }));
  const projCard = card("Readiness projection", { icon: "chart", sub: "What each next step is worth" },
    projection(pr.steps, { threshold: th }));
  const quickCard = card("Quick wins", { icon: "zap", sub: "10-minute checks, ranked by how much they add if you pass", right: el("button", { class: "btn quiet sm", onclick: () => { S.tab = "prove"; draw(); } }, "All checks") },
    quick.length ? el("div", { class: "quick" }, quick.slice(0, 5).map((c) => el("div", { class: "quick-item" },
      el("div", { class: "i" }, icon(STATUS_ICON[c.status][0], 16)), el("div", { class: "nm" }, c.skill, el("div", { class: "small muted" }, c.status === "Unverified" ? "You list it — prove it" : c.status === "Missing" ? "If you already know it" : "Lift it to working level")),
      el("span", { class: "badge gain" }, `+${fmt.n1(c.gain)}`),
      el("button", { class: "btn sm", onclick: () => startCheck(c.skill_id) }, c.attempts ? "Retake" : "Start")))) : el("p", { class: "muted" }, "No quick checks left for this role."));
  const radarCard = card("Coverage by skill area", { icon: "target", sub: "Share of each area's importance you already meet" },
    a.area_coverage.length >= 3 ? radar(a.area_coverage.map((c) => c.area), a.area_coverage.map((c) => c.coverage)) :
      hbar(a.area_coverage.map((c) => ({ label: c.area, value: c.coverage })), { max: 100, valueSuffix: "%", color: "#6366f1" }));
  return el("div", {}, hero, kpis, el("div", { class: "grid g-7-5" }, projCard, quickCard), el("div", { class: "grid g-5-7", style: { marginTop: "18px" } }, donutCard, radarCard));
}

// ---------------------------------------------------------------- gaps (kanban + drawer)
function gapsTab() {
  const a = S.analysis;
  const cols = ["Missing", "Weak", "Unverified", "Strong"].map((s) => {
    const items = a.rows.filter((r) => r.status === s).sort((x, y) => (s === "Strong" ? y.importance - x.importance : y.priority - x.priority));
    const [ic, tone] = STATUS_ICON[s];
    return el("section", { class: "ledger-col", "aria-label": STATUS[s].verb },
      el("div", { class: "ledger-head" }, el("div", { class: `i ${tone}` }, icon(ic, 16)),
        el("div", {}, el("div", { class: "ledger-verb" }, STATUS[s].verb), el("div", { class: "ledger-def" }, STATUS[s].def)), el("span", { class: "ledger-n" }, items.length)),
      items.length ? el("ul", { class: "ledger-list" }, items.map((r) => el("li", {},
        el("button", { class: "ledger-item", onclick: () => openDrawer(r) },
          el("span", { class: "nm" }, r.skill), s === "Strong" ? el("span", { class: "pr" }, icon("check", 14)) : el("span", { class: "badge brand", title: "Priority" }, fmt.n0(r.priority)),
          el("span", { class: "meter", "aria-hidden": "true" }, el("b", { style: { width: `${Math.min(100, (r.level / Math.max(r.required, 0.5)) * 100)}%`, background: STATUS_COLOR[s] } })),
          el("span", { class: "meta" }, el("span", {}, `Level ${fmt.n1(r.level)} of ${fmt.n1(r.required)}`), s !== "Strong" ? el("span", {}, `~${r.weeks} wk`) : el("span", {}, "met")))))) :
        el("div", { class: "ledger-empty" }, "Nothing here"));
  });
  return el("div", {},
    el("p", { class: "muted", style: { marginTop: 0 } }, "Every skill the role asks for, sorted into what to do about it. The number is priority (0–100): importance × size of the gap × what it unlocks ÷ time needed. Select a skill for the full explanation."),
    el("div", { class: "ledger" }, cols));
}

function openDrawer(r) {
  const checkable = S.analysis.checks.candidates.find((c) => c.skill_id === r.skill_id);
  const close = () => { bd.remove(); dr.remove(); removeEventListener("keydown", esc); };
  const esc = (e) => { if (e.key === "Escape") close(); };
  const bd = el("div", { class: "backdrop", onclick: close });
  const pct = (v) => `${Math.min(100, (v / 4) * 100)}%`;
  const dr = el("aside", { class: "drawer", role: "dialog", "aria-modal": "true", "aria-label": `${r.skill} details` },
    el("div", { class: "drawer-head" },
      el("div", { class: "row" }, statusTag(r.status), el("span", { class: "small muted" }, r.area), el("span", { class: "spacer" }),
        el("button", { class: "btn quiet sm", onclick: close, "aria-label": "Close" }, icon("x", 18))),
      el("h2", { style: { marginTop: "10px", fontSize: "22px" } }, r.skill),
      el("div", { class: "level-bars" },
        el("span", { class: "muted" }, "You"), el("div", { class: "track" }, el("b", { style: { width: pct(r.level), background: STATUS_COLOR[r.status] } })), el("b", {}, fmt.n1(r.level)),
        el("span", { class: "muted" }, "Role needs"), el("div", { class: "track" }, el("b", { style: { width: pct(r.required), background: "var(--text-3)" } })), el("b", {}, fmt.n1(r.required)))),
    el("div", { class: "drawer-body" },
      el("div", { class: "grid g-3", style: { marginBottom: "16px" } },
        stat("Priority", fmt.n0(r.priority)), stat("Importance", fmt.n2(r.importance)), stat("Time to close", r.status === "Strong" ? "—" : `${r.weeks} wk`)),
      el("h3", {}, "Why"), el("p", { style: { marginTop: "6px" } }, r.explanation),
      r.jd_examples.length ? el("div", { style: { margin: "14px 0" } }, el("h3", {}, "How job descriptions phrase it"), r.jd_examples.map((x) => el("p", { class: "quote", style: { margin: "6px 0" } }, `“${x}”`))) : null,
      el("h3", { style: { marginTop: "18px" } }, "Evidence trail"),
      r.evidence.length ? el("ul", { class: "evidence-list" }, r.evidence.map((e) => el("li", {},
        el("div", { class: "kind" }, el("b", {}, e.label), el("span", {}, `${e.source}${e.year ? " · " + e.year : ""} · trust ${fmt.n2(e.weight)}`)),
        ["claim", "summary", "assessment_failed"].includes(e.kind) ? e.snippet : hl(e.snippet)))) :
        el("p", { class: "muted" }, "Nothing in the resume, transcript or GitHub mentions this skill.")),
    checkable ? el("div", { class: "drawer-foot" }, el("button", { class: "btn primary", onclick: () => { close(); startCheck(r.skill_id); } }, icon("zap", 16), `Prove ${r.skill} now`),
      checkable.gain ? el("span", { class: "badge gain", style: { alignSelf: "center" } }, `+${fmt.n1(checkable.gain)} readiness if passed`) : null) : null);
  document.body.append(bd, dr);
  addEventListener("keydown", esc);
  dr.querySelector("button").focus();
}

// ---------------------------------------------------------------- prove it
function proveTab() {
  const c = S.analysis.checks, j = c.journey;
  const cards = c.candidates.map((x) => el("article", { class: "check-card" },
    el("div", { class: "row" }, statusTag(x.status), el("span", { class: "spacer" }), x.gain ? el("span", { class: "badge gain" }, `+${fmt.n1(x.gain)}`) : null),
    el("h3", {}, x.skill),
    el("div", { class: "small muted" }, `5 questions · about 10 minutes${x.attempts ? ` · ${x.attempts} ${x.attempts === 1 ? "attempt" : "attempts"} so far` : ""}`),
    el("div", { class: "foot" }, el("span", { class: "small muted" }, `priority ${fmt.n0(x.priority)}`),
      el("button", { class: x.attempts ? "btn sm" : "btn primary sm", onclick: () => startCheck(x.skill_id) }, x.attempts ? "Retake" : "Start check"))));
  return el("div", {},
    el("div", { class: "note", style: { marginBottom: "18px" } }, icon("shield", 18),
      el("div", {}, el("b", {}, "Pass a check and it counts as evidence. "), "A pass shows working knowledge (level 1.5–2.5); independent level still needs a project. Options reshuffle on every attempt, answers stay on the server, and a failed check removes the 20% credit a bare claim earns — so guessing doesn't pay.")),
    cards.length ? el("div", { class: "check-grid" }, cards) : el("div", { class: "note" }, "Nothing left to prove for this role."),
    c.not_checkable.length ? el("p", { class: "small muted" }, `${c.not_checkable.join(", ")} can't be tested with a quiz. Ask a faculty mentor to verify it in a mock interview or presentation.`) : null,
    el("div", { style: { marginTop: "20px" } }, card("Readiness journey", { icon: "chart", sub: "Starts from your documents alone and moves with every check",
      right: j.length > 1 ? el("button", { class: "btn quiet sm", onclick: async () => { await api(`/api/students/${encodeURIComponent(S.key)}/checks/reset`, { method: "POST" }); toast("Check history cleared."); refresh(); } }, icon("refresh", 14), "Clear history") : null },
      j.length > 1 ? el("div", { class: "grid g-7-5" }, journeyLine(j), table([{ label: "Step", render: (p) => p.label }, { label: "Readiness", num: true, render: (p) => fmt.n0(p.readiness) }], j, { maxHeight: 240 }))
        : el("p", { class: "muted" }, "Take your first check to start the journey."))));
}

async function startCheck(skillId) {
  let data;
  try { data = await api("/api/checks/start", { method: "POST", body: { student: S.key, skill_id: skillId } }); }
  catch (e) { toast(e.message); return; }
  const before = S.analysis.readiness;
  const st = { i: 0, answers: Array(data.questions.length).fill(null) };
  const wrap = el("div", { class: "modal", role: "dialog", "aria-modal": "true", "aria-label": `${data.skill} check` });
  const bd = el("div", { class: "backdrop" });
  const close = () => { wrap.remove(); bd.remove(); removeEventListener("keydown", keys); };
  const keys = (e) => {
    if (e.key === "Escape") close();
    if (!wrap.querySelector(".options")) return;
    const k = "abcd".indexOf(e.key.toLowerCase());
    if (k >= 0 && k < 4) { st.answers[st.i] = k; render(); }
  };
  const render = () => {
    const q = data.questions[st.i], last = st.i === data.questions.length - 1, all = st.answers.every((x) => x !== null);
    wrap.replaceChildren(el("div", { class: "modal-card" },
      el("div", { class: "modal-top" }, el("div", { class: "brand-logo", style: { width: "30px", height: "30px", borderRadius: "8px" } }, icon("zap", 16)),
        el("div", {}, el("b", {}, `${data.skill} check`), el("div", { class: "small muted" }, `Question ${st.i + 1} of ${data.questions.length}${data.attempt > 1 ? ` · attempt ${data.attempt}` : ""}`)),
        el("span", { class: "spacer" }), el("button", { class: "btn quiet sm", onclick: close, "aria-label": "Close" }, icon("x", 18))),
      el("div", { class: "modal-body" },
        el("div", { class: "quiz-progress", "aria-hidden": "true", style: { marginBottom: "16px" } }, data.questions.map((_, k) => el("i", { class: k === st.i ? "on" : st.answers[k] !== null ? "done" : "" }))),
        el("span", { class: "diff" }, "Difficulty", el("span", { style: { color: "var(--brand)", letterSpacing: "2px" } }, "●".repeat(q.difficulty) + "○".repeat(3 - q.difficulty))),
        el("div", { class: "quiz-q" }, q.question),
        q.code ? el("pre", { class: "code" }, q.code) : null,
        el("div", { class: "options", role: "radiogroup", "aria-label": q.question }, q.options.map((o, k) => el("button", { class: "option", role: "radio", "aria-checked": String(st.answers[st.i] === k),
          onclick: () => { st.answers[st.i] = k; render(); } }, el("kbd", {}, "ABCD"[k]), el("span", {}, o)))),
        el("div", { class: "quiz-nav" },
          el("span", { class: "small muted", style: { alignSelf: "center" } }, "Tip: press A–D to answer"),
          el("div", { class: "row" },
            st.i > 0 ? el("button", { class: "btn", onclick: () => { st.i--; render(); } }, "Back") : null,
            last ? el("button", { class: "btn primary", disabled: all ? null : "", onclick: submit }, all ? "Submit answers" : "Answer all 5 to submit")
              : el("button", { class: "btn primary", disabled: st.answers[st.i] === null ? "" : null, onclick: () => { st.i++; render(); } }, "Next question", icon("arrowRight", 16)))))));
    (wrap.querySelector('.option[aria-checked="true"]') || wrap.querySelector(".option"))?.focus({ preventScroll: true });
  };
  const submit = async () => {
    let res;
    try { res = await api("/api/checks/submit", { method: "POST", body: { quiz_id: data.quiz_id, answers: st.answers } }); }
    catch (e) { toast(e.message); return; }
    await loadAnalysis();
    S.profile = await api(`/api/students/${encodeURIComponent(S.key)}/profile`);
    const after = S.analysis.readiness, r = res.result;
    if (r.passed && !reduce()) confetti();
    wrap.replaceChildren(el("div", { class: "modal-card" },
      el("div", { class: "modal-top" }, el("b", {}, `${data.skill} check`), el("span", { class: "spacer" }), el("button", { class: "btn quiet sm", onclick: () => { close(); draw(); }, "aria-label": "Close" }, icon("x", 18))),
      el("div", { class: "modal-body" },
        el("div", { class: "result-hero" },
          el("div", { class: `result-ring ${r.passed ? "pass" : "fail"}` }, icon(r.passed ? "check" : "x", 40)),
          el("h2", {}, r.passed ? `${data.skill} is now evidence` : `Not passed this time`),
          el("p", { class: "muted", style: { margin: "6px auto" } }, `${r.n_correct} of ${r.n_items} correct · ${Math.round(r.score * 100)}% weighted by difficulty${r.passed ? ` · counts at level ${fmt.n1(r.level)}` : " · 60% needed"}`),
          el("div", { class: "result-delta" }, el("span", { class: "from" }, fmt.n0(before)), icon("arrowRight", 22), el("span", { style: { color: after >= before ? "var(--good)" : "var(--bad)" } }, fmt.n0(after)), el("span", { class: "small muted", style: { fontFamily: "var(--body)" } }, "readiness")),
          !r.passed ? el("p", { class: "small muted", style: { margin: "0 auto" } }, "The claim no longer earns credit. Read the explanations, practise, and retake when ready.") : null),
        el("details", { open: r.passed ? null : "" }, el("summary", { class: "btn quiet sm", style: { margin: "8px auto 0", display: "flex", width: "fit-content" } }, "Review the answers"),
          el("ol", { class: "review" }, res.review.map((rv) => el("li", { class: rv.ok ? "ok" : "no" }, el("b", {}, rv.question), el("br"), `Answer: ${rv.options[rv.correct]}`,
            !rv.ok && rv.your_answer !== null ? el("span", { class: "muted" }, ` (you chose: ${rv.options[rv.your_answer]})`) : null, el("div", { class: "small muted" }, rv.why))))),
        el("div", { class: "row", style: { justifyContent: "center", marginTop: "18px" } },
          el("button", { class: "btn primary", onclick: () => { close(); draw(); } }, "Back to dashboard"),
          el("button", { class: "btn", onclick: () => { close(); S.tab = "prove"; draw(); } }, "Prove another skill")))));
  };
  document.body.append(bd, wrap);
  addEventListener("keydown", keys);
  render();
}

function confetti() {
  const box = el("div", { class: "confetti", "aria-hidden": "true" });
  const cols = ["#6366f1", "#22c55e", "#38bdf8", "#f59e0b", "#a78bfa", "#f472b6"];
  for (let i = 0; i < 70; i++) box.append(el("i", { style: { left: `${Math.random() * 100}%`, background: cols[i % cols.length], animationDelay: `${Math.random() * 0.4}s`, animationDuration: `${1.2 + Math.random()}s`, transform: `rotate(${Math.random() * 90}deg)` } }));
  document.body.append(box);
  setTimeout(() => box.remove(), 2600);
}

// ---------------------------------------------------------------- plan
function planTab() {
  const a = S.analysis;
  const out = el("output", {}, `${S.hours} h / week`);
  const hrs = el("input", { type: "range", min: 4, max: 20, step: 2, value: S.hours, "aria-label": "Hours per week", oninput: (e) => { out.textContent = `${e.target.value} h / week`; },
    onchange: (e) => { S.hours = +e.target.value; refresh(); } });
  const total = a.roadmap.length ? a.roadmap[a.roadmap.length - 1].end : 0;
  const roadmap = card("Roadmap", { icon: "calendar", sub: `Prerequisites first, scheduled to your time · about ${Math.ceil(total)} weeks`, right: el("label", { class: "row small" }, hrs, out) },
    a.roadmap.length ? [el("div", { class: "legend" }, Object.entries(ACTION_COLOR).map(([k, c]) => el("span", {}, el("i", { style: { background: c } }), k === "Demonstrate" ? "Prove" : k))),
      gantt(a.roadmap, ACTION_COLOR),
      el("details", { style: { marginTop: "12px" } }, el("summary", { class: "btn quiet sm" }, "Every step, with tasks and where to learn"),
        el("div", { style: { marginTop: "10px" } }, table([{ key: "order", label: "#", num: true }, { label: "Action", render: (s) => (s.action === "Demonstrate" ? "Prove" : s.action) }, { label: "Skill", render: (s) => el("b", {}, s.skill) },
          { label: "Weeks", render: (s) => `${s.start}–${s.end}` }, { key: "task", label: "Do this" }, { label: "Where to learn", render: (s) => s.resources.slice(0, 2).join(" · ") }], a.roadmap)))]
      : el("p", { class: "muted" }, "No gaps left for this role."));
  const projects = a.projects.map((p) => {
    const on = S.whatif.has(p.id);
    return el("article", { class: "proj" + (on ? " on" : "") },
      el("div", { class: "row small muted" }, icon("briefcase", 14), `${p.kind} · ~${p.weeks} weeks`),
      el("h3", {}, p.title),
      el("div", { class: "gain" }, fmt.n0(p.after), el("span", { class: "badge gain" }, `${fmt.signed(p.after - p.before)}`), el("small", {}, "readiness")),
      el("div", { class: "covers" }, p.covers.map((c) => el("span", {}, `${c.skill} ${fmt.n1(c.from)}→${fmt.n1(c.to)}`))),
      el("div", { class: "small muted" }, `Publish: ${p.evidence}`),
      el("label", {}, el("input", { type: "checkbox", checked: on ? "" : null, onchange: async (e) => { e.target.checked ? S.whatif.add(p.id) : S.whatif.delete(p.id); await refresh(); } }), "Include in what-if"));
  });
  const wi = S.whatifResult && S.whatif.size ? el("div", { class: "note", style: { marginTop: "16px" } }, icon("sparkle", 18),
    el("div", {}, el("b", {}, `With ${S.whatif.size === 1 ? "this project" : "these projects"}: ${fmt.n0(S.whatifResult.before)} → ${fmt.n0(S.whatifResult.after)} readiness. `),
      S.whatifResult.changes.length ? S.whatifResult.changes.map((c, i) => [i ? " · " : "", `${c.skill}: ${c.before} → ${c.after}`]) : "No status changes for this role.")) : null;
  return el("div", {}, roadmap,
    el("div", { class: "section-title" }, el("h2", {}, "Recommended projects"), el("span", { class: "spacer" }), el("span", { class: "small muted" }, "Chosen to close the most important gaps per week of effort")),
    el("div", { class: "proj-grid" }, projects), wi,
    el("div", { class: "section-title" }, el("h2", {}, "Take it with you")),
    el("div", { class: "grid g-2" },
      card("Skill passport", { icon: "shield", sub: "One printable page: verified skills only, each with its evidence." }, el("button", { class: "btn grad", onclick: downloadPassport }, icon("download", 16), "Download passport")),
      card("Full gap report", { icon: "file", sub: "Every gap with its explanation, plus the roadmap and projects (Markdown)." }, el("button", { class: "btn", onclick: downloadReport }, icon("download", 16), "Download report"))));
}

// ---------------------------------------------------------------- evidence
function evidenceTab() {
  const p = S.profile;
  return el("div", {},
    el("div", { class: "grid g-3", style: { marginBottom: "18px" } },
      stat("Skills found", p.skills.length, null, { icon: "search" }), stat("Backed by evidence", p.verified, null, { icon: "shield" }), stat("Claims only", p.skills.length - p.verified, "never raise your level", { icon: "alert", tone: "neutral" })),
    table([{ label: "Skill", render: (r) => el("b", {}, r.skill) }, { key: "area", label: "Area" },
      { label: "Level (0–4)", render: (r) => el("div", { class: "bar-cell" }, el("span", { style: { width: `${r.level * 22}px` } }), fmt.n1(r.level)) },
      { label: "Confidence", num: true, render: (r) => fmt.n2(r.confidence) },
      { label: "Basis", render: (r) => r.verified ? el("span", { class: "status s-Strong" }, el("i"), "Evidence") : el("span", { class: "status s-Unverified" }, el("i"), r.failed_check ? "Check not passed" : "Claim only") },
      { label: "Strongest evidence", render: (r) => r.verified ? hl(r.top_evidence) : el("span", { class: "muted" }, r.top_evidence) }], p.skills, { maxHeight: 520 }),
    p.documents ? el("div", { class: "grid g-2", style: { marginTop: "18px" } },
      card("Resume", { icon: "file" }, el("pre", { style: { whiteSpace: "pre-wrap", fontFamily: "inherit", fontSize: "13px", margin: 0, maxHeight: "380px", overflow: "auto" } }, p.documents.resume)),
      card("Transcript", { icon: "graduation", sub: p.documents.github ? `GitHub: ${p.documents.github.repos.length} public repositories` : null },
        table([{ key: "code", label: "Code" }, { key: "name", label: "Course" }, { key: "grade", label: "Grade" }], p.documents.transcript, { maxHeight: 340 }))) : null);
}

// ---------------------------------------------------------------- upload
function drawUpload() {
  drawTopbar();
  const files = {};
  const pick = (name, label, accept, hint, ic) => el("label", { class: "drop" }, el("div", { class: "row" }, icon(ic, 18), el("b", {}, label)), el("div", { class: "muted small" }, hint),
    el("input", { type: "file", accept, onchange: (e) => { files[name] = e.target.files[0]; } }));
  const gh = el("input", { type: "text", placeholder: "GitHub username (public repos)" });
  const branch = el("select", {}, ["auto-detect", "CSE", "ECE", "MECH", "CIVIL"].map((b) => el("option", { value: b === "auto-detect" ? "" : b }, b)));
  const status = el("div", { class: "small muted", role: "status" });
  const go = el("button", { class: "btn grad", onclick: async () => {
    const f = new FormData();
    for (const [k, v] of Object.entries(files)) if (v) f.append(k, v);
    f.append("github_user", gh.value); f.append("branch", branch.value);
    go.disabled = true; status.textContent = "Reading your documents…";
    try {
      const r = await api("/api/students/upload", { method: "POST", form: f });
      Object.assign(S, { key: r.key, roleId: null, roleMode: "role", whatif: new Set(), analysis: null, startReadiness: null, tab: "overview" });
      root.replaceChildren(skeleton()); await loadAll();
    } catch (e) { status.textContent = e.message; go.disabled = false; }
  } }, icon("upload", 16), "Build my profile");
  root.replaceChildren(el("div", { class: "page-head" }, el("div", {}, el("h1", {}, "Build your evidence profile"),
      el("p", { class: "lede" }, "Add any of these. Files are read on this computer and kept in memory only. Try the samples in data/samples."))),
    card(null, {}, el("div", { class: "upload-grid" },
      pick("resume", "Resume", ".pdf,.docx,.txt", "PDF, DOCX or TXT", "file"),
      pick("transcript", "Transcript", ".csv", "CSV with code, name, grade", "graduation"),
      pick("github_json", "GitHub summary", ".json", "Optional JSON export", "layers"),
      el("div", { class: "stack" }, el("label", { class: "field" }, "GitHub username", gh), el("label", { class: "field" }, "Branch", branch))),
      el("div", { class: "row", style: { marginTop: "16px" } }, go, status)));
}

async function downloadPassport() {
  try { download(`skill_passport_${S.key}.html`, await api(`/api/students/${encodeURIComponent(S.key)}/passport`, { method: "POST", body: roleSpec() }), "text/html"); }
  catch (e) { toast(e.message); }
}
async function downloadReport() {
  try { download(`skillgap_report_${S.key}.md`, await api(`/api/students/${encodeURIComponent(S.key)}/report`, { method: "POST", body: { ...roleSpec(), hours_per_week: S.hours } }), "text/markdown"); }
  catch (e) { toast(e.message); }
}
