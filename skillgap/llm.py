"""Optional LLM extractor for job descriptions — runs on a LOCAL model through Ollama (no data leaves the machine).

Design: the LLM may only answer with ontology ids, and every skill it proposes must come with a short quote that is
actually present in the JD ("grounding check"). Unknown ids and ungrounded quotes are dropped and counted, so
hallucinations are measured, not hidden. The hybrid extractor keeps every rule-based match and adds only the
grounded LLM extras — so it can catch paraphrases the rules miss without losing the rules' precision.

Enable: install Ollama (https://ollama.com), `ollama pull llama3.2` (or qwen2.5:7b, mistral, …), then pick the model
in the app. Nothing here is required for the rest of the platform.
"""
from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

from .jd import JDRequirement, extract_jd
from .ontology import Ontology

DEFAULT_HOST = os.environ.get("OLLAMA_HOST", "http://localhost:11434")
DEFAULT_MODEL = os.environ.get("SKILLGAP_LLM_MODEL", "llama3.2")


@dataclass
class LLMResult:
    requirements: List[JDRequirement]
    dropped_unknown_ids: List[str] = field(default_factory=list)
    dropped_ungrounded: List[str] = field(default_factory=list)
    seconds: float = 0.0
    raw: str = ""
    error: Optional[str] = None


def _post(url: str, payload: dict, timeout: float) -> dict:
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def list_models(host: str = DEFAULT_HOST, timeout: float = 1.5) -> List[str]:
    """Installed Ollama models, or [] when Ollama is not running."""
    try:
        with urllib.request.urlopen(f"{host}/api/tags", timeout=timeout) as r:
            return sorted(m["name"] for m in json.loads(r.read().decode()).get("models", []))
    except (urllib.error.URLError, OSError, ValueError, KeyError):
        return []


def build_prompt(text: str, onto: Ontology) -> str:
    catalog = "\n".join(f"{s.id}: {s.name}" for s in onto.skills.values())
    return (
        "You extract skill requirements from a job description.\n"
        "Use ONLY these skill ids (id: name):\n" + catalog + "\n\n"
        "Rules:\n"
        "- Include a skill only if the job description asks for it (not company boilerplate).\n"
        "- required = false if it is described as preferred / nice to have / a plus; otherwise true.\n"
        "- level: 1 = basic/familiarity, 2 = working experience, 3 = strong/expert.\n"
        "- quote: copy 2-8 words EXACTLY from the job description that show the requirement.\n"
        'Answer with JSON only: {"skills": [{"id": "...", "required": true, "level": 2, "quote": "..."}]}\n\n'
        "Job description:\n<<<\n" + text.strip() + "\n>>>"
    )


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9+#]+", " ", s.lower()).strip()


def parse_llm_output(raw: str, text: str, onto: Ontology) -> Tuple[List[JDRequirement], List[str], List[str]]:
    """Validate model output against the ontology and the JD text."""
    try:
        data = json.loads(raw)
    except ValueError:
        m = re.search(r"\{.*\}", raw, re.S)
        data = json.loads(m.group(0)) if m else {}
    items = data.get("skills", data if isinstance(data, list) else [])
    body = _norm(text)
    reqs, unknown, ungrounded, seen = [], [], [], set()
    for it in items if isinstance(items, list) else []:
        if not isinstance(it, dict):
            continue
        sid = str(it.get("id", "")).strip().lower()
        if sid not in onto.skills:
            unknown.append(sid)
            continue
        quote = str(it.get("quote", ""))
        if not quote or _norm(quote) not in body:
            ungrounded.append(sid)
            continue
        if sid in seen:
            continue
        seen.add(sid)
        try:
            level = float(it.get("level", 2))
        except (TypeError, ValueError):
            level = 2.0
        reqs.append(JDRequirement(sid, bool(it.get("required", True)), min(3.0, max(1.0, level)), quote[:160], "llm"))
    return reqs, unknown, ungrounded


def llm_extract_jd(text: str, onto: Ontology, model: str = DEFAULT_MODEL, host: str = DEFAULT_HOST,
                   timeout: float = 120.0) -> LLMResult:
    t0 = time.time()
    try:
        out = _post(f"{host}/api/generate", {"model": model, "prompt": build_prompt(text, onto), "stream": False,
                                             "format": "json", "options": {"temperature": 0}}, timeout)
    except (urllib.error.URLError, OSError, ValueError) as e:
        return LLMResult([], error=f"Could not reach Ollama at {host} ({e}).", seconds=time.time() - t0)
    raw = out.get("response", "")
    reqs, unknown, ungrounded = parse_llm_output(raw, text, onto)
    return LLMResult(reqs, unknown, ungrounded, round(time.time() - t0, 1), raw)


def hybrid_extract(text: str, onto: Ontology, model: str = DEFAULT_MODEL, host: str = DEFAULT_HOST,
                   llm: Optional[LLMResult] = None) -> List[JDRequirement]:
    """Rules first; grounded LLM matches are added only for skills the rules did not find."""
    rules = extract_jd(text, onto)
    have = {r.skill_id for r in rules}
    llm = llm or llm_extract_jd(text, onto, model, host)
    return rules + [r for r in llm.requirements if r.skill_id not in have]
