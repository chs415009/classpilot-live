-- =========================================================
-- pipeline/sql/04_report_views.sql
-- REPORT views: the interface for the agent service (v1).
-- Columns are a contract: no rename/removal without notice; new columns only at the end.
-- COPY GRANTS keeps CLASSPILOT_AGENT_ROLE's SELECT when a view is replaced.
-- Runs as CLASSPILOT_PIPELINE_OWNER, so the views stay owned by it after a re-run.
-- =========================================================
USE ROLE CLASSPILOT_PIPELINE_OWNER;

-- V_SESSION_SUMMARY: one row per session and lesson
CREATE OR REPLACE VIEW {{DATABASE}}.REPORT.V_SESSION_SUMMARY COPY GRANTS
  COMMENT = 'v1: one row per session and lesson'
AS
SELECT
  r.SESSION_ID,
  r.LESSON_ID,
  s.EXPORTED_AT,
  COUNT_IF(r.PATH = 'question')                                 AS QUESTION_COUNT,
  COUNT_IF(r.PATH = 'question' AND r.FINAL_ACTION = 'answer')   AS ANSWERED_COUNT,
  COUNT_IF(r.PATH = 'question' AND r.FINAL_ACTION = 'escalate') AS ESCALATED_COUNT,
  COUNT_IF(r.PATH = 'poll')                                     AS POLL_COUNT,
  COUNT_IF(r.PATH = 'poll' AND r.FINAL_ACTION = 'explain')      AS EXPLAIN_COUNT,
  COUNT_IF(r.PATH = 'poll' AND r.FINAL_ACTION = 'reveal')       AS REVEAL_COUNT,
  ROUND(AVG(IFF(r.PATH = 'question', r.LATENCY_MS, NULL)))::NUMBER AS AVG_QUESTION_LATENCY_MS,
  AVG(IFF(r.PATH = 'question', r.CONFIDENCE, NULL))::FLOAT      AS AVG_CONFIDENCE,
  SUM(r.LLM_CALL_COUNT)                                         AS LLM_CALL_COUNT,
  IFF(COUNT(DISTINCT r.BACKEND) > 1, 'mixed', MAX(r.BACKEND))   AS BACKEND
FROM {{DATABASE}}.GOLD.FACT_PIPELINE_RUN r
LEFT JOIN {{DATABASE}}.GOLD.DIM_SESSION s ON s.SESSION_ID = r.SESSION_ID
GROUP BY r.SESSION_ID, r.LESSON_ID, s.EXPORTED_AT;

-- V_QUESTIONS: one row per question decision
CREATE OR REPLACE VIEW {{DATABASE}}.REPORT.V_QUESTIONS COPY GRANTS
  COMMENT = 'v1: one row per question decision'
AS
SELECT
  r.SESSION_ID,
  r.RUN_ID                           AS DECISION_ID,
  r.LESSON_ID,
  r.SEGMENT_ID,
  d.OBJECTIVE_ID,
  COALESCE(d.EVENT_ID, r.INPUT_REF)  AS EVENT_ID,
  d.ANONYMOUS_LEARNER_ID,
  d.QUESTION_TEXT,
  d.SUBMITTED_AT,
  r.FINAL_ACTION,
  d.ANSWER_TEXT,
  d.CITATIONS,
  r.ESCALATION_REASON,
  r.DECIDING_NODE,
  r.CONFIDENCE,
  r.LATENCY_MS,
  r.LLM_CALL_COUNT,
  r.BACKEND
FROM {{DATABASE}}.GOLD.FACT_PIPELINE_RUN r
LEFT JOIN {{DATABASE}}.GOLD.DIM_DECISION d
  ON d.DECISION_ID = r.RUN_ID AND d.SESSION_ID = r.SESSION_ID
WHERE r.PATH = 'question';

-- V_POLL_RESULTS: one row per option of each poll decision
CREATE OR REPLACE VIEW {{DATABASE}}.REPORT.V_POLL_RESULTS COPY GRANTS
  COMMENT = 'v1: one row per option of each poll decision'
AS
SELECT
  p.SESSION_ID,
  p.RUN_ID                           AS DECISION_ID,
  r.LESSON_ID,
  r.SEGMENT_ID,
  p.POLL_ID,
  p.OPTION,
  p.RESPONSE_COUNT,
  (p.RESPONSE_COUNT / NULLIF(d.ANSWERS_RECEIVED, 0))::FLOAT AS RESPONSE_PCT,
  p.IS_CORRECT,
  p.CONNECTED_STUDENTS,
  d.ANSWERS_RECEIVED,
  r.FINAL_ACTION,
  r.MISCONCEPTION_ID,
  r.REMEDIATION_ID,
  d.REMEDIATION_TEXT
FROM {{DATABASE}}.GOLD.FACT_POLL_EVIDENCE p
JOIN {{DATABASE}}.GOLD.FACT_PIPELINE_RUN r
  ON r.RUN_ID = p.RUN_ID AND r.SESSION_ID = p.SESSION_ID
LEFT JOIN {{DATABASE}}.GOLD.DIM_DECISION d
  ON d.DECISION_ID = p.RUN_ID AND d.SESSION_ID = p.SESSION_ID;
