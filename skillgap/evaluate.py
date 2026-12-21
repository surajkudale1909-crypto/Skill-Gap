"""Measurable evidence: every claim the platform makes is scored against known ground truth, with baselines.

Baseline = the approach of the team's original AI-Resume-Ranker: case-insensitive alias matching over the whole
text, every JD mention treated as required, a skill counts as 'present' if it is mentioned anywhere in the resume.
"""
from __future__ import annotations

import csv
import json
import math
from collections import Counter, defaultdict
from statistics import mean
from typing import Dict, List

import numpy as np
from scipy.stats import spearmanr

from . import GENERATED_DIR
from .gap import analyze, classify
from .jd import build_role_profiles, extract_jd
from .pipeline import World, collect_evidence, load_world, profile_from_record
from .profile import SkillState, StudentProfile
from .recommend import build_roadmap, recommend_projects
from .synth import VARIANTS


def prf(tp, fp, fn):
    p = tp / (tp + fp) if tp + fp else 0.0
    r = tp / (tp + fn) if tp + fn else 0.0
    f = 2 * p * r / (p + r) if p + r else 0.0
    return round(p, 3), round(r, 3), round(f, 3)


# ----------------------------------------------------------------------------- A. JD extraction
def eval_jd_extraction(world: World, jds=None, extra_systems: Dict[str, object] | None = None) -> dict:
    """extra_systems: name -> callable(text) -> List[JDRequirement] (e.g. the optional local-LLM extractors)."""
    jds = jds or world.jds
    systems = {
        "Naive baseline (original ranker style)": dict(naive=True),
        "Ontology + context rules": dict(use_fuzzy=False),
        "Ontology + context rules + fuzzy (ours)": dict(),
    }
    systems.update(extra_systems or {})
    res, examples = {}, {"false_positives": [], "false_negatives": []}
    for name, kw in systems.items():
        tp = fp = fn = 0
        type_ok = level_ok = level_near = n_tp = 0
        for jd in jds:
            reqs = kw(jd["text"]) if callable(kw) else extract_jd(jd["text"], world.onto, **kw)
            pred = {r.skill_id: r for r in reqs}
            gold = jd["gold"]
            for sid, r in pred.items():
                if sid in gold:
                    tp += 1
                    n_tp += 1
                    type_ok += r.required == gold[sid]["required"]
                    level_ok += r.level == gold[sid]["level"]
                    level_near += abs(r.level - gold[sid]["level"]) <= 1
                else:
                    fp += 1
                    if "ours" in name and len(examples["false_positives"]) < 6:
                        examples["false_positives"].append({"jd": jd["jd_id"], "skill": sid, "snippet": r.snippet})
            for sid in gold:
                if sid not in pred:
                    fn += 1
                    if "ours" in name and len(examples["false_negatives"]) < 6:
                        forms = world.onto.skills[sid].aliases + [v.lower() for v in VARIANTS.get(sid, [])]
                        line = next((l for l in jd["text"].replace(". ", ".\n").splitlines()
                                     if any(a in l.lower() for a in forms)), "(not found)")
                        examples["false_negatives"].append({"jd": jd["jd_id"], "skill": sid, "snippet": line[:140]})
        p, r, f = prf(tp, fp, fn)
        res[name] = {"precision": p, "recall": r, "f1": f, "required_vs_preferred_acc": round(type_ok / max(n_tp, 1), 3),
                     "level_exact_acc": round(level_ok / max(n_tp, 1), 3), "level_within1_acc": round(level_near / max(n_tp, 1), 3)}
    return {"systems": res, "examples": examples, "n_jds": len(jds)}


# ----------------------------------------------------------------------------- B. role profiles
def eval_role_profiles(world: World) -> dict:
    out = {}
    for role in world.role_catalog:
        rp = world.roles.get(role["id"])
        if not rp:
            continue
        true_imp = {s: p * (0.5 + 0.5 * q) for s, (p, q, _) in role["market"].items()}
        skills = sorted(set(true_imp) | set(rp.skills))
        a = [true_imp.get(s, 0) for s in skills]
        b = [rp.skills[s].importance if s in rp.skills else 0 for s in skills]
        rho = spearmanr(a, b).statistic
        top_true = {s for s, _ in sorted(true_imp.items(), key=lambda x: -x[1])[:10]}
        top_learned = {r.skill_id for r in rp.top(10)}
        out[rp.title] = {"spearman": round(float(rho), 3), "top10_overlap": len(top_true & top_learned) / 10, "n_jds": rp.n_jds}
    vals = list(out.values())
    return {"per_role": out, "mean_spearman": round(mean(v["spearman"] for v in vals), 3),
            "mean_top10_overlap": round(mean(v["top10_overlap"] for v in vals), 3)}


