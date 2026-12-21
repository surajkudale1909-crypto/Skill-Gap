"""Evidence-based student skill profile: level + confidence + evidence trail per skill."""
from __future__ import annotations

import datetime as _dt
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from .evidence import DEMONSTRATED_KINDS, EVIDENCE_TYPES, Evidence

CURRENT_YEAR = _dt.date.today().year
RECENCY_DECAY = 0.9   # per year older than last year
MULTI_SOURCE_BONUS = 0.5


@dataclass
class SkillState:
    skill_id: str
    level: float                 # demonstrated proficiency 0..4 (self-claims do not raise it)
    confidence: float            # 0..1, noisy-OR of evidence weights
    claimed: bool                # appears in a skills list / summary
    demonstrated: bool           # backed by project/internship/course/repo/cert evidence
    evidence: List[Evidence] = field(default_factory=list)
    failed_check: bool = False   # took a skill check and has not passed one

    @property
    def kinds(self) -> List[str]:
        return sorted({e.kind for e in self.evidence})


@dataclass
class StudentProfile:
    student_id: str
    branch: Optional[str]
    skills: Dict[str, SkillState]
    meta: dict = field(default_factory=dict)

    def get(self, sid: str) -> SkillState:
        return self.skills.get(sid) or SkillState(sid, 0.0, 0.0, False, False, [])


def _recency(year: Optional[int]) -> float:
    if not year:
        return 1.0
    return RECENCY_DECAY ** max(0, CURRENT_YEAR - year - 1)


def build_profile(student_id: str, evidence: List[Evidence], branch: Optional[str] = None,
                  meta: Optional[dict] = None) -> StudentProfile:
    by_skill: Dict[str, List[Evidence]] = {}
    for e in evidence:
        by_skill.setdefault(e.skill_id, []).append(e)
    skills = {}
    for sid, evs in by_skill.items():
        demo = [e for e in evs if e.kind in DEMONSTRATED_KINDS and e.level > 0]
        level = 0.0
        if demo:
            level = max(e.level * (0.85 + 0.15 * _recency(e.year)) for e in demo)
            independent = {(e.source, e.kind) for e in demo if e.kind != "course"}
            if len(independent) >= 2:
                level += MULTI_SOURCE_BONUS
            level = round(min(4.0, level), 2)
        miss = 1.0
        for e in evs:
            miss *= 1 - min(0.95, e.weight * _recency(e.year))
        conf = round(1 - miss, 3)
        claimed = any(e.kind in ("claim", "summary") for e in evs)
        failed = any(e.kind == "assessment_failed" for e in evs) and not any(e.kind == "assessment" for e in evs)
        skills[sid] = SkillState(sid, level, conf, claimed, bool(demo), sorted(evs, key=lambda e: -e.weight), failed)
    return StudentProfile(student_id, branch, skills, meta or {})


def add_evidence(profile: StudentProfile, extra: List[Evidence]) -> StudentProfile:
    """Return a NEW profile with extra evidence (used by the what-if simulator)."""
    all_ev = [e for s in profile.skills.values() for e in s.evidence] + list(extra)
    return build_profile(profile.student_id, all_ev, profile.branch, profile.meta)


def evidence_label(kind: str) -> str:
    return EVIDENCE_TYPES.get(kind, {}).get("label", kind)
