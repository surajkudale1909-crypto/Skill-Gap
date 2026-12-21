# 📘 Method, assumptions, limitations & failure cases

## 1 · How the platform works

```
Job descriptions ──► skill extraction ──► role profiles (importance · required-share · expected level)
                                                                    │
Resume · transcript · GitHub ──► evidence records ──► student profile (level · confidence · evidence trail)
                                                                    │
                                                  gap engine ──► Strong / Weak / Unverified / Missing + priority
                                                                    │
                                   roadmap (prerequisite-ordered) · projects (set cover) · what-if · dashboards
                                                                    │
                         "Prove it" skill checks ──► new evidence ──┘  (a pass adds evidence; a fail removes claim credit)
```

| Capability (problem statement) | Where it lives | How |
|---|---|---|
| Industry skill extraction from JDs | `skillgap/jd.py` | Ontology alias matching → **context rules** for short/ambiguous names (C, React, JS only count inside a list) → **fuzzy normalisation** (character n-gram TF-IDF, optional sentence-transformers) for variants like "Power-BI". Each sentence is classified **required vs preferred** (section headers + cue words) and given an **expected level** (strong/expert → 3, experience → 2, familiarity/exposure → 1). |
| Engineering skill ontology | `data/ontology.json`, `skillgap/ontology.py` | 94 skills · 13 areas · 6 domains (Computing, Data & AI, Electronics, Mechanical, Civil, Professional) · prerequisite DAG · aliases · effort estimate · practice task per skill. |
| Evidence-based student profile | `skillgap/evidence.py`, `skillgap/profile.py` | Every skill is backed by evidence records. **Section-aware**: the same word in *Skills* (self-claim, trust 0.15) and in *Projects with a repo* (trust 0.75) is different evidence. Transcript grades scale the level a course can show. GitHub languages and dependencies count as code evidence. Level = strongest demonstrated evidence (+0.5 when ≥2 independent sources); confidence = noisy-OR of trust weights with recency decay. **A skills-list entry never raises the level.** |
| Target-role selection | `gap.role_fit` | Readiness is computed for every role. The top 3 are suggested, and the student chooses. |
| Skill-gap analysis & prioritisation | `skillgap/gap.py` | **Strong** (level within 0.25 of the requirement) · **Weak** (demonstrated but low → *strengthen*) · **Unverified** (claimed, no evidence → *demonstrate*) · **Missing** (→ *learn*). Priority = importance × gap/4 × (1 + 0.25 × role skills it unlocks) ÷ √weeks. Every row carries a plain-language explanation and its evidence trail. |
| Personalised learning recommendations | `recommend.build_roadmap` | Top gaps plus any undemonstrated prerequisites, in prerequisite order, scheduled by the student's hours per week. Each step has a concrete task and where to learn it. |
| Project / practical-experience recommendations | `recommend.recommend_projects` | Greedy **weighted set cover** over 34 project, internship, certification and hackathon templates: each pick closes the most importance-weighted gap per √week. The **what-if simulator** re-scores readiness as if chosen projects were completed. |
| Employability dashboard | `web/` (Student view) via `server/main.py` | Readiness ruler (now, plus where the next projects would land), evidence table, gap ledger (Learn · Strengthen · Prove · Keep) with an explanation and evidence trail for every skill, skill checks, readiness journey, roadmap timeline, project cards with what-if, skill passport and report downloads. |
| Department-level analytics | `skillgap/analytics.py` → Department | Readiness by branch × role, status mix, role × area heatmap, top cohort gaps (gap rate × importance), **curriculum-gap** view (industry-demanded skills the syllabus does not teach, or teaches below the expected level), and a **course what-if**: each untaught skill is simulated as a new course on its own and ranked by cohort readiness gain; the chosen set is then simulated together (students reaching readiness ≥ 60, per role). Groups under 5 students are suppressed. |
| **"Prove it" skill checks** (v0.2) | `skillgap/assess.py`, `data/assessments.json` | 360 multiple-choice items over 72 technical skills (5 per skill: difficulty 1, 1, 2, 2, 3). Items and options are reshuffled every attempt. Difficulty-weighted score ≥ 0.6 passes and becomes evidence at level 1.5–2.5 (trust 0.6, lowered ×0.85 per retake). A check can show *working* knowledge, never *independent* or *expert*. A **failed** check is recorded too: it cancels the 20% credit a bare self-claim earns. Soft skills are excluded (they need a human assessor). |
| Paste a specific job (v0.2) | `jd.role_from_jd` | One pasted posting becomes the target role: required skills weigh 1.0, preferred 0.6, expected level from the wording. Explanations quote the posting. |
| Progress & skill passport (v0.2) | `skillgap/progress.py`, `skillgap/passport.py` | Each student's check attempts are logged (`data/progress/`, git-ignored); the readiness journey is recomputed from the log, so it cannot drift from the profile. The passport is a printable one-page HTML of verified skills with their evidence, checks taken, and unverified claims listed separately, plus a SHA-256 content fingerprint. |
| Optional local LLM (v0.2) | `skillgap/llm.py` | Through Ollama (local; no data leaves the machine). The model may answer only with ontology ids, and must quote the JD for every skill; unknown ids and quotes not found in the text are **dropped and counted**. *Hybrid* = all rule matches + grounded LLM extras. Off unless Ollama is running. |

