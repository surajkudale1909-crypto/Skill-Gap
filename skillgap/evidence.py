"""Evidence extraction: every skill the system believes a student has is backed by an Evidence record."""
from __future__ import annotations

import csv
import io
import json
import re
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass
from typing import Dict, List, Optional

from .ontology import Ontology
from .parsing import find_year, group_blocks, split_sections

# How much a piece of evidence should be trusted (w) and what proficiency level it typically shows.
# Levels: 0 none · 1 aware/basic · 2 working (can use with guidance) · 3 independent · 4 expert
EVIDENCE_TYPES: Dict[str, dict] = {
    "internship":   {"w": 0.85, "level": 3.0, "label": "Internship / work experience"},
    "project_repo": {"w": 0.75, "level": 2.5, "label": "Project with public repository"},
    "repo":         {"w": 0.60, "level": 2.0, "label": "GitHub repository (code)"},
    "project":      {"w": 0.55, "level": 2.0, "label": "Project (no link)"},
    "certification": {"w": 0.55, "level": 2.0, "label": "Certification"},
    "hackathon":    {"w": 0.50, "level": 2.0, "label": "Hackathon / competition"},
    "course":       {"w": 0.35, "level": None, "label": "Course (transcript grade)"},
    "assessment":   {"w": 0.60, "level": 2.0, "label": "Passed skill check (Prove it)"},
    "assessment_failed": {"w": 0.0, "level": 0.0, "label": "Did not pass skill check"},
    "manual":       {"w": 0.40, "level": 2.0, "label": "Faculty-verified / manual entry"},
    "claim":        {"w": 0.15, "level": 0.0, "label": "Self-claim (skills list only)"},
    "summary":      {"w": 0.10, "level": 0.0, "label": "Mentioned in summary"},
}
DEMONSTRATED_KINDS = {k for k, v in EVIDENCE_TYPES.items() if v["level"] is None or v["level"] > 0}

SECTION_KIND = {
    "skills": "claim", "summary": "summary", "header": "summary", "projects": "project",
    "experience": "internship", "certifications": "certification", "achievements": "hackathon",
    "coursework": "claim", "education": "summary",
}
STRONG_CUES = re.compile(r"\b(led|architected|designed and deployed|deployed|production|optimi[sz]ed|scaled|"
                         r"published|mentored|owned|end-to-end|benchmarked)\b", re.I)
WEAK_CUES = re.compile(r"\b(basic|basics|familiar|beginner|exposure|introductory|currently learning|learning basics)\b", re.I)

URL_RE = re.compile(r"(https?://)?(www\.)?[a-z0-9-]+\.(com|org|io|co|in|dev)(/[^\s,;)]*)?", re.I)

GRADE_FACTOR = {"O": 1.0, "A+": 0.95, "A": 0.9, "B+": 0.8, "B": 0.7, "C+": 0.6, "C": 0.55, "D": 0.45,
                "P": 0.4, "E": 0.4, "F": 0.0, "FF": 0.0}


@dataclass
class Evidence:
    skill_id: str
    kind: str
    source: str           # resume | transcript | github | skill-check | manual | what-if
    snippet: str
    level: float          # proficiency level this evidence supports
    weight: float         # trust weight
    year: Optional[int] = None
    ref: str = ""         # course code / repo name / project title

    def to_dict(self):
        return asdict(self)


def _trim(s: str, n: int = 170) -> str:
    s = re.sub(r"\s+", " ", s).strip()
    return s if len(s) <= n else s[: n - 1] + "…"


