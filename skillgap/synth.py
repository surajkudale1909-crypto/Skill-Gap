"""Synthetic, anonymised data with KNOWN ground truth.

Why synthetic: real resumes/JDs are personal or licensed data. Because we generate the artefacts FROM a hidden
ground truth (true skill levels, padded claims, hidden skills, JD labels), every output of the platform can be
scored. The generator deliberately injects realistic noise: alias variants ("Power-BI", "Free RTOS"),
distractor phrases ("react quickly", "C-level stakeholders"), padded skills lists, skills with no evidence, and
evidence that under-states true ability.
"""
from __future__ import annotations

import csv
import io
import json
import random
import re
from typing import Dict, List, Optional

from . import DATA_DIR, GENERATED_DIR
from .ontology import Ontology
from .profile import CURRENT_YEAR

VARIANTS = {
    "power_bi": ["Power-BI", "PowerBi"], "rtos": ["Free RTOS", "Free-RTOS"], "postgresql": ["Postgre SQL", "Postgres-SQL"],
    "tensorflow": ["Tensor Flow", "Tensorflow 2"], "spring_boot": ["Spring-Boot", "SpringBoot"], "solidworks": ["Solid-Works"],
    "autocad": ["Auto-CAD", "AutoCAD 2D"], "dsa": ["Data-Structures", "DS & Algo"], "embedded_c": ["Embedded-C"],
    "mlops": ["ML Ops", "ML-Ops"], "ci_cd": ["CI-CD pipelines", "CICD"], "kubernetes": ["Kubernates", "K8"],
    "nodejs": ["Node", "NodeJS"], "pytorch": ["Py-Torch"], "sklearn": ["Scikit"], "staad": ["Staad-Pro", "STAADPro"],
    "javascript": ["Java Script"], "mysql": ["My SQL"], "mongodb": ["Mongo"], "fastapi": ["Fast API"],
    "uvm": ["UVM methodology"], "systemverilog": [], "matlab": ["Mat-lab"], "excel": ["MS-Excel"], "gdt": ["GD and T"],
    "comm_protocols": ["I2C/SPI/UART protocols"], "genai": ["Gen AI", "GenAI"], "data_viz": ["data-visualisation"],
}
DISTRACTORS = [
    "You should be able to react quickly to changing priorities.",
    "You will work with C-level stakeholders and the R&D team.",
    "We expect candidates to go the extra mile for customers.",
    "Help spark new ideas within a fast-moving team.",
    "Our AI-first culture values ownership and curiosity.",
    "We follow a safe and inclusive workplace policy.",
    "Be a self-starter who can lead by example.",
    "Strong work ethic and a positive attitude.",
]
REQ_TEMPLATES = {
    3: ["Strong hands-on experience with {s}.", "Must have solid proficiency in {s}.", "Expert-level knowledge of {s} is required."],
    2: ["Experience with {s}.", "Working knowledge of {s} is required.", "{s} is a must.", "Should have used {s} in projects."],
    1: ["Basic familiarity with {s}.", "Exposure to {s} is required."],
}
PREF_TEMPLATES = [("Experience with {s} is a plus.", 2), ("Knowledge of {s} is preferred.", 2),
                  ("Familiarity with {s} would be an added advantage.", 1), ("{s} is good to have.", 2)]
LIST_TEMPLATES = {3: "Strong proficiency in {l}.", 2: "Hands-on experience with {l}.", 1: "Basic familiarity with {l}."}
CITIES = ["Pune", "Bengaluru", "Hyderabad", "Chennai", "Noida", "Mumbai", "Ahmedabad", "Kochi"]
BRANCH_NAMES = {"CSE": "Computer Science & Engineering", "ECE": "Electronics & Communication Engineering",
                "MECH": "Mechanical Engineering", "CIVIL": "Civil Engineering"}
ROLE_BY_BRANCH = {
    "CSE": [("backend_dev", 0.35), ("ml_engineer", 0.25), ("data_analyst", 0.2), ("devops", 0.15), ("embedded", 0.05)],
    "ECE": [("embedded", 0.35), ("vlsi", 0.3), ("ml_engineer", 0.1), ("data_analyst", 0.1), ("backend_dev", 0.15)],
    "MECH": [("mech_design", 0.8), ("data_analyst", 0.2)],
    "CIVIL": [("civil_structural", 0.85), ("data_analyst", 0.15)],
}
SKILL_LANG = {"python": "Python", "java": "Java", "c": "C", "cpp": "C++", "javascript": "JavaScript", "typescript": "TypeScript",
              "html_css": "HTML", "verilog": "SystemVerilog", "vhdl": "VHDL", "matlab": "MATLAB", "embedded_c": "C",
              "linux": "Shell", "docker": "Dockerfile", "terraform": "HCL"}
