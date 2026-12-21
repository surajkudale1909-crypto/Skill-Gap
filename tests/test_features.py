"""Tests for the v0.2 features: Prove-it skill checks, paste-a-job, course what-if, LLM grounding, passport."""
import json
import random

import pytest

from skillgap.assess import (MAX_LEVEL, MIN_LEVEL, QuestionBank, check_evidence, grade, length_guess_pass_rate,
                             score_to_level, simulate_attempt)
from skillgap.gap import analyze
from skillgap.jd import role_from_jd
from skillgap.pipeline import load_world, profile_from_record
from skillgap.profile import add_evidence


@pytest.fixture(scope="module")
def world():
    return load_world()


@pytest.fixture(scope="module")
def bank():
    return QuestionBank()


def test_bank_is_well_formed(world, bank):
    assert len(bank.skills()) >= 60
    for sid, qs in bank.items.items():
        assert sid in world.onto.skills, sid
        assert len(qs) == 5
        assert sorted(q.difficulty for q in qs) == [1, 1, 2, 2, 3]
        for q in qs:
            assert len(q.options) == 4 and len(set(q.options)) == 4
            assert 0 <= q.answer < 4 and q.why


def test_draw_shuffles_but_keeps_the_right_answer(bank):
    a, b = bank.draw("python", seed=1), bank.draw("python", seed=2)
    orig = {q.id: q.options[q.answer] for q in bank.items["python"]}
    for draw in (a, b):
        for q in draw:
            assert q.options[q.answer] == orig[q.id]
    assert [q.id for q in a] != [q.id for q in b] or [q.options for q in a] != [q.options for q in b]


def test_grading_levels_and_retake_decay(bank):
    qs = bank.draw("sql", seed=3)
    perfect = grade("sql", qs, [q.answer for q in qs])
    assert perfect.passed and perfect.level == MAX_LEVEL and perfect.score == 1.0
    wrong = grade("sql", qs, [(q.answer + 1) % 4 for q in qs])
    assert not wrong.passed and wrong.level == 0 and wrong.weight == 0
    retake = grade("sql", qs, [q.answer for q in qs], attempt=3)
    assert retake.weight < perfect.weight
    assert score_to_level(0.6) == MIN_LEVEL and score_to_level(0.59) == 0


def test_length_guessing_never_passes(bank):
    g = length_guess_pass_rate(bank)
    assert g["longest"]["skills_passed"] == 0
    assert g["shortest"]["skills_passed"] == 0


def test_passed_check_turns_unverified_into_evidence(world, bank):
    rec = next(r for r in world.students
               if any(analyze(profile_from_record(world, r), world.roles[r["target_role"]], world.onto).by_status("Unverified")))
    prof = profile_from_record(world, rec)
    role = world.roles[rec["target_role"]]
    rep = analyze(prof, role, world.onto)
    target = next(g for g in rep.by_status("Unverified") if bank.has(g.skill_id))
    qs = bank.draw(target.skill_id, seed=0)
    ev = check_evidence(grade(target.skill_id, qs, [q.answer for q in qs]), target.name)
    after = analyze(add_evidence(prof, [ev]), role, world.onto)
    row = next(r for r in after.rows if r.skill_id == target.skill_id)
    assert row.status in ("Strong", "Weak")
    assert after.readiness > rep.readiness


def test_failed_check_removes_claim_credit(world, bank):
    for rec in world.students:
        prof = profile_from_record(world, rec)
        role = world.roles[rec["target_role"]]
        rep = analyze(prof, role, world.onto)
        u = [g for g in rep.by_status("Unverified") if bank.has(g.skill_id)]
        if u:
            break
    g = u[0]
    qs = bank.draw(g.skill_id, seed=0)
    ev = check_evidence(grade(g.skill_id, qs, [(q.answer + 1) % 4 for q in qs]), g.name)
    p2 = add_evidence(prof, [ev])
    assert p2.get(g.skill_id).failed_check
    after = analyze(p2, role, world.onto)
    assert next(r for r in after.rows if r.skill_id == g.skill_id).status == "Unverified"
    assert after.readiness < rep.readiness


