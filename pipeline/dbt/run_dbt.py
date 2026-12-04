"""Run dbt for the pipeline with settings from .env (dbt itself does not read .env).

Usage (from the repo root):
    python pipeline/dbt/run_dbt.py build      # models + tests (default)
    python pipeline/dbt/run_dbt.py debug      # check the connection
Target and log files go to outputs/pipeline/dbt/ (gitignored).
Exit code is dbt's (0 = success).
"""
import os
import subprocess
import sys
from pathlib import Path

from dotenv import load_dotenv

PROJECT_DIR = Path(__file__).resolve().parent
REPO_ROOT = PROJECT_DIR.parent.parent
OUT_DIR = REPO_ROOT / "outputs" / "pipeline" / "dbt"


def main() -> int:
    load_dotenv(REPO_ROOT / ".env")
    args = sys.argv[1:] or ["build"]
    command = [
        sys.executable, "-c", "from dbt.cli.main import cli; cli()",
        *args,
        "--project-dir", str(PROJECT_DIR),
        "--profiles-dir", str(PROJECT_DIR),
    ]
    # Target and log paths via environment variables: every dbt command accepts these,
    # while the --target-path flag only exists on some commands
    env = os.environ.copy()
    env["DBT_TARGET_PATH"] = str(OUT_DIR / "target")
    env["DBT_LOG_PATH"] = str(OUT_DIR / "logs")
    # dbt State (dbt Labs cache service bundled with newer dbt-core) must stay off: it can
    # skip ("NO-OP") rebuilding GOLD after new sessions land in Bronze, and it wants a
    # browser login. dbt 1.12 has no --no-manage-state flag and ignores the project flag,
    # but honors this variable (the documented switch).
    env["DBT_ENGINE_MANAGE_STATE"] = "false"
    # Run the dbt CLI in a child process so its output always reaches the console
    code = subprocess.call(command, env=env, cwd=REPO_ROOT)
    if code != 0:
        print(f"run_dbt: dbt exited with code {code}", file=sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main())
