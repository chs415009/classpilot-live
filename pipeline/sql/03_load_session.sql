-- =========================================================
-- pipeline/sql/03_load_session.sql
-- LOAD_SESSION(session_id): loads one export from
-- @STG_INPUT/sessions/<session_id>/ into BRONZE.RAW_SESSION_FILES.
-- Idempotent per session_id: deletes that session's rows first, one transaction.
-- Called by the ingest API after it PUTs the unzipped files; the API then runs
-- dbt build, which rebuilds GOLD and REPORT from Bronze (pipeline/dbt).
-- Runs as CLASSPILOT_PIPELINE_OWNER, so the procedure is owned by it and
-- EXECUTE AS OWNER runs with that role, also after a re-run.
-- COPY GRANTS keeps the API role's USAGE when the procedure is replaced.
-- =========================================================
USE ROLE CLASSPILOT_PIPELINE_OWNER;

CREATE OR REPLACE PROCEDURE {{DATABASE}}.BRONZE.LOAD_SESSION(P_SESSION_ID VARCHAR)
COPY GRANTS
RETURNS VARCHAR
LANGUAGE SQL
EXECUTE AS OWNER
AS
$$
DECLARE
  invalid_session_id EXCEPTION (-20001, 'LOAD_SESSION: invalid session_id (allowed: letters, digits, . _ -)');
  load_sql   VARCHAR;
  prefix     VARCHAR;
  row_count  INTEGER;
BEGIN
  -- Raise (not return a string) so the caller sees a failure
  IF (P_SESSION_ID IS NULL OR NOT REGEXP_LIKE(P_SESSION_ID, '^[A-Za-z0-9._-]+$')) THEN
    RAISE invalid_session_id;
  END IF;
  prefix := 'sessions/' || P_SESSION_ID || '/';

  BEGIN TRANSACTION;

  -- BRONZE: replace this session's raw lines
  DELETE FROM {{DATABASE}}.BRONZE.RAW_SESSION_FILES WHERE SESSION_ID = :P_SESSION_ID;
  load_sql := 'INSERT INTO {{DATABASE}}.BRONZE.RAW_SESSION_FILES (SESSION_ID, FILE_NAME, RAW) '
           || 'SELECT ''' || P_SESSION_ID || ''', METADATA$FILENAME, $1 '
           || 'FROM @{{DATABASE}}.BRONZE.STG_INPUT/' || prefix
           || ' (FILE_FORMAT => ''{{DATABASE}}.BRONZE.FF_JSONL'')';
  EXECUTE IMMEDIATE :load_sql;

  COMMIT;

  SELECT COUNT(*) INTO :row_count
  FROM {{DATABASE}}.BRONZE.RAW_SESSION_FILES WHERE SESSION_ID = :P_SESSION_ID;
  RETURN 'Loaded ' || P_SESSION_ID || ': ' || row_count || ' raw lines';
EXCEPTION
  WHEN OTHER THEN
    ROLLBACK;
    RAISE;
END;
$$;
