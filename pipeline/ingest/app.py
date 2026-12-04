"""ClassPilot pipeline ingest API.

Flow (agreed interface, section 2):
  Sai calls POST /ingest {"session_id": ...} when class ends  ->  202 + job_id
  This API pulls GET <agent>/sessions/<session_id>/export itself (server to server)
  404 from the agent = "no data", not a failure
  Unzip locally (Snowflake COPY cannot read .zip)
  PUT the files to @STG_INPUT/sessions/<session_id>/
  CALL LOAD_SESSION(<session_id>)  -> Bronze, idempotent per session_id
  dbt build (pipeline/dbt) as CLASSPILOT_PIPELINE_OWNER -> GOLD + REPORT, with tests
  The job is done only when dbt build passes; the REPORT views then show this session.
  If dbt build fails, it is retried once; if it fails again, the session is removed from
  Bronze (REMOVE_SESSION) and GOLD is rebuilt without it, so one bad session cannot block
  later ingests (if dbt also fails without it, the session is loaded back). Ingests run
  their Snowflake steps one at a time.

Talks to the agent service over HTTP only (no `import classpilot`).
Run:  uvicorn pipeline.ingest.app:app --port 8100
"""
import io
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import httpx
import snowflake.connector
from dotenv import load_dotenv
from fastapi import BackgroundTasks, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

load_dotenv()

AGENT_URL = os.getenv("PIPELINE_AGENT_URL", "http://localhost:8000").rstrip("/")
WORK_DIR = Path(os.getenv("PIPELINE_WORK_DIR", "outputs/pipeline")).resolve()
DATABASE = os.getenv("PIPELINE_SNOWFLAKE_DATABASE", "CLASSPILOT_AI")
if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_$]*", DATABASE):
    raise RuntimeError(f"PIPELINE_SNOWFLAKE_DATABASE is not a plain identifier: {DATABASE!r}")
STAGE = f"@{DATABASE}.BRONZE.STG_INPUT"
COUNT_KEYS = ("decisions", "questions", "polls", "trace_records")

# The API connects with its own role (CLASSPILOT_PIPELINE_ROLE), never an admin role
ROLE = os.getenv("PIPELINE_SNOWFLAKE_ROLE", "").strip().upper()
ADMIN_ROLES = {"ACCOUNTADMIN", "SECURITYADMIN", "USERADMIN", "SYSADMIN", "ORGADMIN"}
if ROLE in ADMIN_ROLES:
    raise RuntimeError(
        f"PIPELINE_SNOWFLAKE_ROLE={ROLE} is an admin role; use CLASSPILOT_PIPELINE_ROLE (pipeline/sql/05_grants.sql)"
    )
# Browser origins allowed to call this API (comma-separated); same defaults as the agent service
CORS_ORIGINS = [
    o.strip()
    for o in os.getenv("PIPELINE_CORS_ORIGINS", "http://localhost:3000,http://localhost:5173").split(",")
    if o.strip()
]

app = FastAPI(title="ClassPilot pipeline ingest")
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_methods=["GET", "POST"],
    allow_headers=["content-type"],
)

# In-memory job list: fine for development. A restart clears it.
JOBS: dict[str, dict] = {}
ACTIVE: dict[str, str] = {}  # session_id -> job_id of a job still running
LOCK = threading.Lock()
# dbt rebuilds GOLD/REPORT from all of Bronze, so the whole Snowflake sequence of an ingest
# (load Bronze, build, retry, quarantine, rebuild) runs one ingest at a time. Otherwise
# ingest B could build while ingest A's bad data is still in Bronze and remove itself.
PIPELINE_LOCK = threading.Lock()
RUN_DBT = Path(__file__).resolve().parent.parent / "dbt" / "run_dbt.py"
DBT_TIMEOUT_S = int(os.getenv("PIPELINE_DBT_TIMEOUT_S", "900"))


class IngestRequest(BaseModel):
    session_id: str


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