# ----------------------------------------------------------------------------- C-F. students
def truth_profile(rec: dict) -> StudentProfile:
    skills = {s: SkillState(s, lv, 1.0, False, True, []) for s, lv in rec["truth"]["levels"].items()}
    return StudentProfile(rec["student_id"] + "-truth", rec["branch"], skills)


def ndcg_at_k(ranked: List[str], rel: Dict[str, float], k: int = 5) -> float:
    dcg = sum(rel.get(s, 0) / math.log2(i + 2) for i, s in enumerate(ranked[:k]))
    ideal = sorted(rel.values(), reverse=True)[:k]
    idcg = sum(v / math.log2(i + 2) for i, v in enumerate(ideal))
    return dcg / idcg if idcg else 1.0


def eval_students(world: World, limit: int | None = None) -> dict:
    recs = world.students[:limit] if limit else world.students
    det = Counter()
    det_base = Counter()
    det_ctx = Counter()
    lvl_err = []
    padded_total = padded_caught = 0
    hidden_total = hidden_credited = 0
    title_fp = []
    ours_r, true_r, base_r = [], [], []
    ndcg_ours, ndcg_base, cover = [], [], []
    confusion = defaultdict(Counter)
    for rec in recs:
        role = world.roles[rec["target_role"]]
        truth = rec["truth"]["levels"]
        prof = profile_from_record(world, rec)
        naive_ev = collect_evidence(world, rec["resume_text"], use_context_rules=False)
        naive_has = {e.skill_id for e in naive_ev}
        ctx_has = {e.skill_id for e in collect_evidence(world, rec["resume_text"])}
        # detection (has the skill at >= level 1)
        for s in set(truth) | set(prof.skills) | naive_has:
            t = truth.get(s, 0) >= 1
            o = prof.get(s).demonstrated and prof.get(s).level >= 1
            b = s in naive_has
            det[(t, o)] += 1
            det_base[(t, b)] += 1
            det_ctx[(t, s in ctx_has)] += 1
            if o and prof.get(s).level > 0:
                lvl_err.append(abs(prof.get(s).level - truth.get(s, 0)))
            if o and not t and len(title_fp) < 5:
                ev = prof.get(s).evidence[0]
                title_fp.append({"student": rec["student_id"], "skill": s, "evidence": ev.snippet})
        rep = analyze(prof, role, world.onto)
        trep = analyze(truth_profile(rec), role, world.onto)
        row_status = {r.skill_id: r.status for r in rep.rows}
        for r in trep.rows:
            confusion[r.status][row_status[r.skill_id]] += 1
        for s in rec["truth"]["padded"]:
            if s in row_status:
                padded_total += 1
                padded_caught += row_status[s] in ("Unverified", "Missing")
        for s in rec["truth"]["hidden"]:
            if s in row_status:
                hidden_total += 1
                hidden_credited += row_status[s] in ("Strong", "Weak")
        # readiness validity
        ours_r.append(rep.readiness)
        true_r.append(trep.readiness)
        core = [r for r in role.top(100, 0.3)]
        base_r.append(100 * sum(r.skill_id in naive_has for r in core) / max(len(core), 1))
        # gap ranking
        rel = {r.skill_id: r.priority for r in trep.rows if r.status != "Strong"}
        ndcg_ours.append(ndcg_at_k([g.skill_id for g in rep.gaps()], rel))
        base_rank = [r.skill_id for r in sorted(role.top(100, 0.15), key=lambda r: -r.importance) if r.skill_id not in naive_has]
        ndcg_base.append(ndcg_at_k(base_rank, rel))
        # recommendation coverage of the true top-5 gaps
        top5 = [s for s, _ in sorted(rel.items(), key=lambda x: -x[1])[:5]]
        if top5:
            steps = {st.skill_id for st in build_roadmap(rep, prof, world.onto)}
            projs = {c[0] for pr in recommend_projects(rep, prof, role, world.onto, world.projects) for c in pr.covers}
            cover.append(len([s for s in top5 if s in steps | projs]) / len(top5))
    p, r, f = prf(det[(True, True)], det[(False, True)], det[(True, False)])
    pb, rb, fb = prf(det_base[(True, True)], det_base[(False, True)], det_base[(True, False)])
    pc, rc, fc = prf(det_ctx[(True, True)], det_ctx[(False, True)], det_ctx[(True, False)])
    statuses = ["Strong", "Weak", "Unverified", "Missing"]
    return {
        "n_students": len(recs),
        "skill_detection": {
            "Baseline: mentioned anywhere in resume (naive matching)": {"precision": pb, "recall": rb, "f1": fb},
            "Ours: mentioned anywhere in resume (context rules)": {"precision": pc, "recall": rc, "f1": fc},
            "Ours: VERIFIED by evidence (resume+transcript+GitHub, claims excluded)": {"precision": p, "recall": r, "f1": f}},
        "level_mae_on_demonstrated": round(float(np.mean(lvl_err)), 3) if lvl_err else None,
        "padded_claims": {"total": padded_total, "flagged_not_credited": padded_caught,
                          "catch_rate": round(padded_caught / max(padded_total, 1), 3), "baseline_catch_rate": 0.0},
        "hidden_skills": {"total": hidden_total, "credited": hidden_credited,
                          "credit_rate": round(hidden_credited / max(hidden_total, 1), 3)},
        "readiness_validity": {"spearman_ours_vs_truth": round(float(spearmanr(ours_r, true_r).statistic), 3),
                               "spearman_baseline_vs_truth": round(float(spearmanr(base_r, true_r).statistic), 3),
                               "mean_abs_error_ours": round(float(np.mean(np.abs(np.array(ours_r) - np.array(true_r)))), 1)},
        "gap_ranking_ndcg@5": {"ours": round(float(np.mean(ndcg_ours)), 3), "baseline": round(float(np.mean(ndcg_base)), 3)},
        "recommendation_coverage_of_true_top5_gaps": round(float(np.mean(cover)), 3) if cover else None,
        "status_confusion (rows=truth, cols=predicted)": {t: {p_: confusion[t][p_] for p_ in statuses} for t in statuses},
        "failure_examples": {"credited_but_not_truly_known": title_fp},
    }


