import { el, api, fmt, table, stat, loading, errorNote, toast } from "./core.js";
import { vbar } from "./charts.js";

const sysTable = (systems, cols) => table([{ label: "System", render: (r) => el("b", {}, r.name) },
  ...cols.map(([k, l]) => ({ label: l, num: true, render: (r) => (r[k] === undefined ? "—" : fmt.n2(r[k])) }))],
  Object.entries(systems).map(([name, v]) => ({ name, ...v })));

export async function renderEvaluation(root, meta) {
  const body = el("div", {}, loading("Scoring the platform against ground truth (a few seconds the first time)…"));
  root.replaceChildren(
    el("header", { class: "view-head" }, el("h1", {}, "Measured, not claimed"),
      el("p", { class: "lede" }, "Every synthetic job description and student was generated from a hidden ground truth, so each output can be scored. The baseline is our original resume ranker: plain keyword matching, where any mention counts and every JD mention is treated as required.")),
    body);
  try {
    const ev = await api("/api/evaluation");
    body.replaceChildren(...sections(ev), await goldBlock(meta));
  } catch (e) { body.replaceChildren(errorNote(e)); }
}

function sections(ev) {
  const s = ev.students, rv = s.readiness_validity, nd = s["gap_ranking_ndcg@5"], sc = ev.skill_checks;
  const jd = ev.jd_extraction, rp = ev.role_profiles;
  const pbl = Object.entries(sc.pass_rate_by_true_level).map(([label, v]) => ({ label, value: v.pass_rate, n: v.taken }));
  return [
    el("div", { class: "grid g-4", style: { marginBottom: "10px" } },
      stat("Readiness vs true readiness", fmt.n2(rv.spearman_ours_vs_truth), `vs ${fmt.n2(rv.spearman_baseline_vs_truth)} baseline (Spearman)`, { icon: "target", tone: "up" }),
      stat("Gap ranking quality", fmt.n2(nd.ours), `vs ${fmt.n2(nd.baseline)} baseline (NDCG@5)`, { icon: "layers", tone: "up" }),
      stat("Fake skills not credited", fmt.pct(s.padded_claims.catch_rate), "vs 0% baseline", { icon: "shield", tone: "up" }),
      stat("True top-5 gaps in the plan", fmt.pct(s.recommendation_coverage_of_true_top5_gaps), "recommendation coverage", { icon: "check", tone: "neutral" })),

    el("h2", { style: { marginTop: "36px" } }, "Reading job descriptions"),
    el("p", { class: "muted" }, `${jd.n_jds} synthetic postings with traps (“react quickly”, “C-level stakeholders”) and variant spellings (“Power-BI”, “Free RTOS”). Synthetic text is easier than real postings — see the real-JD section below.`),
    sysTable(jd.systems, [["precision", "Precision"], ["recall", "Recall"], ["f1", "F1"], ["required_vs_preferred_acc", "Required vs preferred"], ["level_exact_acc", "Level exact"]]),
    el("p", { class: "small muted" }, `Role profiles re-learned from the text match the hidden market with a mean Spearman ρ of ${fmt.n2(rp.mean_spearman)} and ${fmt.pct(rp.mean_top10_overlap)} top-10 overlap.`),

    el("h2", { style: { marginTop: "36px" } }, "Student profiles"),
    table([{ label: "Method", render: (r) => r.name }, { label: "Precision", num: true, render: (r) => fmt.n2(r.precision) }, { label: "Recall", num: true, render: (r) => fmt.n2(r.recall) }, { label: "F1", num: true, render: (r) => fmt.n2(r.f1) }],
      Object.entries(s.skill_detection).map(([name, v]) => ({ name, ...v }))),
    el("div", { class: "stat-row", style: { marginTop: "16px" } },
      stat("level error on verified skills (0–4)", fmt.n2(s.level_mae_on_demonstrated)),
      stat("padded claims not credited", `${s.padded_claims.flagged_not_credited}/${s.padded_claims.total}`),
      stat("undocumented real skills credited", `${s.hidden_skills.credited}/${s.hidden_skills.total}`, "known weakness (see skill checks below)", { tone: "down" })),

    el("h2", { style: { marginTop: "36px" } }, "Prove-it skill checks"),
    el("p", { class: "muted" }, `${sc.bank_items} questions over ${sc.bank_skills} skills. In simulation every student takes a check for each unverified role skill — padded claims included, as someone gaming the system would — and for each missing skill they truly know: ${sc.checks_taken} checks in all. Answers follow a response model driven by the student's true level, which a real pilot must calibrate.`),
    el("div", { class: "grid g-4", style: { margin: "14px 0 18px" } },
      stat("Real but undocumented skills credited", fmt.pct(sc.hidden_skills_credited.after), `from ${fmt.pct(sc.hidden_skills_credited.before)} without checks`, { tone: "up", icon: "check" }),
      stat("Fake claims still earning credit", fmt.pct(sc.padded_claims_earning_any_credit.after), `from ${fmt.pct(sc.padded_claims_earning_any_credit.before)} without checks`, { tone: "up", icon: "shield" }),
      stat("Readiness vs truth", fmt.n2(sc.readiness_spearman_vs_truth.after), `from ${fmt.n2(sc.readiness_spearman_vs_truth.before)} (Spearman)`, { tone: "up", icon: "target" }),
      stat("Checks passed by guessing the longest answer", `${sc.gaming_length_guess.longest.skills_passed} / ${sc.gaming_length_guess.longest.of}`, "gaming resistance", { icon: "alert", tone: "neutral" })),
    el("div", { class: "grid-2" },
      el("div", { class: "panel" }, el("h3", {}, "Pass rate by the student's true level"), vbar(pbl)),
      el("div", { class: "panel" }, el("h3", {}, "The trade-off"),
        el("p", { style: { marginTop: 0 } }, `A blind guesser passes about 1 check in 10, so padded claims wrongly credited as Strong or Weak rise from ${fmt.pct(sc.padded_claims_wrongly_credited.before)} to ${fmt.pct(sc.padded_claims_wrongly_credited.after)}. A stricter pass mark would cut guessing to about 4% but would also fail most students who genuinely work at that level.`),
        el("p", { class: "small muted" }, `Readiness error ${sc.readiness_mae_vs_truth.before} → ${sc.readiness_mae_vs_truth.after} points. Level error on passed checks ${sc["level_mae_passed_checks (vs true level capped at 2.5)"]}. Retakes lose trust, and a bigger bank per skill would make them harder to memorise.`))),

    el("h2", { style: { marginTop: "36px" } }, "Where it goes wrong"),
    el("p", { class: "muted" }, "Rows are the truth, columns what the platform predicted. The truth never says Unverified: that status means the evidence is missing, which is exactly what the student should fix."),
    table([{ label: "Truth", render: (r) => el("b", {}, r.name) }, ...["Strong", "Weak", "Unverified", "Missing"].map((k) => ({ label: k, num: true, render: (r) => r[k] }))],
      Object.entries(s["status_confusion (rows=truth, cols=predicted)"]).filter(([k]) => k !== "Unverified").map(([name, v]) => ({ name, ...v }))),
  ];
}

