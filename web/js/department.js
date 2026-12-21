import { el, api, fmt, table, stat, loading, errorNote, statusTag, toast } from "./core.js";
import { groupedHbar, stacked, heatmap, hbar, STATUS_COLOR, SERIES } from "./charts.js";

const F = { branches: null, roles: null, curBranch: "CSE", course: null, cap: 2, grade: 0.8 };
const BRANCH_COLOR = { CSE: SERIES[0], ECE: SERIES[1], MECH: SERIES[2], CIVIL: SERIES[3] };

export async function renderDepartment(root, meta) {
  F.branches = F.branches || new Set(meta.branches);
  F.roles = F.roles || new Set(meta.roles.map((r) => r.id));
  const chipGroup = (label, items, set, name) => el("div", {}, el("div", { class: "small muted", style: { marginBottom: "6px" } }, label),
    el("div", { class: "chips", role: "group", "aria-label": label }, items.map(([id, l]) => el("button", { class: "chip-toggle", "aria-pressed": String(set.has(id)),
      onclick: () => { set.has(id) ? set.delete(id) : set.add(id); renderDepartment(root, meta); } }, l))));
  const body = el("div", {}, loading("Analysing the whole cohort…"));
  root.replaceChildren(
    el("header", { class: "view-head" }, el("h1", {}, "Where the cohort stands"),
      el("p", { class: "lede" }, `Aggregated over each student's chosen target role. Groups with fewer than ${meta.k_anon} students are hidden to protect privacy.`)),
    el("div", { class: "panel", style: { display: "flex", gap: "28px", flexWrap: "wrap" } },
      chipGroup("Branch", meta.branches.map((b) => [b, b]), F.branches),
      chipGroup("Target role", meta.roles.map((r) => [r.id, r.title]), F.roles)),
    body);
  try {
    const d = await api(`/api/department?branches=${[...F.branches].join(",")}&roles=${[...F.roles].join(",")}`);
    if (d.suppressed) { body.replaceChildren(el("div", { class: "note warn", style: { marginTop: "18px" } }, `Only ${d.students} students match. Results are hidden for groups under ${meta.k_anon}.`)); return; }
    body.replaceChildren(...overview(d, meta), await curriculumBlock(meta, root));
  } catch (e) { body.replaceChildren(errorNote(e)); }
}

function overview(d, meta) {
  const roles = [...new Set(d.readiness_table.map((r) => r.role))];
  const branches = [...new Set(d.readiness_table.map((r) => r.branch))];
  const series = branches.map((b) => ({ name: b, color: BRANCH_COLOR[b], values: roles.map((ro) => d.readiness_table.find((r) => r.role === ro && r.branch === b)?.mean_readiness ?? null),
    extra: roles.map((ro) => { const x = d.readiness_table.find((r) => r.role === ro && r.branch === b); return x ? ` mean readiness (${x.students} students)` : ""; }) }));
  return [
    el("div", { class: "grid g-4", style: { margin: "22px 0" } },
      stat("Students", d.students, null, { icon: "user" }), stat("Mean readiness", fmt.n0(d.mean_readiness), null, { icon: "target" }),
      stat("Have an unverified skill", `${fmt.n0(d.unverified_share)}%`, "quick wins for the cohort", { icon: "shield", tone: "neutral" }), stat("Biggest cohort gap", d.biggest_gap || "—", null, { icon: "alert" })),
    el("div", { class: "grid-2" },
      el("div", { class: "panel" }, el("div", { class: "card-head" }, el("h3", {}, "Mean readiness by target role and branch")), groupedHbar(roles, series)),
      el("div", { class: "panel" }, el("div", { class: "card-head" }, el("h3", {}, "Status of required skills, by role")),
        stacked(d.status_mix.map((r) => ({ label: r.role, parts: { Strong: r.Strong, Weak: r.Weak, Unverified: r.Unverified, Missing: r.Missing } })),
          ["Strong", "Weak", "Unverified", "Missing"], STATUS_COLOR))),
    el("div", { class: "panel", style: { marginTop: "20px" } }, el("h3", {}, "Share of required skills students have shown, by role and area"),
      el("p", { class: "small muted", style: { marginTop: 0 } }, "Weighted by industry importance. Darker means more of the requirement is met."),
      el("div", { class: "heat-wrap" }, heatmap(d.heatmap.roles, d.heatmap.areas, d.heatmap.values))),
    el("h2", { style: { margin: "34px 0 6px" } }, "Biggest cohort gaps"),
    el("p", { class: "muted", style: { marginTop: 0 } }, "Ranked by gap rate × industry importance: skills many students lack that employers care about most."),
    table([{ key: "role", label: "Role" }, { label: "Skill", render: (r) => el("b", {}, r.skill) }, { key: "area", label: "Area" },
      { label: "Gap rate", num: true, render: (r) => `${fmt.n0(r["gap_rate_%"])}%` }, { key: "missing", label: "Missing", num: true }, { key: "weak", label: "Weak", num: true },
      { key: "unverified", label: "Unverified", num: true }, { label: "Importance", num: true, render: (r) => fmt.n2(r.importance) }, { label: "Impact", num: true, render: (r) => fmt.n0(r.impact) }],
      d.top_gaps, { maxHeight: 420 }),
  ];
}