**Readiness** = Σ importance × credit ÷ Σ importance, where credit = min(1, level/required) × (0.6 + 0.4 × confidence) for demonstrated skills, 0.2 for unverified claims (0 once the student has failed that skill's check without passing it since), and 0 for missing skills.
It is a **preparedness indicator, not a placement prediction**.

## 2 · Data

All data is **synthetic and anonymised**. `skillgap/synth.py` generates it from a *hidden ground truth*:
- **320 JDs** (40 per role across 8 engineering roles in CSE, ECE, Mechanical and Civil), sampled from a per-role market distribution. They include sectioned and free-text formats, list sentences, variant spellings, and distractor phrases ("react quickly", "C-level stakeholders", "spark new ideas").
- **240 students**, each with a latent ability, true skill levels, a transcript from the curriculum, projects, internships, certifications and hackathons, GitHub summaries, **padded skills** (claimed but not known) and **hidden skills** (known but undocumented).

The platform never reads the hidden truth at runtime. Role profiles are re-learned from JD text. The truth is used only by `skillgap/evaluate.py`.

## 3 · Assumptions

1. JD wording reflects employer priorities: skills that are mentioned more often and more often required matter more.
2. Proficiency is a 0–4 scale (none · basic · working · independent · expert). Evidence types have fixed trust weights and typical levels (internship 3, project with repo 2.5, course = grade-scaled cap).
3. A course can evidence at most the level set in `curriculum.json`. The curriculum here is illustrative and should be replaced with the institute's real scheme.
4. Effort estimates (weeks to working level) are approximate expert guesses for a student studying about 8 h/week.
5. Recommended resources are search pointers ("search NPTEL/SWAYAM for …", official docs) plus a concrete practice task. We did not curate specific course URLs.
6. A student targets one role at a time. Department analytics use each student's chosen target role.
7. **Skill checks.** Passing 60% of a difficulty-weighted 5-item check is taken as evidence of working knowledge (level 1.5–2.5). The evaluation simulates test-takers with an IRT-style response model, P(correct) = 0.25 + 0.75 / (1 + e^(−2(true level − difficulty + 0.3))). Both the pass mark and the model are assumptions to calibrate in a pilot with real students.
8. **Course what-if.** Every student in the branch takes the new course and earns the chosen average grade; the course can raise a skill only up to its cap, exactly like a transcript entry.

## 4 · Limitations

- **Synthetic-data optimism.** The JD generator and the extractor share the same ontology, so synthetic extraction F1 (about 0.98) overstates real-world accuracy. Use the gold-set template (`data/gold/real_jds_template.csv`) to measure on hand-labelled real postings, and expect noticeably lower recall.
- **Rule-based extraction by default.** Deterministic, cheap and explainable, but paraphrases with no alias or trigger phrase ("you'll write firmware for tiny chips") are missed. The optional local-LLM / hybrid extractor targets exactly these; it has **not yet been scored on real JDs** — use the gold-set tool in the Evaluation view before claiming it helps.
- **Skill checks are small and unproctored.** 5 items per skill means a determined student can memorise them over retakes (each retake lowers trust, but does not block). A blind guesser passes ≈ 9–10% of single attempts. Production needs ≥ 15 items per skill drawn 5 at a time, or checks taken in an invigilated lab session. MCQs also test knowledge, not the ability to build something — which is why a check is capped at level 2.5.
- **The question bank was written for this prototype** and has not been reviewed by subject-matter faculty. Distractor lengths were balanced so "pick the longest option" passes 0/72 checks, but item difficulty has not been calibrated on real students.
- **Ontology coverage.** 94 skills is enough for a demo, not for production. Skills outside the ontology are invisible.
- **Level estimation is coarse.** Mean absolute error is about 0.5 levels on verified skills. Evidence usually *under-states* strong students: a project shows level 2.5 even if the student is at level 4.
- **Soft skills** (communication, problem solving) are poorly evidenced by documents.
- **GitHub** is only read if public. The unauthenticated API allows 60 requests/hour.

## 5 · Known failure cases (each shown in the Evaluation view)

| Failure | Example | Effect | Mitigation |
|---|---|---|---|
| **Undocumented real skills** | A student did hardware work offline and only lists it in *Skills* | Labelled *Unverified*. Without checks, only 55% of such skills get credit. | **Prove-it checks** raise this to 91% in simulation. Soft skills still need faculty verification ("manual" evidence, trust 0.4). |
| **Lucky guess on a skill check** | A student who does not know Docker passes its check by guessing | Credited at level ≈ 1.5 (Weak) — in simulation ~10% of checks taken on skills the student does not know | Retake decay; larger bank; invigilated checks for high-stakes use. Reported in the Evaluation view as "wrongly credited". |
| **Inline section headers in JDs** (fixed in v0.2) | "Nice to have: Docker, Kubernetes" on one line | v0.1 treated the line as a bare header and dropped both skills | Header detection now keeps the content after the colon (regression test added). |
| **Skills named in a project title but not used by the student** | "REST API with auth, tests and Docker" when the student never touched Docker | Over-credits the skill (the main source of truth-Missing → predicted-Strong errors) | Ask students to list their own contribution; down-weight title-only mentions. |
| **Variant spellings without a trigger phrase** | "CICD is a must", "K8 is a must" | Missed requirement | Add aliases as they appear; LLM extraction. |
| **Compound tokens** | "Postgres-SQL" matches both PostgreSQL and SQL | Extra skill | Longest-match rules for hyphenated compounds. |
| **Job titles that name skills** | "Java/Python Backend Engineer" | Counted as required | Usually correct, but may inflate importance. |
| **Inflated JD requirements** | "3+ years experience" in a graduate JD | Not modelled for students; experience-years are ignored on purpose | Report this to students as context, not as a gap. |
| **Branch detection** | A resume mentioning several branches | Wrong branch → wrong curriculum mapping | The student can override the branch in the UI. |

## 6 · Ethics & privacy

- Synthetic data only. Real deployment needs student consent and institute authorisation.
- Department views aggregate data and suppress groups smaller than 5 students.
- The system ranks **gaps, not students**. The original ranker's student-vs-student ranking is deliberately not used.
- The optional LLM runs locally through Ollama, so job descriptions and student data are never sent to a third-party API.
- Skill-check logs belong to the student: they can reset their history, and the passport lists unverified claims separately instead of hiding or inflating them.
- Every number is traceable to evidence, and a student can see (and challenge) why a skill was scored the way it was.
