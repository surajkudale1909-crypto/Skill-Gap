"""Industry skill extraction from job descriptions + data-driven role profiles."""
from __future__ import annotations

import json
import re
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from statistics import mean
from typing import Dict, List, Optional

from .ontology import Ontology

PREFERRED_CUES = re.compile(r"\b(preferred|nice to have|nice-to-have|good to have|is a plus|a plus|bonus|desirable|"
                            r"added advantage|advantageous|optional|not mandatory|would be great|plus point)\b", re.I)
REQUIRED_CUES = re.compile(r"\b(must|required|mandatory|essential|should have|need to have|needs to have|"
                           r"minimum qualifications?|requirements?)\b", re.I)
PREF_HEADER = re.compile(r"^\s*(preferred|nice to have|good to have|bonus|desirable|preferred qualifications|"
                         r"good-to-have|additional skills)\b.*:?\s*$", re.I)
REQ_HEADER = re.compile(r"^\s*(requirements|required skills|must have|must-have|qualifications|minimum qualifications|"
                        r"what you need|skills required|eligibility)\b.*:?\s*$", re.I)
OTHER_HEADER = re.compile(r"^\s*(responsibilities|about (us|the role|the company)|what you will do|role overview|"
                          r"benefits|perks|why join us)\b.*:?\s*$", re.I)
LEVEL3 = re.compile(r"\b(strong|expert|expertise|proficient|proficiency|advanced|deep|hands-on|solid|excellent|"
                    r"in-depth|extensive|thorough)\b", re.I)
LEVEL1 = re.compile(r"\b(basic|familiar|familiarity|exposure|awareness|introductory|some knowledge|beginner)\b", re.I)
TRIGGER = re.compile(r"(?:experience (?:with|in|using)|knowledge (?:of|in)|proficien\w* (?:in|with)|familiarity with|"
                     r"expertise in|skills? in|hands-on (?:experience )?(?:with|in)|working knowledge of|"
                     r"understanding of|exposure to|worked with|tools? (?:like|such as)|such as|including)\s+"
                     r"([^.;:\n]+)", re.I)
FILLER = re.compile(r"\b(strong|solid|good|basic|working|deep|advanced|hands-on|excellent|the|any|one|at least|"
                    r"tools?|frameworks?|concepts?|technologies|platforms?|languages?|etc|is|are|a|an|plus)\b", re.I)


@dataclass
class JDRequirement:
    skill_id: str
    required: bool
    level: float
    snippet: str
    method: str  # alias | list-context | fuzzy


def _sentences(text: str):
    """Yield (sentence, section_state) with section_state in {req, pref, other, none}."""
    state = "none"
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        hit = None
        for pat, st_ in ((PREF_HEADER, "pref"), (REQ_HEADER, "req"), (OTHER_HEADER, "other")):
            if pat.match(line) and len(line) < 60:
                hit = st_
                break
        if hit:
            state = hit
            # inline header ("Nice to have: Docker, Kubernetes") — keep the content after the colon
            head, sep, rest = line.partition(":")
            if not (sep and rest.strip()):
                continue
            line = rest.strip()
        for s in re.split(r"(?<=[.;!?])\s+", line):
            if s.strip():
                yield s.strip(), state


def extract_jd(text: str, onto: Ontology, use_fuzzy: bool = True, use_context_rules: bool = True,
               naive: bool = False) -> List[JDRequirement]:
    """Extract skill requirements from one JD. naive=True mimics the original ranker (every mention required, level 2)."""
    found: Dict[str, JDRequirement] = {}
    for sent, state in _sentences(text):
        if naive:
            for m in onto.find_mentions(sent, use_context_rules=False):
                found.setdefault(m.skill_id, JDRequirement(m.skill_id, True, 2.0, sent[:160], "naive"))
            continue
        pref = bool(PREFERRED_CUES.search(sent)) or (state == "pref" and not re.search(r"\b(must|mandatory)\b", sent, re.I))
        required = not pref
        level = 3.0 if LEVEL3.search(sent) else 1.0 if LEVEL1.search(sent) else 2.0
        mentions = onto.find_mentions(sent, use_context_rules=use_context_rules)
        hits = [(m.skill_id, m.method) for m in mentions]
        if use_fuzzy:
            covered = [(m.start, m.end) for m in mentions]
            for tm in TRIGGER.finditer(sent):
                for piece in re.split(r",|/|\band\b|\bor\b|&|\(|\)", tm.group(1)):
                    p0 = piece.strip()
                    if not p0:
                        continue
                    pos = sent.find(p0, tm.start(1))
                    if any(not (pos + len(p0) <= s or pos >= e) for s, e in covered):
                        continue
                    p = FILLER.sub(" ", p0)
                    p = re.sub(r"\s+", " ", p).strip(" -")
                    if not p or len(p.split()) > 4:
                        continue
                    res = onto.normalize(p)
                    if res:
                        hits.append((res[0], "fuzzy"))
        for sid, method in hits:
            prev = found.get(sid)
            if prev is None:
                found[sid] = JDRequirement(sid, required, level, sent[:160], method)
            else:  # strongest statement wins
                prev.required = prev.required or required
                prev.level = max(prev.level, level)
    return list(found.values())