@app.post("/ingest", status_code=202)
def ingest(req: IngestRequest, background_tasks: BackgroundTasks) -> dict:
    """Start loading one class session. Returns at once with a job id (202).

    If the same session is already loading, the existing job is returned,
    so a double trigger never runs two loads at once.
    """
    session_id = req.session_id.strip()
    if not session_id or not all(c.isalnum() or c in "._-" for c in session_id):
        raise HTTPException(status_code=422, detail="session_id may contain only letters, digits, . _ -")
    with LOCK:
        if session_id in ACTIVE:
            return JOBS[ACTIVE[session_id]]
        job_id = f"job-{uuid.uuid4().hex[:8]}"
        JOBS[job_id] = {
            "job_id": job_id,
            "session_id": session_id,
            "status": "queued",  # queued | running | done | no_data | failed
            "detail": None,
            "created_at": _now(),
            "finished_at": None,
        }
        ACTIVE[session_id] = job_id
    background_tasks.add_task(run_ingest, job_id, session_id)
    return JOBS[job_id]


@app.get("/jobs/{job_id}")
def get_job(job_id: str) -> dict:
    """Check a job's progress."""
    if job_id not in JOBS:
        raise HTTPException(status_code=404, detail="unknown job_id")
    return JOBS[job_id]


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "agent_url": AGENT_URL, "cors_origins": CORS_ORIGINS}


def _snowflake_connect():
    """Key-pair auth as the pipeline service user; settings come from the gitignored .env."""
    if not ROLE:
        raise RuntimeError("PIPELINE_SNOWFLAKE_ROLE is not set (expected CLASSPILOT_PIPELINE_ROLE)")
    params = {
        "account": os.environ["PIPELINE_SNOWFLAKE_ACCOUNT"],
        "user": os.environ["PIPELINE_SNOWFLAKE_USER"],  # CLASSPILOT_PIPELINE_SVC
        "authenticator": "SNOWFLAKE_JWT",
        "private_key_file": os.environ["PIPELINE_SNOWFLAKE_PRIVATE_KEY_FILE"],
        "role": ROLE,
        "warehouse": os.getenv("PIPELINE_SNOWFLAKE_WAREHOUSE", "CLASSPILOT_WH"),
        "database": DATABASE,
    }
    passphrase = os.getenv("PIPELINE_SNOWFLAKE_PRIVATE_KEY_PASSPHRASE")
    if passphrase:
        params["private_key_file_pwd"] = passphrase
    return snowflake.connector.connect(**params)


def _file_url(path: Path) -> str:
    # Linux/Mac: file:///home/... ; Windows: file://C:/Users/...
    return "file://" + path.as_posix()


def load_into_snowflake(session_id: str, out_dir: Path, files: list[str]) -> str:
    """Upload the unzipped files to the stage, then run the idempotent loader."""
    conn = _snowflake_connect()
    try:
        cur = conn.cursor()
        target = f"{STAGE}/sessions/{session_id}/"
        # Clear this session's old files so a re-export fully replaces the previous one
        cur.execute(f"REMOVE {target}")
        for rel in files:
            sub = Path(rel).parent.as_posix()
            dest = target if sub in ("", ".") else f"{target}{sub}/"
            cur.execute(
                f"PUT '{_file_url(out_dir / rel)}' {dest} AUTO_COMPRESS=FALSE OVERWRITE=TRUE"
            )
        cur.execute(f"CALL {DATABASE}.BRONZE.LOAD_SESSION(%s)", (session_id,))
        result = cur.fetchone()[0]
        # LOAD_SESSION raises on errors; also refuse anything that is not a success message
        if not str(result).startswith("Loaded "):
            raise RuntimeError(f"LOAD_SESSION did not load: {result}")
        return result
    finally:
        conn.close()


def remove_session_from_bronze(session_id: str) -> str:
    """Quarantine a session: delete it from Bronze and its staged files.

    Used when dbt build fails after loading it, so one bad session cannot block every
    later build. The agent service can export the session again, so nothing is lost.
    """
    conn = _snowflake_connect()
    try:
        cur = conn.cursor()
        cur.execute(f"CALL {DATABASE}.BRONZE.REMOVE_SESSION(%s)", (session_id,))
        result = cur.fetchone()[0]
        cur.execute(f"REMOVE {STAGE}/sessions/{session_id}/")
        return result
    finally:
        conn.close()


def run_dbt_build() -> str:
    """Run `dbt build` (models + tests) as CLASSPILOT_PIPELINE_OWNER via pipeline/dbt/run_dbt.py.

    Raises if any model or test fails, so the job is marked failed.
    """
    proc = subprocess.run(
        [sys.executable, str(RUN_DBT), "build"],
        capture_output=True,
        text=True,
        timeout=DBT_TIMEOUT_S,
        env=os.environ.copy(),
    )
    lines = [line for line in (proc.stdout + proc.stderr).splitlines() if line.strip()]
    summary = next((line for line in reversed(lines) if "PASS=" in line), "")
    if proc.returncode != 0:
        tail = "\n".join(lines[-15:])
        raise RuntimeError(f"dbt build failed:\n{tail}")
    return summary.strip() or "dbt build passed"


