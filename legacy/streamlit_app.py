"""SkillGap — AI-based Engineering Employability & Skill-Gap Intelligence (TECHFIESTA prototype).

Run:  streamlit run app.py
"""
from __future__ import annotations

import io
import json
from pathlib import Path

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from skillgap import ROOT
from skillgap import DATA_DIR
from skillgap import llm as LLM
from skillgap.analytics import (K_ANON, READY_THRESHOLD, area_heatmap, cohort_frame, course_impact_summary,
                                curriculum_gaps, rank_course_skills, readiness_table, simulate_course, status_mix,
                                top_gaps)
from skillgap.assess import NOT_CHECKABLE, QuestionBank, grade
from skillgap.evidence import fetch_github_summary
from skillgap.gap import STATUSES, analyze, role_fit
from skillgap.jd import extract_jd, role_from_jd
from skillgap.parsing import extract_text
from skillgap.passport import build_passport_html
from skillgap.pipeline import load_world, profile_from_inputs, profile_from_record
from skillgap.profile import add_evidence, evidence_label
from skillgap.progress import attempts_for, clear_log, evidence_from_log, journey, load_log, save_log
from skillgap.recommend import build_roadmap, recommend_projects, what_if

# Streamlit >= 1.46 replaced **WIDE with width="stretch"
try:
    _ST_VER = tuple(int(x) for x in str(getattr(st, "__version__", "1.40")).split(".")[:2])
except ValueError:
    _ST_VER = (1, 40)
WIDE = {"width": "stretch"} if _ST_VER >= (1, 46) else {"use_container_width": True}

st.set_page_config(page_title="SkillGap · Employability Intelligence", page_icon="🎯", layout="wide")

# Status colours follow a fixed status palette and ALWAYS ship with an icon + label (never colour alone).
STATUS_COLOR = {"Strong": "#0aac23", "Weak": "#fbb315", "Unverified": "#6a4ce2", "Missing": "#dc3c3d"}
STATUS_ICON = {"Strong": "✅", "Weak": "🟡", "Unverified": "🔍", "Missing": "❌"}
STATUS_HELP = {"Strong": "Demonstrated at the required level",
               "Weak": "Demonstrated, but below the required level → strengthen",
               "Unverified": "Claimed in your skills list but no evidence → demonstrate",
               "Missing": "No sign of this skill → learn"}
SEQ_BLUE = ["#cce3fd", "#9dc8f7", "#6aabf1", "#338ced", "#2370cd", "#1757ac", "#0e3d7e"]
CHART_LAYOUT = dict(font=dict(family="Inter, Segoe UI, sans-serif", size=13, color="#191919"),
                    plot_bgcolor="#ffffff", paper_bgcolor="rgba(0,0,0,0)", margin=dict(l=10, r=10, t=40, b=10),
                    hoverlabel=dict(bgcolor="#ffffff", font_size=13))


def style(fig, height=360):
    fig.update_layout(height=height, **CHART_LAYOUT)
    fig.update_xaxes(gridcolor="#e7e7e7", linecolor="#c2c2c2", zeroline=False)
    fig.update_yaxes(gridcolor="#e7e7e7", linecolor="#c2c2c2", zeroline=False)
    return fig


def status_label(s):
    return f"{STATUS_ICON[s]} {s}"


@st.cache_resource(show_spinner="Loading ontology, role profiles and synthetic cohort…")
def world():
    return load_world()


@st.cache_resource
def bank():
    return QuestionBank()


W = world()
BANK = bank()
ONTO = W.onto
TITLES = {rid: r.title for rid, r in W.roles.items()}

# ============================================================================ sidebar
st.sidebar.title("🎯 SkillGap")
st.sidebar.caption("Explainable engineering employability & skill-gap intelligence")
MODE = st.sidebar.radio("View", ["🎓 Student", "🏭 Industry roles & ontology", "🏫 Department analytics",
                                 "📊 Evaluation (measurable evidence)", "📘 Method, assumptions & limits"])
st.sidebar.divider()
st.sidebar.markdown(
    f"**Data in this prototype**  \n{len(W.jds)} synthetic JDs · {len(W.roles)} roles  \n"
    f"{len(ONTO.skills)} ontology skills · {len(W.students)} synthetic students  \n"
    f"{len(W.curriculum)} curriculum courses · {len(W.projects)} project templates  \n"
    f"{sum(len(BANK.items[s]) for s in BANK.skills())} skill-check questions ({len(BANK.skills())} skills)")
st.sidebar.caption("All people and companies are synthetic. No real personal data is used.")


# ============================================================================ helpers
def profile_table(profile):
    rows = []
    for sid, s in sorted(profile.skills.items(), key=lambda kv: (-kv[1].level, -kv[1].confidence)):
        if sid not in ONTO.skills:
            continue
        rows.append({"Skill": ONTO.name(sid), "Area": ONTO.area(sid), "Level (0-4)": s.level,
                     "Confidence": s.confidence,
                     "Basis": "Verified by evidence" if s.demonstrated else "Self-claim only",
                     "Evidence types": ", ".join(evidence_label(k) for k in s.kinds),
                     "Strongest evidence": s.evidence[0].snippet if s.evidence else ""})
    return pd.DataFrame(rows)


def markdown_report(profile, rep, steps, recs):
    lines = [f"# Skill-gap report — {profile.student_id}", "",
             f"**Target role:** {rep.role_title}  ", f"**Readiness:** {rep.readiness:.0f}/100  ",
             "**Status counts:** " + ", ".join(f"{k}: {v}" for k, v in rep.counts().items()), "",
             "## Prioritised gaps"]
    for g in rep.gaps():
        lines.append(f"- **{g.name}** — {g.status} → {g.action} (priority {g.priority:.0f}). {g.explanation}")
    lines += ["", "## Roadmap"]
    for s in steps:
        lines.append(f"{s.order}. **{s.action} {s.name}** (weeks {s.start_week:g}–{s.end_week:g}): {s.task}")
    lines += ["", "## Recommended projects"]
    for r in recs:
        lines.append(f"- **{r.project['title']}** ({r.project['weeks']} wk) — readiness {r.readiness_before:.0f} → "
                     f"{r.readiness_after:.0f}. Evidence to publish: {r.project['evidence']}")
    lines += ["", "_Generated by the SkillGap prototype. Levels: 0 none · 1 basic · 2 working · 3 independent · 4 expert._"]
    return "\n".join(lines)


