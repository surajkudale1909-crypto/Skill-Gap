"""Core behaviour tests: run with `pytest -q`."""
import pytest

from skillgap.evidence import resume_evidence, transcript_evidence
from skillgap.gap import analyze, classify
from skillgap.jd import extract_jd
from skillgap.ontology import Ontology
from skillgap.parsing import detect_education, split_sections
from skillgap.pipeline import load_world, profile_from_record
from skillgap.profile import build_profile
from skillgap.recommend import build_roadmap, recommend_projects, what_if


@pytest.fixture(scope="module")
def world():
    return load_world()


@pytest.fixture(scope="module")
def onto():
    return Ontology()


def ids(mentions):
    return {m.skill_id for m in mentions}


def test_ambiguous_aliases_need_list_context(onto):
    assert ids(onto.find_mentions("Languages: C, Python, Java")) == {"c", "python", "java"}
    assert "c" not in ids(onto.find_mentions("Work with C-level stakeholders"))
    assert "react" not in ids(onto.find_mentions("You should be able to react quickly to changes."))
    assert "react" in ids(onto.find_mentions("Frontend: React, Redux, HTML"))
    assert ids(onto.find_mentions("javascript")) == {"javascript"}  # 'java' must not fire inside 'javascript'


def test_fuzzy_normalisation(onto):
    assert onto.normalize("Power-BI")[0] == "power_bi"
    assert onto.normalize("Free RTOS")[0] == "rtos"
    assert onto.normalize("excellent teamwork") is None


def test_education_bug_from_ranker_is_fixed():
    assert detect_education("You will be responsible for testing") is None
    assert detect_education("B.Tech in Computer Science")["level"] == 2


def test_jd_required_vs_preferred_and_level(onto):
    jd = "Requirements:\n- Strong hands-on experience with Python.\n- Basic familiarity with Docker.\n" \
         "Preferred / Nice to have:\n- Experience with Kubernetes is a plus."
    r = {x.skill_id: x for x in extract_jd(jd, onto)}
    assert r["python"].required and r["python"].level == 3
    assert r["docker"].required and r["docker"].level == 1
    assert not r["kubernetes"].required


def test_section_aware_evidence(onto):
    text = "Technical Skills\nPython, Docker\nProjects\nChat app (2025) — github.com/x/chat\n- Built with Python and Flask"
    ev = resume_evidence(text, onto)
    kinds = {(e.skill_id, e.kind) for e in ev}
    assert ("python", "claim") in kinds and ("python", "project_repo") in kinds
    assert ("docker", "claim") in kinds
    git = [e for e in ev if e.skill_id == "git"]  # the URL itself is not matched; a linked repo gives basic Git credit
    assert len(git) == 1 and git[0].level == 1.5
    assert split_sections(text)[0] == ("skills", "Python, Docker")


def test_claim_only_skill_is_unverified(onto, world):
    ev = resume_evidence("Skills\nKubernetes, Docker", onto)
    prof = build_profile("t", ev)
    assert prof.get("kubernetes").claimed and not prof.get("kubernetes").demonstrated
    assert classify(0, True, False, 2) == "Unverified"
    rep = analyze(prof, world.roles["devops"], onto)
    st = {r.skill_id: r.status for r in rep.rows}
    assert st["kubernetes"] == "Unverified" and st["terraform"] == "Missing"


def test_transcript_grade_scales_level(world):
    csv_text = "code,name,grade\nCS204,Database Management Systems,O\nCS201,Data Structures,C"
    ev = {(e.skill_id, e.ref): e for e in transcript_evidence(csv_text, world.curriculum, world.onto)}
    assert ev[("sql", "CS204")].level > ev[("dsa", "CS201")].level


def test_end_to_end_report_roadmap_projects(world):
    rec = world.students[0]
    prof = profile_from_record(world, rec)
    role = world.roles[rec["target_role"]]
    rep = analyze(prof, role, world.onto)
    assert 0 <= rep.readiness <= 100 and rep.rows
    steps = build_roadmap(rep, prof, world.onto)
    pos = {s.skill_id: s.order for s in steps}
    for s in steps:  # prerequisites always come first
        for pre in world.onto.graph.predecessors(s.skill_id):
            if pre in pos:
                assert pos[pre] < pos[s.skill_id]
    recs = recommend_projects(rep, prof, role, world.onto, world.projects)
    if recs:
        assert recs[-1].readiness_after >= rep.readiness
        assert what_if(prof, role, world.onto, [r.project for r in recs]).readiness >= rep.readiness


def test_every_gap_has_explanation(world):
    rec = world.students[5]
    rep = analyze(profile_from_record(world, rec), world.roles[rec["target_role"]], world.onto)
    assert all("job descriptions" in r.explanation for r in rep.rows)
