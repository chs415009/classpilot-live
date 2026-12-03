-- =========================================================
-- pipeline/sql/01_setup.sql
-- Database, schemas, owner role, file format and landing stage for the pipeline.
-- Template: render with  python pipeline/sql/render.py  ({{DATABASE}} from .env)
-- Run as ACCOUNTADMIN. Safe to re-run.
--
-- The schemas go to CLASSPILOT_PIPELINE_OWNER here, and 02-04 run with that role,
-- so every object they create (or re-create with CREATE OR REPLACE) is owned by it.
-- =========================================================
USE ROLE ACCOUNTADMIN;

CREATE DATABASE IF NOT EXISTS {{DATABASE}};
CREATE SCHEMA IF NOT EXISTS {{DATABASE}}.BRONZE COMMENT = 'Raw session export files, untouched';
CREATE SCHEMA IF NOT EXISTS {{DATABASE}}.GOLD   COMMENT = 'Report tables built from session exports';
CREATE SCHEMA IF NOT EXISTS {{DATABASE}}.REPORT COMMENT = 'Report views: interface for the agent service';

-- Owner role: owns BRONZE/GOLD/REPORT and everything in them; no user logs in with it
CREATE ROLE IF NOT EXISTS CLASSPILOT_PIPELINE_OWNER
  COMMENT = 'Owns pipeline objects (BRONZE, GOLD, REPORT, LOAD_SESSION); no login';
-- Admins keep control of the owner role through the standard hierarchy
GRANT ROLE CLASSPILOT_PIPELINE_OWNER TO ROLE SYSADMIN;
GRANT USAGE ON DATABASE {{DATABASE}} TO ROLE CLASSPILOT_PIPELINE_OWNER;

-- COPY CURRENT GRANTS keeps existing grants (e.g. the agent role's USAGE on REPORT)
GRANT OWNERSHIP ON SCHEMA {{DATABASE}}.BRONZE TO ROLE CLASSPILOT_PIPELINE_OWNER COPY CURRENT GRANTS;
GRANT OWNERSHIP ON SCHEMA {{DATABASE}}.GOLD   TO ROLE CLASSPILOT_PIPELINE_OWNER COPY CURRENT GRANTS;
GRANT OWNERSHIP ON SCHEMA {{DATABASE}}.REPORT TO ROLE CLASSPILOT_PIPELINE_OWNER COPY CURRENT GRANTS;

-- From here on (and in 02-04) objects are created by the owner role
USE ROLE CLASSPILOT_PIPELINE_OWNER;

-- One JSON object per line (.jsonl) or one document (.json)
CREATE FILE FORMAT IF NOT EXISTS {{DATABASE}}.BRONZE.FF_JSONL
  TYPE = JSON STRIP_OUTER_ARRAY = FALSE;

-- Ingest API PUTs each session's unzipped export to @STG_INPUT/sessions/<session_id>/
CREATE STAGE IF NOT EXISTS {{DATABASE}}.BRONZE.STG_INPUT
  DIRECTORY = (ENABLE = TRUE)
  COMMENT = 'Landing area for session exports';