async function curriculumBlock(meta, root) {
  const wrap = el("section", { style: { marginTop: "40px" } });
  const draw = async () => {
    wrap.replaceChildren(loading("Simulating each untaught skill as a new course…"));
    const c = await api(`/api/department/curriculum?branch=${F.curBranch}`);
    if (!F.course || F.course.branch !== F.curBranch) F.course = { branch: F.curBranch, ids: new Set(c.ranking.slice(0, 3).map((r) => r.skill_id)) };
    const bsel = el("select", { "aria-label": "Branch syllabus", onchange: (e) => { F.curBranch = e.target.value; draw(); } },
      meta.branches.map((b) => el("option", { value: b, selected: b === F.curBranch ? "" : null }, b)));
    const result = el("div", {});
    const runSim = async () => {
      if (!F.course.ids.size) { result.replaceChildren(el("div", { class: "note" }, "Choose at least one skill.")); return; }
      result.replaceChildren(loading("Re-scoring every student…"));
      try {
        const r = await api("/api/department/course-whatif", { method: "POST", body: { branch: F.curBranch, skill_ids: [...F.course.ids], cap: F.cap, grade: F.grade } });
        result.replaceChildren(
          el("div", { class: "stat-row", style: { margin: "16px 0" } },
            stat("Mean readiness", fmt.n1(r.after), r.after - r.before, { icon: "target" }),
            stat(`Students at ${meta.ready_threshold}+`, r.ready_after, `${fmt.signed(r.ready_after - r.ready_before)} students`, { icon: "trophy", tone: "up" }),
            stat("Students who gain", `${fmt.n0(r.helped_pct)}%`, null, { icon: "user" })),
          r.by_role.length ? groupedHbar(r.by_role.map((x) => x.role), [
            { name: "Now", color: "#94a3b8", values: r.by_role.map((x) => x.before) },
            { name: "With the course", color: "#6366f1", values: r.by_role.map((x) => x.after) }]) : null,
          el("p", { class: "small muted" }, "Assumes every student in the branch takes the course and earns the chosen grade; a course can lift a skill only up to its level. Use it to compare options, not as a forecast."));
      } catch (e) { result.replaceChildren(errorNote(e)); }
    };
    const rankingRows = c.ranking.map((r) => ({ ...r, on: F.course.ids.has(r.skill_id) }));
    wrap.replaceChildren(
      el("div", { class: "row" }, el("h2", {}, "Curriculum gap"), el("span", { class: "spacer" }), el("label", { class: "row small" }, "Syllabus of", bsel)),
      el("p", { class: "muted" }, "Skills employers ask for that this branch's courses don't teach, or teach below the expected level."),
      el("div", { class: "stat-row", style: { marginBottom: "14px" } },
        [["Not taught", "x"], ["Taught below expected level", "alert"], ["Covered", "check"]].map(([k, ic]) => stat(k, c.counts[k] || 0, null, { icon: ic }))),
      table([{ key: "role", label: "Role" }, { label: "Skill", render: (r) => el("b", {}, r.skill) }, { label: "Importance", num: true, render: (r) => fmt.n2(r.industry_importance) },
        { key: "expected_level", label: "Expected level", num: true }, { key: "taught_in", label: "Taught in" },
        { label: "Coverage", render: (r) => el("span", { class: r.coverage === "Covered" ? "" : "status s-Missing" }, r.coverage === "Covered" ? "Covered" : [el("i"), r.coverage]) }], c.rows, { maxHeight: 340 }),
      el("div", { class: "panel", style: { marginTop: "24px", borderColor: "var(--brand)", boxShadow: "0 0 0 3px var(--brand-soft), var(--shadow)" } },
        el("h3", {}, `What if ${F.curBranch} adds a course?`),
        el("p", { class: "small muted", style: { marginTop: 0 } }, "Each untaught skill below was simulated as a new elective on its own. The top three are pre-selected; change the selection to test your own course."),
        el("div", { class: "grid-2" },
          el("div", {}, c.ranking.length ? hbar(rankingRows.map((r) => ({ label: r.skill, value: r.mean_gain, color: "#6366f1",
            tipText: `+${fmt.n2(r.mean_gain)} mean readiness · helps ${fmt.n0(r["students_helped_%"])}% · ${r.newly_ready} newly placement-ready` })), { format: (v) => `+${fmt.n1(v)}` }) : el("div", { class: "note" }, "Nothing left untaught."),
            el("p", { class: "small muted" }, "Mean readiness gain across the branch if taught alone.")),
          el("div", {},
            el("div", { class: "small muted", style: { marginBottom: "6px" } }, "Skills the course teaches"),
            el("div", { class: "chips", role: "group", "aria-label": "Course skills" }, rankingRows.map((r) => el("button", { class: "chip-toggle", "aria-pressed": String(r.on),
              onclick: (e) => { F.course.ids.has(r.skill_id) ? F.course.ids.delete(r.skill_id) : F.course.ids.add(r.skill_id); e.target.setAttribute("aria-pressed", String(F.course.ids.has(r.skill_id))); runSim(); } }, r.skill))),
            el("div", { class: "row", style: { marginTop: "14px" } },
              el("label", { class: "field" }, "Teaches up to level", el("select", { onchange: (e) => { F.cap = +e.target.value; runSim(); } },
                [1, 1.5, 2, 2.5, 3].map((v) => el("option", { value: v, selected: v === F.cap ? "" : null }, v)))),
              el("label", { class: "field" }, "Average grade", el("select", { onchange: (e) => { F.grade = +e.target.value; runSim(); } },
                [["O", 1], ["A", 0.9], ["B+", 0.8], ["B", 0.7], ["C", 0.55]].map(([g, v]) => el("option", { value: v, selected: v === F.grade ? "" : null }, g))))))),
        result));
    runSim();
  };
  await draw();
  return wrap;
}