# ============================================================================ STUDENT
def student_view():
    st.title("🎓 My employability & skill-gap profile")
    st.caption("Step 1 — evidence  ·  Step 2 — target role  ·  Step 3 — gaps  ·  Step 4 — roadmap & projects")

    src = st.radio("Evidence source", ["Demo student (synthetic persona)", "Upload my own documents"], horizontal=True)
    target_default = None
    if src.startswith("Demo"):
        opts = {f"{s['student_id']} · {s['branch']} · aiming for {TITLES[s['target_role']]}": s for s in W.students}
        label = st.selectbox("Choose a synthetic student", list(opts), index=3)
        rec = opts[label]
        profile = profile_from_record(W, rec)
        target_default = rec["target_role"]
        with st.expander("📄 View this student's input documents (resume · transcript · GitHub)"):
            c1, c2 = st.columns(2)
            c1.text(rec["resume_text"])
            c2.dataframe(pd.read_csv(io.StringIO(rec["transcript_csv"])), hide_index=True, height=300)
            if rec.get("github"):
                c2.json(rec["github"], expanded=False)
    else:
        c1, c2 = st.columns(2)
        up = c1.file_uploader("Resume (PDF, DOCX or TXT)", type=["pdf", "docx", "txt"])
        tr = c2.file_uploader("Transcript CSV (code,name,grade[,semester,year])", type=["csv"])
        c3, c4 = st.columns(2)
        gh_user = c3.text_input("GitHub username (optional, public repos)")
        gh_file = c4.file_uploader("…or a GitHub summary JSON", type=["json"])
        branch = st.selectbox("Branch", ["auto-detect", "CSE", "ECE", "MECH", "CIVIL"])
        st.caption("Sample files to try: `data/samples/` in the repo.")
        resume_text = extract_text(up.name, up.getvalue()) if up else ""
        transcript = tr.getvalue().decode("utf-8", errors="ignore") if tr else ""
        github = json.loads(gh_file.getvalue()) if gh_file else None
        if gh_user and not github:
            if st.button("Fetch GitHub repos"):
                try:
                    st.session_state["gh"] = fetch_github_summary(gh_user.strip())
                    st.success(f"Fetched {len(st.session_state['gh']['repos'])} public repositories.")
                except RuntimeError as e:
                    st.error(str(e))
            github = st.session_state.get("gh")
        if not (resume_text or transcript or github):
            st.info("Upload at least one document to build your evidence profile.")
            return
        profile = profile_from_inputs(W, "You", resume_text, transcript, github,
                                      None if branch == "auto-detect" else branch)

    # ---------------------------------------------------------------- skill-check evidence ("Prove it")
    base_profile = profile                       # documents only
    log = load_log(profile.student_id)
    if log:
        profile = add_evidence(base_profile, evidence_from_log(log, ONTO))

    # ---------------------------------------------------------------- 1. evidence profile
    st.header("1 · Evidence-based skill profile")
    ptab = profile_table(profile)
    verified = (ptab["Basis"] == "Verified by evidence").sum() if len(ptab) else 0
    c1, c2, c3 = st.columns(3)
    c1.metric("Skills detected", len(ptab))
    c2.metric("Verified by evidence", int(verified))
    c3.metric("Self-claim only", int(len(ptab) - verified))
    st.dataframe(ptab, hide_index=True, **WIDE, height=300,
                 column_config={"Level (0-4)": st.column_config.ProgressColumn(min_value=0, max_value=4, format="%.1f"),
                                "Confidence": st.column_config.ProgressColumn(min_value=0, max_value=1, format="%.2f")})
    st.caption("Level = what the evidence demonstrates (a skills-list entry alone never raises it). "
               "Confidence = how much independent, recent evidence backs the skill.")

    # ---------------------------------------------------------------- 2. target role
    st.header("2 · Target role")
    fits = role_fit(profile, W.roles, ONTO)
    cols = st.columns(3)
    for c, (rid, title, ready) in zip(cols, fits[:3]):
        c.metric(f"Best fit: {title}", f"{ready:.0f}/100")
    target_mode = st.radio("Compare me against…", ["A typical role (learned from all job descriptions)",
                                                   "A specific job posting I paste"], horizontal=True)
    if target_mode.startswith("A typical"):
        role_ids = list(W.roles)
        default = role_ids.index(target_default) if target_default in role_ids else role_ids.index(fits[0][0])
        role_id = st.selectbox("Analyse my readiness for…", role_ids, index=default, format_func=lambda r: TITLES[r])
        role = W.roles[role_id]
    else:
        sample = next(j for j in W.jds if j["role_id"] == (target_default or fits[0][0]))["text"]
        c1, c2 = st.columns([1, 2])
        jd_title = c1.text_input("Job title", "Graduate role at a company I'm applying to")
        c1.caption("Paste the real posting you are applying for. Required skills weigh 1.0 and preferred ones 0.6; "
                   "the expected level comes from wording like 'strong' or 'familiarity with'.")
        jd_text = c2.text_area("Job posting", sample, height=220)
        role = role_from_jd(jd_text, ONTO, jd_title)
        if not role.skills:
            st.info("No ontology skills found in that posting. Paste the requirements section.")
            return
        st.caption(f"Found {len(role.skills)} skills in the posting: "
                   + ", ".join(f"{ONTO.name(k)} ({'req' if v.req_share else 'pref'})" for k, v in role.skills.items()))
    rep = analyze(profile, role, ONTO)

    # ---------------------------------------------------------------- 3. gaps
    st.header(f"3 · Skill-gap analysis — {role.title}")
    counts = rep.counts()
    c0, *cs = st.columns(5)
    c0.metric("Readiness", f"{rep.readiness:.0f}/100", help="Importance-weighted share of the role's skills you "
              "have demonstrated at the expected level (self-claims earn only 20% credit).")
    for c, s in zip(cs, STATUSES):
        c.metric(status_label(s), counts[s], help=STATUS_HELP[s])

    left, right = st.columns([1, 1])
    with left:
        cov = pd.DataFrame({"Area": list(rep.area_coverage), "Coverage": list(rep.area_coverage.values())}) \
            .sort_values("Coverage")
        fig = px.bar(cov, x="Coverage", y="Area", orientation="h", text="Coverage",
                     title="Coverage by skill area (% of importance met)")
        fig.update_traces(marker_color="#257de0", texttemplate="%{text:.0f}%", textposition="outside",
                          hovertemplate="%{y}: %{x:.0f}% covered<extra></extra>")
        fig.update_xaxes(range=[0, 110], title=None)
        fig.update_yaxes(title=None)
        st.plotly_chart(style(fig, 60 + 34 * len(cov)), **WIDE)
    with right:
        rows = sorted(rep.rows, key=lambda r: -r.importance)[:15][::-1]
        fig = go.Figure()
        for s in STATUSES:
            sub = [r for r in rows if r.status == s]
            if not sub:
                continue
            fig.add_bar(y=[r.name for r in sub], x=[r.importance for r in sub], orientation="h",
                        name=status_label(s), marker_color=STATUS_COLOR[s],
                        customdata=[[r.level, r.required_level] for r in sub],
                        hovertemplate="%{y}<br>importance %{x:.2f}<br>your level %{customdata[0]:.1f} / "
                                      "required %{customdata[1]:.1f}<extra>" + s + "</extra>")
        fig.update_layout(title="Top role skills by industry importance", barmode="stack",
                          yaxis=dict(categoryorder="array", categoryarray=[r.name for r in rows]),
                          legend=dict(orientation="h", y=-0.12))
        st.plotly_chart(style(fig, 470), **WIDE)

    gaps = rep.gaps()
    st.subheader("Prioritised gaps — what to learn vs. what to demonstrate")
    gdf = pd.DataFrame([{"Priority": g.priority, "Status": status_label(g.status), "Action": g.action, "Skill": g.name,
                         "Area": g.area, "Industry importance": g.importance, "Your level": g.level,
                         "Required": g.required_level, "Est. weeks": g.est_weeks,
                         "Unlocks": ", ".join(ONTO.name(u) for u in g.unlocks)} for g in gaps])
    if len(gdf):
        st.dataframe(gdf, hide_index=True, **WIDE,
                     column_config={"Priority": st.column_config.ProgressColumn(min_value=0, max_value=100, format="%.0f")})
    st.caption("Priority = importance × gap size × (1 + 0.25 × skills it unlocks) ÷ √(weeks of effort), scaled to 100. "
               "Unverified skills rank high because proving them is cheap.")
    st.markdown("**Why? — explanation and evidence trail for each gap**")
    for g in gaps[:10]:
        with st.expander(f"{status_label(g.status)} · {g.name} — priority {g.priority:.0f}"):
            st.write(g.explanation)
            if g.evidence:
                st.dataframe(pd.DataFrame([{"Type": evidence_label(e["kind"]), "Source": e["source"],
                                            "Level shown": e["level"], "Trust": e["weight"], "Year": e["year"],
                                            "Snippet": e["snippet"]} for e in g.evidence]),
                             hide_index=True, **WIDE)
            rs = role.skills.get(g.skill_id)
            if rs and rs.examples:
                st.caption("How job descriptions phrase it: " + " · ".join(f"“{x}”" for x in rs.examples[:2]))

    prove_it_section(profile, base_profile, rep, role, log)

    # ---------------------------------------------------------------- 4. roadmap & projects
    st.header("4 · Personalised roadmap & practical experience")
    hpw = st.slider("Hours per week you can invest", 4, 20, 8, step=2)
    steps = build_roadmap(rep, profile, ONTO, hours_per_week=hpw)
    if steps:
        fig = go.Figure()
        for s in steps[::-1]:
            fig.add_bar(y=[f"{s.order}. {s.action}: {s.name}"], x=[s.weeks], base=[s.start_week], orientation="h",
                        marker_color={"Demonstrate": "#6a4ce2", "Learn": "#257de0", "Strengthen": "#f2a600",
                                      "Prerequisite": "#9dc8f7"}[s.action], showlegend=False,
                        hovertemplate=f"{s.name}<br>weeks {s.start_week:g}–{s.end_week:g}<br>{s.why}<extra></extra>")
        fig.update_layout(title=f"Roadmap timeline (~{steps[-1].end_week:g} weeks at {hpw} h/week)",
                          xaxis_title="Week")
        st.plotly_chart(style(fig, 80 + 36 * len(steps)), **WIDE)
        st.dataframe(pd.DataFrame([{"#": s.order, "Action": s.action, "Skill": s.name, "Target level": s.target_level,
                                    "Weeks": f"{s.start_week:g}–{s.end_week:g}", "Why": s.why, "Do this": s.task,
                                    "Where to learn": " · ".join(s.resources[:2])} for s in steps]),
                     hide_index=True, **WIDE)

    recs = recommend_projects(rep, profile, role, ONTO, W.projects)
    st.subheader("Recommended projects (chosen to close the most gaps per week of effort)")
    cols = st.columns(max(1, len(recs)))
    for c, r in zip(cols, recs):
        with c.container(border=True):
            st.markdown(f"**{r.project['title']}**")
            st.caption(f"{r.project['kind']} · ~{r.project['weeks']} weeks")
            st.metric("Readiness after", f"{r.readiness_after:.0f}", f"+{r.readiness_after - r.readiness_before:.0f}")
            st.markdown("Closes: " + ", ".join(f"{ONTO.name(s)} ({a:g}→{b:g})" for s, a, b in r.covers))
            st.caption(f"Evidence to publish: {r.project['evidence']}")

    st.subheader("🔮 What-if simulator")
    titles = {p["title"]: p for p in W.projects}
    picked = st.multiselect("If I complete these projects…", list(titles),
                            default=[r.project["title"] for r in recs[:1]])
    if picked:
        new = what_if(profile, role, ONTO, [titles[t] for t in picked])
        c1, c2 = st.columns([1, 2])
        c1.metric("Readiness", f"{new.readiness:.0f}/100", f"{new.readiness - rep.readiness:+.0f}")
        before = {r.skill_id: r.status for r in rep.rows}
        changed = [{"Skill": r.name, "Before": status_label(before[r.skill_id]), "After": status_label(r.status)}
                   for r in new.rows if before.get(r.skill_id) != r.status]
        if changed:
            c2.dataframe(pd.DataFrame(changed), hide_index=True, **WIDE)
        else:
            c2.info("No status changes for this role.")

    st.subheader("📄 Take it with you")
    c1, c2 = st.columns(2)
    c1.download_button("⬇️ Skill passport (one page, printable)", build_passport_html(profile, ONTO, rep, log),
                       file_name=f"skill_passport_{profile.student_id}.html", mime="text/html")
    c1.caption("Verified skills with the evidence behind each. Open it and use Print → Save as PDF.")
    c2.download_button("⬇️ Full gap report (Markdown)", markdown_report(profile, rep, steps, recs),
                       file_name=f"skillgap_report_{profile.student_id}.md")
    c2.caption("Every gap with its explanation, the roadmap and the recommended projects.")


