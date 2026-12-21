"""API tests for the web interface: every endpoint the browser uses, including the skill-check flow."""
import pytest
from fastapi.testclient import TestClient

import skillgap.progress as progress
from server import main as srv

c = TestClient(srv.app)


@pytest.fixture(autouse=True)
def _tmp_progress(tmp_path, monkeypatch):
    monkeypatch.setattr(progress, "PROGRESS_DIR", tmp_path)
    import skillgap.progress
    monkeypatch.setattr(srv, "load_log", skillgap.progress.load_log)
    monkeypatch.setattr(srv, "save_log", skillgap.progress.save_log)
    monkeypatch.setattr(srv, "clear_log", skillgap.progress.clear_log)


def test_index_and_static():
    assert "SkillGap" in c.get("/").text
    for f in ["/static/js/app.js", "/static/js/student.js", "/static/css/app.css", "/static/vendor/marked.umd.js"]:
        assert c.get(f).status_code == 200, f


def test_meta():
    m = c.get("/api/meta").json()
    assert m["counts"]["students"] == 240 and len(m["roles"]) == 8 and m["counts"]["check_questions"] >= 300


def test_student_profile_and_analysis():
    p = c.get("/api/students/S-0009/profile").json()
    assert p["verified"] > 0 and p["documents"]["resume"] and len(p["fits"]) == 8
    a = c.post("/api/students/S-0009/analysis", json={"role_id": "data_analyst"}).json()
    assert round(a["readiness"]) == 44
    assert sum(a["counts"].values()) == len(a["rows"])
    assert a["roadmap"] and a["projects"] and a["checks"]["candidates"]
    assert all(not r["skill"].startswith("-") for r in a["rows"])
    pr = a["projection"]
    vals = [x["value"] for x in pr["steps"]]
    assert vals == sorted(vals) and round(pr["after_checks"]) == 61 and pr["n_unverified"] == 3
    assert all(c["gain"] is None or c["gain"] >= 0 for c in a["checks"]["candidates"])
    assert c.get("/api/students/nobody/profile").status_code == 404


def test_paste_a_job():
    a = c.post("/api/students/S-0009/analysis", json={"jd_text": "Requirements: Python, SQL.\nNice to have: Docker", "jd_title": "X"}).json()
    req = {s["skill"]: s["required"] for s in a["role"]["jd_skills"]}
    assert req == {"Python": True, "SQL": True, "Docker": False}
    assert c.post("/api/students/S-0009/analysis", json={"jd_text": "We like nice people."}).status_code == 422


def test_check_flow_never_leaks_answers_and_moves_readiness():
    before = c.post("/api/students/S-0009/analysis", json={"role_id": "data_analyst"}).json()["readiness"]
    q = c.post("/api/checks/start", json={"student": "S-0009", "skill_id": "excel"}).json()
    assert all("answer" not in x and "why" not in x for x in q["questions"])
    quiz = srv.QUIZZES[q["quiz_id"]]
    qs = srv.BANK.draw("excel", quiz["seed"])
    assert [x["question"] for x in q["questions"]] == [x.question for x in qs]
    r = c.post("/api/checks/submit", json={"quiz_id": q["quiz_id"], "answers": [x.answer for x in qs]}).json()
    assert r["result"]["passed"] and all(x["ok"] for x in r["review"])
    assert c.post("/api/checks/submit", json={"quiz_id": q["quiz_id"], "answers": [0] * 5}).status_code == 410
    a = c.post("/api/students/S-0009/analysis", json={"role_id": "data_analyst"}).json()
    assert round(a["readiness"]) == 52 and a["readiness"] > before and len(a["checks"]["journey"]) == 2
    assert c.post("/api/students/S-0009/checks/reset").json()["ok"]
    a = c.post("/api/students/S-0009/analysis", json={"role_id": "data_analyst"}).json()
    assert round(a["readiness"]) == 44


def test_whatif_passport_report():
    a = c.post("/api/students/S-0009/analysis", json={"role_id": "data_analyst"}).json()
    w = c.post("/api/students/S-0009/whatif", json={"role_id": "data_analyst", "project_ids": [a["projects"][0]["id"]]}).json()
    assert w["after"] > w["before"] and w["changes"]
    assert "Skill passport" in c.post("/api/students/S-0009/passport", json={"role_id": "data_analyst"}).text
    assert "# Skill-gap report" in c.post("/api/students/S-0009/report", json={"role_id": "data_analyst"}).text


def test_upload_docx_resume():
    with open(srv.DATA_DIR / "samples" / "Priya_Nair_fictional_resume.docx", "rb") as f:
        r = c.post("/api/students/upload", files={"resume": ("cv.docx", f)}, data={"branch": "CSE"}).json()
    p = c.get(f"/api/students/{r['key']}/profile").json()
    assert p["skills"] and p["branch"] == "CSE"
    assert c.post("/api/students/upload", data={"branch": ""}).status_code == 422


def test_industry_endpoints():
    r = c.get("/api/roles/embedded").json()
    assert r["skills"][0]["importance"] == 1.0
    sample = c.get("/api/meta").json()["sample_jds"]["embedded"]
    assert c.post("/api/jd/extract", json={"text": sample}).json()["skills"]
    o = c.get("/api/ontology").json()
    assert len(o["skills"]) == 94 and any(s["checkable"] for s in o["skills"])
    assert "models" in c.get("/api/llm/models").json()


def test_department_endpoints():
    d = c.get("/api/department").json()
    assert d["students"] == 240 and d["heatmap"]["values"] and d["top_gaps"]
    assert c.get("/api/department?branches=MECH&roles=devops").json()["suppressed"]
    cu = c.get("/api/department/curriculum?branch=CSE").json()
    assert cu["ranking"] and cu["rows"]
    w = c.post("/api/department/course-whatif", json={"branch": "CSE", "skill_ids": [x["skill_id"] for x in cu["ranking"][:3]]}).json()
    assert w["after"] > w["before"] and w["ready_after"] >= w["ready_before"]


def test_evaluation_gold_method(tmp_path, monkeypatch):
    e = c.get("/api/evaluation").json()
    assert {"jd_extraction", "students", "skill_checks"} <= set(e)
    monkeypatch.setattr(srv, "GOLD", tmp_path / "gold.csv")
    assert c.get("/api/gold").json()["count"] == 0
    assert c.post("/api/gold/add", json={"jd_id": "t1", "text": "Must know Python and SQL.", "skill_ids": ["python", "sql"]}).json()["count"] == 1
    assert c.post("/api/gold/add", json={"jd_id": "t2", "text": "x", "skill_ids": ["nope"]}).status_code == 422
    s = c.post("/api/gold/score").json()
    assert s["n_jds"] == 1 and s["systems"]
    assert "Method" in c.get("/api/method").text
