"""'Prove it' skill checks — turn an Unverified (or Missing) skill into demonstrated evidence.

A check is 5 multiple-choice items at three difficulty levels (1 basic · 2 working · 3 applied). Items and their options
are shuffled at every attempt. The difficulty-weighted score decides pass/fail and the level the check demonstrates:

    score = Σ difficulty of correct items / Σ difficulty of all items
    pass  ⇔ score ≥ PASS_SCORE (0.6)
    level = 1.5 + (score − 0.6) / 0.4 × 1.0      → 1.5 … 2.5

A check can show 'working' knowledge (≤ 2.5) but never 'independent' (3) or 'expert' (4) — those still need a project,
internship or repository. Retakes are allowed, but each retake lowers the trust weight of the evidence.
"""
from __future__ import annotations

import datetime as _dt
import json
import math
import random
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

from . import DATA_DIR
from .evidence import EVIDENCE_TYPES, Evidence

PASS_SCORE = 0.6
MIN_LEVEL, MAX_LEVEL = 1.5, 2.5
BASE_WEIGHT = EVIDENCE_TYPES["assessment"]["w"]
RETAKE_DECAY = 0.85          # trust multiplier per extra attempt
NOT_CHECKABLE = {"communication", "problem_solving"}   # need a human assessor (mock interview, viva)


@dataclass
class Question:
    id: str
    difficulty: int
    question: str
    options: List[str]
    answer: int
    why: str
    code: Optional[str] = None


@dataclass
class CheckResult:
    skill_id: str
    attempt: int
    n_items: int
    n_correct: int
    score: float                  # difficulty-weighted 0..1
    passed: bool
    level: float                  # 0 if failed
    weight: float
    taken_at: str
    item_results: List[dict] = field(default_factory=list)

    def to_dict(self):
        return asdict(self)


class QuestionBank:
    def __init__(self, path: Path | str | None = None):
        path = Path(path) if path else DATA_DIR / "assessments.json"
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        self.pass_score = float(raw.get("pass_score", PASS_SCORE))
        self.items: Dict[str, List[Question]] = {
            sid: [Question(q["id"], int(q["difficulty"]), q["question"], list(q["options"]), int(q["answer"]),
                           q.get("why", ""), q.get("code")) for q in qs]
            for sid, qs in raw["skills"].items()}

    def has(self, skill_id: str) -> bool:
        return skill_id in self.items and skill_id not in NOT_CHECKABLE

    def skills(self) -> List[str]:
        return sorted(s for s in self.items if s not in NOT_CHECKABLE)

    def draw(self, skill_id: str, seed: Optional[int] = None) -> List[Question]:
        """A fresh attempt: items in random order, options shuffled, answer index remapped."""
        rng = random.Random(seed)
        qs = list(self.items[skill_id])
        rng.shuffle(qs)
        out = []
        for q in qs:
            order = list(range(len(q.options)))
            rng.shuffle(order)
            out.append(Question(q.id, q.difficulty, q.question, [q.options[i] for i in order], order.index(q.answer),
                                q.why, q.code))
        return out


def score_answers(questions: List[Question], answers: List[Optional[int]]) -> tuple:
    tot = sum(q.difficulty for q in questions)
    got = sum(q.difficulty for q, a in zip(questions, answers) if a is not None and a == q.answer)
    return (got / tot if tot else 0.0), sum(1 for q, a in zip(questions, answers) if a == q.answer)


def score_to_level(score: float, pass_score: float = PASS_SCORE) -> float:
    if score < pass_score:
        return 0.0
    return round(MIN_LEVEL + (score - pass_score) / max(1e-9, 1 - pass_score) * (MAX_LEVEL - MIN_LEVEL), 2)


def grade(skill_id: str, questions: List[Question], answers: List[Optional[int]], attempt: int = 1,
          pass_score: float = PASS_SCORE, today: Optional[_dt.date] = None) -> CheckResult:
    score, n_correct = score_answers(questions, answers)
    passed = score >= pass_score
    level = score_to_level(score, pass_score)
    weight = round(BASE_WEIGHT * RETAKE_DECAY ** max(0, attempt - 1), 3) if passed else 0.0
    items = [{"id": q.id, "difficulty": q.difficulty, "correct": a == q.answer} for q, a in zip(questions, answers)]
    return CheckResult(skill_id, attempt, len(questions), n_correct, round(score, 3), passed, level, weight,
                       (today or _dt.date.today()).isoformat(), items)


def check_evidence(result: CheckResult, skill_name: str = "") -> Evidence:
    """A passed check is demonstrated evidence. A failed one is recorded too: it cancels the 20% credit a bare
    self-claim earns, until the student passes a retake or shows other evidence."""
    year = int(result.taken_at[:4])
    if not result.passed:
        return Evidence(result.skill_id, "assessment_failed", "skill-check",
                        f"Did not pass the {skill_name or result.skill_id} skill check: {result.n_correct}/"
                        f"{result.n_items} correct, weighted score {result.score:.0%} ({result.taken_at})",
                        0.0, 0.0, year, f"check:{result.skill_id}:{result.attempt}")
    tries = "" if result.attempt == 1 else f", attempt {result.attempt}"
    snippet = (f"Passed the {skill_name or result.skill_id} skill check: {result.n_correct}/{result.n_items} correct, "
               f"difficulty-weighted score {result.score:.0%}{tries} ({result.taken_at})")
    return Evidence(result.skill_id, "assessment", "skill-check", snippet, result.level, result.weight, year,
                    f"check:{result.skill_id}:{result.attempt}")


# ----------------------------------------------------------------------------- simulation (for evaluation)
def p_correct(true_level: float, difficulty: int, n_options: int = 4, slope: float = 2.0, offset: float = 0.3) -> float:
    """Probability a student of a given true level answers an item correctly (IRT-style with guessing floor)."""
    g = 1.0 / n_options
    return g + (1 - g) / (1 + math.exp(-slope * (true_level - difficulty + offset)))


def simulate_attempt(bank: QuestionBank, skill_id: str, true_level: float, rng: random.Random) -> CheckResult:
    qs = bank.draw(skill_id, seed=rng.randrange(1 << 30))
    answers = []
    for q in qs:
        if rng.random() < p_correct(true_level, q.difficulty, len(q.options)):
            answers.append(q.answer)
        else:
            answers.append(rng.choice([i for i in range(len(q.options)) if i != q.answer]))
    return grade(skill_id, qs, answers, pass_score=bank.pass_score)


def length_guess_pass_rate(bank: QuestionBank) -> dict:
    """Gaming check: would 'always pick the longest / shortest option' pass any skill check?"""
    out = {}
    for strat in ("longest", "shortest"):
        passed = []
        for sid in bank.skills():
            qs = bank.items[sid]
            ans = [max(range(len(q.options)), key=lambda i: len(q.options[i])) if strat == "longest"
                   else min(range(len(q.options)), key=lambda i: len(q.options[i])) for q in qs]
            if score_answers(qs, ans)[0] >= bank.pass_score:
                passed.append(sid)
        out[strat] = {"skills_passed": len(passed), "of": len(bank.skills()), "which": passed}
    return out