# ============================================================================ PROVE IT
def check_candidates(rep):
    """Skills a check can actually move, highest priority first. Weak skills qualify only below level 2.5, the most a
    check can demonstrate."""
    from skillgap.assess import MAX_LEVEL
    rows = [g for g in rep.gaps() if BANK.has(g.skill_id) and
            (g.status in ("Unverified", "Missing") or (g.status == "Weak" and g.level < MAX_LEVEL - 0.25))]
    return sorted(rows, key=lambda g: -g.priority)


def prove_it_section(profile, base_profile, rep, role, log):
    st.header("✅ Prove it — 10-minute skill checks")
    st.markdown("Know a skill but have nothing on paper to show it? Pass a short check and it counts as **evidence**. "
                "A pass proves *working* knowledge (level 1.5–2.5); reaching *independent* (3+) still needs a project "
                "or internship. A failed check cancels the 20% credit a bare self-claim gets, so guessing does not pay.")
    cands = check_candidates(rep)
    sid_key = profile.student_id
    quiz = st.session_state.get("quiz")
    if quiz and (quiz["student"] != sid_key):
        quiz = None
    left, right = st.columns([3, 2])
    with left:
        if not cands:
            st.success("Nothing left to prove for this role with the available checks.")
        elif not quiz:
            labels = {f"{status_label(g.status)} · {g.name} (priority {g.priority:.0f})": g.skill_id for g in cands}
            pick = st.selectbox("Choose a skill to prove", list(labels))
            sid = labels[pick]
            n_prev = attempts_for(log, sid)
            st.caption(f"5 questions · difficulty 1–3 · pass mark 60% (difficulty-weighted)"
                       + (f" · this would be attempt {n_prev + 1}: each retake lowers the evidence's trust weight"
                          if n_prev else ""))
            if st.button(f"Start the {ONTO.name(sid)} check", type="primary"):
                st.session_state["quiz"] = {"student": sid_key, "skill": sid,
                                            "seed": abs(hash((sid_key, sid, len(log)))) % (1 << 30)}
                st.session_state.pop("last_check", None)
                st.rerun()
        if quiz:
            sid = quiz["skill"]
            qs = BANK.draw(sid, quiz["seed"])
            with st.form("skill_check"):
                st.markdown(f"**{ONTO.name(sid)} skill check**")
                answers = []
                for i, q in enumerate(qs, 1):
                    st.markdown(f"**{i}. {q.question}**  \n<span style='color:#6b6b6b;font-size:0.85em'>"
                                f"difficulty {'●' * q.difficulty}{'○' * (3 - q.difficulty)}</span>",
                                unsafe_allow_html=True)
                    if q.code:
                        st.code(q.code, language="python" if sid == "python" else None)
                    a = st.radio(f"q{i}", q.options, index=None, key=f"ans_{quiz['seed']}_{i}",
                                 label_visibility="collapsed")
                    answers.append(q.options.index(a) if a is not None else None)
                c1, c2 = st.columns(2)
                submitted = c1.form_submit_button("Submit answers", type="primary")
                cancelled = c2.form_submit_button("Cancel")
            if cancelled:
                st.session_state.pop("quiz", None)
                st.rerun()
            if submitted:
                res = grade(sid, qs, answers, attempt=attempts_for(log, sid) + 1, pass_score=BANK.pass_score)
                log.append(res.to_dict())
                save_log(sid_key, log)
                st.session_state["last_check"] = {"result": res.to_dict(), "seed": quiz["seed"], "answers": answers}
                st.session_state.pop("quiz", None)
                st.rerun()
        last = st.session_state.get("last_check")
        if last and not quiz and last["result"]["skill_id"] in BANK.items:
            r = last["result"]
            name = ONTO.name(r["skill_id"])
            if r["passed"]:
                st.success(f"Passed the {name} check: {r['n_correct']}/{r['n_items']} correct, weighted score "
                           f"{r['score']:.0%} → evidence at level {r['level']:.1f}. Your readiness has been updated.")
            else:
                st.error(f"Did not pass the {name} check ({r['n_correct']}/{r['n_items']}, weighted {r['score']:.0%}). "
                         "Review the explanations below, practise, and retake when ready.")
            with st.expander("Review answers"):
                for i, (q, a) in enumerate(zip(BANK.draw(r["skill_id"], last["seed"]), last["answers"]), 1):
                    ok = a == q.answer
                    st.markdown(f"{'✅' if ok else '❌'} **{i}. {q.question}** — correct: *{q.options[q.answer]}*  \n"
                                f"<span style='color:#6b6b6b'>{q.why}</span>", unsafe_allow_html=True)
    with right:
        pts = journey(base_profile, log, role, ONTO)
        if len(pts) > 1:
            jdf = pd.DataFrame(pts)
            fig = go.Figure()
            fig.add_scatter(x=jdf.step, y=jdf.readiness, mode="lines+markers", line=dict(color="#257de0", width=2),
                            marker=dict(size=9, color=["#6b6b6b"] + ["#0aac23" if e == "pass" else "#dc3c3d"
                                                                      for e in jdf.event[1:]]),
                            customdata=jdf.label, hovertemplate="%{customdata}<br>readiness %{y:.0f}<extra></extra>")
            fig.update_layout(title=f"My readiness journey — {role.title}", xaxis_title="Step",
                              yaxis_title="Readiness", showlegend=False)
            fig.update_xaxes(tickmode="array", tickvals=list(jdf.step), ticktext=["Start"] + [str(i) for i in jdf.step[1:]])
            st.plotly_chart(style(fig, 300), **WIDE)
            st.dataframe(pd.DataFrame([{"Step": p["step"], "Event": p["label"], "Readiness": p["readiness"]}
                                       for p in pts]), hide_index=True, **WIDE)
            if st.button("Reset my check history"):
                clear_log(sid_key)
                st.session_state.pop("last_check", None)
                st.rerun()
        else:
            st.info("Your readiness journey appears here after your first check. Each passed check adds evidence; "
                    "the chart shows how readiness moves from the documents-only starting point.")
        not_checkable = [g.name for g in rep.gaps() if g.skill_id in NOT_CHECKABLE]
        if not_checkable:
            st.caption(f"{', '.join(not_checkable)}: not suited to a quiz. Ask a faculty mentor to verify it through a "
                       "mock interview or presentation (recorded as faculty-verified evidence).")


