"""Personalised learning roadmap, project recommendations (weighted set cover) and what-if simulation."""
from __future__ import annotations

import json
import math
from dataclasses import dataclass
from typing import Dict, List, Optional

from .evidence import Evidence
from .gap import GapReport, analyze
from .jd import RoleProfile
from .ontology import Ontology
from .profile import StudentProfile, add_evidence


@dataclass
class RoadmapStep:
    order: int
    skill_id: str
    name: str
    action: str           # Learn | Strengthen | Demonstrate | Prerequisite
    target_level: float
    weeks: float
    start_week: float
    end_week: float
    why: str
    task: str
    resources: List[str]


def _resources(onto: Ontology, sid: str) -> List[str]:
    name = onto.name(sid)
    return [f"Search NPTEL/SWAYAM for a course on “{name}”",
            f"Official documentation / standard textbook chapter for {name}",
            f"Practice: {onto.skills[sid].practice}" if onto.skills[sid].practice else f"Practice exercises on {name}"]


def build_roadmap(report: GapReport, profile: StudentProfile, onto: Ontology, top_k: int = 8,
                  hours_per_week: int = 8) -> List[RoadmapStep]:
    """Top-k gaps by priority, plus any missing prerequisites, ordered by the prerequisite graph."""
    gaps = report.gaps()[:top_k]
    chosen: Dict[str, dict] = {}
    for g in gaps:
        chosen[g.skill_id] = {"action": g.action, "target": g.required_level, "weeks": g.est_weeks,
                              "why": f"Priority {g.priority:.0f}/100 — {g.status.lower()} for {report.role_title}",
                              "priority": g.priority}
    # pull in prerequisites the student has not demonstrated
    for sid in list(chosen):
        if chosen[sid]["action"] == "Demonstrate":
            continue
        for pre in onto.prereq_closure(sid):
            if pre in chosen:
                continue
            st = profile.get(pre)
            if st.level < 1.5:
                eff = onto.skills[pre].effort
                chosen[pre] = {"action": "Prerequisite", "target": 2.0, "weeks": round(max(0.5, eff * (2 - st.level) / 2), 1),
                               "why": f"Needed before {onto.name(sid)}", "priority": chosen[sid]["priority"] + 0.1}
    order = onto.topo_order(chosen)
    # among unconstrained items keep priority order: stable sort by (depth, -priority)
    depth = {}
    for sid in order:
        preds = [p for p in onto.graph.predecessors(sid) if p in chosen]
        depth[sid] = 1 + max((depth[p] for p in preds), default=0)
    order.sort(key=lambda s: (depth[s], -chosen[s]["priority"]))
    scale = 8 / max(hours_per_week, 1)  # effort table assumes ~8 h/week
    steps, t = [], 0.0
    for i, sid in enumerate(order, 1):
        c = chosen[sid]
        w = round(c["weeks"] * scale, 1)
        task = (f"Publish proof: {onto.skills[sid].practice}" if c["action"] == "Demonstrate"
                else onto.skills[sid].practice)
        steps.append(RoadmapStep(i, sid, onto.name(sid), c["action"], c["target"], w, round(t, 1), round(t + w, 1),
                                 c["why"], task, _resources(onto, sid)))
        t += w
    return steps


# ----------------------------------------------------------------------------- projects
def load_projects(path) -> List[dict]:
    return json.loads(open(path, encoding="utf-8").read())["projects"]


@dataclass
class ProjectRec:
    project: dict
    covers: List[tuple]   # (skill_id, from_level, to_level)
    value: float
    readiness_before: float
    readiness_after: float


def project_evidence(project: dict, skill_ids: Optional[List[str]] = None) -> List[Evidence]:
    return [Evidence(sid, "project_repo", "what-if", f"[planned] {project['title']}", float(lvl), 0.75, None, project["id"])
            for sid, lvl in project["skills"].items() if skill_ids is None or sid in skill_ids]


def recommend_projects(report: GapReport, profile: StudentProfile, role: RoleProfile, onto: Ontology,
                       projects: List[dict], k: int = 3) -> List[ProjectRec]:
    """Greedy weighted set cover: each pick maximises importance-weighted gap closed per sqrt(week)."""
    residual = {r.skill_id: (r.importance, r.required_level, r.level if r.status in ("Strong", "Weak") else 0.0)
                for r in report.rows}
    picks: List[ProjectRec] = []
    current = profile
    base_ready = report.readiness
    used = set()
    for _ in range(k):
        best, best_val, best_cov = None, 0.0, []
        for p in projects:
            if p["id"] in used:
                continue
            val, cov = 0.0, []
            for sid, lvl in p["skills"].items():
                if sid not in residual:
                    continue
                imp, req, have = residual[sid]
                closed = max(0.0, min(req, lvl) - have)
                if closed > 0:
                    val += imp * closed
                    cov.append((sid, have, min(req, lvl)))
            val /= math.sqrt(p["weeks"])
            if val > best_val:
                best, best_val, best_cov = p, val, cov
        if not best or best_val <= 0.05:
            break
        used.add(best["id"])
        for sid, _, to in best_cov:
            imp, req, _ = residual[sid]
            residual[sid] = (imp, req, to)
        current = add_evidence(current, project_evidence(best))
        after = analyze(current, role, onto).readiness
        picks.append(ProjectRec(best, best_cov, round(best_val, 3), base_ready, after))
        base_ready = after
    return picks


def what_if(profile: StudentProfile, role: RoleProfile, onto: Ontology, projects: List[dict]) -> GapReport:
    ev = [e for p in projects for e in project_evidence(p)]
    return analyze(add_evidence(profile, ev), role, onto)