# ----------------------------------------------------------------------------- role profiles
@dataclass
class RoleSkill:
    skill_id: str
    freq: float          # share of JDs mentioning the skill
    req_share: float     # share of those mentions that are 'required'
    level: float         # typical expected proficiency
    importance: float    # 0..1, normalised within role
    examples: List[str] = field(default_factory=list)


@dataclass
class RoleProfile:
    role_id: str
    title: str
    n_jds: int
    skills: Dict[str, RoleSkill]

    def top(self, n: int = 50, min_importance: float = 0.0) -> List[RoleSkill]:
        rs = sorted(self.skills.values(), key=lambda r: -r.importance)
        return [r for r in rs if r.importance >= min_importance][:n]

    def to_dict(self):
        return {"role_id": self.role_id, "title": self.title, "n_jds": self.n_jds,
                "skills": {k: asdict(v) for k, v in self.skills.items()}}

    @staticmethod
    def from_dict(d):
        return RoleProfile(d["role_id"], d["title"], d["n_jds"], {k: RoleSkill(**v) for k, v in d["skills"].items()})


def build_role_profiles(jds: List[dict], onto: Ontology, titles: Optional[Dict[str, str]] = None,
                        min_freq: float = 0.12, **extract_kw) -> Dict[str, RoleProfile]:
    """jds: [{"role_id":..., "text":...}]. Importance = frequency x (0.5 + 0.5 x required-share), scaled to max 1."""
    by_role: Dict[str, List[List[JDRequirement]]] = defaultdict(list)
    for jd in jds:
        by_role[jd["role_id"]].append(extract_jd(jd["text"], onto, **extract_kw))
    profiles = {}
    for rid, reqs_list in by_role.items():
        n = len(reqs_list)
        agg = defaultdict(list)
        for reqs in reqs_list:
            for r in reqs:
                agg[r.skill_id].append(r)
        skills = {}
        for sid, rs in agg.items():
            freq = len(rs) / n
            if freq < min_freq:
                continue
            req_share = sum(r.required for r in rs) / len(rs)
            level = round(mean(r.level for r in rs) * 2) / 2
            skills[sid] = RoleSkill(sid, round(freq, 3), round(req_share, 3), level,
                                    freq * (0.5 + 0.5 * req_share), [r.snippet for r in rs[:3]])
        mx = max((s.importance for s in skills.values()), default=1) or 1
        for s in skills.values():
            s.importance = round(s.importance / mx, 3)
        profiles[rid] = RoleProfile(rid, (titles or {}).get(rid, rid), n, skills)
    return profiles


def save_profiles(profiles: Dict[str, RoleProfile], path):
    with open(path, "w", encoding="utf-8") as f:
        json.dump({k: v.to_dict() for k, v in profiles.items()}, f, indent=1)


def load_profiles(path) -> Dict[str, RoleProfile]:
    with open(path, encoding="utf-8") as f:
        return {k: RoleProfile.from_dict(v) for k, v in json.load(f).items()}


def role_from_jd(text: str, onto: Ontology, title: str = "This job posting", role_id: str = "custom_jd") -> RoleProfile:
    """Treat ONE pasted job posting as a target role: required skills weigh 1.0, preferred ones 0.6."""
    skills = {}
    for r in extract_jd(text, onto):
        skills[r.skill_id] = RoleSkill(r.skill_id, 1.0, 1.0 if r.required else 0.0, max(1.0, r.level),
                                       1.0 if r.required else 0.6, [r.snippet])
    return RoleProfile(role_id, title, 1, skills)
