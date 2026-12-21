"""SkillGap web API + static web interface.

Run:   python -m uvicorn server.main:app --port 8000      (then open http://localhost:8000)
   or: python run.py

The browser never receives skill-check answers before a check is submitted: questions are drawn and graded here.
"""
from __future__ import annotations

import csv
import io
import json
import re
import secrets
import tempfile
import threading
from functools import lru_cache
from typing import Dict, List, Optional

import pandas as pd
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from skillgap import DATA_DIR, ROOT, __version__
from skillgap import llm as LLM
from skillgap.analytics import (K_ANON, READY_THRESHOLD, area_heatmap, cohort_frame, course_impact_summary,
                                curriculum_gaps, rank_course_skills, readiness_table, simulate_course, status_mix,
                                top_gaps)
from skillgap.assess import MAX_LEVEL, NOT_CHECKABLE, QuestionBank, grade
from skillgap.evidence import fetch_github_summary
from skillgap.gap import STATUSES, analyze, role_fit
from skillgap.jd import extract_jd, role_from_jd
from skillgap.parsing import extract_text
from skillgap.passport import build_passport_html
from skillgap.pipeline import load_world, profile_from_inputs, profile_from_record
from skillgap.profile import add_evidence, evidence_label
from skillgap.progress import attempts_for, clear_log, evidence_from_log, journey, load_log, save_log
from skillgap.recommend import build_roadmap, recommend_projects, what_if

WEB = ROOT / "web"
app = FastAPI(title="SkillGap API", version=__version__)

W = load_world()
ONTO = W.onto
BANK = QuestionBank()
PERSONAS = {s["student_id"]: s for s in W.students}
UPLOADS: Dict[str, dict] = {}          # key -> inputs for an uploaded student (kept in memory)
QUIZZES: Dict[str, dict] = {}          # quiz_id -> {student, skill, seed, attempt}
_LOCK = threading.Lock()


# ----------------------------------------------------------------------------- helpers
class RoleSpec(BaseModel):
    role_id: Optional[str] = None
    jd_text: Optional[str] = None
    jd_title: Optional[str] = None


class AnalysisReq(RoleSpec):
    hours_per_week: int = 8


def _base_profile(key: str):
    if key in PERSONAS:
        return profile_from_record(W, PERSONAS[key])
    if key in UPLOADS:
        u = UPLOADS[key]
        return profile_from_inputs(W, key, u["resume"], u["transcript"], u["github"], u["branch"])
    raise HTTPException(404, f"Unknown student '{key}'. Pick a demo student or upload documents again.")


def _profile(key: str):
    base = _base_profile(key)
    log = load_log(key)
    return base, (add_evidence(base, evidence_from_log(log, ONTO)) if log else base), log


def _role(spec: RoleSpec):
    if spec.jd_text and spec.jd_text.strip():
        role = role_from_jd(spec.jd_text, ONTO, (spec.jd_title or "This job posting").strip())
        if not role.skills:
            raise HTTPException(422, "No skills from the ontology were found in that posting. Paste its requirements "
                                     "section.")
        return role
    if spec.role_id in W.roles:
        return W.roles[spec.role_id]
    raise HTTPException(422, "Choose a role or paste a job posting.")


def _q(text: str) -> str:
    """Drop bullet characters at the start of a quoted sentence."""
    return re.sub(r"^[\s\-–•*·]+", "", text or "")


def _ev(e) -> dict:
    d = e.to_dict() if hasattr(e, "to_dict") else dict(e)
    d["label"] = evidence_label(d["kind"])
    d["snippet"] = _q(d["snippet"])
    return d


def _records(df: pd.DataFrame) -> List[dict]:
    return json.loads(df.to_json(orient="records"))


