# pipeline

Loads each class session's export from the agent service into Snowflake and exposes it
through three report views. Owner: Yaksha.

## Ingest API (for the front end)

Call it when a class ends, with the same `session_id` the agent service uses.

| Call | Returns |
|---|---|
| `POST /ingest` body `{"session_id": "session-001"}` | `202` + job: `{"job_id": "job-…", "status": "queued", …}` |
| `GET /jobs/<job_id>` | job with `status`: `queued`, `running`, `done`, `no_data`, `failed` |
| `GET /health` | `{"status": "ok", "agent_url": …, "cors_origins": […]}` |

- `done`: loaded and dbt build passed; `detail` has the export counts, the Bronze load
  message and the dbt summary.
- `no_data`: the agent service answered 404 (no decisions for that session). Not an error.
- `failed`: `detail` says why (including a failing dbt model or test). If dbt fails after
  a load, it is retried once (a transient failure keeps the session). If it fails again,
  the session is removed from Bronze and GOLD is rebuilt without it, so later ingests keep
  working; fix the export and call `/ingest` again. If dbt also fails without the session,
  the problem is elsewhere and the session is loaded back into Bronze.
- Ingests run their Snowflake steps (load, build, retry, quarantine) one at a time.
- Idempotent per `session_id`: a repeat call replaces that session's rows. If a load for
  the session is already running, the running job is returned.
- `session_id`: letters, digits, `.`, `_`, `-` only (otherwise `422`).
- CORS: `PIPELINE_CORS_ORIGINS` (default `http://localhost:3000,http://localhost:5173`).
- Job status is in memory; restarting the API forgets job ids (loaded data stays).

What it does: `GET <agent>/sessions/<id>/export` (HTTP only) → unzip → `PUT` to
`@STG_INPUT/sessions/<id>/` → `CALL LOAD_SESSION(<id>)` (Bronze) → `dbt build` (GOLD + REPORT,
with tests). A load takes a little longer than before because of the dbt build.

## Report views (for the report)

`REPORT.V_SESSION_SUMMARY`, `REPORT.V_QUESTIONS`, `REPORT.V_POLL_RESULTS`; every row has
`SESSION_ID`. Columns: `dbt/models/report/`. `CLASSPILOT_AGENT_ROLE` has `SELECT`.
Prep data (lesson `manifest.json`, `generation_report.json`) is kept in Bronze
(`RAW_SESSION_FILES`) but not modeled yet.

## Run locally

Use Python 3.12 (`py -3.12 -m venv <name>`); dbt-core is pinned below 1.13, which is only a beta so far.

```
pip install -r pipeline/requirements.txt
uvicorn pipeline.ingest.app:app --port 8100
```

## dbt (GOLD and REPORT)

`dbt/` builds four Gold tables (`dim_session`, `dim_decision`, `fact_pipeline_run`,
`fact_poll_evidence`) and the three REPORT views from `BRONZE.RAW_SESSION_FILES`, as tables
rebuilt on every run (idempotent). Tests: keys, accepted values, relationships, one correct
option per poll, counts vs `export.json` (`dbt/models/*/schema.yml`, `dbt/tests/`).

```
python pipeline/dbt/run_dbt.py debug     # check the connection
python pipeline/dbt/run_dbt.py build     # models + tests
python -m pytest pipeline/tests -q       # API retry/quarantine logic (no Snowflake)
```

`run_dbt.py` loads `.env`, then runs dbt with `pipeline/dbt/profiles.yml`; target and logs go to
`outputs/pipeline/dbt/`. `generate_schema_name` is overridden so models land in GOLD and
REPORT as named. dbt State (the dbt Labs cache service bundled with dbt-core) is turned off,
so GOLD is always rebuilt from Bronze (`DBT_ENGINE_MANAGE_STATE=false` in `run_dbt.py`).

Settings come from `.env` (`PIPELINE_*`, see `.env.example`).

## Snowflake access

- Objects are owned by `CLASSPILOT_PIPELINE_OWNER`; `LOAD_SESSION` runs as that role.
- The API connects as service user `CLASSPILOT_PIPELINE_SVC` with role
  `CLASSPILOT_PIPELINE_ROLE` (PUT/REMOVE on `STG_INPUT`, CALL `LOAD_SESSION` and `REMOVE_SESSION`), key-pair
  auth. It refuses to start with an admin role.
- dbt connects as service user `CLASSPILOT_DBT_SVC` with role `CLASSPILOT_PIPELINE_OWNER`
  (the only login with that role), key-pair auth, so everything it builds stays owned by it.
- Setup: `sql/README.md`. Key pairs: `python pipeline/tools/gen_keypair.py`
  (`--user CLASSPILOT_DBT_SVC` for dbt).
- Remove a session by hand: `CALL CLASSPILOT_AI.BRONZE.REMOVE_SESSION('<session_id>');`
  then `python pipeline/dbt/run_dbt.py build` (see `sql/README.md`).
