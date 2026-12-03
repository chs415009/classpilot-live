-- =========================================================
-- pipeline/sql/02_tables.sql
-- Bronze raw table + Gold report tables. Every row carries SESSION_ID.
-- CREATE ... IF NOT EXISTS: re-running never drops loaded data.
-- Runs as CLASSPILOT_PIPELINE_OWNER (created in 01_setup.sql), which owns the tables.
-- =========================================================
USE ROLE CLASSPILOT_PIPELINE_OWNER;

-- BRONZE: every line of every file of an export, as-is
CREATE TABLE IF NOT EXISTS {{DATABASE}}.BRONZE.RAW_SESSION_FILES (
  SESSION_ID  VARCHAR NOT NULL,
  FILE_NAME   VARCHAR,          -- sessions/<session_id>/<path in zip>
  RAW         VARIANT,
  LOADED_AT   TIMESTAMP_NTZ DEFAULT CURRENT_TIMESTAMP()
);

-- GOLD: one row per export
CREATE TABLE IF NOT EXISTS {{DATABASE}}.GOLD.DIM_SESSION (
  SESSION_ID      VARCHAR NOT NULL,
  SCHEMA_VERSION  VARCHAR,
  EXPORTED_AT     TIMESTAMP_NTZ,
  LOADED_AT       TIMESTAMP_NTZ DEFAULT CURRENT_TIMESTAMP()
);

-- GOLD: one row per decision, text from decision_log.jsonl
CREATE TABLE IF NOT EXISTS {{DATABASE}}.GOLD.DIM_DECISION (
  DECISION_ID           VARCHAR NOT NULL,
  SESSION_ID            VARCHAR NOT NULL,
  LESSON_ID             VARCHAR,
  PATH                  VARCHAR,        -- question | poll
  EVENT_ID              VARCHAR,
  ANONYMOUS_LEARNER_ID  VARCHAR,
  OBJECTIVE_ID          VARCHAR,
  QUESTION_TEXT         VARCHAR,
  SUBMITTED_AT          TIMESTAMP_NTZ,
  ANSWER_TEXT           VARCHAR,
  CITATIONS             ARRAY,
  REMEDIATION_TEXT      VARCHAR,
  ANSWERS_RECEIVED      NUMBER
);

-- GOLD: one row per decision (traces.jsonl, record_type = run)
CREATE TABLE IF NOT EXISTS {{DATABASE}}.GOLD.FACT_PIPELINE_RUN (
  RUN_ID             VARCHAR NOT NULL,
  SESSION_ID         VARCHAR NOT NULL,
  LESSON_ID          VARCHAR,
  PATH               VARCHAR,
  INPUT_REF          VARCHAR,
  SEGMENT_ID         VARCHAR,
  MISCONCEPTION_ID   VARCHAR,
  REMEDIATION_ID     VARCHAR,
  FINAL_ACTION       VARCHAR,          -- answer | escalate | explain | reveal
  ESCALATION_REASON  VARCHAR,
  DECIDING_NODE      VARCHAR,
  STARTED_AT         TIMESTAMP_NTZ,
  ENDED_AT           TIMESTAMP_NTZ,
  LATENCY_MS         NUMBER,
  LLM_CALL_COUNT     NUMBER,
  CONFIDENCE         FLOAT,
  BACKEND            VARCHAR           -- mock | cortex
);

-- GOLD: one row per option of one poll (traces.jsonl, record_type = poll_evidence)
CREATE TABLE IF NOT EXISTS {{DATABASE}}.GOLD.FACT_POLL_EVIDENCE (
  RUN_ID              VARCHAR NOT NULL,
  SESSION_ID          VARCHAR NOT NULL,
  POLL_ID             VARCHAR,
  OPTION              VARCHAR,
  RESPONSE_COUNT      NUMBER,
  IS_CORRECT          BOOLEAN,
  CONNECTED_STUDENTS  NUMBER
);