# ----------------------------------------------------------------------------- meta
@app.get("/api/meta")
def meta():
    return {
        "version": __version__,
        "counts": {"jds": len(W.jds), "roles": len(W.roles), "skills": len(ONTO.skills), "students": len(W.students),
                   "courses": len(W.curriculum), "projects": len(W.projects),
                   "check_questions": sum(len(BANK.items[s]) for s in BANK.skills()), "check_skills": len(BANK.skills())},
        "roles": [{"id": rid, "title": r.title, "n_jds": r.n_jds} for rid, r in W.roles.items()],
        "personas": [{"id": s["student_id"], "branch": s["branch"], "target_role": s["target_role"],
                      "target_title": W.roles[s["target_role"]].title} for s in W.students],
        "branches": sorted({s["branch"] for s in W.students}),
        "projects": [{"id": p["id"], "title": p["title"], "weeks": p["weeks"], "kind": p["kind"]} for p in W.projects],
        "statuses": STATUSES, "k_anon": K_ANON, "ready_threshold": READY_THRESHOLD,
        "sample_jds": {rid: next(j["text"] for j in W.jds if j["role_id"] == rid) for rid in W.roles},
    }


# ----------------------------------------------------------------------------- student
@app.post("/api/students/upload")
async def upload(resume: Optional[UploadFile] = File(None), transcript: Optional[UploadFile] = File(None),
                 github_json: Optional[UploadFile] = File(None), github_user: str = Form(""), branch: str = Form("")):
    resume_text = extract_text(resume.filename, await resume.read()) if resume and resume.filename else ""
    transcript_csv = (await transcript.read()).decode("utf-8", "ignore") if transcript and transcript.filename else ""
    github = json.loads(await github_json.read()) if github_json and github_json.filename else None
    if github_user.strip() and not github:
        try:
            github = fetch_github_summary(github_user.strip())
        except RuntimeError as e:
            raise HTTPException(502, str(e))
    if not (resume_text or transcript_csv or github):
        raise HTTPException(422, "Add at least one document: a resume, a transcript CSV, or GitHub repositories.")
    key = "You-" + secrets.token_hex(3)
    UPLOADS[key] = {"resume": resume_text, "transcript": transcript_csv, "github": github,
                    "branch": branch if branch in ("CSE", "ECE", "MECH", "CIVIL") else None}
    return {"key": key}


@app.get("/api/students/{key}/profile")
def student_profile(key: str):
    base, prof, log = _profile(key)
    rows = []
    for sid, s in sorted(prof.skills.items(), key=lambda kv: (-kv[1].level, -kv[1].confidence)):
        if sid not in ONTO.skills:
            continue
        rows.append({"skill_id": sid, "skill": ONTO.name(sid), "area": ONTO.area(sid), "level": s.level,
                     "confidence": s.confidence, "verified": bool(s.demonstrated), "failed_check": s.failed_check,
                     "kinds": [evidence_label(k) for k in s.kinds],
                     "top_evidence": _q(s.evidence[0].snippet) if s.evidence else ""})
    fits = role_fit(prof, W.roles, ONTO)
    docs = None
    if key in PERSONAS:
        r = PERSONAS[key]
        docs = {"resume": r["resume_text"], "transcript": _records(pd.read_csv(io.StringIO(r["transcript_csv"]))),
                "github": r.get("github")}
    return {"key": key, "branch": prof.branch, "target_role": PERSONAS.get(key, {}).get("target_role"),
            "skills": rows, "verified": sum(r["verified"] for r in rows), "fits": [
                {"role_id": rid, "title": t, "readiness": rd} for rid, t, rd in fits], "documents": docs}


def check_candidates(rep):
    rows = [g for g in rep.gaps() if BANK.has(g.skill_id) and
            (g.status in ("Unverified", "Missing") or (g.status == "Weak" and g.level < MAX_LEVEL - 0.25))]
    return sorted(rows, key=lambda g: -g.priority)


