"""Student progress: a per-student log of skill-check attempts, and the readiness 'journey' derived from it.

The log is stored as JSON in data/progress/<student>.json (git-ignored) so progress survives an app restart.
Readiness history is not stored separately — it is recomputed from the log, so it can never disagree with the profile.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Dict, List

from . import DATA_DIR
from .assess import CheckResult, check_evidence
from .evidence import Evidence
from .gap import analyze
from .jd import RoleProfile
from .ontology import Ontology
from .profile import StudentProfile, add_evidence

PROGRESS_DIR = DATA_DIR / "progress"


def _path(student_id: str) -> Path:
    return PROGRESS_DIR / (re.sub(r"[^A-Za-z0-9_-]+", "_", student_id) + ".json")


def load_log(student_id: str) -> List[dict]:
    p = _path(student_id)
    if p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except ValueError:
            return []
    return []


def save_log(student_id: str, log: List[dict]) -> None:
    PROGRESS_DIR.mkdir(parents=True, exist_ok=True)
    _path(student_id).write_text(json.dumps(log, indent=1), encoding="utf-8")


def clear_log(student_id: str) -> None:
    p = _path(student_id)
    if p.exists():
        p.write_text("[]", encoding="utf-8")


def _result(d: dict) -> CheckResult:
    return CheckResult(**d)


def evidence_from_log(log: List[dict], onto: Ontology) -> List[Evidence]:
    return [check_evidence(_result(d), onto.name(d["skill_id"])) for d in log]


def attempts_for(log: List[dict], skill_id: str) -> int:
    return sum(1 for d in log if d["skill_id"] == skill_id)


def journey(base: StudentProfile, log: List[dict], role: RoleProfile, onto: Ontology) -> List[Dict]:
    """Readiness after the documents alone, then after each check in the order taken."""
    pts = [{"step": 0, "label": "Documents only", "readiness": analyze(base, role, onto).readiness, "event": "start"}]
    ev: List[Evidence] = []
    for i, d in enumerate(log, 1):
        ev.append(check_evidence(_result(d), onto.name(d["skill_id"])))
        r = analyze(add_evidence(base, ev), role, onto).readiness
        verb = "Passed" if d["passed"] else "Did not pass"
        pts.append({"step": i, "label": f"{verb} {onto.name(d['skill_id'])} check", "readiness": r,
                    "event": "pass" if d["passed"] else "fail", "date": d["taken_at"]})
    return pts