SKILL_DEP = {"pandas": "pandas", "numpy": "numpy", "sklearn": "scikit-learn", "pytorch": "torch", "tensorflow": "tensorflow",
             "django": "django", "flask": "flask", "fastapi": "fastapi", "react": "react", "nodejs": "express",
             "postgresql": "psycopg2", "mongodb": "pymongo", "cv": "opencv-python", "nlp": "transformers",
             "genai": "langchain", "mlops": "mlflow", "testing": "pytest", "aws": "boto3", "data_viz": "matplotlib",
             "spark": "pyspark"}


def _grade(gp: float) -> str:
    for cut, g in [(9.5, "O"), (8.5, "A+"), (7.5, "A"), (6.5, "B+"), (5.5, "B"), (5.0, "C")]:
        if gp >= cut:
            return g
    return "P"


GRADE_F = {"O": 1.0, "A+": 0.95, "A": 0.9, "B+": 0.8, "B": 0.7, "C": 0.55, "P": 0.4}


def _surface(onto: Ontology, sid: str, rng: random.Random, allow_variant=True) -> str:
    sk = onto.skills[sid]
    r = rng.random()
    if allow_variant and r < 0.15 and VARIANTS.get(sid):
        return rng.choice(VARIANTS[sid])
    if r < 0.25 and sk.cs_aliases:
        return rng.choice(sk.cs_aliases)
    if r < 0.6:
        return re.split(r" / | & ", sk.name)[0]
    a = rng.choice(sk.aliases)
    return a if not a.islower() else (a.upper() if len(a) <= 4 else a.title() if " " in a else a.capitalize())


# ----------------------------------------------------------------------------- JDs
def generate_jds(onto: Ontology, roles: List[dict], per_role: int = 40, seed: int = 7) -> List[dict]:
    rng = random.Random(seed)
    out = []
    for role in roles:
        for j in range(per_role):
            gold = {}
            req_lines, pref_lines = [], []
            items = []
            for sid, (p, preq, lvl) in role["market"].items():
                if rng.random() < p:
                    required = rng.random() < preq
                    level = int(min(3, max(1, lvl + rng.choice([0, 0, 0, -1, 1])))) if required else None
                    items.append((sid, required, level))
            rng.shuffle(items)
            # group some required skills of the same level into list sentences (exercise list-context matching)
            i = 0
            while i < len(items):
                sid, required, level = items[i]
                if required:
                    group = [items[i]]
                    k = i + 1
                    while k < len(items) and len(group) < 3 and items[k][1] and items[k][2] == level and rng.random() < 0.5:
                        group.append(items[k])
                        k += 1
                    if len(group) > 1:
                        names = [_surface(onto, g[0], rng, allow_variant=False) for g in group]
                        lst = ", ".join(names[:-1]) + " and " + names[-1]
                        req_lines.append(LIST_TEMPLATES[level].format(l=lst))
                        for g in group:
                            gold[g[0]] = {"required": True, "level": level}
                        i = k
                        continue
                    tpl = rng.choice(REQ_TEMPLATES[level])
                    req_lines.append(tpl.format(s=_surface(onto, sid, rng)))
                    gold[sid] = {"required": True, "level": level}
                else:
                    tpl, lv = rng.choice(PREF_TEMPLATES)
                    pref_lines.append(tpl.format(s=_surface(onto, sid, rng)))
                    gold[sid] = {"required": False, "level": lv}
                i += 1
            title = rng.choice(role["titles"])
            for m in onto.find_mentions(title):  # a skill named in the job title is a real requirement
                gold.setdefault(m.skill_id, {"required": True, "level": 2})
            dis = rng.sample(DISTRACTORS, 2)
            if rng.random() < 0.6:  # sectioned format
                text = (f"Job Title: {title}\nCompany: Company {chr(65 + j % 26)}{j} (synthetic)\nLocation: {rng.choice(CITIES)}\n\n"
                        f"About the role:\nWe are hiring a {title} to join our engineering team. {dis[0]}\n\n"
                        f"Responsibilities:\n- Build, test and maintain engineering deliverables with the team.\n- {dis[1]}\n\n"
                        "Requirements:\n" + "\n".join(f"- {l}" for l in req_lines) +
                        ("\n\nPreferred / Nice to have:\n" + "\n".join(f"- {l}" for l in pref_lines) if pref_lines else ""))
            else:  # free-text paragraph format
                body = req_lines + pref_lines
                rng.shuffle(body)
                text = f"{title} — Company {chr(65 + j % 26)}{j} (synthetic), {rng.choice(CITIES)}. {dis[0]} " + " ".join(body) + f" {dis[1]}"
            out.append({"jd_id": f"{role['id']}-{j:03d}", "role_id": role["id"], "title": title, "text": text, "gold": gold})
    return out


