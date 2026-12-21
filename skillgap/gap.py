"""Skill-gap analysis & prioritisation — answers 'what to LEARN' vs 'what to DEMONSTRATE'."""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Dict, List

from .jd import RoleProfile
from .ontology import Ontology
from .profile import StudentProfile, evidence_label

STATUSES = ["Strong", "Weak", "Unverified", "Missing"]
STATUS_ACTION = {"Strong": "Maintain", "Weak": "Strengthen", "Unverified": "Demonstrate", "Missing": "Learn"}
STRONG_TOLERANCE = 0.25      # within a quarter level of the requirement counts as met
CLAIM_CREDIT = 0.2           # readiness credit for an unverified self-claim
DEPENDENCY_BOOST = 0.25      # per role skill this one is a prerequisite for


@dataclass
class GapRow:
    skill_id: str
    name: str
    area: str
    importance: float
    required_level: float
    level: float
    confidence: float
    status: str
    gap: float
    est_weeks: float
    priority: float
    unlocks: List[str]
    explanation: str
    evidence: list = field(default_factory=list)

    @property
    def action(self) -> str:
        return STATUS_ACTION[self.status]


@dataclass
class GapReport:
    student_id: str
    role_id: str
    role_title: str
    readiness: float                 # 0..100
    rows: List[GapRow]
    area_coverage: Dict[str, float]  # 0..100 per area

    def by_status(self, status: str) -> List[GapRow]:
        return [r for r in self.rows if r.status == status]

    def gaps(self) -> List[GapRow]:
        return sorted([r for r in self.rows if r.status != "Strong"], key=lambda r: -r.priority)

    def counts(self) -> Dict[str, int]:
        return {s: len(self.by_status(s)) for s in STATUSES}


def classify(level: float, claimed: bool, demonstrated: bool, req: float) -> str:
    if demonstrated and level >= req - STRONG_TOLERANCE:
        return "Strong"
    if demonstrated and level > 0:
        return "Weak"
    if claimed:
        return "Unverified"
    return "Missing"


def skill_credit(status: str, level: float, req: float, conf: float, failed_check: bool = False) -> float:
    if status in ("Strong", "Weak"):
        return min(1.0, level / max(req, 0.5)) * (0.6 + 0.4 * conf)
    if status == "Unverified":
        return 0.0 if failed_check else CLAIM_CREDIT  # a failed skill check cancels the benefit of the doubt
    return 0.0


def gap_and_effort(status: str, level: float, req: float, effort: float):
    if status == "Strong":
        return 0.0, 0.0
    if status == "Unverified":   # may know it — needs proof, not a course
        return req * 0.5, min(2.0, max(1.0, effort / 2))
    gap = max(0.0, req - level)
    return gap, max(0.5, effort * gap / 2)


def analyze(profile: StudentProfile, role: RoleProfile, onto: Ontology, min_importance: float = 0.15) -> GapReport:
    role_skills = [rs for rs in role.top(100) if rs.importance >= min_importance and rs.skill_id in onto.skills]
    role_ids = [rs.skill_id for rs in role_skills]
    rows: List[GapRow] = []
    num = den = 0.0
    area_num: Dict[str, float] = {}
    area_den: Dict[str, float] = {}
    for rs in role_skills:
        sk = onto.skills[rs.skill_id]
        st = profile.get(rs.skill_id)
        req = max(1.0, rs.level)
        status = classify(st.level, st.claimed, st.demonstrated, req)
        gap, weeks = gap_and_effort(status, st.level, req, sk.effort)
        unlocks = onto.dependents(rs.skill_id, within=role_ids)
        priority = 0.0
        if status != "Strong":
            priority = rs.importance * (gap / 4) * (1 + DEPENDENCY_BOOST * len(unlocks)) / math.sqrt(max(weeks, 0.5))
        credit = skill_credit(status, st.level, req, st.confidence, st.failed_check)
        num += rs.importance * credit
        den += rs.importance
        area_num[sk.area] = area_num.get(sk.area, 0) + rs.importance * credit
        area_den[sk.area] = area_den.get(sk.area, 0) + rs.importance
        rows.append(GapRow(rs.skill_id, sk.name, sk.area, rs.importance, req, st.level, st.confidence, status,
                           round(gap, 2), round(weeks, 1), priority, unlocks,
                           _explain(rs, role, st, status, req, gap, weeks, unlocks, onto),
                           [e.to_dict() for e in st.evidence]))
    mx = max((r.priority for r in rows), default=0) or 1
    for r in rows:
        r.priority = round(100 * r.priority / mx, 1)
    rows.sort(key=lambda r: (r.status == "Strong", -r.priority, -r.importance))
    readiness = round(100 * num / den, 1) if den else 0.0
    cov = {a: round(100 * area_num[a] / area_den[a], 1) for a in area_den}
    return GapReport(profile.student_id, role.role_id, role.title, readiness, rows, cov)


def _explain(rs, role, st, status, req, gap, weeks, unlocks, onto) -> str:
    if role.n_jds == 1:  # a single pasted posting
        demand = (f"This posting lists it as {'required' if rs.req_share >= 0.5 else 'preferred'} "
                  f"(expected level {req:g}/4): “{rs.examples[0] if rs.examples else ''}”.")
    else:
        demand = (f"Appears in {rs.freq:.0%} of {role.n_jds} '{role.title}' job descriptions "
                  f"({rs.req_share:.0%} of those list it as required); typical expected level {req:g}/4.")
    if st.evidence:
        top = st.evidence[0]
        ev = f"Your strongest evidence: {evidence_label(top.kind).lower()} — “{top.snippet}”."
    else:
        ev = "No evidence found in your resume, transcript or GitHub."
    verdict = {
        "Strong": f"Demonstrated level {st.level:g} meets the requirement.",
        "Weak": f"Demonstrated level {st.level:g} is {gap:g} below the requirement (~{weeks:g} weeks to close).",
        "Unverified": ("You list it but did not pass its skill check, so it earns no credit. Revise, retake the check, "
                       f"or show a project (~{weeks:g} weeks)." if st.failed_check else
                       "You list it, but nothing shows you have used it. Pass its 10-minute skill check, or publish a "
                       f"small project or certificate (~{weeks:g} weeks)."),
        "Missing": f"Not yet learned (~{weeks:g} weeks to reach level {req:g}).",
    }[status]
    unl = f" Prerequisite for: {', '.join(onto.name(u) for u in unlocks)}." if unlocks and status != "Strong" else ""
    return f"{demand} {ev} {verdict}{unl}"


def role_fit(profile: StudentProfile, roles: Dict[str, RoleProfile], onto: Ontology) -> List[tuple]:
    """Readiness for every role, best first — used to suggest target roles."""
    res = [(rid, r.title, analyze(profile, r, onto).readiness) for rid, r in roles.items()]
    return sorted(res, key=lambda x: -x[2])