@app.post("/api/students/{key}/analysis")
def analysis(key: str, req: AnalysisReq):
    base, prof, log = _profile(key)
    role = _role(req)
    rep = analyze(prof, role, ONTO)
    steps = build_roadmap(rep, prof, ONTO, hours_per_week=req.hours_per_week)
    recs = recommend_projects(rep, prof, role, ONTO, W.projects)
    gaps = rep.gaps()
    cands = check_candidates(rep)
    # what each quick check would add if passed (evaluated at the top check level), best first
    from skillgap.evidence import Evidence
    gains = {}
    for g in cands[:10]:
        ev = Evidence(g.skill_id, "assessment", "skill-check", "[if passed]", MAX_LEVEL, 0.6, None, "sim")
        gains[g.skill_id] = round(analyze(add_evidence(prof, [ev]), role, ONTO).readiness - rep.readiness, 1)
    unverified = [g for g in cands if g.status == "Unverified"]
    from skillgap.recommend import project_evidence
    psteps = [{"label": "Now", "value": rep.readiness}]
    cur = prof
    if unverified:
        cur = add_evidence(prof, [Evidence(g.skill_id, "assessment", "skill-check", "[if passed]", MAX_LEVEL, 0.6, None, "sim")
                                  for g in unverified])
        psteps.append({"label": f"Prove {len(unverified)} listed skills", "value": analyze(cur, role, ONTO).readiness})
    after_checks = psteps[-1]["value"]
    for i, r in enumerate(recs, 1):
        cur = add_evidence(cur, project_evidence(r.project))
        psteps.append({"label": f"+ project {i}", "value": analyze(cur, role, ONTO).readiness})
    return {
        "projection": {"now": rep.readiness, "after_checks": after_checks, "after_projects": psteps[-1]["value"],
                       "n_unverified": len(unverified), "steps": psteps},
        "role": {"id": role.role_id, "title": role.title, "n_jds": role.n_jds,
                 "jd_skills": [{"skill": ONTO.name(k), "required": v.req_share >= 0.5}
                               for k, v in role.skills.items()] if role.n_jds == 1 else None},
        "readiness": rep.readiness, "counts": rep.counts(),
        "area_coverage": sorted([{"area": a, "coverage": c} for a, c in rep.area_coverage.items()],
                                key=lambda x: x["coverage"]),
        "rows": [{"skill_id": r.skill_id, "skill": r.name, "area": r.area, "status": r.status, "action": r.action,
                  "importance": r.importance, "required": r.required_level, "level": r.level,
                  "priority": r.priority, "weeks": r.est_weeks, "unlocks": [ONTO.name(u) for u in r.unlocks],
                  "explanation": r.explanation, "evidence": [_ev(e) for e in r.evidence],
                  "jd_examples": list(dict.fromkeys(_q(x) for x in (role.skills[r.skill_id].examples if r.skill_id in role.skills else [])))[:2]}
                 for r in sorted(rep.rows, key=lambda r: (r.status == "Strong", -r.priority, -r.importance))],
        "gap_ids": [g.skill_id for g in gaps],
        "roadmap": [{"order": s.order, "skill": s.name, "action": s.action, "target": s.target_level, "weeks": s.weeks,
                     "start": s.start_week, "end": s.end_week, "why": s.why, "task": s.task, "resources": s.resources}
                    for s in steps],
        "projects": [{"id": r.project["id"], "title": r.project["title"], "kind": r.project["kind"],
                      "weeks": r.project["weeks"], "evidence": r.project["evidence"],
                      "before": r.readiness_before, "after": r.readiness_after,
                      "covers": [{"skill": ONTO.name(s), "from": a, "to": b} for s, a, b in r.covers]} for r in recs],
        "checks": {
            "candidates": [{"skill_id": g.skill_id, "skill": g.name, "status": g.status, "priority": g.priority,
                            "gain": gains.get(g.skill_id), "attempts": attempts_for(log, g.skill_id)} for g in cands],
            "not_checkable": [g.name for g in gaps if g.skill_id in NOT_CHECKABLE],
            "journey": journey(base, log, role, ONTO),
        },
    }


class WhatIfReq(RoleSpec):
    project_ids: List[str] = []


@app.post("/api/students/{key}/whatif")
def whatif(key: str, req: WhatIfReq):
    _, prof, _ = _profile(key)
    role = _role(req)
    rep = analyze(prof, role, ONTO)
    chosen = [p for p in W.projects if p["id"] in req.project_ids]
    new = what_if(prof, role, ONTO, chosen) if chosen else rep
    before = {r.skill_id: r.status for r in rep.rows}
    return {"before": rep.readiness, "after": new.readiness,
            "changes": [{"skill": r.name, "before": before[r.skill_id], "after": r.status}
                        for r in new.rows if before.get(r.skill_id) != r.status]}


