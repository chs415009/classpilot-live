-- =========================================================
-- pipeline/sql/06_quality_checks.sql
-- Data quality checks on the Gold report tables.
-- Each returned row is one problem. 0 rows = all checks pass.
-- Read-only (SELECT only); safe to run any time, e.g. after each load.
-- Stand-in for dbt tests until Gold moves to dbt.
-- =========================================================
WITH
runs AS (SELECT * FROM {{DATABASE}}.GOLD.FACT_PIPELINE_RUN),
decisions AS (SELECT * FROM {{DATABASE}}.GOLD.DIM_DECISION),
polls AS (SELECT * FROM {{DATABASE}}.GOLD.FACT_POLL_EVIDENCE),
-- counts as stated in each export.json (top-level keys)
exported AS (
  SELECT SESSION_ID,
         RAW:decisions::NUMBER      AS DECISIONS,
         RAW:questions::NUMBER      AS QUESTIONS,
         RAW:polls::NUMBER          AS POLLS,
         RAW:trace_records::NUMBER  AS TRACE_RECORDS
  FROM {{DATABASE}}.BRONZE.RAW_SESSION_FILES
  WHERE FILE_NAME = 'sessions/' || SESSION_ID || '/export.json'
),
-- counts actually loaded
loaded AS (
  SELECT SESSION_ID,
         COUNT(*)                       AS DECISIONS,
         COUNT_IF(PATH = 'question')    AS QUESTIONS,
         COUNT_IF(PATH = 'poll')        AS POLLS
  FROM runs GROUP BY SESSION_ID
),
trace_lines AS (
  SELECT SESSION_ID, COUNT(*) AS TRACE_RECORDS
  FROM {{DATABASE}}.BRONZE.RAW_SESSION_FILES
  WHERE FILE_NAME = 'sessions/' || SESSION_ID || '/traces.jsonl'
  GROUP BY SESSION_ID
)

-- ---------- Keys ----------
SELECT 'duplicate run_id' AS CHECK_NAME, SESSION_ID, RUN_ID || ' appears ' || COUNT(*) || 'x' AS DETAIL
FROM runs GROUP BY SESSION_ID, RUN_ID HAVING COUNT(*) > 1

UNION ALL
SELECT 'duplicate decision_id', SESSION_ID, DECISION_ID || ' appears ' || COUNT(*) || 'x'
FROM decisions GROUP BY SESSION_ID, DECISION_ID HAVING COUNT(*) > 1

UNION ALL
SELECT 'duplicate poll option', SESSION_ID, RUN_ID || ' / ' || POLL_ID || ' / ' || OPTION
FROM polls GROUP BY SESSION_ID, RUN_ID, POLL_ID, OPTION HAVING COUNT(*) > 1

-- ---------- Accepted values ----------
UNION ALL
SELECT 'invalid path', SESSION_ID, RUN_ID || ': ' || COALESCE(PATH, 'NULL')
FROM runs WHERE PATH IS NULL OR PATH NOT IN ('question', 'poll')

UNION ALL
SELECT 'invalid final_action', SESSION_ID, RUN_ID || ': ' || COALESCE(FINAL_ACTION, 'NULL')
FROM runs WHERE FINAL_ACTION IS NULL
             OR FINAL_ACTION NOT IN ('answer', 'escalate', 'explain', 'reveal')

UNION ALL
SELECT 'final_action does not fit path', SESSION_ID, RUN_ID || ': ' || PATH || ' -> ' || FINAL_ACTION
FROM runs WHERE (PATH = 'question' AND FINAL_ACTION NOT IN ('answer', 'escalate'))
             OR (PATH = 'poll'     AND FINAL_ACTION NOT IN ('explain', 'reveal'))

UNION ALL
SELECT 'escalate without reason', SESSION_ID, RUN_ID
FROM runs WHERE FINAL_ACTION = 'escalate' AND ESCALATION_REASON IS NULL

UNION ALL
SELECT 'invalid backend', SESSION_ID, RUN_ID || ': ' || COALESCE(BACKEND, 'NULL')
FROM runs WHERE BACKEND IS NULL OR BACKEND NOT IN ('mock', 'cortex')

