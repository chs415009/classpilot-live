-- Stage 2, step 1: role, warehouse, database, schema, and a service user for Python.
-- Template: render with `python scripts/run_sql.py sql/01_setup_objects.sql`, which fills
-- the double-brace placeholders from .env (SNOWFLAKE_ROLE, _WAREHOUSE, _DATABASE, _SCHEMA,
-- _USER, _LOGIN_USER) and derives the public key from SNOWFLAKE_PRIVATE_KEY_FILE. Paste
-- the printed SQL into a Snowsight worksheet and run it as ACCOUNTADMIN. Rerunnable.
-- run_sql: print-only (paste into Snowsight as ACCOUNTADMIN)
--
-- Auth: key pair on a TYPE=SERVICE user. Password logins are being phased out for
-- programmatic users (MFA rollout), and PATs need a network policy.
-- https://docs.snowflake.com/en/user-guide/key-pair-auth

USE ROLE ACCOUNTADMIN;

CREATE ROLE IF NOT EXISTS {{ROLE}};

CREATE WAREHOUSE IF NOT EXISTS {{WAREHOUSE}}
  WAREHOUSE_SIZE = XSMALL
  AUTO_SUSPEND = 60
  AUTO_RESUME = TRUE
  INITIALLY_SUSPENDED = TRUE;

CREATE DATABASE IF NOT EXISTS {{DATABASE}};
CREATE SCHEMA IF NOT EXISTS {{DATABASE}}.{{SCHEMA}};

-- CREATE STAGE and CREATE TABLE for sql/04, CREATE CORTEX SEARCH SERVICE for sql/05.
GRANT USAGE ON WAREHOUSE {{WAREHOUSE}} TO ROLE {{ROLE}};
GRANT USAGE ON DATABASE {{DATABASE}} TO ROLE {{ROLE}};
GRANT USAGE, CREATE TABLE, CREATE STAGE, CREATE CORTEX SEARCH SERVICE
  ON SCHEMA {{DATABASE}}.{{SCHEMA}} TO ROLE {{ROLE}};

-- Cortex LLM + search access. CORTEX_USER is granted to PUBLIC by default on new
-- accounts; granting it explicitly keeps working if that default is revoked.
-- https://docs.snowflake.com/en/user-guide/snowflake-cortex/aisql-privileges-and-access
GRANT DATABASE ROLE SNOWFLAKE.CORTEX_USER TO ROLE {{ROLE}};

-- Let your own login use the role too (Snowsight checks, cost readings).
-- SNOWFLAKE_LOGIN_USER is the name shown by SELECT CURRENT_USER(), exact case; the
-- double quotes are needed when the name has a dot, e.g. "first.last123".
GRANT ROLE {{ROLE}} TO USER "{{LOGIN_USER}}";

-- Service user for the Python code, with the public key of SNOWFLAKE_PRIVATE_KEY_FILE.
CREATE USER IF NOT EXISTS {{USER}}
  TYPE = SERVICE
  DEFAULT_ROLE = {{ROLE}}
  DEFAULT_WAREHOUSE = {{WAREHOUSE}}
  DEFAULT_NAMESPACE = {{DATABASE}}.{{SCHEMA}};
ALTER USER {{USER}} SET RSA_PUBLIC_KEY = '{{PUBLIC_KEY}}';
GRANT ROLE {{ROLE}} TO USER {{USER}};

-- Check: RSA_PUBLIC_KEY_FP should be set.
DESC USER {{USER}};
