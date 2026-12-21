import { el, api, errorNote, loading } from "./core.js";
import { icon } from "./icons.js";
import { renderStudent } from "./student.js";
import { renderIndustry } from "./industry.js";
import { renderDepartment } from "./department.js";
import { renderEvaluation } from "./evaluation.js";

const view = document.getElementById("view");
const topbar = document.getElementById("topbar");
let META;

const NAV = [
  { id: "student", label: "Student", icon: "graduation", title: "Student readiness", sub: "Gaps, skill checks and plan" },
  { id: "industry", label: "Industry roles", icon: "briefcase", title: "Industry roles", sub: "What employers ask for" },
  { id: "department", label: "Department", icon: "building", title: "Department analytics", sub: "Cohort and curriculum" },
  { id: "evaluation", label: "Evaluation", icon: "chart", title: "Evaluation", sub: "Measured against ground truth" },
  { id: "method", label: "Method", icon: "book", title: "Method", sub: "Assumptions, limits and failure cases" },
];

const VIEWS = {
  student: renderStudent,
  industry: renderIndustry,
  department: renderDepartment,
  evaluation: renderEvaluation,
  method: async (root) => {
    root.replaceChildren(loading());
    const md = await api("/api/method");
    const box = el("article", { class: "md" });
    // METHOD.md is our own repository file; raw HTML in it is escaped before rendering.
    box.innerHTML = window.marked.parse(md.replace(/</g, "&lt;"));
    root.replaceChildren(box);
  },
};

function theme() { return document.documentElement.dataset.theme === "dark" ? "dark" : "light"; }
function setTheme(t) {
  document.documentElement.dataset.theme = t;
  try { localStorage.setItem("sg-theme", t); } catch (e) { /* storage may be unavailable */ }
  drawRail(current());
}
function current() { return (location.hash.replace(/^#\/?/, "") || "student").split("?")[0]; }

function drawRail(active) {
  const c = META ? META.counts : null;
  document.getElementById("rail").replaceChildren(
    el("div", { class: "brand" }, el("div", { class: "brand-logo" }, icon("check", 20)),
      el("div", {}, el("div", { class: "brand-name" }, "SkillGap"), el("div", { class: "brand-tag" }, "Evidence-based readiness"))),
    el("div", { class: "nav-label" }, "Workspace"),
    el("nav", { class: "nav", "aria-label": "Views" }, NAV.map((n) => el("a", { href: `#/${n.id}`, "aria-current": n.id === active ? "page" : "false", title: n.label },
      icon(n.icon, 18), el("span", {}, n.label)))),
    c ? el("div", { class: "rail-card" }, el("b", {}, "Prototype data"),
      el("div", { class: "rail-stats" },
        el("div", {}, el("strong", {}, c.jds), "job descriptions"), el("div", {}, el("strong", {}, c.students), "students"),
        el("div", {}, el("strong", {}, c.skills), "skills"), el("div", {}, el("strong", {}, c.check_questions), "check questions")),
      el("div", { style: { marginTop: "10px" } }, "All people and companies are synthetic.")) : null,
    el("button", { class: "theme-toggle", onclick: () => setTheme(theme() === "dark" ? "light" : "dark"), "aria-label": "Switch colour theme" },
      el("span", {}, theme() === "dark" ? "Dark mode" : "Light mode"), icon(theme() === "dark" ? "moon" : "sun", 16)));
}

export function setTopbar(...extra) {
  const n = NAV.find((x) => x.id === current()) || NAV[0];
  topbar.replaceChildren(el("div", { class: "crumbs" }, el("div", {}, el("b", {}, n.title), el("div", {}, n.sub))), el("div", { class: "spacer" }), ...extra);
}

async function route() {
  const name = current();
  const fn = VIEWS[name] || VIEWS.student;
  drawRail(name);
  setTopbar();
  document.title = `${(NAV.find((x) => x.id === name) || NAV[0]).label} · SkillGap`;
  try { await fn(view, META); } catch (e) { view.replaceChildren(errorNote(e)); }
  view.focus({ preventScroll: true });
  scrollTo(0, 0);
}

(async function start() {
  drawRail(current());
  view.replaceChildren(loading("Starting SkillGap…"));
  try { META = await api("/api/meta"); }
  catch (e) { view.replaceChildren(errorNote(new Error("Can't reach the SkillGap server. Start it with: python run.py"))); return; }
  addEventListener("hashchange", route);
  route();
})();
