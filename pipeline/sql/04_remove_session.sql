-- =========================================================
-- pipeline/sql/04_remove_session.sql
-- REMOVE_SESSION(session_id): deletes one session from BRONZE.RAW_SESSION_FILES.
-- Why: dbt rebuilds GOLD from all of Bronze, so one bad session would make every
-- later dbt build (and every later ingest) fail until it is removed.
-- Safe: the agent service can export a session again at any time, so a removed
-- session can be re-ingested after the export is fixed.
-- Used by the ingest API automatically when dbt build fails after a load, and by
-- admins by hand:  CALL CLASSPILOT_AI.BRONZE.REMOVE_SESSION('<session_id>');
-- then rebuild:   python pipeline/dbt/run_dbt.py build
-- Runs as CLASSPILOT_PIPELINE_OWNER (EXECUTE AS OWNER); COPY GRANTS keeps the API role's USAGE.
-- =========================================================
USE ROLE CLASSPILOT_PIPELINE_OWNER;

CREATE OR REPLACE PROCEDURE {{DATABASE}}.BRONZE.REMOVE_SESSION(P_SESSION_ID VARCHAR)
COPY GRANTS
RETURNS VARCHAR
LANGUAGE SQL
EXECUTE AS OWNER
AS
$$
DECLARE
  invalid_session_id EXCEPTION (-20001, 'REMOVE_SESSION: invalid session_id (allowed: letters, digits, . _ -)');
  removed INTEGER;
BEGIN
  IF (P_SESSION_ID IS NULL OR NOT REGEXP_LIKE(P_SESSION_ID, '^[A-Za-z0-9._-]+$')) THEN
    RAISE invalid_session_id;
  END IF;
  DELETE FROM {{DATABASE}}.BRONZE.RAW_SESSION_FILES WHERE SESSION_ID = :P_SESSION_ID;
  removed := SQLROWCOUNT;
  RETURN 'Removed ' || P_SESSION_ID || ': ' || removed || ' raw lines';
END;
$$;
