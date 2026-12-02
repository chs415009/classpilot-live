# pipeline/sql

Snowflake objects for the pipeline, as templates (`{{DATABASE}}`, `{{WAREHOUSE}}`).

| File | Creates |
|---|---|
| 01_setup.sql | database, BRONZE/GOLD/REPORT schemas, FF_JSONL, STG_INPUT |
| 02_tables.sql | BRONZE.RAW_SESSION_FILES; GOLD.DIM_SESSION, DIM_DECISION, FACT_PIPELINE_RUN, FACT_POLL_EVIDENCE |
| 03_load_session.sql | BRONZE.LOAD_SESSION(session_id), idempotent per session |
| 04_report_views.sql | REPORT.V_SESSION_SUMMARY, V_QUESTIONS, V_POLL_RESULTS (the interface) |
| 05_grants.sql | CLASSPILOT_AGENT_ROLE: SELECT on the 3 views |
| 06_quality_checks.sql | read-only data quality checks on Gold; 0 rows = pass (stand-in for dbt tests) |

Rebuild: `python pipeline/sql/render.py`, then paste `outputs/pipeline/sql/pipeline_setup.sql`
into a Snowsight worksheet and run it as ACCOUNTADMIN. Everything is safe to re-run.