def _markdown_report(profile, rep, steps, recs) -> str:
    lines = [f"# Skill-gap report — {profile.student_id}", "", f"**Target role:** {rep.role_title}  ",
             f"**Readiness:** {rep.readiness:.0f}/100  ",
             "**Status counts:** " + ", ".join(f"{k}: {v}" for k, v in rep.counts().items()), "", "## Prioritised gaps"]
    lines += [f"- **{g.name}** — {g.status} → {g.action} (priority {g.priority:.0f}). {g.explanation}" for g in rep.gaps()]
    lines += ["", "## Roadmap"] + [f"{s.order}. **{s.action} {s.name}** (weeks {s.start_week:g}–{s.end_week:g}): "
                                   f"{s.task}" for s in steps]
    lines += ["", "## Recommended projects"] + [
        f"- **{r.project['title']}** ({r.project['weeks']} wk) — readiness {r.readiness_before:.0f} → "
        f"{r.readiness_after:.0f}. Evidence to publish: {r.project['evidence']}" for r in recs]
    lines += ["", "_Generated by SkillGap. Levels: 0 none · 1 basic · 2 working · 3 independent · 4 expert._"]
    return "\n".join(lines)


@app.post("/api/students/{key}/passport", response_class=HTMLResponse)
def passport(key: str, spec: RoleSpec):
    _, prof, log = _profile(key)
    return build_passport_html(prof, ONTO, analyze(prof, _role(spec), ONTO), log)


@app.post("/api/students/{key}/report", response_class=PlainTextResponse)
def report(key: str, req: AnalysisReq):
    _, prof, _ = _profile(key)
    role = _role(req)
    rep = analyze(prof, role, ONTO)
    return _markdown_report(prof, rep, build_roadmap(rep, prof, ONTO, hours_per_week=req.hours_per_week),
                            recommend_projects(rep, prof, role, ONTO, W.projects))


@app.post("/api/students/{key}/checks/reset")
def reset_checks(key: str):
    _base_profile(key)
    clear_log(key)
    return {"ok": True}


# ----------------------------------------------------------------------------- skill checks
class StartCheck(BaseModel):
    student: str
    skill_id: str


@app.post("/api/checks/start")
def start_check(req: StartCheck):
    _base_profile(req.student)
    if not BANK.has(req.skill_id):
        raise HTTPException(404, "There is no skill check for that skill yet.")
    quiz_id = secrets.token_urlsafe(9)
    seed = secrets.randbits(30)
    attempt = attempts_for(load_log(req.student), req.skill_id) + 1
    QUIZZES[quiz_id] = {"student": req.student, "skill": req.skill_id, "seed": seed, "attempt": attempt}
    qs = BANK.draw(req.skill_id, seed)
    return {"quiz_id": quiz_id, "skill_id": req.skill_id, "skill": ONTO.name(req.skill_id), "attempt": attempt,
            "pass_score": BANK.pass_score,
            "questions": [{"n": i, "question": q.question, "code": q.code, "difficulty": q.difficulty,
                           "options": q.options} for i, q in enumerate(qs)]}


class SubmitCheck(BaseModel):
    quiz_id: str
    answers: List[Optional[int]]


@app.post("/api/checks/submit")
def submit_check(req: SubmitCheck):
    quiz = QUIZZES.pop(req.quiz_id, None)
    if not quiz:
        raise HTTPException(410, "This check has expired or was already submitted. Start it again.")
    qs = BANK.draw(quiz["skill"], quiz["seed"])
    answers = (list(req.answers) + [None] * len(qs))[:len(qs)]
    res = grade(quiz["skill"], qs, answers, attempt=quiz["attempt"], pass_score=BANK.pass_score)
    with _LOCK:
        log = load_log(quiz["student"])
        log.append(res.to_dict())
        save_log(quiz["student"], log)
    return {"result": res.to_dict(), "skill": ONTO.name(quiz["skill"]),
            "review": [{"question": q.question, "your_answer": a, "correct": q.answer, "options": q.options,
                        "why": q.why, "ok": a == q.answer} for q, a in zip(qs, answers)]}


# ----------------------------------------------------------------------------- industry
@app.get("/api/roles/{role_id}")
def role_profile(role_id: str):
    if role_id not in W.roles:
        raise HTTPException(404, "Unknown role.")
    rp = W.roles[role_id]
    return {"id": role_id, "title": rp.title, "n_jds": rp.n_jds,
            "skills": [{"skill_id": r.skill_id, "skill": ONTO.name(r.skill_id), "area": ONTO.area(r.skill_id),
                        "importance": r.importance, "freq": r.freq, "req_share": r.req_share, "level": r.level,
                        "example": _q(r.examples[0]) if r.examples else ""} for r in rp.top(20)]}


