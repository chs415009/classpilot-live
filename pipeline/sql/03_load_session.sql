-- =========================================================
-- pipeline/sql/03_load_session.sql
-- LOAD_SESSION(session_id): loads one export from
-- @STG_INPUT/sessions/<session_id>/ into Bronze and the Gold tables.
-- Idempotent per session_id: deletes that session's rows first, one transaction.
-- Called by the ingest API after it PUTs the unzipped files.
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
  run_count  INTEGER;
BEGIN
  -- Raise (not return a string) so the caller sees a failure
  IF (P_SESSION_ID IS NULL OR NOT REGEXP_LIKE(P_SESSION_ID, '^[A-Za-z0-9._-]+$')) THEN
    RAISE invalid_session_id;
  END IF;
  prefix := 'sessions/' || P_SESSION_ID || '/';

  BEGIN TRANSACTION;

  -- 1. BRONZE: replace this session's raw lines
  DELETE FROM {{DATABASE}}.BRONZE.RAW_SESSION_FILES WHERE SESSION_ID = :P_SESSION_ID;
  load_sql := 'INSERT INTO {{DATABASE}}.BRONZE.RAW_SESSION_FILES (SESSION_ID, FILE_NAME, RAW) '
           || 'SELECT ''' || P_SESSION_ID || ''', METADATA$FILENAME, $1 '
           || 'FROM @{{DATABASE}}.BRONZE.STG_INPUT/' || prefix
           || ' (FILE_FORMAT => ''{{DATABASE}}.BRONZE.FF_JSONL'')';
  EXECUTE IMMEDIATE :load_sql;

  -- 2. GOLD: remove this session's old rows
  DELETE FROM {{DATABASE}}.GOLD.DIM_SESSION        WHERE SESSION_ID = :P_SESSION_ID;
  DELETE FROM {{DATABASE}}.GOLD.DIM_DECISION       WHERE SESSION_ID = :P_SESSION_ID;
  DELETE FROM {{DATABASE}}.GOLD.FACT_PIPELINE_RUN  WHERE SESSION_ID = :P_SESSION_ID;
  DELETE FROM {{DATABASE}}.GOLD.FACT_POLL_EVIDENCE WHERE SESSION_ID = :P_SESSION_ID;

  -- 3. DIM_SESSION from export.json
  INSERT INTO {{DATABASE}}.GOLD.DIM_SESSION (SESSION_ID, SCHEMA_VERSION, EXPORTED_AT)
  SELECT :P_SESSION_ID, RAW:schema_version::VARCHAR,
         TRY_TO_TIMESTAMP_NTZ(RAW:exported_at::VARCHAR)
  FROM {{DATABASE}}.BRONZE.RAW_SESSION_FILES
  WHERE SESSION_ID = :P_SESSION_ID AND FILE_NAME = :prefix || 'export.json';

  -- 4. FACT_PIPELINE_RUN from traces.jsonl (record_type = run)
  INSERT INTO {{DATABASE}}.GOLD.FACT_PIPELINE_RUN
    (RUN_ID, SESSION_ID, LESSON_ID, PATH, INPUT_REF, SEGMENT_ID, MISCONCEPTION_ID,
     REMEDIATION_ID, FINAL_ACTION, ESCALATION_REASON, DECIDING_NODE, STARTED_AT,
     ENDED_AT, LATENCY_MS, LLM_CALL_COUNT, CONFIDENCE, BACKEND)
  SELECT RAW:run_id::VARCHAR, :P_SESSION_ID, RAW:lesson_id::VARCHAR, RAW:path::VARCHAR,
         RAW:input_ref::VARCHAR, RAW:segment_id::VARCHAR, RAW:misconception_id::VARCHAR,
         RAW:remediation_id::VARCHAR, RAW:final_action::VARCHAR,
         RAW:escalation_reason::VARCHAR, RAW:deciding_node::VARCHAR,
         TRY_TO_TIMESTAMP_NTZ(RAW:started_at::VARCHAR),
         TRY_TO_TIMESTAMP_NTZ(RAW:ended_at::VARCHAR),
         RAW:latency_ms::NUMBER, RAW:llm_call_count::NUMBER,
         RAW:confidence::FLOAT, RAW:backend::VARCHAR
  FROM {{DATABASE}}.BRONZE.RAW_SESSION_FILES
  WHERE SESSION_ID = :P_SESSION_ID AND FILE_NAME = :prefix || 'traces.jsonl'
    AND RAW:record_type::VARCHAR = 'run';

  -- 5. FACT_POLL_EVIDENCE from traces.jsonl (record_type = poll_evidence)
  INSERT INTO {{DATABASE}}.GOLD.FACT_POLL_EVIDENCE
    (RUN_ID, SESSION_ID, POLL_ID, OPTION, RESPONSE_COUNT, IS_CORRECT, CONNECTED_STUDENTS)
  SELECT RAW:run_id::VARCHAR, :P_SESSION_ID, RAW:poll_id::VARCHAR, RAW:option::VARCHAR,
         RAW:response_count::NUMBER, RAW:is_correct::BOOLEAN, RAW:connected_students::NUMBER
  FROM {{DATABASE}}.BRONZE.RAW_SESSION_FILES
  WHERE SESSION_ID = :P_SESSION_ID AND FILE_NAME = :prefix || 'traces.jsonl'
    AND RAW:record_type::VARCHAR = 'poll_evidence';

  -- 6. DIM_DECISION from decision_log.jsonl (the text)
  INSERT INTO {{DATABASE}}.GOLD.DIM_DECISION
    (DECISION_ID, SESSION_ID, LESSON_ID, PATH, EVENT_ID, ANONYMOUS_LEARNER_ID,
     OBJECTIVE_ID, QUESTION_TEXT, SUBMITTED_AT, ANSWER_TEXT, CITATIONS,
     REMEDIATION_TEXT, ANSWERS_RECEIVED)
  SELECT RAW:decision.decision_id::VARCHAR, :P_SESSION_ID, RAW:lesson_id::VARCHAR,
         RAW:decision.path::VARCHAR, RAW:question.event_id::VARCHAR,
         RAW:question.anonymous_learner_id::VARCHAR, RAW:question.objective_id::VARCHAR,
         RAW:question.question_text::VARCHAR,
         TRY_TO_TIMESTAMP_NTZ(RAW:question.submitted_at::VARCHAR),
         RAW:decision.answer_text::VARCHAR, RAW:decision.citations::ARRAY,
         RAW:decision.remediation_text::VARCHAR, RAW:poll_evidence.answers_received::NUMBER
  FROM {{DATABASE}}.BRONZE.RAW_SESSION_FILES
  WHERE SESSION_ID = :P_SESSION_ID AND FILE_NAME = :prefix || 'decision_log.jsonl';

  COMMIT;

  SELECT COUNT(*) INTO :run_count
  FROM {{DATABASE}}.GOLD.FACT_PIPELINE_RUN WHERE SESSION_ID = :P_SESSION_ID;
  RETURN 'Loaded ' || P_SESSION_ID || ': ' || run_count || ' decisions';
EXCEPTION
  WHEN OTHER THEN
    ROLLBACK;
    RAISE;
END;
$$;
