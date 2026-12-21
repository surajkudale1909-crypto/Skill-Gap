"""SkillGap — explainable engineering employability & skill-gap intelligence.

Pipeline:  JDs -> role profiles  |  resume/transcript/GitHub -> evidence -> student profile
           -> gap report (Strong / Weak / Unverified / Missing) -> roadmap + projects -> dashboards
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
GENERATED_DIR = DATA_DIR / "generated"

__version__ = "0.2.0"
