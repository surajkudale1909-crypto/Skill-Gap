"""Regenerate synthetic JDs + students and re-learn role profiles from the JD text.

    python scripts/build_data.py            # default: 40 JDs/role, 240 students
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from skillgap.pipeline import ensure_generated  # noqa: E402

if __name__ == "__main__":
    ensure_generated(force=True)
    print("Generated data/generated/{jds.jsonl, students.jsonl, role_profiles.json}")
