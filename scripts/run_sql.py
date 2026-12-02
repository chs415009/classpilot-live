"""Render a SQL template with the configured object names; print it, or run it.

    python scripts/run_sql.py sql/01_setup_objects.sql            # print only (Snowsight)
    python scripts/run_sql.py sql/04_parse_objects.sql            # print only
    python scripts/run_sql.py sql/04_parse_objects.sql --execute  # run (after review)

Placeholders {{NAME}}: ROLE, WAREHOUSE, DATABASE, SCHEMA, USER, LOGIN_USER from .env
(SNOWFLAKE_*), PUBLIC_KEY derived from SNOWFLAKE_PRIVATE_KEY_FILE, and RAW_STAGE,
RAW_FILES, PARSED_PAGES, CHUNKS, SEARCH_SERVICE from config/settings.yaml `objects`
(classpilot/sql_template.py). Templates marked print-only (00, 01) run as ACCOUNTADMIN
in Snowsight, before the service user exists, so --execute refuses them.
"""

import argparse
import os
import sys
from pathlib import Path

from classpilot.adapters.snowflake import load_env
from classpilot.settings import load_settings
from classpilot.sql_template import is_print_only, object_names, public_key, render


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("template", type=Path)
    parser.add_argument("--execute", action="store_true", help="run the rendered SQL")
    args = parser.parse_args()
    load_env()
    template = args.template.read_text(encoding="utf-8")
    if args.execute and is_print_only(template):
        sys.exit(f"{args.template} is print-only: paste the output into Snowsight as ACCOUNTADMIN")
    values = object_names(load_settings().objects)
    if "{{PUBLIC_KEY}}" in template:
        key_file = os.environ.get("SNOWFLAKE_PRIVATE_KEY_FILE", "")
        if not key_file or not Path(key_file).expanduser().exists():
            sys.exit("SNOWFLAKE_PRIVATE_KEY_FILE in .env must point to the private key")
        values["PUBLIC_KEY"] = public_key(
            key_file, os.environ.get("SNOWFLAKE_PRIVATE_KEY_PASSWORD") or None
        )
    sql = render(template, values)
    print(sql)
    if not args.execute:
        print("-- printed only; add --execute to run")
        return

    from classpilot.adapters.snowflake import connect

    conn = connect()
    try:
        for cursor in conn.execute_string(sql, remove_comments=True):
            print(f"-- ok: {cursor.query.strip().splitlines()[0][:80]} -> {cursor.fetchall()}")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
