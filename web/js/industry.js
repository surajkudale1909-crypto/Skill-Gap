import { el, api, fmt, table, loading, errorNote, toast } from "./core.js";
import { hbar } from "./charts.js";

let tab = "roles", roleId = null, jdText = null, areaFilter = null, query = "";

export async function renderIndustry(root, meta) {
  roleId = roleId || meta.roles[0].id;
  jdText = jdText ?? meta.sample_jds.embedded ?? Object.values(meta.sample_jds)[0];
  const tabs = el("div", { class: "tabs", role: "tablist" }, [["roles", "What each role asks for"], ["jd", "Read a job posting"], ["onto", "Skill map"]].map(([k, l]) =>
    el("button", { role: "tab", "aria-selected": String(tab === k), onclick: () => { tab = k; renderIndustry(root, meta); } }, l)));
  const body = el("div", {}, loading());
  root.replaceChildren(
    el("header", { class: "view-head" }, el("h1", {}, "What employers ask for"),
      el("p", { class: "lede" }, `Role profiles are learned from ${meta.counts.jds} job descriptions: how often each skill is mentioned, how often it is required rather than preferred, and the level the wording implies.`)),
    tabs, body);
  try {
    if (tab === "roles") body.replaceChildren(...await rolesTab(meta, () => renderIndustry(root, meta)));
    if (tab === "jd") body.replaceChildren(...await jdTab());
    if (tab === "onto") body.replaceChildren(...await ontoTab(() => renderIndustry(root, meta)));
  } catch (e) { body.replaceChildren(errorNote(e)); }
}

async function rolesTab(meta, rerender) {
  const r = await api(`/api/roles/${roleId}`);
  const sel = el("select", { "aria-label": "Role", onchange: (e) => { roleId = e.target.value; rerender(); } },
    meta.roles.map((x) => el("option", { value: x.id, selected: x.id === roleId ? "" : null }, x.title)));
  return [
    el("div", { class: "row", style: { marginBottom: "18px" } }, el("label", { class: "field" }, "Role", sel),
      el("span", { class: "small muted", style: { alignSelf: "flex-end", paddingBottom: "8px" } }, `Learned from ${r.n_jds} job descriptions. Importance = how often mentioned × how often required, scaled so the top skill is 1.`)),
    el("div", { class: "panel" }, el("h3", {}, `${r.title}: the 20 most important skills`),
      hbar(r.skills.map((s) => ({ label: s.skill, value: s.importance, tipText: `In ${fmt.pct(s.freq)} of postings, required in ${fmt.pct(s.req_share)}; expected level ${s.level}` })), { max: 1, format: fmt.n2 })),
    el("div", { style: { marginTop: "18px" } }, table([
      { key: "skill", label: "Skill" }, { key: "area", label: "Area" },
      { label: "Mentioned in", num: true, render: (s) => fmt.pct(s.freq) }, { label: "Required in", num: true, render: (s) => fmt.pct(s.req_share) },
      { label: "Expected level", num: true, render: (s) => s.level }, { label: "Example wording", render: (s) => el("span", { class: "quote" }, `“${s.example}”`) }], r.skills, { maxHeight: 420 })),
  ];
}