# ============================================================================ ROLES
def roles_view():
    st.title("🏭 Industry skill demand & engineering ontology")
    t1, t2, t3 = st.tabs(["Role profiles (learned from JDs)", "Analyse a job description", "Skill ontology"])
    with t1:
        rid = st.selectbox("Role", list(W.roles), format_func=lambda r: TITLES[r])
        rp = W.roles[rid]
        st.caption(f"Learned from {rp.n_jds} job descriptions. Importance = how often the skill appears × how often it is "
                   "listed as required, scaled so the top skill = 1.")
        top = rp.top(20)
        df = pd.DataFrame([{"Skill": ONTO.name(r.skill_id), "Area": ONTO.area(r.skill_id), "Importance": r.importance,
                            "Mentioned in": r.freq, "Required share": r.req_share, "Expected level": r.level,
                            "Example phrasing": r.examples[0] if r.examples else ""} for r in top])
        fig = px.bar(df[::-1], x="Importance", y="Skill", orientation="h", title=f"{rp.title}: skill importance",
                     hover_data={"Mentioned in": ":.0%", "Required share": ":.0%", "Expected level": True})
        fig.update_traces(marker_color="#257de0")
        fig.update_yaxes(title=None)
        st.plotly_chart(style(fig, 80 + 26 * len(df)), **WIDE)
        st.dataframe(df, hide_index=True, **WIDE,
                     column_config={"Mentioned in": st.column_config.NumberColumn(format="%.2f"),
                                    "Importance": st.column_config.ProgressColumn(min_value=0, max_value=1, format="%.2f")})
    with t2:
        sample = next(j for j in W.jds if j["role_id"] == "embedded")["text"]
        txt = st.text_area("Paste any job description", sample, height=260)
        reqs = extract_jd(txt, ONTO)
        if reqs:
            st.dataframe(pd.DataFrame([{"Skill": ONTO.name(r.skill_id), "Area": ONTO.area(r.skill_id),
                                        "Type": "Required" if r.required else "Preferred", "Expected level": r.level,
                                        "Matched by": r.method, "Source sentence": r.snippet} for r in reqs]),
                         hide_index=True, **WIDE)
            st.caption("Matched by: alias = ontology alias · list-context = short/ambiguous name accepted only inside a "
                       "list (e.g. 'C', 'React') · fuzzy = variant spelling normalised by character n-gram similarity.")
        else:
            st.info("No ontology skills found.")
        llm_panel(txt, reqs)
    with t3:
        areas = sorted({s.area for s in ONTO.skills.values()})
        area = st.selectbox("Area", areas)
        st.dataframe(pd.DataFrame([{"Skill": s.name, "Domain": s.domain, "Aliases": ", ".join(s.aliases[:6]),
                                    "Prerequisites": ", ".join(ONTO.name(p) for p in s.prereqs) or "—",
                                    "Unlocks": ", ".join(ONTO.name(d) for d in sorted(ONTO.graph.successors(s.id))) or "—",
                                    "Effort (weeks)": s.effort, "Practice task": s.practice}
                                   for s in ONTO.skills.values() if s.area == area]),
                     hide_index=True, **WIDE)
        st.caption(f"{len(ONTO.skills)} skills · {ONTO.graph.number_of_edges()} prerequisite links · "
                   f"{len(set(ONTO.areas.values()))} domains. Edit `data/ontology.json` to extend.")


