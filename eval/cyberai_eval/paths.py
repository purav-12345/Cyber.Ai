from pathlib import Path

EVAL_DIR = Path(__file__).resolve().parents[1]
DATA_DIR = EVAL_DIR / "data"
SYNTH_DIR = DATA_DIR / "synthetic"
ANSWERS_PATH = DATA_DIR / "answers" / "answers.jsonl"
REAL_DIR = DATA_DIR / "real"
REPORTS_DIR = EVAL_DIR / "reports"
