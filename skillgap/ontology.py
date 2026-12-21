"""Engineering skill ontology: skills, aliases, areas, prerequisite graph, fuzzy normalisation."""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

import networkx as nx

from . import DATA_DIR

# Characters that may NOT touch an alias for it to count as a whole-word match.
_WORD = r"a-z0-9+#"


@dataclass
class Skill:
    id: str
    name: str
    area: str
    domain: str
    aliases: List[str]
    cs_aliases: List[str] = field(default_factory=list)
    prereqs: List[str] = field(default_factory=list)
    effort: float = 3.0
    practice: str = ""
    ambiguous: bool = False


@dataclass
class Mention:
    skill_id: str
    alias: str
    start: int
    end: int
    method: str = "alias"  # alias | list-context | fuzzy
    score: float = 1.0


class Ontology:
    def __init__(self, path: Path | str | None = None):
        path = Path(path) if path else DATA_DIR / "ontology.json"
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        self.areas: Dict[str, str] = raw["areas"]
        self.skills: Dict[str, Skill] = {}
        for s in raw["skills"]:
            self.skills[s["id"]] = Skill(
                id=s["id"], name=s["name"], area=s["area"], domain=self.areas[s["area"]],
                aliases=_with_name([a.lower() for a in s.get("aliases", [])], s["name"],
                                   s.get("cs_aliases", []), bool(s.get("ambiguous"))),
                cs_aliases=s.get("cs_aliases", []), prereqs=s.get("prereqs", []),
                effort=float(s.get("effort", 3)), practice=s.get("practice", ""),
                ambiguous=bool(s.get("ambiguous", False)),
            )
        self.graph = nx.DiGraph()
        for sid, sk in self.skills.items():
            self.graph.add_node(sid)
            for p in sk.prereqs:
                self.graph.add_edge(p, sid)  # prerequisite -> skill
        if not nx.is_directed_acyclic_graph(self.graph):
            raise ValueError("Prerequisite graph has a cycle")
        self._compile()
        self._fuzzy = None

    # ------------------------------------------------------------------ matching
    def _compile(self):
        alias_items: List[Tuple[str, str]] = []
        for sid, sk in self.skills.items():
            for a in sk.aliases:
                alias_items.append((a, sid))
        # longest aliases first so "embedded c" wins over "c programming" style overlaps
        alias_items.sort(key=lambda x: -len(x[0]))
        self._alias_to_skill = {a: s for a, s in alias_items}
        self._alias_patterns = [
            (re.compile(rf"(?<![{_WORD}]){re.escape(a)}(?![{_WORD}])"), a, sid) for a, sid in alias_items
        ]
        # Case-sensitive short aliases ("C", "JS", "React") only count as items of a list:
        # "Languages: C, Python"  /  "proficiency in C and C++"   but NOT "C-level", "react quickly".
        self._cs_patterns = []
        for sid, sk in self.skills.items():
            for a in sk.cs_aliases:
                pat = re.compile(
                    rf"(?:(?<=^)|(?<=[\s,(/|:•;]))(?P<tok>{re.escape(a)})(?=\s*[,)/|;.]|\s+(?:and|or|&)\s|\s*$)",
                    re.MULTILINE,
                )
                self._cs_patterns.append((pat, a, sid))
        self._cs_prefix = re.compile(rf"(?:[,(/|:•;]\s*|\b(?:and|or|with|in|using|&)\s+|^\s*[-*•]?\s*)$", re.IGNORECASE)

    def find_mentions(self, text: str, use_context_rules: bool = True) -> List[Mention]:
        """Find ontology skills mentioned in text. Returns non-overlapping mentions (longest alias wins)."""
        low = text.lower()
        taken = [False] * (len(text) + 1)
        out: List[Mention] = []
        for pat, alias, sid in self._alias_patterns:
            for m in pat.finditer(low):
                if any(taken[m.start():m.end()]):
                    continue
                for i in range(m.start(), m.end()):
                    taken[i] = True
                out.append(Mention(sid, alias, m.start(), m.end(), "alias"))
        if use_context_rules:
            for pat, alias, sid in self._cs_patterns:
                for m in pat.finditer(text):
                    s, e = m.start("tok"), m.end("tok")
                    if any(taken[s:e]):
                        continue
                    line_start = text.rfind("\n", 0, s) + 1
                    if not self._cs_prefix.search(text[line_start:s]):
                        continue
                    for i in range(s, e):
                        taken[i] = True
                    out.append(Mention(sid, alias, s, e, "list-context"))
        else:  # naive baseline: case-insensitive, no context checks (mimics the original resume ranker)
            for sid, sk in self.skills.items():
                for a in sk.cs_aliases:
                    for m in re.finditer(rf"(?<![{_WORD}]){re.escape(a.lower())}(?![{_WORD}])", low):
                        if any(taken[m.start():m.end()]):
                            continue
                        out.append(Mention(sid, a, m.start(), m.end(), "naive"))
        out.sort(key=lambda m: m.start)
        return out

    # ------------------------------------------------------------- normalisation
    def _build_fuzzy(self):
        names, ids = [], []
        for sid, sk in self.skills.items():
            for a in set(sk.aliases + [sk.name.lower()]):
                names.append(a)
                ids.append(sid)
        backend = os.environ.get("SKILLGAP_EMBEDDINGS", "0") == "1"
        if backend:
            try:  # optional semantic backend (same model as the original resume ranker)
                from sentence_transformers import SentenceTransformer

                model = SentenceTransformer("all-MiniLM-L6-v2")
                mat = model.encode(names, normalize_embeddings=True)
                self._fuzzy = ("st", model, mat, names, ids)
                return
            except Exception:
                pass
        from sklearn.feature_extraction.text import TfidfVectorizer

        vec = TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 4))
        mat = vec.fit_transform([_squash(n) for n in names])
        self._fuzzy = ("tfidf", vec, mat, names, ids)

    def normalize(self, phrase: str, threshold: float = 0.78) -> Optional[Tuple[str, float, str]]:
        """Map a free-text skill phrase to an ontology id. Returns (skill_id, score, matched_alias) or None."""
        p = phrase.strip().lower().strip(" .;:-()")
        if not p:
            return None
        if p in self._alias_to_skill:
            return self._alias_to_skill[p], 1.0, p
        if self._fuzzy is None:
            self._build_fuzzy()
        kind, model, mat, names, ids = self._fuzzy
        if kind == "st":
            v = model.encode([p], normalize_embeddings=True)[0]
            sims = mat @ v
        else:
            from sklearn.metrics.pairwise import cosine_similarity

            sims = cosine_similarity(model.transform([_squash(p)]), mat)[0]
        i = int(sims.argmax())
        if sims[i] >= threshold:
            return ids[i], float(sims[i]), names[i]
        return None

    # ------------------------------------------------------------------- graph
    def prereq_closure(self, sid: str) -> List[str]:
        return list(nx.ancestors(self.graph, sid))

    def dependents(self, sid: str, within: Optional[Iterable[str]] = None) -> List[str]:
        d = nx.descendants(self.graph, sid)
        if within is not None:
            d = d & set(within)
        return sorted(d)

    def topo_order(self, ids: Iterable[str]) -> List[str]:
        sub = self.graph.subgraph(set(ids))
        return list(nx.lexicographical_topological_sort(sub))

    def name(self, sid: str) -> str:
        return self.skills[sid].name if sid in self.skills else sid

    def area(self, sid: str) -> str:
        return self.skills[sid].area if sid in self.skills else "Other"


def _with_name(aliases: List[str], name: str, cs_aliases: List[str], ambiguous: bool) -> List[str]:
    """The display name is also an alias ('Technical Communication', 'Data Structures & Algorithms') — except for
    short/ambiguous names like 'C' or 'React', which must only match in list context."""
    n = name.lower()
    if ambiguous or len(n) <= 2 or n in {c.lower() for c in cs_aliases}:
        return aliases
    extra = [n] + ([n.replace(" & ", " and ")] if " & " in n else [])
    return aliases + [e for e in extra if e not in aliases and " / " not in e]


def _squash(s: str) -> str:
    """Normalise punctuation/spacing so 'Power-BI', 'PowerBI', 'power bi' look alike to char n-grams."""
    s = s.lower()
    s = re.sub(r"[-_./]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return f" {s} | {s.replace(' ', '')} "


@lru_cache(maxsize=4)
def load_ontology(path: str | None = None) -> Ontology:
    return Ontology(path)
