"""Document ingestion + section splitting.

Text extraction is adapted from the team's AI-Resume-Ranker (extract_pdf_text / extract_docx_text),
with the education-detection bug (bare alias "be" matched the English word "be") fixed.
"""
from __future__ import annotations

import io
import re
from typing import Dict, List, Optional, Tuple

SECTION_HEADERS: Dict[str, List[str]] = {
    "summary": ["summary", "objective", "career objective", "profile", "about me", "professional summary"],
    "skills": ["skills", "technical skills", "skill set", "skillset", "core competencies", "technologies",
               "tools", "tools & technologies", "technical proficiency", "key skills"],
    "projects": ["projects", "academic projects", "personal projects", "project experience", "major projects",
                 "key projects", "project work"],
    "experience": ["experience", "work experience", "internship", "internships", "professional experience",
                   "employment", "industrial training", "internship experience"],
    "certifications": ["certifications", "certificates", "certification", "courses & certifications",
                       "licenses", "online courses"],
    "education": ["education", "academic background", "qualifications", "academics", "educational qualification"],
    "coursework": ["coursework", "relevant coursework", "subjects"],
    "achievements": ["achievements", "hackathons", "awards", "extracurricular", "extra-curricular activities",
                     "activities", "competitions", "accomplishments", "positions of responsibility"],
}
_HEADER_LOOKUP = {h: sec for sec, hs in SECTION_HEADERS.items() for h in hs}


# ------------------------------------------------------------------ raw text extraction
def extract_pdf_text(data: bytes) -> str:
    try:
        import fitz  # PyMuPDF
    except ImportError as e:  # pragma: no cover
        raise RuntimeError("PyMuPDF is required for PDF resumes: pip install PyMuPDF") from e
    text = []
    with fitz.open(stream=data, filetype="pdf") as pdf:
        for page in pdf:
            text.append(page.get_text())
    return "\n".join(text)


def extract_docx_text(data: bytes) -> str:
    from docx import Document

    doc = Document(io.BytesIO(data))
    parts = [p.text for p in doc.paragraphs]
    for table in doc.tables:  # many resume templates put skills in tables
        for row in table.rows:
            parts.append(" | ".join(c.text for c in row.cells))
    return "\n".join(parts)


def extract_text(filename: str, data: bytes) -> str:
    name = filename.lower()
    if name.endswith(".pdf"):
        return extract_pdf_text(data)
    if name.endswith(".docx"):
        return extract_docx_text(data)
    return data.decode("utf-8", errors="ignore")


# ------------------------------------------------------------------ sections
def _header_of(line: str) -> Optional[str]:
    s = re.sub(r"[^a-z&\- ]", "", line.strip().lower()).strip(" -")
    if not s or len(s.split()) > 5:
        return None
    return _HEADER_LOOKUP.get(s)


def split_sections(text: str) -> List[Tuple[str, str]]:
    """Split a resume into (section, line) pairs. Lines before any header are 'header'."""
    out: List[Tuple[str, str]] = []
    current = "header"
    for raw in text.splitlines():
        line = raw.rstrip()
        if not line.strip():
            continue
        sec = _header_of(line)
        if sec:
            current = sec
            continue
        out.append((current, line.strip()))
    return out


def group_blocks(pairs: List[Tuple[str, str]]) -> List[Tuple[str, List[str]]]:
    """Group consecutive lines into blocks (a project / an internship) — a block starts at a non-bullet line."""
    blocks: List[Tuple[str, List[str]]] = []
    for sec, line in pairs:
        is_bullet = bool(re.match(r"^\s*[-*•▪◦]\s+", line))
        if blocks and blocks[-1][0] == sec and (is_bullet or sec in ("skills", "coursework")):
            blocks[-1][1].append(line)
        else:
            blocks.append((sec, [line]))
    return blocks


# ------------------------------------------------------------------ education (fixed from ranker)
EDUCATION_LEVELS = [
    ("Ph.D.", 4, ["ph.d", "phd", "doctor of philosophy"]),
    ("Master's", 3, ["m.tech", "mtech", "m.e.", "master of technology", "master of engineering", "m.sc", "msc", "mca"]),
    ("Bachelor's", 2, ["b.tech", "btech", "b. tech", "b.e.", "b.e ", "bachelor of engineering", "bachelor of technology",
                       "b.sc", "bsc", "bca"]),
    ("Diploma", 1, ["diploma"]),
]
BRANCH_PATTERNS = {
    "CSE": ["computer science", "computer engineering", "information technology", "cse", "it engineering",
            "artificial intelligence", "data science"],
    "ECE": ["electronics", "ece", "e&tc", "entc", "electrical", "eee", "instrumentation"],
    "MECH": ["mechanical", "production engineering", "automobile"],
    "CIVIL": ["civil"],
}


def detect_education(text: str) -> Optional[dict]:
    low = " " + text.lower() + " "
    for label, level, pats in EDUCATION_LEVELS:
        for p in pats:
            if re.search(rf"(?<![a-z]){re.escape(p.strip())}(?![a-z])", low):
                return {"degree": label, "level": level}
    return None


def detect_branch(text: str) -> Optional[str]:
    low = text.lower()
    best, best_pos = None, 10 ** 9
    for br, pats in BRANCH_PATTERNS.items():
        for p in pats:
            m = re.search(rf"(?<![a-z]){re.escape(p)}(?![a-z])", low)
            if m and m.start() < best_pos:
                best, best_pos = br, m.start()
    return best


YEAR_RE = re.compile(r"\b(20[0-3]\d)\b")


def find_year(text: str) -> Optional[int]:
    years = [int(y) for y in YEAR_RE.findall(text)]
    return max(years) if years else None