def test_simulated_pass_rate_rises_with_true_level(bank):
    rng = random.Random(0)
    rate = lambda lv: sum(simulate_attempt(bank, "python", lv, rng).passed for _ in range(400)) / 400
    r0, r2, r3 = rate(0.0), rate(2.0), rate(3.0)
    assert r0 < 0.2 < r2 < r3 and r3 > 0.85


def test_role_from_pasted_jd(world):
    jd = ("Graduate Backend Engineer\nRequirements:\n- Strong Python and SQL\n- Experience with REST APIs\n"
          "Nice to have: Docker, Kubernetes")
    role = role_from_jd(jd, world.onto, "Backend @ Acme")
    assert {"python", "sql", "rest_api"} <= set(role.skills)
    assert role.skills["python"].importance == 1.0 and role.skills["python"].level == 3.0
    assert role.skills["docker"].importance == 0.6
    rep = analyze(profile_from_record(world, world.students[0]), role, world.onto)
    assert "This posting lists it" in rep.rows[0].explanation


def test_course_whatif_never_lowers_readiness(world):
    from skillgap.analytics import course_impact_summary, simulate_course
    ids = [s["student_id"] for s in world.students if s["branch"] == "CSE"][:20]
    profs = {s["student_id"]: profile_from_record(world, s) for s in world.students if s["student_id"] in ids}
    targets = {s["student_id"]: s["target_role"] for s in world.students}
    sim = simulate_course(profs, targets, world.roles, world.onto, {"docker": 2.0, "ci_cd": 2.0}, 0.8)
    assert (sim.gain >= -1e-9).all() and sim.gain.sum() > 0
    assert set(course_impact_summary(sim, 60).columns) >= {"before", "after", "ready_before", "ready_after"}


def test_llm_output_is_validated_and_grounded(world):
    from skillgap.llm import hybrid_extract, LLMResult, parse_llm_output
    jd = "We need someone who has built firmware for tiny chips and knows Python. Docker is a plus."
    raw = json.dumps({"skills": [
        {"id": "microcontrollers", "required": True, "level": 2, "quote": "built firmware for tiny chips"},
        {"id": "python", "required": True, "level": 2, "quote": "knows Python"},
        {"id": "docker", "required": False, "level": 1, "quote": "Docker is a plus"},
        {"id": "quantum_computing", "required": True, "level": 3, "quote": "knows Python"},   # not in ontology
        {"id": "kubernetes", "required": True, "level": 2, "quote": "Kubernetes clusters"},   # not in the text
    ]})
    reqs, unknown, ungrounded = parse_llm_output(raw, jd, world.onto)
    assert {r.skill_id for r in reqs} == {"microcontrollers", "python", "docker"}
    assert unknown == ["quantum_computing"] and ungrounded == ["kubernetes"]
    assert next(r for r in reqs if r.skill_id == "docker").required is False
    hyb = hybrid_extract(jd, world.onto, llm=LLMResult(reqs))
    assert "microcontrollers" in {r.skill_id for r in hyb}          # the paraphrase only the LLM caught


def test_progress_journey_and_passport(world, bank, tmp_path, monkeypatch):
    import skillgap.progress as progress
    from skillgap.passport import build_passport_html
    monkeypatch.setattr(progress, "PROGRESS_DIR", tmp_path)
    rec = world.students[3]
    prof = profile_from_record(world, rec)
    role = world.roles[rec["target_role"]]
    sid = next(s for s in bank.skills() if s in role.skills)
    qs = bank.draw(sid, seed=5)
    progress.save_log(rec["student_id"], [grade(sid, qs, [q.answer for q in qs]).to_dict()])
    log = progress.load_log(rec["student_id"])
    pts = progress.journey(prof, log, role, world.onto)
    assert len(pts) == 2 and pts[1]["event"] == "pass" and pts[1]["readiness"] >= pts[0]["readiness"]
    full = add_evidence(prof, progress.evidence_from_log(log, world.onto))
    html = build_passport_html(full, world.onto, analyze(full, role, world.onto), log)
    assert "Skill passport" in html and "Passed" in html and world.onto.name(sid) in html
