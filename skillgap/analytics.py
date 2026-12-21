"""Department-level skill-gap analytics (aggregated, small groups suppressed)."""
from __future__ import annotations

from typing import Dict, List

import pandas as pd

from .evidence import EVIDENCE_TYPES, Evidence
from .gap import analyze
from .profile import add_evidence

from .gap import GapReport
from .jd import RoleProfile
from .ontology import Ontology

K_ANON = 5  # groups smaller than this are suppressed


def cohort_frame(reports: List[GapReport], branches: Dict[str, str]) -> pd.DataFrame:
    rows = []
    for rep in reports:
        for r in rep.rows:
            rows.append({"student": rep.student_id, "branch": branches.get(rep.student_id, "?"), "role": rep.role_title,
                         "role_id": rep.role_id, "readiness": rep.readiness, "skill_id": r.skill_id, "skill": r.name,
                         "area": r.area, "importance": r.importance, "status": r.status, "gap": r.gap,
                         "priority": r.priority})
    return pd.DataFrame(rows)


def readiness_table(df: pd.DataFrame, by: List[str]) -> pd.DataFrame:
    s = df.drop_duplicates("student").groupby(by).agg(students=("student", "nunique"),
                                                      mean_readiness=("readiness", "mean"),
                                                      median_readiness=("readiness", "median")).reset_index()
    s = s[s.students >= K_ANON]
    return s.round(1)


def area_heatmap(df: pd.DataFrame, index: str = "role") -> pd.DataFrame:
    """% of (student, required skill) pairs that are Strong, per area — weighted by importance."""
    d = df.copy()
    d["met"] = (d.status == "Strong").astype(float) * d.importance
    g = d.groupby([index, "area"]).agg(met=("met", "sum"), imp=("importance", "sum"), n=("student", "nunique"))
    g = g[g.n >= K_ANON]
    return (100 * g.met / g.imp).unstack("area").round(0)


def top_gaps(df: pd.DataFrame, n: int = 15) -> pd.DataFrame:
    d = df[df.status != "Strong"]
    total = df.groupby(["role", "skill"]).student.nunique().rename("targeting")
    g = d.groupby(["role", "skill", "area"]).agg(students_with_gap=("student", "nunique"),
                                                 missing=("status", lambda s: (s == "Missing").sum()),
                                                 weak=("status", lambda s: (s == "Weak").sum()),
                                                 unverified=("status", lambda s: (s == "Unverified").sum()),
                                                 importance=("importance", "mean")).reset_index()
    g = g.merge(total.reset_index(), on=["role", "skill"])
    g["gap_rate_%"] = (100 * g.students_with_gap / g.targeting).round(0)
    g["impact"] = (g["gap_rate_%"] * g.importance).round(1)
    g = g[g.targeting >= K_ANON]
    return g.sort_values("impact", ascending=False).head(n)


def status_mix(df: pd.DataFrame, by: str = "role") -> pd.DataFrame:
    return (df.groupby([by, "status"]).size().unstack(fill_value=0)
            .pipe(lambda t: (100 * t.div(t.sum(axis=1), axis=0)).round(1)))


def curriculum_gaps(roles: Dict[str, RoleProfile], curriculum: Dict[str, dict], onto: Ontology,
                    branch: str, role_ids: List[str], min_importance: float = 0.35) -> pd.DataFrame:
    """Skills the market asks for (per role) that no course in this branch (or first-year) teaches."""
    taught: Dict[str, List[str]] = {}
    for c in curriculum.values():
        if c["branch"] in (branch, "ALL"):
            for sid, cap in c["skills"].items():
                taught.setdefault(sid, []).append(f"{c['code']} (≤L{cap})")
    rows = []
    for rid in role_ids:
        rp = roles[rid]
        for rs in rp.top(100, min_importance):
            courses = taught.get(rs.skill_id, [])
            max_cap = max((int(x.split("≤L")[1].rstrip(")")) for x in courses), default=0)
            rows.append({"role": rp.title, "skill": onto.name(rs.skill_id), "area": onto.area(rs.skill_id),
                         "industry_importance": rs.importance, "expected_level": rs.level,
                         "taught_in": ", ".join(courses) or "—",
                         "coverage": ("Not taught" if not courses else
                                      "Taught below expected level" if max_cap < rs.level else "Covered")})
    df = pd.DataFrame(rows)
    order = {"Not taught": 0, "Taught below expected level": 1, "Covered": 2}
    return df.sort_values(["coverage", "industry_importance"], key=lambda s: s.map(order) if s.name == "coverage" else -s)


READY_THRESHOLD = 60  # readiness at or above this counts as "placement-ready" in the department what-if


def simulate_course(profiles: Dict[str, "object"], targets: Dict[str, str], roles: Dict[str, RoleProfile],
                    onto: Ontology, course_skills: Dict[str, float], grade_factor: float = 0.8) -> pd.DataFrame:
    """Department what-if: every student in `profiles` takes a new course teaching `course_skills` (skill -> max level)
    and earns an average grade (`grade_factor` of the cap, B+ = 0.8). Returns before/after readiness per student.

    The course is treated exactly like a transcript entry, so it can raise a skill to the course cap but no higher;
    students who already demonstrate a skill above the cap gain nothing from it.
    """
    w = round(EVIDENCE_TYPES["course"]["w"] * (0.5 + 0.5 * grade_factor), 3)
    rows = []
    for sid, prof in profiles.items():
        role = roles[targets[sid]]
        before = analyze(prof, role, onto).readiness
        ev = [Evidence(k, "course", "what-if", f"[planned course] grade factor {grade_factor:g}",
                       round(cap * grade_factor, 2), w, None, "NEW-COURSE") for k, cap in course_skills.items()]
        after = analyze(add_evidence(prof, ev), role, onto).readiness
        rows.append({"student": sid, "role": role.title, "before": before, "after": after, "gain": round(after - before, 1)})
    return pd.DataFrame(rows)


def course_impact_summary(sim: pd.DataFrame, threshold: float = READY_THRESHOLD) -> pd.DataFrame:
    g = sim.groupby("role").agg(students=("student", "nunique"), before=("before", "mean"), after=("after", "mean"),
                                ready_before=("before", lambda s: int((s >= threshold).sum())),
                                ready_after=("after", lambda s: int((s >= threshold).sum()))).reset_index()
    g = g[g.students >= K_ANON]
    g["gain"] = g.after - g.before
    return g.round(1).sort_values("gain", ascending=False)


def rank_course_skills(profiles: Dict[str, "object"], targets: Dict[str, str], roles: Dict[str, RoleProfile],
                       onto: Ontology, candidates: List[str], cap: float = 2.0, grade_factor: float = 0.8) -> pd.DataFrame:
    """Simulate teaching each candidate skill on its own; rank by mean readiness gain across the cohort."""
    rows = []
    for sid in candidates:
        sim = simulate_course(profiles, targets, roles, onto, {sid: cap}, grade_factor)
        rows.append({"skill_id": sid, "skill": onto.name(sid), "mean_gain": round(sim.gain.mean(), 2),
                     "students_helped_%": round(100 * (sim.gain > 0.05).mean(), 0),
                     "newly_ready": int((sim.after >= READY_THRESHOLD).sum() - (sim.before >= READY_THRESHOLD).sum())})
    return pd.DataFrame(rows).sort_values("mean_gain", ascending=False).reset_index(drop=True) if rows else pd.DataFrame()