def build_with_quarantine(session_id: str, out_dir: Path, files: list[str]) -> str:
    """dbt build after loading `session_id`; call with PIPELINE_LOCK held.

    1. Build. If it passes, done.
    2. If it fails, retry once with the session still in Bronze (transient failures such
       as a dropped connection or a timeout must not cost a good session).
    3. If the retry fails too, remove the session from Bronze and rebuild without it.
       - Rebuild passes: this session was the problem; it stays removed (quarantined).
       - Rebuild fails too: the problem is not this session; load it back into Bronze
         from the local unzipped files, so it is not lost.
    Raises in cases 3a and 3b, so the job is marked failed with the reason.
    """
    try:
        return run_dbt_build()
    except Exception:
        pass
    try:
        return f"{run_dbt_build()} (passed on retry)"
    except Exception as dbt_error:
        removed = remove_session_from_bronze(session_id)
        try:
            run_dbt_build()
        except Exception:
            load_into_snowflake(session_id, out_dir, files)
            raise RuntimeError(
                f"{dbt_error}\ndbt also fails without {session_id}: the problem is not this "
                "session, so it was loaded back into Bronze. Check the dbt output above."
            ) from dbt_error
        raise RuntimeError(
            f"{dbt_error}\n{removed} (quarantined). Rebuilt GOLD without it (dbt passed). "
            "Fix the export, then call /ingest again for this session."
        ) from dbt_error


def load_and_build(session_id: str, out_dir: Path, files: list[str]) -> tuple[str, str]:
    """Stage + load Bronze, then dbt build (with retry and quarantine), one ingest at a time."""
    with PIPELINE_LOCK:
        result = load_into_snowflake(session_id, out_dir, files)
        dbt_result = build_with_quarantine(session_id, out_dir, files)
    return result, dbt_result


def run_ingest(job_id: str, session_id: str) -> None:
    job = JOBS[job_id]
    job["status"] = "running"
    try:
        # 1. Pull the export from the agent service (server to server)
        resp = httpx.get(f"{AGENT_URL}/sessions/{session_id}/export", timeout=60)
        if resp.status_code == 404:
            # Agreed interface: 404 = no decisions for this session -> no data, not a failure
            job.update(status="no_data", detail="session has no decisions")
            return
        resp.raise_for_status()

        # 2. Unzip into outputs/pipeline/<session_id>/ (replaced on every run)
        out_dir = (WORK_DIR / session_id).resolve()
        if out_dir.exists():
            shutil.rmtree(out_dir)
        out_dir.mkdir(parents=True)
        with zipfile.ZipFile(io.BytesIO(resp.content)) as z:
            for member in z.infolist():  # refuse paths that escape the folder
                if not (out_dir / member.filename).resolve().is_relative_to(out_dir):
                    raise ValueError(f"unsafe path in zip: {member.filename}")
            z.extractall(out_dir)

        # 3. Sanity check against export.json
        export = json.loads((out_dir / "export.json").read_text(encoding="utf-8"))
        if export.get("session_id") != session_id:
            raise ValueError(f"export is for {export.get('session_id')}, not {session_id}")
        files = sorted(p.relative_to(out_dir).as_posix() for p in out_dir.rglob("*") if p.is_file())

        # 4-5. Stage + load Bronze (idempotent per session_id), then dbt build:
        #      GOLD + REPORT from Bronze with tests, retry once, quarantine only a
        #      session that is really the problem. One ingest at a time.
        result, dbt_result = load_and_build(session_id, out_dir, files)

        job.update(
            status="done",
            detail={
                "schema_version": export.get("schema_version"),
                # counts are top-level keys in export.json
                "counts": {k: export.get(k) for k in COUNT_KEYS},
                "files": files,
                "snowflake": result,
                "dbt": dbt_result,
            },
        )
    except Exception as exc:  # report any problem on the job instead of crashing
        job.update(status="failed", detail=f"{type(exc).__name__}: {exc}")
    finally:
        job["finished_at"] = _now()
        with LOCK:
            ACTIVE.pop(session_id, None)