# ----------------------------------------------------------------------------- students
def _pick(rng, weighted):
    r, acc = rng.random(), 0.0
    for v, w in weighted:
        acc += w
        if r < acc:
            return v
    return weighted[-1][0]


def generate_students(onto: Ontology, roles: List[dict], curriculum: List[dict], projects: List[dict],
                      n: int = 240, seed: int = 11) -> List[dict]:
    rng = random.Random(seed)
    role_by_id = {r["id"]: r for r in roles}
    mix = [("CSE", 0.38), ("ECE", 0.30), ("MECH", 0.16), ("CIVIL", 0.16)]
    students = []
    for i in range(n):
        sid_ = f"S-{i + 1:04d}"
        branch = _pick(rng, mix)
        role_id = _pick(rng, ROLE_BY_BRANCH[branch])
        market = role_by_id[role_id]["market"]
        ability = rng.gauss(0, 1)
        engage = rng.random()
        grad_year = CURRENT_YEAR + rng.choice([0, 1])
        truth: Dict[str, float] = {}
        course_skill: Dict[str, float] = {}
        transcript = []
        for c in curriculum:
            if c["branch"] not in (branch, "ALL"):
                continue
            gp = max(4.0, min(10.0, 7.0 + 1.3 * ability + rng.gauss(0, 1)))
            g = _grade(gp)
            transcript.append({"code": c["code"], "name": c["name"], "grade": g, "semester": c["sem"],
                               "year": grad_year - 4 + (c["sem"] + 1) // 2})
            for s, cap in c["skills"].items():
                lv = round(cap * GRADE_F[g] * rng.uniform(0.85, 1.1), 2)
                course_skill[s] = max(course_skill.get(s, 0), lv)
        truth.update(course_skill)
        for s, (p, _, lvl) in market.items():
            if rng.random() < min(0.95, p * (0.45 + 0.5 * engage + 0.15 * ability)):
                lv = max(1.0, min(4.0, round(rng.gauss(lvl - 0.2 + 0.4 * ability, 0.7) * 2) / 2))
                truth[s] = max(truth.get(s, 0), lv)
        for s in rng.sample(list(onto.skills), 2):
            truth[s] = max(truth.get(s, 0), rng.choice([1.0, 1.5, 2.0]))
        truth = {k: round(v, 2) for k, v in truth.items() if v >= 0.5}

        practiced = sorted([s for s, v in truth.items() if v >= 2 and course_skill.get(s, 0) < v - 0.4], key=lambda s: -truth[s])
        shown: Dict[str, str] = {}
        # projects
        proj_lines, repos = [], []
        n_proj = min(3, int(engage * 3.5 + rng.random()))
        cands = sorted(projects, key=lambda p: -sum(1 for s in p["skills"] if s in practiced) - rng.random())
        handle = f"stu{i + 1:04d}"
        for p in cands[:n_proj]:
            skills = [s for s in p["skills"] if s in practiced][:4]
            if not skills:
                continue
            for s in skills:
                shown.setdefault(s, "project")
            has_repo = rng.random() < 0.6
            slug = p["id"].replace("_", "-")
            names = [_surface(onto, s, rng, allow_variant=False) for s in skills]
            line = f"{p['title']} ({rng.choice([CURRENT_YEAR - 1, CURRENT_YEAR])})"
            if has_repo:
                line += f" — github.com/{handle}/{slug}"
                truth["git"] = max(truth.get("git", 0), 1.5)  # world model: repo owners use Git
            proj_lines.append(line)
            proj_lines.append(f"- Built using {', '.join(names[:-1]) + ' and ' + names[-1] if len(names) > 1 else names[0]}.")
            if any(truth[s] >= 3 for s in skills) and rng.random() < 0.5:
                proj_lines.append("- Deployed and optimised the solution; benchmarked results against a baseline.")
            if has_repo:
                langs = {SKILL_LANG[s]: rng.randint(2000, 90000) for s in p["skills"] if s in SKILL_LANG and s in truth}
                deps = [SKILL_DEP[s] for s in p["skills"] if s in SKILL_DEP and s in truth]
                repos.append({"name": slug, "description": p["title"], "languages": langs, "topics": [],
                              "dependencies": deps, "pushed_year": CURRENT_YEAR, "fork": False, "stars": rng.randint(0, 8)})
        # internship
        intern_lines = []
        strong = [s for s in practiced if truth[s] >= 2.5]
        if strong and rng.random() < 0.15 + 0.35 * engage:
            skills = strong[:3]
            for s in skills:
                shown[s] = "internship"
            intern_lines = [f"{role_by_id[role_id]['title']} Intern — Company {chr(70 + i % 20)} (synthetic), {CURRENT_YEAR - 1}",
                            f"- Worked on {', '.join(_surface(onto, s, rng, False) for s in skills)} in a production team."]
        # certification / hackathon
        cert_lines, ach_lines = [], []
        rest = [s for s in practiced if s not in shown]
        if rest and rng.random() < 0.3:
            s = rest.pop(0)
            shown[s] = "certification"
            cert_lines.append(f"{onto.name(s)} Certification — Online learning platform ({CURRENT_YEAR - 1})")
        if rest and rng.random() < 0.25:
            s = rest.pop(0)
            shown[s] = "hackathon"
            ach_lines.append(f"Finalist, Inter-college Hackathon {CURRENT_YEAR - 1} — prototype built with {_surface(onto, s, rng, False)}")
        hidden = [s for s in practiced if s not in shown]  # real ability with no resume evidence
        # skills list (self-claims) with padding
        claimed = [s for s, v in truth.items() if v >= 1 and rng.random() < 0.8]
        padded = [s for s in market if s not in truth and rng.random() < 0.12][:3]
        skills_list = claimed + padded
        rng.shuffle(skills_list)
        dis = rng.sample(["Able to react quickly under pressure.", "Comfortable presenting to C-level audiences.",
                          "Quick learner and team player.", "Passionate about solving real-world problems."], 2)
        resume = "\n".join([
            f"Student {sid_} (synthetic persona)",
            "Summary",
            f"Final-year B.Tech {BRANCH_NAMES[branch]} student aiming for a {role_by_id[role_id]['title']} role. {' '.join(dis)}",
            "Education",
            f"B.Tech in {BRANCH_NAMES[branch]}, Institute of Technology (synthetic), {grad_year - 4}-{grad_year}",
            "Technical Skills",
            ", ".join(_surface(onto, s, rng, allow_variant=False) for s in skills_list) or "—",
            *(["Projects", *proj_lines] if proj_lines else []),
            *(["Internships", *intern_lines] if intern_lines else []),
            *(["Certifications", *cert_lines] if cert_lines else []),
            *(["Achievements", *ach_lines] if ach_lines else []),
        ])
        buf = io.StringIO()
        w = csv.DictWriter(buf, fieldnames=["code", "name", "grade", "semester", "year"])
        w.writeheader()
        w.writerows(transcript)
        github = None
        if repos and rng.random() < (0.85 if branch in ("CSE", "ECE") else 0.4):
            repos.append({"name": "awesome-list-fork", "description": "forked list", "languages": {"Markdown": 1},
                          "fork": True, "pushed_year": CURRENT_YEAR})
            github = {"username": handle, "repos": repos}
        students.append({
            "student_id": sid_, "branch": branch, "target_role": role_id, "grad_year": grad_year,
            "resume_text": resume, "transcript_csv": buf.getvalue(), "github": github,
            "truth": {"levels": truth, "padded": padded, "hidden": hidden, "shown": shown, "ability": round(ability, 2)},
        })
    return students


def generate_all(per_role: int = 40, n_students: int = 240, out_dir=None, seed: int = 7) -> dict:
    out_dir = out_dir or GENERATED_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    onto = Ontology()
    roles = json.loads((DATA_DIR / "roles.json").read_text())["roles"]
    curriculum = json.loads((DATA_DIR / "curriculum.json").read_text())["courses"]
    projects = json.loads((DATA_DIR / "projects.json").read_text())["projects"]
    jds = generate_jds(onto, roles, per_role, seed)
    students = generate_students(onto, roles, curriculum, projects, n_students, seed + 4)
    with open(out_dir / "jds.jsonl", "w", encoding="utf-8") as f:
        for jd in jds:
            f.write(json.dumps(jd) + "\n")
    with open(out_dir / "students.jsonl", "w", encoding="utf-8") as f:
        for s in students:
            f.write(json.dumps(s) + "\n")
    return {"jds": len(jds), "students": len(students)}


def load_jsonl(path) -> List[dict]:
    with open(path, encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]