@st.cache_data(ttl=30, show_spinner=False)
def ollama_models():
    return LLM.list_models()


def llm_panel(txt, rule_reqs):
    st.markdown("**🤖 Compare with a local LLM (optional)**")
    models = ollama_models()
    if not models:
        st.caption("Ollama is not running on this machine. To compare, install Ollama, run `ollama pull llama3.2`, "
                   "then reload. The LLM may only answer with ontology ids and must quote the JD for every skill; "
                   "anything it cannot ground in the text is dropped and counted.")
        return
    c1, c2 = st.columns([2, 1])
    model = c1.selectbox("Local model", models)
    if c2.button("Run the LLM extractor"):
        with st.spinner(f"Asking {model}… (runs locally; nothing leaves this machine)"):
            res = LLM.llm_extract_jd(txt, ONTO, model)
        if res.error:
            st.error(res.error)
            return
        rule_ids = {r.skill_id for r in rule_reqs}
        llm_ids = {r.skill_id: r for r in res.requirements}
        rows = [{"Skill": ONTO.name(k), "Rules": "✓" if k in rule_ids else "", "LLM": "✓" if k in llm_ids else "",
                 "Hybrid keeps": "✓", "LLM quote": llm_ids[k].snippet if k in llm_ids else ""}
                for k in sorted(rule_ids | set(llm_ids), key=ONTO.name)]
        st.dataframe(pd.DataFrame(rows), hide_index=True, **WIDE)
        k1, k2, k3, k4 = st.columns(4)
        k1.metric("Agreed", len(rule_ids & set(llm_ids)))
        k2.metric("Only rules", len(rule_ids - set(llm_ids)))
        k3.metric("Only LLM (grounded)", len(set(llm_ids) - rule_ids))
        k4.metric("Dropped (bad id / no quote)", len(res.dropped_unknown_ids) + len(res.dropped_ungrounded))
        st.caption(f"{res.seconds:.1f} s. Hybrid = every rule match + grounded LLM extras. Score both on your "
                   "hand-labelled real JDs in the Evaluation view before trusting either.")