# ----------------------------------------------------------------------------- resume
def resume_evidence(text: str, onto: Ontology, use_context_rules: bool = True) -> List[Evidence]:
    """Section-aware extraction: the SAME skill in 'Skills' vs 'Projects' produces different evidence."""
    out: List[Evidence] = []
    for sec, lines in group_blocks(split_sections(text)):
        block = "\n".join(lines)
        kind = SECTION_KIND.get(sec, "summary")
        if kind == "project" and re.search(r"github\.com|gitlab\.com|bitbucket\.org|kaggle\.com|huggingface\.co", block, re.I):
            kind = "project_repo"
        year = find_year(block)
        title = _trim(re.sub(r"^\s*[-*•▪◦]\s*", "", lines[0]), 80)
        seen = set()
        if kind == "project_repo" and "git" in onto.skills:  # a public repo is basic evidence of using Git
            seen.add("git")
            out.append(Evidence("git", "project_repo", "resume", _trim(title), 1.5, 0.5, year, ref=title))
        masked = URL_RE.sub(lambda u: " " * len(u.group(0)), block)  # 'github.com/...' is not the skill Git
        for m in onto.find_mentions(masked, use_context_rules=use_context_rules):
            if m.skill_id in seen:
                continue
            seen.add(m.skill_id)
            # the line containing the mention is the snippet
            ls = block.rfind("\n", 0, m.start) + 1
            le = block.find("\n", m.end)
            line = block[ls: le if le != -1 else len(block)]
            base = EVIDENCE_TYPES[kind]
            level = base["level"]
            if kind in DEMONSTRATED_KINDS and level:
                if STRONG_CUES.search(block):
                    level += 0.5
                if WEAK_CUES.search(line):
                    level -= 0.5
            snippet = f"listed under '{sec}'" if kind in ("claim", "summary") else _trim(line)
            out.append(Evidence(m.skill_id, kind, "resume", snippet, float(level or 0), base["w"], year,
                                ref=title if kind not in ("claim", "summary") else sec))
    return out


# ----------------------------------------------------------------------------- transcript
def load_curriculum(path) -> Dict[str, dict]:
    data = json.loads(open(path, encoding="utf-8").read())
    return {c["code"].upper(): c for c in data["courses"]}


def transcript_evidence(csv_text: str, curriculum: Dict[str, dict], onto: Ontology) -> List[Evidence]:
    """CSV columns: code,name,grade[,semester][,year]. Unknown codes are matched by course name."""
    out: List[Evidence] = []
    by_name = {c["name"].lower(): c for c in curriculum.values()}
    reader = csv.DictReader(io.StringIO(csv_text.strip()))
    for row in reader:
        row = {k.strip().lower(): (v or "").strip() for k, v in row.items() if k}
        course = curriculum.get(row.get("code", "").upper()) or by_name.get(row.get("name", "").lower())
        grade = row.get("grade", "").upper()
        factor = GRADE_FACTOR.get(grade)
        if factor is None:
            try:  # numeric grade point out of 10
                factor = max(0.0, min(1.0, float(grade) / 10))
            except ValueError:
                factor = 0.6
        year = int(row["year"]) if row.get("year", "").isdigit() else None
        if course is None:
            # unmapped course: still try to read skills from its name
            for m in onto.find_mentions(row.get("name", "")):
                out.append(Evidence(m.skill_id, "course", "transcript", f"{row.get('name')} — grade {grade}",
                                    round(1.5 * factor, 2), EVIDENCE_TYPES["course"]["w"] * factor, year, row.get("code", "")))
            continue
        if factor <= 0:
            continue
        for sid, cap in course["skills"].items():
            out.append(Evidence(sid, "course", "transcript", f"{course['code']} {course['name']} — grade {grade}",
                                round(cap * factor, 2), round(EVIDENCE_TYPES["course"]["w"] * (0.5 + 0.5 * factor), 3),
                                year, course["code"]))
    return out


# ----------------------------------------------------------------------------- GitHub
LANGUAGE_SKILL = {
    "python": "python", "jupyter notebook": "python", "java": "java", "c": "c", "c++": "cpp",
    "javascript": "javascript", "typescript": "typescript", "html": "html_css", "css": "html_css",
    "verilog": "verilog", "systemverilog": "verilog", "vhdl": "vhdl", "matlab": "matlab", "shell": "linux",
    "dockerfile": "docker", "hcl": "terraform", "kotlin": "java", "go": None, "r": "statistics",
}
# package names that are not ontology aliases on their own
DEPENDENCY_SKILL = {
    "react": "react", "react-dom": "react", "express": "nodejs", "torch": "pytorch", "torchvision": "pytorch",
    "keras": "tensorflow", "opencv-python": "cv", "psycopg2": "postgresql", "pymongo": "mongodb",
    "mongoose": "mongodb", "sqlalchemy": "sql", "matplotlib": "data_viz", "seaborn": "data_viz",
    "transformers": "nlp", "langchain": "genai", "openai": "genai", "anthropic": "genai", "mlflow": "mlops",
    "pytest": "testing", "jest": "testing", "boto3": "aws", "pyspark": "spark",
}


