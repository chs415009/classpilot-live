# pipeline/sql

Snowflake objects for the pipeline, as templates (`{{DATABASE}}`, `{{WAREHOUSE}}`).
GOLD and REPORT are built by dbt (`pipeline/dbt`), not by SQL files here.

| File | Creates |
|---|---|
| 01_setup.sql | database, BRONZE/GOLD/REPORT schemas, owner role CLASSPILOT_PIPELINE_OWNER (owns the schemas, uses the warehouse), dbt service user CLASSPILOT_DBT_SVC (key-pair, owner role only), FF_JSONL, STG_INPUT |
| 02_tables.sql | BRONZE.RAW_SESSION_FILES |
| 03_load_session.sql | BRONZE.LOAD_SESSION(session_id): loads one session into Bronze, idempotent |
| 05_grants.sql | CLASSPILOT_PIPELINE_ROLE (ingest API) gets PUT/REMOVE on STG_INPUT + CALL LOAD_SESSION; service user CLASSPILOT_PIPELINE_SVC (key-pair); CLASSPILOT_AGENT_ROLE gets SELECT on the 3 REPORT views |

Setup order on a new account:

1. `python pipeline/sql/render.py`, paste the 01-03 part of `outputs/pipeline/sql/pipeline_setup.sql`
   into a Snowsight worksheet, run it as ACCOUNTADMIN.
2. Register the public keys once (`python pipeline/tools/gen_keypair.py` for the API user,
   `--user CLASSPILOT_DBT_SVC` for dbt) and fill `.env`.
3. `python pipeline/dbt/run_dbt.py build` creates GOLD and REPORT as CLASSPILOT_PIPELINE_OWNER.
4. Run the 05 part (the REPORT views must exist for its grants).

Everything is safe to re-run. 01 runs as ACCOUNTADMIN and hands the schemas to
`CLASSPILOT_PIPELINE_OWNER`; 02-03 start with `USE ROLE CLASSPILOT_PIPELINE_OWNER` and dbt
connects with that role, so every object is owned by it. dbt uses `copy_grants`, so the agent
role keeps SELECT on the views after every build.
