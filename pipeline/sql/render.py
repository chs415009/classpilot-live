"""Render pipeline/sql/*.sql templates with values from .env.

Replaces {{DATABASE}} and {{WAREHOUSE}} with PIPELINE_SNOWFLAKE_DATABASE and
PIPELINE_SNOWFLAKE_WAREHOUSE, and writes outputs/pipeline/sql/pipeline_setup.sql
(all files in order) to paste into a Snowsight worksheet. Runs nothing in Snowflake.

Usage:  python pipeline/sql/render.py
"""
import os
import re
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

SQL_DIR = Path(__file__).resolve().parent
OUT = Path("outputs/pipeline/sql/pipeline_setup.sql")

values = {
    "DATABASE": os.getenv("PIPELINE_SNOWFLAKE_DATABASE", "CLASSPILOT_AI"),
    "WAREHOUSE": os.getenv("PIPELINE_SNOWFLAKE_WAREHOUSE", "CLASSPILOT_WH"),
}
for key, val in values.items():
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_$]*", val):
        raise SystemExit(f"{key} is not a plain identifier: {val!r}")

parts = []
for path in sorted(SQL_DIR.glob("[0-9][0-9]_*.sql")):
    text = path.read_text(encoding="utf-8")
    for key, val in values.items():
        text = text.replace("{{" + key + "}}", val)
    left = re.findall(r"\{\{\w+\}\}", text)
    if left:
        raise SystemExit(f"{path.name}: unknown placeholders {sorted(set(left))}")
    parts.append(f"-- ===== {path.name} =====\n{text}")

OUT.parent.mkdir(parents=True, exist_ok=True)
OUT.write_text("\n".join(parts), encoding="utf-8")
print(f"Wrote {OUT} ({len(parts)} files, database {values['DATABASE']})")