def github_evidence(summary: dict, onto: Ontology) -> List[Evidence]:
    """summary = {"username":..., "repos":[{"name","description","languages":{lang:bytes},"topics":[],
    "dependencies":[], "pushed_year":2025, "fork":false, "stars":0}]}"""
    out: List[Evidence] = []
    user = summary.get("username", "?")
    for repo in summary.get("repos", []):
        if repo.get("fork"):
            continue
        name = repo.get("name", "repo")
        year = repo.get("pushed_year")
        langs = repo.get("languages") or {}
        total = sum(langs.values()) or 1
        found: Dict[str, float] = {}
        for lang, nbytes in langs.items():
            sid = LANGUAGE_SKILL.get(lang.lower())
            share = nbytes / total
            if sid and share >= 0.05:
                found[sid] = max(found.get(sid, 0), 2.0 if share >= 0.25 else 1.5)
        for dep in repo.get("dependencies") or []:
            sid = DEPENDENCY_SKILL.get(dep.lower())
            if sid:
                found[sid] = max(found.get(sid, 0), 2.0)
        text = " ".join([repo.get("description") or "", " ".join(repo.get("topics") or []),
                         " ".join(repo.get("dependencies") or [])]).replace("-", " ")
        for m in onto.find_mentions(text):
            found[m.skill_id] = max(found.get(m.skill_id, 0), 2.0)
        bonus = 0.5 if (repo.get("stars", 0) >= 5 or repo.get("has_tests")) else 0.0
        for sid, lvl in found.items():
            out.append(Evidence(sid, "repo", "github", _trim(f"github.com/{user}/{name}: {repo.get('description') or ''}"),
                                lvl + bonus, EVIDENCE_TYPES["repo"]["w"], year, name))
    return out


def fetch_github_summary(username: str, max_repos: int = 12, timeout: float = 8.0) -> dict:
    """Live fetch of public repos (unauthenticated GitHub API: 60 requests/hour). Raises RuntimeError on failure."""
    def get(url):
        req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json", "User-Agent": "skillgap"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode())

    try:
        repos = get(f"https://api.github.com/users/{username}/repos?per_page=100&sort=pushed")
    except (urllib.error.URLError, TimeoutError, ValueError) as e:
        raise RuntimeError(f"Could not reach GitHub for '{username}': {e}") from e
    out = {"username": username, "repos": []}
    for r in [r for r in repos if not r.get("fork")][:max_repos]:
        try:
            langs = get(r["languages_url"])
        except Exception:
            langs = {r["language"]: 1} if r.get("language") else {}
        deps = []
        for fname in ("requirements.txt", "package.json"):
            try:
                url = f"https://raw.githubusercontent.com/{username}/{r['name']}/{r.get('default_branch', 'main')}/{fname}"
                with urllib.request.urlopen(url, timeout=timeout) as resp:
                    body = resp.read().decode(errors="ignore")
                if fname == "requirements.txt":
                    deps += [re.split(r"[<>=~!\[ ]", l.strip())[0] for l in body.splitlines() if l.strip() and not l.startswith("#")]
                else:
                    pj = json.loads(body)
                    deps += list((pj.get("dependencies") or {}).keys()) + list((pj.get("devDependencies") or {}).keys())
            except Exception:
                pass
        out["repos"].append({
            "name": r["name"], "description": r.get("description"), "languages": langs, "topics": r.get("topics", []),
            "dependencies": deps, "pushed_year": int((r.get("pushed_at") or "2000")[:4]), "fork": False,
            "stars": r.get("stargazers_count", 0),
        })
    return out
