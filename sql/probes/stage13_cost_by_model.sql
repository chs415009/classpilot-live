-- Stage 13 cost per model (read-only SELECTs on ACCOUNT_USAGE). Run in Snowsight as
-- ACCOUNTADMIN (the service user cannot read ACCOUNT_USAGE). The window covers every
-- Stage 13 run: 2026-11-16 19:00 to 2026-11-21 00:00 UTC. ACCOUNT_USAGE lags a few hours.
-- Paste the three result tables back: credits per query per model turn into a cost per
-- lesson prep (per lesson: about 50 writer calls, 50 mistral Guardian calls, 2 others).

USE ROLE ACCOUNTADMIN;

-- 1. AI credits per model, with credits per query and per day.
SELECT TO_DATE(START_TIME)                          AS day,
       MODEL_NAME,
       FUNCTION_NAME,
       COUNT(DISTINCT QUERY_ID)                     AS queries,
       ROUND(SUM(CREDITS), 4)                       AS ai_credits,
       ROUND(SUM(CREDITS) / NULLIF(COUNT(DISTINCT QUERY_ID), 0), 6) AS credits_per_query
FROM SNOWFLAKE.ACCOUNT_USAGE.CORTEX_AI_FUNCTIONS_USAGE_HISTORY
WHERE START_TIME >= '2026-11-16 19:00:00 +00:00'
  AND START_TIME <  '2026-11-21 00:00:00 +00:00'
GROUP BY 1, 2, 3
ORDER BY 1, 2, 3;

-- 2. Warehouse credits per day (AI_COMPLETE keeps the warehouse up while it runs).
SELECT WAREHOUSE_NAME, TO_DATE(START_TIME) AS day, ROUND(SUM(CREDITS_USED), 4) AS credits
FROM SNOWFLAKE.ACCOUNT_USAGE.WAREHOUSE_METERING_HISTORY
WHERE START_TIME >= '2026-11-16 19:00:00 +00:00'
  AND START_TIME <  '2026-11-21 00:00:00 +00:00'
GROUP BY 1, 2
ORDER BY 1, 2;

-- 3. Cortex Search credits per day.
SELECT USAGE_DATE, SERVICE_NAME, CONSUMPTION_TYPE, ROUND(SUM(CREDITS), 4) AS credits
FROM SNOWFLAKE.ACCOUNT_USAGE.CORTEX_SEARCH_DAILY_USAGE_HISTORY
WHERE USAGE_DATE BETWEEN '2026-11-16' AND '2026-11-20'
GROUP BY 1, 2, 3
ORDER BY 1, 2, 3;