class JDReq(BaseModel):
    text: str
    model: Optional[str] = None


@app.post("/api/jd/extract")
def jd_extract(req: JDReq):
    return {"skills": [{"skill_id": r.skill_id, "skill": ONTO.name(r.skill_id), "area": ONTO.area(r.skill_id),
                        "required": r.required, "level": r.level, "method": r.method, "snippet": _q(r.snippet)}
                       for r in extract_jd(req.text, ONTO)]}


@app.get("/api/llm/models")
def llm_models():
    return {"models": LLM.list_models()}


@app.post("/api/jd/llm")
def jd_llm(req: JDReq):
    res = LLM.llm_extract_jd(req.text, ONTO, req.model or LLM.DEFAULT_MODEL)
    if res.error:
        raise HTTPException(502, res.error)
    rules = {r.skill_id for r in extract_jd(req.text, ONTO)}
    llm = {r.skill_id: r for r in res.requirements}
    return {"seconds": res.seconds, "dropped_unknown": res.dropped_unknown_ids, "dropped_ungrounded": res.dropped_ungrounded,
            "rows": [{"skill": ONTO.name(k), "rules": k in rules, "llm": k in llm,
                      "quote": llm[k].snippet if k in llm else ""} for k in sorted(rules | set(llm), key=ONTO.name)]}


@app.get("/api/ontology")
def ontology():
    return {"areas": sorted({s.area for s in ONTO.skills.values()}), "edges": ONTO.graph.number_of_edges(),
            "skills": [{"id": s.id, "name": s.name, "area": s.area, "domain": s.domain, "aliases": s.aliases[:6],
                        "prereqs": [ONTO.name(p) for p in s.prereqs],
                        "unlocks": [ONTO.name(d) for d in sorted(ONTO.graph.successors(s.id))],
                        "effort": s.effort, "practice": s.practice, "checkable": BANK.has(s.id)}
                       for s in ONTO.skills.values()]}


# ----------------------------------------------------------------------------- department
@lru_cache(maxsize=1)
def _cohort_profiles():
    return {s["student_id"]: profile_from_record(W, s) for s in W.students}


@lru_cache(maxsize=1)
def _cohort():
    profs = _cohort_profiles()
    reports = [analyze(profs[s["student_id"]], W.roles[s["target_role"]], ONTO) for s in W.students]
    return cohort_frame(reports, {s["student_id"]: s["branch"] for s in W.students})


@app.get("/api/department")
def department(branches: str = "", roles: str = ""):
    df = _cohort()
    br = [b for b in branches.split(",") if b] or sorted(df.branch.unique())
    rl = [r for r in roles.split(",") if r] or sorted(df.role_id.unique())
    d = df[df.branch.isin(br) & df.role_id.isin(rl)]
    n = d.student.nunique()
    if n < K_ANON:
        return {"suppressed": True, "students": n}
    stu = d.drop_duplicates("student")
    tg = top_gaps(d, 15)
    mix = status_mix(d, "role").reindex(columns=STATUSES, fill_value=0).reset_index()
    hm = area_heatmap(d)
    return {
        "suppressed": False, "students": int(n), "mean_readiness": round(float(stu.readiness.mean()), 1),
        "unverified_share": round(100 * d[d.status == "Unverified"].student.nunique() / n, 0),
        "biggest_gap": tg.iloc[0]["skill"] if len(tg) else None,
        "readiness_table": _records(readiness_table(d, ["branch", "role"])),
        "status_mix": _records(mix),
        "heatmap": {"roles": list(hm.index), "areas": list(hm.columns),
                    "values": [[None if pd.isna(v) else float(v) for v in row] for row in hm.values]},
        "top_gaps": _records(tg),
    }


