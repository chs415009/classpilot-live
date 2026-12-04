# pipeline/sql

Snowflake objects for the pipeline, as templates (`{{DATABASE}}`, `{{WAREHOUSE}}`).
GOLD and REPORT are built by dbt (`pipeline/dbt`), not by SQL files here.

| File | Creates |
|---|---|
| 01_setup.sql | database, BRONZE/GOLD/REPORT schemas, owner role CLASSPILOT_PIPELINE_OWNER (owns the schemas, uses the warehouse), dbt service user CLASSPILOT_DBT_SVC (key-pair, owner role only), FF_JSONL, STG_INPUT |
| 02_tables.sql | BRONZE.RAW_SESSION_FILES |
| 03_load_session.sql | BRONZE.LOAD_SESSION(session_id): loads one session into Bronze, idempotent |
| 04_remove_session.sql | BRONZE.REMOVE_SESSION(session_id): deletes one session from Bronze (quarantine a bad session) |
| 05_grants.sql | CLASSPILOT_PIPELINE_ROLE (ingest API) gets PUT/REMOVE on STG_INPUT + CALL LOAD_SESSION and REMOVE_SESSION; service user CLASSPILOT_PIPELINE_SVC (key-pair); CLASSPILOT_AGENT_ROLE gets SELECT on the 3 REPORT views |

Setup order on a new account:

1. `python pipeline/sql/render.py`, paste the 01-04 part of `outputs/pipeline/sql/pipeline_setup.sql`
   into a Snowsight worksheet, run it as ACCOUNTADMIN.
2. Register the public keys once (`python pipeline/tools/gen_keypair.py` for the API user,
   `--user CLASSPILOT_DBT_SVC` for dbt) and fill `.env`.
3. `python pipeline/dbt/run_dbt.py build` creates GOLD and REPORT as CLASSPILOT_PIPELINE_OWNER.
4. Run the 05 part (the REPORT views must exist for its grants).

Everything is safe to re-run. 01 runs as ACCOUNTADMIN and hands the schemas to
`CLASSPILOT_PIPELINE_OWNER`; 02-04 start with `USE ROLE CLASSPILOT_PIPELINE_OWNER` and dbt
connects with that role, so every object is owned by it. dbt uses `copy_grants`, so the agent
role keeps SELECT on the views after every build.

## Removing a bad session

dbt rebuilds GOLD from all of Bronze, so one bad session makes every later build fail.
The ingest API handles this itself: if `dbt build` fails after a load, it removes that
session from Bronze, rebuilds without it, and marks the job `failed` (detail says so).
To remove a session by hand (as ACCOUNTADMIN or SYSADMIN):

```
CALL CLASSPILOT_AI.BRONZE.REMOVE_SESSION('<session_id>');
```

then `python pipeline/dbt/run_dbt.py build`. A removed session can be ingested again
(`POST /ingest`) once its export is fixed; the agent service can export it any time.
