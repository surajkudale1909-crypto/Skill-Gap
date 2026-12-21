"""Skill passport: a one-page, printable HTML summary of a student's VERIFIED skills and the evidence behind each.

Self-claims are listed separately and never presented as verified. A SHA-256 fingerprint of the content is printed
so a recipient can tell whether the page was edited after it was generated (it is not a signature).
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import html
import json
from typing import List, Optional

from .gap import GapReport
from .ontology import Ontology
from .profile import StudentProfile, evidence_label

LEVEL_WORD = {0: "none", 1: "basic", 2: "working", 3: "independent", 4: "expert"}


def _level_word(x: float) -> str:
    return LEVEL_WORD[int(min(4, max(0, round(x))))]


def build_passport_html(profile: StudentProfile, onto: Ontology, rep: Optional[GapReport] = None,
                        checks: Optional[List[dict]] = None, today: Optional[_dt.date] = None) -> str:
    today = today or _dt.date.today()
    checks = checks or []
    verified, claimed = [], []
    for sid, s in sorted(profile.skills.items(), key=lambda kv: (-kv[1].level, -kv[1].confidence)):
        if sid not in onto.skills:
            continue
        if s.demonstrated and s.level > 0:
            ev = [e for e in s.evidence if e.kind not in ("claim", "summary", "assessment_failed")][:2]
            verified.append({"skill": onto.name(sid), "area": onto.area(sid), "level": s.level,
                             "confidence": s.confidence,
                             "evidence": [f"{evidence_label(e.kind)} — {e.snippet}" for e in ev]})
        elif s.claimed:
            claimed.append(onto.name(sid) + (" (skill check not passed)" if s.failed_check else ""))
    payload = {"student": profile.student_id, "date": today.isoformat(), "verified": verified, "claimed": claimed,
               "role": rep.role_title if rep else None, "readiness": rep.readiness if rep else None,
               "checks": [{k: c[k] for k in ("skill_id", "passed", "score", "taken_at")} for c in checks]}
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
    e = html.escape

    rows = "".join(
        f"<tr><td><b>{e(v['skill'])}</b><div class='muted'>{e(v['area'])}</div></td>"
        f"<td><div class='bar'><span style='width:{v['level'] / 4 * 100:.0f}%'></span></div>"
        f"<div class='muted'>{v['level']:.1f}/4 · {_level_word(v['level'])} · confidence {v['confidence']:.2f}</div></td>"
        f"<td>{'<br>'.join(e(x) for x in v['evidence'])}</td></tr>" for v in verified) or \
        "<tr><td colspan='3' class='muted'>No verified skills yet.</td></tr>"
    check_rows = "".join(
        f"<li>{'✅ Passed' if c['passed'] else '✗ Not passed'} — {e(onto.name(c['skill_id']))} "
        f"({c['score']:.0%}, {e(c['taken_at'])})</li>" for c in checks)
    role_block = ""
    if rep:
        role_block = (f"<div class='kpi'><div><div class='muted'>Target role</div><b>{e(rep.role_title)}</b></div>"
                      f"<div><div class='muted'>Readiness</div><b>{rep.readiness:.0f}/100</b></div>"
                      f"<div><div class='muted'>Verified skills</div><b>{len(verified)}</b></div></div>")
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Skill passport — {e(profile.student_id)}</title>
<style>
 body{{font-family:Inter,"Segoe UI",Arial,sans-serif;color:#191919;max-width:860px;margin:32px auto;padding:0 24px;font-size:14px}}
 h1{{font-size:24px;margin:0}} h2{{font-size:16px;margin:28px 0 8px;border-bottom:1px solid #e7e7e7;padding-bottom:4px}}
 .muted{{color:#6b6b6b;font-size:12px}} table{{width:100%;border-collapse:collapse}}
 td{{vertical-align:top;padding:8px 6px;border-bottom:1px solid #f0f0f0}} td:first-child{{width:28%}} td:nth-child(2){{width:24%}}
 .bar{{background:#eef2f7;border-radius:4px;height:8px;margin:4px 0}} .bar span{{display:block;height:8px;border-radius:4px;background:#257de0}}
 .kpi{{display:flex;gap:40px;margin:16px 0;padding:12px 16px;background:#f6f8fb;border-radius:8px}}
 .kpi b{{font-size:18px}} ul{{padding-left:18px}} .foot{{margin-top:32px;font-size:11px;color:#6b6b6b}}
 @media print{{body{{margin:0}} .noprint{{display:none}}}}
</style></head><body>
<h1>Skill passport</h1>
<div class="muted">{e(profile.student_id)} · generated {today.isoformat()} by SkillGap · evidence-based, not self-reported</div>
{role_block}
<h2>Verified skills</h2>
<table>{rows}</table>
<h2>Skill checks taken</h2>
{('<ul>' + check_rows + '</ul>') if check_rows else '<div class="muted">None yet.</div>'}
<h2>Listed but not yet verified</h2>
<div>{e(', '.join(claimed)) or '<span class="muted">None.</span>'}</div>
<div class="foot">Levels: 0 none · 1 basic · 2 working · 3 independent · 4 expert. A skill counts as verified only when backed by
a project, repository, internship, course grade, certification, hackathon or a passed skill check — a skills-list entry
alone never counts. Content fingerprint (SHA-256): <code>{digest[:32]}…</code></div>
<p class="noprint muted">Tip: use your browser's Print → Save as PDF to get a PDF copy.</p>
</body></html>"""