async function goldBlock(meta) {
  const wrap = el("section", { style: { marginTop: "40px" } });
  const info = await api("/api/gold");
  const count = el("b", {}, info.count);
  const id = el("input", { type: "text", placeholder: "e.g. naukri-backend-01" });
  const text = el("textarea", { rows: 9, placeholder: "Paste a real job description" });
  const picks = el("div", {});
  let chosen = new Set();
  const onto = (await api("/api/ontology")).skills.sort((a, b) => a.name.localeCompare(b.name));
  const drawPicks = () => {
    const filter = el("input", { type: "text", placeholder: "Add a skill the extractor missed", list: "onto-list", style: { width: "100%" } });
    const dl = el("datalist", { id: "onto-list" }, onto.map((s) => el("option", { value: s.name })));
    filter.addEventListener("change", () => { const s = onto.find((x) => x.name === filter.value); if (s) { chosen.add(s.id); drawPicks(); } });
    picks.replaceChildren(
      el("div", { class: "chips", role: "group", "aria-label": "Labelled skills" }, [...chosen].map((sid) => el("button", { class: "chip-toggle", "aria-pressed": "true", title: "Remove",
        onclick: () => { chosen.delete(sid); drawPicks(); } }, `${onto.find((s) => s.id === sid).name} ✕`))),
      el("div", { style: { marginTop: "8px" } }, filter, dl));
  };
  const prefill = el("button", { class: "btn", onclick: async () => {
    const r = await api("/api/jd/extract", { method: "POST", body: { text: text.value } });
    chosen = new Set(r.skills.map((s) => s.skill_id)); drawPicks();
  } }, "Pre-fill from the extractor");
  const save = el("button", { class: "btn primary", onclick: async () => {
    try {
      const r = await api("/api/gold/add", { method: "POST", body: { jd_id: id.value, text: text.value, skill_ids: [...chosen] } });
      count.textContent = r.count; toast(`Saved. ${r.count} labelled postings.`);
      id.value = ""; text.value = ""; chosen = new Set(); drawPicks();
    } catch (e) { toast(e.message); }
  } }, "Add to gold set");
  drawPicks();

  const scoreOut = el("div", {});
  const file = el("input", { type: "file", accept: ".csv" });
  const models = (await api("/api/llm/models")).models;
  const msel = models.length ? el("select", {}, [el("option", { value: "" }, "No LLM"), ...models.map((m) => el("option", { value: m }, `Also score ${m}`))]) : null;
  const score = el("button", { class: "btn primary", onclick: async () => {
    const f = new FormData();
    if (file.files[0]) f.append("file", file.files[0]);
    f.append("model", msel ? msel.value : "");
    scoreOut.replaceChildren(loading("Scoring…"));
    try {
      const r = await api("/api/gold/score", { method: "POST", form: f });
      scoreOut.replaceChildren(el("p", {}, `${r.n_jds} real postings. Put these numbers next to the synthetic ones — lower but honest beats perfect but synthetic.`),
        sysTable(r.systems, [["precision", "Precision"], ["recall", "Recall"], ["f1", "F1"]]));
    } catch (e) { scoreOut.replaceChildren(errorNote(e)); }
  } }, "Score the extractors");

  wrap.append(el("h2", {}, "Real job descriptions"),
    el("p", { class: "muted" }, ["Label 30–50 real postings across all eight roles, then score every extractor on them. So far: ", count, " labelled."]),
    el("div", { class: "grid-2" },
      el("div", { style: { display: "flex", flexDirection: "column", gap: "10px" } }, el("label", { class: "field" }, "Posting ID", id), el("label", { class: "field" }, "Posting text", text)),
      el("div", { style: { display: "flex", flexDirection: "column", gap: "10px" } },
        el("div", { class: "small muted" }, "Skills the posting really asks for"), el("div", { class: "row" }, prefill), picks,
        el("div", { class: "note" }, "Pre-filling saves time but can flatter our extractor. Remove what's wrong and add what it missed."),
        el("div", { class: "row" }, save))),
    el("h3", { style: { marginTop: "24px" } }, "Score them"),
    el("div", { class: "row" }, el("label", { class: "field" }, "Use the saved set, or upload a gold CSV (jd_id, text, skills)", file), msel, score),
    scoreOut);
  return wrap;
}
