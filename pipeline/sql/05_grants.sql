-- =========================================================
-- pipeline/sql/05_grants.sql
-- API role, API service user, agent grants. Run as ACCOUNTADMIN, after 01-04
-- and the first dbt build (the REPORT views must exist).
-- Safe to re-run.
--
--   CLASSPILOT_PIPELINE_OWNER  owns BRONZE/GOLD/REPORT and LOAD_SESSION
--                              (created in 01_setup.sql; 02-03 and dbt run with it).
--                              Only login: CLASSPILOT_DBT_SVC (dbt). LOAD_SESSION
--                              runs EXECUTE AS OWNER, so it runs with this role,
--                              not ACCOUNTADMIN.
--   CLASSPILOT_PIPELINE_ROLE   the ingest API: PUT/REMOVE on STG_INPUT and
--                              CALL LOAD_SESSION / REMOVE_SESSION. Nothing else
--                              (cannot read or change tables directly).
--   CLASSPILOT_AGENT_ROLE      the agent service: SELECT on the 3 REPORT views.
-- =========================================================
USE ROLE ACCOUNTADMIN;

-- ---------- 1. Roles ----------
CREATE ROLE IF NOT EXISTS CLASSPILOT_PIPELINE_ROLE
  COMMENT = 'Ingest API: stage session files and call LOAD_SESSION';
CREATE ROLE IF NOT EXISTS CLASSPILOT_AGENT_ROLE
  COMMENT = 'Agent service: read-only access to REPORT views';

-- ---------- 2. Ingest API role: only what the API does ----------
GRANT USAGE ON WAREHOUSE {{WAREHOUSE}}        TO ROLE CLASSPILOT_PIPELINE_ROLE;
GRANT USAGE ON DATABASE  {{DATABASE}}         TO ROLE CLASSPILOT_PIPELINE_ROLE;
GRANT USAGE ON SCHEMA    {{DATABASE}}.BRONZE  TO ROLE CLASSPILOT_PIPELINE_ROLE;
GRANT READ, WRITE ON STAGE {{DATABASE}}.BRONZE.STG_INPUT TO ROLE CLASSPILOT_PIPELINE_ROLE;   -- PUT, REMOVE
GRANT USAGE ON PROCEDURE {{DATABASE}}.BRONZE.LOAD_SESSION(VARCHAR) TO ROLE CLASSPILOT_PIPELINE_ROLE;
GRANT USAGE ON PROCEDURE {{DATABASE}}.BRONZE.REMOVE_SESSION(VARCHAR) TO ROLE CLASSPILOT_PIPELINE_ROLE;  -- quarantine a bad session

-- Service user for the API: key-pair auth only (TYPE = SERVICE has no password)
CREATE USER IF NOT EXISTS CLASSPILOT_PIPELINE_SVC
  TYPE = SERVICE
  DEFAULT_ROLE = CLASSPILOT_PIPELINE_ROLE
  DEFAULT_WAREHOUSE = {{WAREHOUSE}}
  COMMENT = 'Ingest API (pipeline/ingest); key-pair auth';
GRANT ROLE CLASSPILOT_PIPELINE_ROLE TO USER CLASSPILOT_PIPELINE_SVC;
-- Public key is set once per account, outside the repo:
--   python pipeline/tools/gen_keypair.py   -> prints the ALTER USER ... SET RSA_PUBLIC_KEY statement

-- ---------- 3. Agent service role: SELECT on the 3 REPORT views ----------
GRANT USAGE ON DATABASE  {{DATABASE}}        TO ROLE CLASSPILOT_AGENT_ROLE;
GRANT USAGE ON SCHEMA    {{DATABASE}}.REPORT TO ROLE CLASSPILOT_AGENT_ROLE;
GRANT USAGE ON WAREHOUSE {{WAREHOUSE}}       TO ROLE CLASSPILOT_AGENT_ROLE;
GRANT SELECT ON VIEW {{DATABASE}}.REPORT.V_SESSION_SUMMARY TO ROLE CLASSPILOT_AGENT_ROLE;
GRANT SELECT ON VIEW {{DATABASE}}.REPORT.V_QUESTIONS       TO ROLE CLASSPILOT_AGENT_ROLE;
GRANT SELECT ON VIEW {{DATABASE}}.REPORT.V_POLL_RESULTS    TO ROLE CLASSPILOT_AGENT_ROLE;