# ----------------------------------------------------------------------------- G. 'Prove it' skill checks
def eval_skill_checks(world: World, limit: int | None = None, seed: int = 11) -> dict:
    """Simulate students taking skill checks, then re-score the platform against ground truth.

    Who takes a check: every Unverified role skill (including padded claims — a student gaming the system will try)
    and every Missing role skill the student truly knows at level >= 1.5 (real ability never written down).
    Answers come from an IRT-style response model driven by the student's TRUE level (see assess.p_correct); this is
    an assumption that must be calibrated with a real pilot.
    """
    import random
    from .assess import QuestionBank, check_evidence, length_guess_pass_rate, simulate_attempt
    from .profile import add_evidence

    bank = QuestionBank()
    rng = random.Random(seed)
    recs = world.students[:limit] if limit else world.students
    hidden_tot = hidden_before = hidden_after = 0
    padded_tot = padded_cred_before = padded_cred_after = padded_any_before = padded_any_after = 0
    r_before, r_after, r_true = [], [], []
    attempts = passes = 0
    lvl_err = []
    pass_by_truth = defaultdict(lambda: [0, 0])  # bucket -> [passed, taken]
    for rec in recs:
        role = world.roles[rec["target_role"]]
        truth = rec["truth"]["levels"]
        prof = profile_from_record(world, rec)
        rep = analyze(prof, role, world.onto)
        status = {r.skill_id: r.status for r in rep.rows}
        cands = [r.skill_id for r in rep.rows if bank.has(r.skill_id) and
                 (r.status == "Unverified" or (r.status == "Missing" and truth.get(r.skill_id, 0) >= 1.5))]
        ev = []
        for sid in cands:
            tl = truth.get(sid, 0.0)
            res = simulate_attempt(bank, sid, tl, rng)
            attempts += 1
            bucket = "0 (does not know)" if tl < 0.5 else "0.5–1.5 (basic)" if tl < 1.5 else "1.5–2.5 (working)" \
                if tl < 2.5 else "≥ 2.5 (independent+)"
            pass_by_truth[bucket][1] += 1
            if res.passed:
                passes += 1
                pass_by_truth[bucket][0] += 1
                lvl_err.append(abs(res.level - min(tl, 2.5)))
            ev.append(check_evidence(res, world.onto.name(sid)))
        after = analyze(add_evidence(prof, ev), role, world.onto) if ev else rep
        status_after = {r.skill_id: r.status for r in after.rows}
        prof_after = add_evidence(prof, ev) if ev else prof
        for s in rec["truth"]["hidden"]:
            if s in status:
                hidden_tot += 1
                hidden_before += status[s] in ("Strong", "Weak")
                hidden_after += status_after[s] in ("Strong", "Weak")
        for s in rec["truth"]["padded"]:
            if s in status:
                padded_tot += 1
                padded_cred_before += status[s] in ("Strong", "Weak")
                padded_cred_after += status_after[s] in ("Strong", "Weak")
                # any readiness credit at all (Unverified claims earn 20% unless a check was failed)
                padded_any_before += status[s] != "Missing"
                padded_any_after += status_after[s] in ("Strong", "Weak") or (
                    status_after[s] == "Unverified" and not prof_after.get(s).failed_check)
        r_before.append(rep.readiness)
        r_after.append(after.readiness)
        r_true.append(analyze(truth_profile(rec), role, world.onto).readiness)
    order = ["0 (does not know)", "0.5–1.5 (basic)", "1.5–2.5 (working)", "≥ 2.5 (independent+)"]
    return {
        "n_students": len(recs), "bank_skills": len(bank.skills()),
        "bank_items": sum(len(bank.items[s]) for s in bank.skills()),
        "checks_taken": attempts, "checks_per_student": round(attempts / max(len(recs), 1), 2),
        "pass_rate": round(passes / max(attempts, 1), 3),
        "pass_rate_by_true_level": {b: {"taken": pass_by_truth[b][1],
                                        "pass_rate": round(pass_by_truth[b][0] / max(pass_by_truth[b][1], 1), 3)}
                                    for b in order if pass_by_truth[b][1]},
        "hidden_skills_credited": {"total": hidden_tot, "before": round(hidden_before / max(hidden_tot, 1), 3),
                                   "after": round(hidden_after / max(hidden_tot, 1), 3)},
        "padded_claims_wrongly_credited": {"total": padded_tot,
                                           "before": round(padded_cred_before / max(padded_tot, 1), 3),
                                           "after": round(padded_cred_after / max(padded_tot, 1), 3)},
        "padded_claims_earning_any_credit": {"total": padded_tot,
                                             "before": round(padded_any_before / max(padded_tot, 1), 3),
                                             "after": round(padded_any_after / max(padded_tot, 1), 3)},
        "readiness_spearman_vs_truth": {"before": round(float(spearmanr(r_before, r_true).statistic), 3),
                                        "after": round(float(spearmanr(r_after, r_true).statistic), 3)},
        "readiness_mae_vs_truth": {"before": round(float(np.mean(np.abs(np.array(r_before) - np.array(r_true)))), 1),
                                   "after": round(float(np.mean(np.abs(np.array(r_after) - np.array(r_true)))), 1)},
        "mean_readiness_gain": round(float(np.mean(np.array(r_after) - np.array(r_before))), 1),
        "level_mae_passed_checks (vs true level capped at 2.5)": round(float(np.mean(lvl_err)), 3) if lvl_err else None,
        "gaming_length_guess": length_guess_pass_rate(bank),
        "response_model": "P(correct) = 0.25 + 0.75 / (1 + exp(-2 (true_level - difficulty + 0.3))) — assumption",
    }


