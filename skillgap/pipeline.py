"""One-stop loader used by the app, scripts and tests."""
from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from typing import Dict, List, Optional

from . import DATA_DIR, GENERATED_DIR
from .evidence import Evidence, github_evidence, load_curriculum, resume_evidence, transcript_evidence
from .jd import RoleProfile, build_role_profiles, load_profiles, save_profiles
from .ontology import Ontology
from .parsing import detect_branch
from .profile import StudentProfile, build_profile
from .recommend import load_projects
from .synth import generate_all, load_jsonl


@dataclass
class World:
    onto: Ontology
    curriculum: Dict[str, dict]
    projects: List[dict]
    role_catalog: List[dict]
    roles: Dict[str, RoleProfile]          # learned from JD text
    jds: List[dict]
    students: List[dict]

    def role_titles(self) -> Dict[str, str]:
        return {r["id"]: r["title"] for r in self.role_catalog}


def ensure_generated(force: bool = False) -> None:
    if force or not (GENERATED_DIR / "jds.jsonl").exists() or not (GENERATED_DIR / "students.jsonl").exists():
        generate_all()
    prof = GENERATED_DIR / "role_profiles.json"
    if force or not prof.exists():
        onto = Ontology()
        titles = {r["id"]: r["title"] for r in json.loads((DATA_DIR / "roles.json").read_text())["roles"]}
        save_profiles(build_role_profiles(load_jsonl(GENERATED_DIR / "jds.jsonl"), onto, titles), prof)


@lru_cache(maxsize=1)
def load_world() -> World:
    ensure_generated()
    onto = Ontology()
    return World(
        onto=onto,
        curriculum=load_curriculum(DATA_DIR / "curriculum.json"),
        projects=load_projects(DATA_DIR / "projects.json"),
        role_catalog=json.loads((DATA_DIR / "roles.json").read_text())["roles"],
        roles=load_profiles(GENERATED_DIR / "role_profiles.json"),
        jds=load_jsonl(GENERATED_DIR / "jds.jsonl"),
        students=load_jsonl(GENERATED_DIR / "students.jsonl"),
    )


def collect_evidence(world: World, resume_text: str = "", transcript_csv: str = "",
                     github: Optional[dict] = None, use_context_rules: bool = True) -> List[Evidence]:
    ev: List[Evidence] = []
    if resume_text:
        ev += resume_evidence(resume_text, world.onto, use_context_rules=use_context_rules)
    if transcript_csv:
        ev += transcript_evidence(transcript_csv, world.curriculum, world.onto)
    if github:
        ev += github_evidence(github, world.onto)
    return ev


def profile_from_inputs(world: World, student_id: str, resume_text: str = "", transcript_csv: str = "",
                        github: Optional[dict] = None, branch: Optional[str] = None) -> StudentProfile:
    ev = collect_evidence(world, resume_text, transcript_csv, github)
    if not branch and resume_text:
        branch = detect_branch(resume_text)
    return build_profile(student_id, ev, branch, {"has_resume": bool(resume_text), "has_transcript": bool(transcript_csv),
                                                  "has_github": bool(github)})


def profile_from_record(world: World, rec: dict) -> StudentProfile:
    return profile_from_inputs(world, rec["student_id"], rec["resume_text"], rec["transcript_csv"], rec.get("github"),
                               rec["branch"])
