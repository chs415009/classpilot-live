-- =========================================================
-- pipeline/sql/02_tables.sql
-- Bronze raw table. Every row carries SESSION_ID.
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

-- GOLD and REPORT are built by dbt (pipeline/dbt), not here.