# ----------------------------------------------------------------------------- gold set for REAL JDs
def eval_gold_csv(world: World, path, llm_model: str | None = None) -> dict:
    """CSV with columns: jd_id,text,skills  (skills = ';'-separated ontology ids, hand-labelled).
    With llm_model set (and Ollama running), the LLM-only and hybrid extractors are scored too."""
    jds = []
    with open(path, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            ids = [s.strip() for s in (row.get("skills") or "").split(";") if s.strip()]
            jds.append({"jd_id": row["jd_id"], "text": row["text"],
                        "gold": {s: {"required": True, "level": 2} for s in ids}})
    extra = {}
    if llm_model:
        from .llm import hybrid_extract, llm_extract_jd
        cache = {}

        def _llm(text):
            if text not in cache:
                cache[text] = llm_extract_jd(text, world.onto, llm_model)
            return cache[text]
        extra = {f"LLM only ({llm_model}, ontology-constrained, grounded)": lambda t: _llm(t).requirements,
                 f"Hybrid: rules + grounded LLM ({llm_model})": lambda t: hybrid_extract(t, world.onto, llm=_llm(t))}
    r = eval_jd_extraction(world, jds, extra)
    for v in r["systems"].values():  # type/level not labelled in the simple template
        v.pop("required_vs_preferred_acc", None)
        v.pop("level_exact_acc", None)
        v.pop("level_within1_acc", None)
    return r


def run_all(limit: int | None = None, save: bool = True) -> dict:
    world = load_world()
    out = {"jd_extraction": eval_jd_extraction(world), "role_profiles": eval_role_profiles(world),
           "students": eval_students(world, limit), "skill_checks": eval_skill_checks(world, limit)}
    if save:
        (GENERATED_DIR / "eval_results.json").write_text(json.dumps(out, indent=2))
    return out