@app.get("/api/department/curriculum")
def curriculum(branch: str):
    df = _cohort()
    roles_for_b = sorted(df[df.branch == branch].role_id.unique())
    cg = curriculum_gaps(W.roles, W.curriculum, ONTO, branch, roles_for_b)
    name_to_id = {ONTO.name(k): k for k in ONTO.skills}
    gap_ids = [name_to_id[n] for n in dict.fromkeys(cg[cg.coverage != "Covered"].skill)]
    ranking = _rank(branch, tuple(gap_ids))
    return {"rows": _records(cg), "counts": cg.coverage.value_counts().to_dict(),
            "ranking": _records(ranking.head(8)) if len(ranking) else []}


@lru_cache(maxsize=16)
def _rank(branch: str, ids: tuple):
    profs = _cohort_profiles()
    sids = [x["student_id"] for x in W.students if x["branch"] == branch]
    if len(sids) < K_ANON:
        return pd.DataFrame()
    return rank_course_skills({i: profs[i] for i in sids}, {x["student_id"]: x["target_role"] for x in W.students},
                              W.roles, ONTO, list(ids))


class CourseReq(BaseModel):
    branch: str
    skill_ids: List[str]
    cap: float = 2.0
    grade: float = 0.8


@app.post("/api/department/course-whatif")
def course_whatif(req: CourseReq):
    sids = [x["student_id"] for x in W.students if x["branch"] == req.branch]
    skills = {s: req.cap for s in req.skill_ids if s in ONTO.skills}
    if len(sids) < K_ANON or not skills:
        raise HTTPException(422, "Choose at least one skill (and a branch with 5 or more students).")
    profs = _cohort_profiles()
    sim = simulate_course({i: profs[i] for i in sids}, {x["student_id"]: x["target_role"] for x in W.students},
                          W.roles, ONTO, skills, req.grade)
    return {"before": round(float(sim.before.mean()), 1), "after": round(float(sim.after.mean()), 1),
            "ready_before": int((sim.before >= READY_THRESHOLD).sum()), "ready_after": int((sim.after >= READY_THRESHOLD).sum()),
            "helped_pct": round(float(100 * (sim.gain > 0.05).mean()), 0), "students": len(sids),
            "by_role": _records(course_impact_summary(sim))}


# ----------------------------------------------------------------------------- evaluation
@lru_cache(maxsize=1)
def _evaluation():
    from skillgap.evaluate import run_all
    return run_all(save=False)


@app.get("/api/evaluation")
def evaluation():
    return _evaluation()


GOLD = DATA_DIR / "gold" / "real_jds.csv"


def _gold_count() -> int:
    if not GOLD.exists():
        return 0
    with open(GOLD, encoding="utf-8") as f:
        return max(0, sum(1 for _ in csv.DictReader(f)))


@app.get("/api/gold")
def gold_info():
    return {"count": _gold_count()}


class GoldAdd(BaseModel):
    jd_id: str
    text: str
    skill_ids: List[str]


@app.post("/api/gold/add")
def gold_add(req: GoldAdd):
    if not (req.jd_id.strip() and req.text.strip() and req.skill_ids):
        raise HTTPException(422, "Give the posting an ID, paste its text and keep at least one skill.")
    bad = [s for s in req.skill_ids if s not in ONTO.skills]
    if bad:
        raise HTTPException(422, f"Unknown skill ids: {', '.join(bad)}")
    new = not GOLD.exists()
    with _LOCK, open(GOLD, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["jd_id", "text", "skills"])
        w.writerow([re.sub(r"\s+", "-", req.jd_id.strip()), req.text.strip(), ";".join(req.skill_ids)])
    return {"count": _gold_count()}


@app.post("/api/gold/score")
async def gold_score(file: Optional[UploadFile] = File(None), model: str = Form("")):
    from skillgap.evaluate import eval_gold_csv
    if file and file.filename:
        with tempfile.NamedTemporaryFile("wb", suffix=".csv", delete=False) as f:
            f.write(await file.read())
        path = f.name
    elif GOLD.exists():
        path = str(GOLD)
    else:
        raise HTTPException(422, "Label some real postings first, or upload a gold CSV.")
    res = eval_gold_csv(W, path, model or None)
    return {"n_jds": res["n_jds"], "systems": res["systems"]}


@app.get("/api/method", response_class=PlainTextResponse)
def method():
    return (ROOT / "docs" / "METHOD.md").read_text(encoding="utf-8")


# ----------------------------------------------------------------------------- web interface
app.mount("/static", StaticFiles(directory=WEB), name="static")


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(WEB / "index.html")
