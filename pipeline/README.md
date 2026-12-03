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

- `done`: loaded; `detail` has the export counts and `"Loaded <session_id>: N decisions"`.
- `no_data`: the agent service answered 404 (no decisions for that session). Not an error.
- `failed`: `detail` says why.
- Idempotent per `session_id`: a repeat call replaces that session's rows. If a load for
  the session is already running, the running job is returned.
- `session_id`: letters, digits, `.`, `_`, `-` only (otherwise `422`).
- CORS: `PIPELINE_CORS_ORIGINS` (default `http://localhost:3000,http://localhost:5173`).
- Job status is in memory; restarting the API forgets job ids (loaded data stays).

What it does: `GET <agent>/sessions/<id>/export` (HTTP only) → unzip → `PUT` to
`@STG_INPUT/sessions/<id>/` → `CALL LOAD_SESSION(<id>)`.

## Report views (for the report)

`REPORT.V_SESSION_SUMMARY`, `REPORT.V_QUESTIONS`, `REPORT.V_POLL_RESULTS`; every row has
`SESSION_ID`. Columns: `sql/04_report_views.sql`. `CLASSPILOT_AGENT_ROLE` has `SELECT`.
Prep data (lesson `manifest.json`, `generation_report.json`) is kept in Bronze
(`RAW_SESSION_FILES`) but not modeled yet.

## Run locally

```
pip install -r pipeline/requirements.txt
uvicorn pipeline.ingest.app:app --port 8100
```

Settings come from `.env` (`PIPELINE_*`, see `.env.example`).

## Snowflake access

- Objects are owned by `CLASSPILOT_PIPELINE_OWNER`; `LOAD_SESSION` runs as that role.
- The API connects as service user `CLASSPILOT_PIPELINE_SVC` with role
  `CLASSPILOT_PIPELINE_ROLE` (PUT/REMOVE on `STG_INPUT`, CALL `LOAD_SESSION`), key-pair
  auth. It refuses to start with an admin role.
- Setup: `sql/README.md`. Key pair: `python pipeline/tools/gen_keypair.py`.
