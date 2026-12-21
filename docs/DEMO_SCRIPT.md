# 🎤 Demo script — 5 minutes, one student, one number that moves

**The story:** *S-0009*, a Mechanical student aiming for a **Data Analyst** role. They start at **44/100**. Two 10-minute skill checks take them to **57**, and the two projects SkillGap recommends take them to **88**. Every step is explained and backed by evidence.

> Before you present: run `python run.py` (it opens http://localhost:8000; the data builds on the first start), then open the **Prove it** tab and press **Clear history** if you rehearsed. The sun/moon button at the bottom left switches light and dark mode — dark looks great on a projector. Close other tabs. Zoom the browser to 90%.

---

## 0:00 – 0:30 · The problem (no app yet)

"Students know they're *not ready*, but not *why*. Placement predictors give a score with no explanation. Resume keyword matchers believe anything you type in your Skills section. We built a platform that answers the question in the problem statement: **what does this student need to learn — or demonstrate — to be ready?**"

## 0:30 – 1:30 · The overview (Student)

1. The app opens on **S-0009 · MECH · Data Analyst**. Point at the gauge: "**44** out of 100. The white tick is placement-ready at 60."
2. Read the headline: "**You're 16 points from placement-ready. Proving the 3 skills you already list could get you there.**" Point at the three tiles: *44 now → 61 → 95 with 3 projects*.
3. Scroll once: the **Readiness projection** chart, the **Quick wins** list (each check shows what it adds, e.g. Excel +7), the status donut and the coverage radar.
4. Open the **Skill gaps** tab: "Four columns — *Learn*, *Strengthen*, *Prove*, *Keep*." Click **Excel** in *Prove*: the drawer explains why it matters (82% of postings ask for it), shows *You 0.0 vs role needs 3.0*, and the evidence trail — only a skills-list claim.

## 1:30 – 2:45 · The moment: Prove it

1. In the drawer, click **Prove Excel now** (or the white **Prove Excel now (+7)** button in the overview).
2. Answer the 5 questions (key below; keys A–D work, then **Next question**, **Submit answers**).
3. Confetti, then the result card: "**44 → 52.** That claim is now evidence." Click **Back to dashboard**: the gauge, KPIs and projection have all moved, and the badge says *Up 7 points from your documents alone*.
4. Optional: **Prove Power BI now** from the hero → **57**.
5. One line on integrity: "The browser never sees the answers. Options reshuffle every attempt. Picking the longest answer passes 0 of 72 checks, and a failed check removes the claim's credit."

## 2:45 – 3:30 · What to do next (Plan tab)

1. **Roadmap** timeline: prerequisite-ordered, scheduled by hours per week (drag the slider to 12).
2. **Recommended projects**: each card shows where readiness lands (~77, ~88, ~94) and the skills it closes. Tick **Include in what-if** on two of them.
3. **Download passport** and open it for 3 seconds: verified skills only, with evidence.

**Optional (20 s):** at the top, switch to **A job posting**, paste a real posting and click **Analyse this posting**. "Same analysis, for the exact job you're applying to."

## 3:30 – 4:15 · For the department (Department)

1. Heatmap + top cohort gaps: "Where the whole cohort is weak, weighted by what industry wants."
2. Scroll to **What if CSE adds a course?** "We simulated every untaught skill as a new elective; the bars rank them. A course covering the top three — Pandas, Statistics, Python — lifts mean readiness by about 4 points and makes 8 more students placement-ready. That's an evidence-based input for the Board of Studies."

## 4:15 – 5:00 · Proof and honesty (Evaluation → Method)

1. "Every number is measured against hidden ground truth, with a baseline." Point at: readiness validity **0.81 vs 0.68**, gap ranking **0.85 vs 0.68**, padded skills caught **81% vs 0%**.
2. *Prove-it skill checks*: "Skill checks raise credit for real-but-undocumented skills from **55% to 91%**, and the length-guessing strategy passes 0 of 72."
3. Close on 📘 Method → *Known failure cases*. "We know where it breaks, and we've written it down."

---

## Answer key for the live checks (questions appear in random order)

**Excel**
- Adds A1 to A10 → `=SUM(A1:A10)`
- `$A$1` is… → an absolute reference
- Look up in the first column, return another column → VLOOKUP
- Summarise without formulas → PivotTable
- `=COUNTIFS(B:B,"North",C:C,">1000")` → region is North AND sales exceed 1000

**Power BI**
- Power Query is used to… → clean and transform data before modelling
- DAX is… → the formula language for measures
- A measure is… → computed at query time in the filter context
- A star schema has… → a fact table linked to dimension tables
- `CALCULATE([Total Sales], Region[Name] = "North")` → evaluates the measure with the filter set to North

---

## Likely judge questions — short answers

**"Where is the AI?"**
Four places: skill extraction from JDs (ontology + context rules + n-gram similarity), evidence-weighted proficiency estimation, priority ranking, and set-cover project recommendation. There's also an optional local LLM that may only answer with ontology ids and must quote the JD; we score it against rules on real labelled JDs rather than assume it's better.

**"Your F1 of 0.99 is on synthetic data — isn't that cheating?"**
Yes, it's optimistic, and we say so on the Evaluation page. We have [N] hand-labelled real postings: F1 there is [X]. *(Fill this in after labelling — see below.)* The synthetic set exists because only synthetic data has a known ground truth for student skills.

**"Can't students just Google the quiz answers?"**
For a few skills, yes. That's why a check proves at most level 2.5 (working), never independent or expert, and why retakes lose trust. In production, checks would run in an invigilated lab slot with a larger bank. A blind guesser passes about 1 in 10; we report that number.

**"How is this different from LinkedIn Skill Assessments / a resume scorer?"**
It is role-specific (learned from JDs), evidence-based (it reads projects, transcripts and repos, not just keywords), it separates *learn* from *demonstrate*, and it gives the department a curriculum view, not just individual scores.

**"Is the quiz secure?"**
The browser never receives the answers: questions are drawn on the server, graded on the server, and each check can be submitted only once.

**"Privacy?"**
All demo data is synthetic. Department views suppress groups under 5. The LLM option runs locally. Students own and can reset their check history.

**"What would you do with one more month?"**
Pilot with one class: calibrate the pass mark against faculty ratings, grow the bank to 15+ items per skill, and load the institute's real curriculum.

---

## Before the demo — checklist

- [ ] Label 30–50 real JDs in Evaluation → *Real job descriptions*, then click **Score the extractors** and put the real F1 on a slide.
- [ ] Replace `data/curriculum.json` with your institute's real course scheme, if you can.
- [ ] Run `python run.py --host 0.0.0.0` on the venue Wi-Fi and put `http://<laptop-ip>:8000` as a QR code on the last slide (see README).
- [ ] Rehearse once with a timer. Reset the check history afterwards.
