# pipeline/sql

Snowflake objects for the pipeline, as templates (`{{DATABASE}}`, `{{WAREHOUSE}}`).

| File | Creates |
|---|---|
| 01_setup.sql | database, BRONZE/GOLD/REPORT schemas, owner role CLASSPILOT_PIPELINE_OWNER (owns the schemas), FF_JSONL, STG_INPUT |
| 02_tables.sql | BRONZE.RAW_SESSION_FILES; GOLD.DIM_SESSION, DIM_DECISION, FACT_PIPELINE_RUN, FACT_POLL_EVIDENCE |
| 03_load_session.sql | BRONZE.LOAD_SESSION(session_id), idempotent per session |
| 04_report_views.sql | REPORT.V_SESSION_SUMMARY, V_QUESTIONS, V_POLL_RESULTS (the interface) |
| 05_grants.sql | CLASSPILOT_PIPELINE_ROLE (ingest API) gets PUT/REMOVE on STG_INPUT + CALL LOAD_SESSION; service user CLASSPILOT_PIPELINE_SVC (key-pair); CLASSPILOT_AGENT_ROLE gets SELECT on the 3 views |
| 06_quality_checks.sql | read-only data quality checks on Gold; 0 rows = pass (stand-in for dbt tests) |

Rebuild: `python pipeline/sql/render.py`, then paste `outputs/pipeline/sql/pipeline_setup.sql`
into a Snowsight worksheet and run it as ACCOUNTADMIN. Everything is safe to re-run.

01 runs as ACCOUNTADMIN and hands the schemas to `CLASSPILOT_PIPELINE_OWNER`; 02-04 start
with `USE ROLE CLASSPILOT_PIPELINE_OWNER`, so every object is created (and re-created by
`CREATE OR REPLACE`) as that role. Re-running 03 or 04 alone keeps the owner and the grants.
05 needs 01-04 first; 06 is read-only checks.
After a fresh setup, register the API's public key once: `python pipeline/tools/gen_keypair.py`.