async function jdTab() {
  const ta = el("textarea", { rows: 14, "aria-label": "Job description" }, jdText);
  const out = el("div", {});
  const llmBox = el("div", {});
  const run = async () => {
    jdText = ta.value;
    out.replaceChildren(loading("Reading…"));
    try {
      const r = await api("/api/jd/extract", { method: "POST", body: { text: jdText } });
      out.replaceChildren(r.skills.length ? table([
        { key: "skill", label: "Skill" }, { key: "area", label: "Area" },
        { label: "Type", render: (s) => (s.required ? "Required" : "Preferred") }, { label: "Level", num: true, render: (s) => s.level },
        { label: "Matched by", render: (s) => s.method }, { label: "Sentence", render: (s) => el("span", { class: "quote" }, s.snippet) }], r.skills) :
        el("div", { class: "note" }, "No skills from the ontology were found. Paste the requirements section of the posting."));
    } catch (e) { out.replaceChildren(errorNote(e)); }
  };
  await run();
  const models = (await api("/api/llm/models")).models;
  if (!models.length) {
    llmBox.append(el("p", { class: "small muted" }, "Optional: compare with a local LLM. Install Ollama, run “ollama pull llama3.2”, and reload this page. The model may only answer with skills from the ontology and must quote the posting for each one; anything it cannot quote is dropped and counted."));
  } else {
    const msel = el("select", { "aria-label": "Local model" }, models.map((m) => el("option", { value: m }, m)));
    const res = el("div", {});
    llmBox.append(el("h3", { style: { marginTop: "26px" } }, "Compare with a local LLM"),
      el("div", { class: "row" }, msel, el("button", { class: "btn", onclick: async () => {
        res.replaceChildren(loading(`Asking ${msel.value} — this runs on this computer…`));
        try {
          const r = await api("/api/jd/llm", { method: "POST", body: { text: ta.value, model: msel.value } });
          const agree = r.rows.filter((x) => x.rules && x.llm).length, onlyR = r.rows.filter((x) => x.rules && !x.llm).length, onlyL = r.rows.filter((x) => !x.rules && x.llm).length;
          res.replaceChildren(el("p", {}, `${agree} agreed, ${onlyR} found only by the rules, ${onlyL} only by the LLM (each backed by a quote). Dropped: ${r.dropped_unknown.length + r.dropped_ungrounded.length}. Took ${r.seconds}s.`),
            table([{ key: "skill", label: "Skill" }, { label: "Rules", render: (x) => (x.rules ? "✓" : "") }, { label: "LLM", render: (x) => (x.llm ? "✓" : "") }, { label: "LLM's quote", render: (x) => x.quote }], r.rows));
        } catch (e) { res.replaceChildren(errorNote(e)); }
      } }, "Run the LLM")), res);
  }
  return [el("div", { class: "grid-2" },
    el("div", {}, el("label", { class: "field" }, "Paste any job description", ta), el("div", { class: "row", style: { marginTop: "10px" } }, el("button", { class: "btn primary", onclick: run }, "Extract skills"))),
    el("div", {}, el("h3", {}, "What the extractor found"), out,
      el("p", { class: "small muted" }, "alias: a known name for the skill · list-context: a short or ambiguous name (C, React) accepted only inside a list · fuzzy: a variant spelling matched by similarity."))),
    llmBox];
}

async function ontoTab(rerender) {
  const o = await api("/api/ontology");
  areaFilter = areaFilter || o.areas[0];
  const search = el("input", { type: "text", placeholder: "Search skills", value: query, "aria-label": "Search skills" });
  const tbl = el("div", {});
  const draw = () => {
    const q = search.value.trim().toLowerCase();
    const rows = o.skills.filter((s) => (q ? (s.name + " " + s.aliases.join(" ")).toLowerCase().includes(q) : s.area === areaFilter));
    tbl.replaceChildren(table([
      { label: "Skill", render: (s) => el("b", {}, s.name) }, { key: "domain", label: "Domain" },
      { label: "Also called", render: (s) => s.aliases.join(", ") }, { label: "Needs first", render: (s) => s.prereqs.join(", ") || "—" },
      { label: "Unlocks", render: (s) => s.unlocks.join(", ") || "—" }, { label: "Weeks", num: true, render: (s) => s.effort },
      { label: "Skill check", render: (s) => (s.checkable ? "Yes" : "—") }, { key: "practice", label: "Practice task" }], rows));
  };
  search.addEventListener("input", () => { query = search.value; draw(); });
  draw();
  return [
    el("p", { class: "muted" }, `${o.skills.length} skills in ${o.areas.length} areas, linked by ${o.edges} prerequisite relations. Edit data/ontology.json to extend it.`),
    el("div", { class: "row", style: { marginBottom: "14px" } }, search),
    el("div", { class: "chips", style: { marginBottom: "16px" }, role: "group", "aria-label": "Area" }, o.areas.map((a) =>
      el("button", { class: "chip-toggle", "aria-pressed": String(!query && a === areaFilter), onclick: () => { areaFilter = a; query = ""; rerender(); } }, a))),
    tbl];
}