# ============================================================================ DEPARTMENT
@st.cache_resource(show_spinner="Building cohort profiles…")
def cohort_profiles():
    return {s["student_id"]: profile_from_record(W, s) for s in W.students}


@st.cache_data(show_spinner="Simulating each untaught skill as a new course…")
def best_course_skills(branch, candidate_ids):
    profs = cohort_profiles()
    ids = [x["student_id"] for x in W.students if x["branch"] == branch]
    if len(ids) < K_ANON:
        return pd.DataFrame()
    return rank_course_skills({i: profs[i] for i in ids}, {x["student_id"]: x["target_role"] for x in W.students},
                              W.roles, ONTO, list(candidate_ids))


@st.cache_data(show_spinner="Analysing the whole cohort…")
def cohort():
    reports = [analyze(profile_from_record(W, s), W.roles[s["target_role"]], ONTO) for s in W.students]
    return cohort_frame(reports, {s["student_id"]: s["branch"] for s in W.students})


def department_view():
    st.title("🏫 Department-level skill-gap analytics")
    st.caption(f"Aggregated over students' chosen target roles. Groups with fewer than {K_ANON} students are suppressed.")
    df = cohort()
    c1, c2 = st.columns(2)
    br = c1.multiselect("Branch", sorted(df.branch.unique()), default=sorted(df.branch.unique()))
    rl = c2.multiselect("Target role", sorted(df.role.unique()), default=sorted(df.role.unique()))
    d = df[df.branch.isin(br) & df.role.isin(rl)]
    if d.student.nunique() < K_ANON:
        st.warning(f"Fewer than {K_ANON} students match — results suppressed for privacy.")
        return
    stu = d.drop_duplicates("student")
    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Students", stu.student.nunique())
    k2.metric("Mean readiness", f"{stu.readiness.mean():.0f}/100")
    k3.metric("Have ≥1 unverified skill", f"{100 * d[d.status == 'Unverified'].student.nunique() / stu.student.nunique():.0f}%")
    tg = top_gaps(d, 1)
    k4.metric("Biggest gap", tg.iloc[0]["skill"] if len(tg) else "—")

    left, right = st.columns(2)
    with left:
        rt = readiness_table(d, ["branch", "role"])
        fig = px.bar(rt, x="mean_readiness", y="role", color="branch", orientation="h", barmode="group",
                     title="Mean readiness by target role and branch",
                     color_discrete_sequence=["#257de0", "#f47230", "#00b894", "#f2a600"],
                     labels={"mean_readiness": "Mean readiness", "role": "", "branch": "Branch"},
                     hover_data={"students": True})
        st.plotly_chart(style(fig, 420), **WIDE)
    with right:
        mix = status_mix(d, "role").reindex(columns=STATUSES, fill_value=0).reset_index()
        fig = go.Figure()
        for s in STATUSES:
            fig.add_bar(y=mix["role"], x=mix[s], name=status_label(s), orientation="h", marker_color=STATUS_COLOR[s],
                        marker_line=dict(color="#ffffff", width=2),
                        hovertemplate="%{y}<br>" + s + ": %{x:.0f}% of required skills<extra></extra>")
        fig.update_layout(barmode="stack", title="Status mix of required skills (%)", legend=dict(orientation="h", y=-0.15))
        st.plotly_chart(style(fig, 420), **WIDE)

    hm = area_heatmap(d)
    if not hm.empty:
        fig = px.imshow(hm, color_continuous_scale=SEQ_BLUE, aspect="auto", text_auto=".0f", zmin=0, zmax=100,
                        title="Importance-weighted % of required skills students have demonstrated (role × area)",
                        labels=dict(color="% met"))
        fig.update_traces(hovertemplate="%{y} · %{x}: %{z:.0f}% met<extra></extra>")
        st.plotly_chart(style(fig, 120 + 45 * len(hm)), **WIDE)

    st.subheader("Top cohort gaps (gap rate × industry importance)")
    tg = top_gaps(d, 15)
    st.dataframe(tg.rename(columns={"students_with_gap": "students with gap", "targeting": "students targeting role"}),
                 hide_index=True, **WIDE)

    st.subheader("Curriculum gap — what industry asks for that the syllabus does not teach")
    b = st.selectbox("Branch syllabus", ["CSE", "ECE", "MECH", "CIVIL"])
    roles_for_b = sorted(df[df.branch == b].role_id.unique())
    cg = curriculum_gaps(W.roles, W.curriculum, ONTO, b, roles_for_b)
    c1, c2, c3 = st.columns(3)
    for c, k in zip((c1, c2, c3), ["Not taught", "Taught below expected level", "Covered"]):
        c.metric(k, int((cg.coverage == k).sum()))
    st.dataframe(cg, hide_index=True, **WIDE)

    st.subheader(f"🔮 What if we add a course or workshop? ({b})")
    st.caption("Pick the skills a new elective, value-added course or workshop would teach. Every student in the branch is "
               "assumed to take it and earn the chosen average grade; readiness is re-scored for their own target role.")
    name_to_id = {ONTO.name(k): k for k in ONTO.skills}
    gap_ids = [name_to_id[n] for n in dict.fromkeys(cg[cg.coverage != "Covered"].skill)]
    ranking = best_course_skills(b, tuple(gap_ids))
    if len(ranking):
        with st.expander(f"📈 Which untaught skills would help {b} students most? (each simulated on its own)", expanded=True):
            st.dataframe(ranking.drop(columns="skill_id").head(8).rename(columns={
                "mean_gain": "mean readiness gain", "students_helped_%": "% students helped",
                "newly_ready": f"newly ≥{READY_THRESHOLD}"}), hide_index=True, **WIDE)
    default = list(ranking.skill.head(3)) if len(ranking) else []
    c1, c2, c3 = st.columns([3, 1, 1])
    chosen = c1.multiselect("Skills the course teaches", sorted(name_to_id), default=default, key=f"course_{b}")
    cap = c2.select_slider("Level it teaches up to", [1.0, 1.5, 2.0, 2.5, 3.0], value=2.0)
    grade_label = c3.selectbox("Average grade", ["O (1.0)", "A (0.9)", "B+ (0.8)", "B (0.7)", "C (0.55)"], index=2)
    gf = float(grade_label.split("(")[1].rstrip(")"))
    branch_ids = [x["student_id"] for x in W.students if x["branch"] == b]
    if chosen and len(branch_ids) >= K_ANON:
        profs = cohort_profiles()
        sim = simulate_course({i: profs[i] for i in branch_ids}, {x["student_id"]: x["target_role"] for x in W.students},
                              W.roles, ONTO, {name_to_id[n]: cap for n in chosen}, gf)
        k1, k2, k3 = st.columns(3)
        k1.metric("Mean readiness", f"{sim.after.mean():.1f}", f"{sim.after.mean() - sim.before.mean():+.1f}")
        k2.metric(f"Students at ≥ {READY_THRESHOLD} readiness", int((sim.after >= READY_THRESHOLD).sum()),
                  f"{int((sim.after >= READY_THRESHOLD).sum() - (sim.before >= READY_THRESHOLD).sum()):+d}")
        k3.metric("Students who gain anything", f"{100 * (sim.gain > 0.05).mean():.0f}%")
        summ = course_impact_summary(sim)
        if len(summ):
            fig = go.Figure()
            fig.add_bar(y=summ.role, x=summ.before, name="Before", orientation="h", marker_color="#9dc8f7")
            fig.add_bar(y=summ.role, x=summ.after, name="With the course", orientation="h", marker_color="#257de0")
            fig.update_layout(barmode="group", title="Mean readiness by target role", legend=dict(orientation="h", y=-0.2))
            st.plotly_chart(style(fig, 120 + 60 * len(summ)), **WIDE)
            st.dataframe(summ.rename(columns={"ready_before": f"≥{READY_THRESHOLD} before",
                                              "ready_after": f"≥{READY_THRESHOLD} after"}), hide_index=True, **WIDE)
        st.caption("Assumes every student takes the course and the course can lift a skill only up to its cap. Treat it "
                   "as a ranking of options for the Board of Studies, not a forecast.")
    elif not chosen:
        st.info("Choose at least one skill.")
    st.download_button("⬇️ Download cohort gap table (CSV)", top_gaps(d, 200).to_csv(index=False), "cohort_gaps.csv")


