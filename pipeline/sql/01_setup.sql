-- =========================================================
-- pipeline/sql/01_setup.sql
-- Database, schemas, file format and landing stage for the pipeline.
-- Template: render with  python pipeline/sql/render.py  ({{DATABASE}} from .env)
-- Safe to re-run.
-- =========================================================
CREATE DATABASE IF NOT EXISTS {{DATABASE}};
CREATE SCHEMA IF NOT EXISTS {{DATABASE}}.BRONZE COMMENT = 'Raw session export files, untouched';
CREATE SCHEMA IF NOT EXISTS {{DATABASE}}.GOLD   COMMENT = 'Report tables built from session exports';
CREATE SCHEMA IF NOT EXISTS {{DATABASE}}.REPORT COMMENT = 'Report views: interface for the agent service';

-- One JSON object per line (.jsonl) or one document (.json)
CREATE FILE FORMAT IF NOT EXISTS {{DATABASE}}.BRONZE.FF_JSONL
  TYPE = JSON STRIP_OUTER_ARRAY = FALSE;

-- Ingest API PUTs each session's unzipped export to @STG_INPUT/sessions/<session_id>/
CREATE STAGE IF NOT EXISTS {{DATABASE}}.BRONZE.STG_INPUT
  DIRECTORY = (ENABLE = TRUE)
  COMMENT = 'Landing area for session exports';