UNION ALL
SELECT 'confidence outside 0-1', SESSION_ID, RUN_ID || ': ' || CONFIDENCE
FROM runs WHERE CONFIDENCE < 0 OR CONFIDENCE > 1

UNION ALL
SELECT 'negative latency', SESSION_ID, RUN_ID || ': ' || LATENCY_MS
FROM runs WHERE LATENCY_MS < 0

-- ---------- Relationships ----------
UNION ALL
SELECT 'run without decision text', r.SESSION_ID, r.RUN_ID
FROM runs r LEFT JOIN decisions d
  ON d.DECISION_ID = r.RUN_ID AND d.SESSION_ID = r.SESSION_ID
WHERE d.DECISION_ID IS NULL

UNION ALL
SELECT 'decision text without run', d.SESSION_ID, d.DECISION_ID
FROM decisions d LEFT JOIN runs r
  ON r.RUN_ID = d.DECISION_ID AND r.SESSION_ID = d.SESSION_ID
WHERE r.RUN_ID IS NULL

UNION ALL
SELECT 'poll evidence without run', p.SESSION_ID, p.RUN_ID
FROM polls p LEFT JOIN runs r
  ON r.RUN_ID = p.RUN_ID AND r.SESSION_ID = p.SESSION_ID
WHERE r.RUN_ID IS NULL

UNION ALL
SELECT 'poll without exactly one correct option', SESSION_ID,
       RUN_ID || ' / ' || POLL_ID || ': ' || COUNT_IF(IS_CORRECT) || ' correct'
FROM polls GROUP BY SESSION_ID, RUN_ID, POLL_ID HAVING COUNT_IF(IS_CORRECT) <> 1

UNION ALL
SELECT 'session missing from DIM_SESSION', l.SESSION_ID, 'no export row'
FROM loaded l LEFT JOIN {{DATABASE}}.GOLD.DIM_SESSION s ON s.SESSION_ID = l.SESSION_ID
WHERE s.SESSION_ID IS NULL

-- ---------- Reconciliation with export.json counts ----------
-- (skipped when export.json does not state the count)
UNION ALL
SELECT 'decisions count mismatch', e.SESSION_ID,
       e.DECISIONS || ' in export.json vs ' || COALESCE(l.DECISIONS, 0) || ' loaded'
FROM exported e LEFT JOIN loaded l ON l.SESSION_ID = e.SESSION_ID
WHERE e.DECISIONS IS NOT NULL AND e.DECISIONS <> COALESCE(l.DECISIONS, 0)

UNION ALL
SELECT 'questions count mismatch', e.SESSION_ID,
       e.QUESTIONS || ' in export.json vs ' || COALESCE(l.QUESTIONS, 0) || ' loaded'
FROM exported e LEFT JOIN loaded l ON l.SESSION_ID = e.SESSION_ID
WHERE e.QUESTIONS IS NOT NULL AND e.QUESTIONS <> COALESCE(l.QUESTIONS, 0)

UNION ALL
SELECT 'polls count mismatch', e.SESSION_ID,
       e.POLLS || ' in export.json vs ' || COALESCE(l.POLLS, 0) || ' loaded'
FROM exported e LEFT JOIN loaded l ON l.SESSION_ID = e.SESSION_ID
WHERE e.POLLS IS NOT NULL AND e.POLLS <> COALESCE(l.POLLS, 0)

UNION ALL
SELECT 'trace_records count mismatch', e.SESSION_ID,
       e.TRACE_RECORDS || ' in export.json vs ' || COALESCE(t.TRACE_RECORDS, 0) || ' in Bronze'
FROM exported e LEFT JOIN trace_lines t ON t.SESSION_ID = e.SESSION_ID
WHERE e.TRACE_RECORDS IS NOT NULL AND e.TRACE_RECORDS <> COALESCE(t.TRACE_RECORDS, 0)

ORDER BY SESSION_ID, CHECK_NAME;