# ============================================================================ EVALUATION
@st.cache_data(show_spinner="Scoring the platform against ground truth…")
def evaluation():
    from skillgap.evaluate import run_all
    return run_all(save=False)


def evaluation_view():
    st.title("📊 Measurable evidence")
    st.markdown("Every synthetic JD and student was generated from a **hidden ground truth**, so each output can be "
                "scored. **Baseline** = the approach of our original AI-Resume-Ranker (plain keyword matching; any "
                "mention counts; every JD mention is 'required').")
    ev = evaluation()
    s = ev["students"]
    k = st.columns(4)
    k[0].metric("Readiness ↔ true readiness (Spearman)", s["readiness_validity"]["spearman_ours_vs_truth"],
                f"{s['readiness_validity']['spearman_ours_vs_truth'] - s['readiness_validity']['spearman_baseline_vs_truth']:+.2f} vs baseline")
    k[1].metric("Gap ranking NDCG@5", s["gap_ranking_ndcg@5"]["ours"],
                f"{s['gap_ranking_ndcg@5']['ours'] - s['gap_ranking_ndcg@5']['baseline']:+.2f} vs baseline")
    k[2].metric("Padded skills caught", f"{100 * s['padded_claims']['catch_rate']:.0f}%", "baseline 0%")
    k[3].metric("True top-5 gaps covered by recommendations", f"{100 * s['recommendation_coverage_of_true_top5_gaps']:.0f}%")

    st.subheader("A · Industry skill extraction from JDs")
    st.dataframe(pd.DataFrame(ev["jd_extraction"]["systems"]).T, **WIDE)
    st.caption(f"{ev['jd_extraction']['n_jds']} JDs with injected distractors ('react quickly', 'C-level stakeholders') "
               "and variant spellings ('Power-BI', 'Free RTOS'). Synthetic text is easier than real postings — use the "
               "gold-set upload below to measure on real, hand-labelled JDs.")
    with st.expander("Error examples (ours)"):
        st.json(ev["jd_extraction"]["examples"])

    st.subheader("B · Role profiles learned from JD text vs hidden market truth")
    rp = pd.DataFrame(ev["role_profiles"]["per_role"]).T
    st.dataframe(rp, **WIDE)

    st.subheader("C · Student skill profile")
    st.dataframe(pd.DataFrame(s["skill_detection"]).T, **WIDE)
    c1, c2, c3 = st.columns(3)
    c1.metric("Level error on verified skills (MAE, levels 0-4)", s["level_mae_on_demonstrated"])
    c2.metric("Padded claims not credited", f"{s['padded_claims']['flagged_not_credited']}/{s['padded_claims']['total']}")
    c3.metric("Undocumented real skills credited (failure mode)",
              f"{s['hidden_skills']['credited']}/{s['hidden_skills']['total']}")
    st.markdown("**Status confusion** (rows = truth, columns = predicted). Truth has no 'Unverified' — that status means "
                "*the evidence is missing*, which is exactly what the student should fix.")
    st.dataframe(pd.DataFrame(s["status_confusion (rows=truth, cols=predicted)"]).T, **WIDE)
    with st.expander("Failure examples: credited but not truly known"):
        st.json(s["failure_examples"])

    st.subheader("D · ✅ Prove-it skill checks")
    sc = ev["skill_checks"]
    st.caption(f"{sc['bank_items']} questions over {sc['bank_skills']} skills. Simulation: every student takes a check "
               "for each Unverified role skill (padded claims included, as a student gaming the system would) and for "
               f"each Missing skill they truly know. {sc['checks_taken']} checks in total. Answers come from a response "
               "model driven by the student's TRUE level — an assumption to calibrate in a real pilot.")
    k = st.columns(4)
    hs, pc, rs = sc["hidden_skills_credited"], sc["padded_claims_earning_any_credit"], sc["readiness_spearman_vs_truth"]
    k[0].metric("Real-but-undocumented skills credited", f"{100 * hs['after']:.0f}%", f"{100 * (hs['after'] - hs['before']):+.0f} pts")
    k[1].metric("Padded claims still earning credit", f"{100 * pc['after']:.0f}%", f"{100 * (pc['after'] - pc['before']):+.0f} pts",
                delta_color="inverse")
    k[2].metric("Readiness ↔ truth (Spearman)", rs["after"], f"{rs['after'] - rs['before']:+.3f}")
    k[3].metric("Length-guessing passes", f"{sc['gaming_length_guess']['longest']['skills_passed']}/"
                f"{sc['gaming_length_guess']['longest']['of']} skills", help="Always picking the longest option")
    pbl = pd.DataFrame(sc["pass_rate_by_true_level"]).T.reset_index().rename(columns={"index": "True level"})
    c1, c2 = st.columns([1, 1])
    fig = px.bar(pbl, x="True level", y="pass_rate", text="pass_rate", title="Check pass rate by the student's TRUE level")
    fig.update_traces(marker_color="#257de0", texttemplate="%{text:.0%}", textposition="outside",
                      hovertemplate="%{x}: %{y:.0%} pass (n=%{customdata})<extra></extra>", customdata=pbl.taken)
    fig.update_yaxes(range=[0, 1.1], tickformat=".0%", title=None)
    fig.update_xaxes(title=None)
    c1.plotly_chart(style(fig, 320), **WIDE)
    c2.markdown(f"- Wrongly credited padded claims (Strong/Weak): {100 * sc['padded_claims_wrongly_credited']['before']:.0f}% → "
                f"**{100 * sc['padded_claims_wrongly_credited']['after']:.0f}%** — a blind guesser passes about 1 check in 10.\n"
                f"- Readiness mean absolute error: {sc['readiness_mae_vs_truth']['before']} → **{sc['readiness_mae_vs_truth']['after']}**\n"
                f"- Level error on passed checks (vs true level, capped at 2.5): **{sc['level_mae_passed_checks (vs true level capped at 2.5)']}**\n"
                f"- Response model: `{sc['response_model']}`")
    c2.caption("Why accept the guessing risk: the 60% pass mark lets ~half of genuinely 'working-level' students through. "
               "A stricter mark would cut guessing to ~4% but also fail most of them. Retakes lose trust weight, and a "
               "larger bank per skill (next step) makes retakes harder to memorise.")

    st.subheader("Evaluate on REAL job descriptions (hand-labelled gold set)")
    gold_path = DATA_DIR / "gold" / "real_jds.csv"
    n_gold = max(0, len(pd.read_csv(gold_path)) if gold_path.exists() else 0)
    st.markdown(f"**Step 1 — label real postings here** ({n_gold} labelled so far; aim for 30–50 across all 8 roles).")
    c1, c2 = st.columns([3, 2])
    jd_text = c1.text_area("Paste a real job description", "", height=200, key="gold_text")
    jd_id = c2.text_input("ID (e.g. naukri-backend-01)", key="gold_id")
    pre = [r.skill_id for r in extract_jd(jd_text, ONTO)] if jd_text.strip() else []
    labels = c2.multiselect("Skills the posting really asks for", sorted(ONTO.skills, key=ONTO.name), default=pre,
                            format_func=ONTO.name, key=f"gold_sk_{hash(jd_text) % 10**6}")
    c2.caption("Pre-filled by our extractor. **Remove wrong ones and add missed ones** — otherwise the gold set will "
               "flatter the extractor.")
    if c2.button("➕ Add to gold set", disabled=not (jd_text.strip() and jd_id.strip() and labels)):
        import csv as _csv
        new_file = not gold_path.exists()
        with open(gold_path, "a", newline="", encoding="utf-8") as f:
            w = _csv.writer(f)
            if new_file:
                w.writerow(["jd_id", "text", "skills"])
            w.writerow([jd_id.strip(), jd_text.strip(), ";".join(labels)])
        st.success(f"Saved to data/gold/real_jds.csv ({n_gold + 1} JDs).")
    st.markdown("**Step 2 — score every extractor on it.**")
    c1, c2 = st.columns([2, 1])
    g = c1.file_uploader("…or upload a gold CSV (jd_id,text,skills — skills as ';'-separated ontology ids)", type=["csv"])
    models = ollama_models()
    llm_model = c2.selectbox("Also score a local LLM", ["(none)"] + models) if models else None
    src = None
    if g:
        import tempfile
        with tempfile.NamedTemporaryFile("wb", suffix=".csv", delete=False) as f:
            f.write(g.getvalue())
        src = f.name
    elif n_gold and st.button(f"Score the {n_gold} labelled JDs"):
        src = str(gold_path)
    if src:
        from skillgap.evaluate import eval_gold_csv
        with st.spinner("Scoring…"):
            res = eval_gold_csv(W, src, None if llm_model in (None, "(none)") else llm_model)
        st.dataframe(pd.DataFrame(res["systems"]).T, **WIDE)
        st.caption(f"{res['n_jds']} real JDs. Report these numbers next to the synthetic ones — lower but honest beats "
                   "perfect but synthetic.")


# ============================================================================ METHOD
def method_view():
    st.markdown((ROOT / "docs" / "METHOD.md").read_text(encoding="utf-8"))


{"🎓 Student": student_view, "🏭 Industry roles & ontology": roles_view, "🏫 Department analytics": department_view,
 "📊 Evaluation (measurable evidence)": evaluation_view, "📘 Method, assumptions & limits": method_view}[MODE]()
