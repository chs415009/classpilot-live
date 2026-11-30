"""SQL templates with {{NAME}} placeholders for object names (scripts/run_sql.py).

Client-side rendering instead of IDENTIFIER($var), which Snowflake does not document for
every statement used here (Stage 0 finding). Every value must match a strict pattern
(plain identifier, login name, or base64 key), so nothing else can be injected.
"""

import base64
import os
import re
from pathlib import Path

from classpilot.settings import ObjectNames

IDENTIFIER = re.compile(r"^[A-Z_][A-Z0-9_$]*$")
PLACEHOLDER = re.compile(r"\{\{([A-Z_]+)\}\}")
# Values that are not plain identifiers. LOGIN_USER goes inside double quotes in the
# template and keeps its case ("first.last123"); PUBLIC_KEY goes inside single quotes.
PATTERNS = {
    "LOGIN_USER": re.compile(r"^[A-Za-z0-9_.@$-]+$"),
    "PUBLIC_KEY": re.compile(r"^[A-Za-z0-9+/]+={0,2}$"),
}
# A template with this line runs as ACCOUNTADMIN in Snowsight; run_sql.py only prints it.
PRINT_ONLY = "-- run_sql: print-only"


def object_names(objects: ObjectNames, env: dict[str, str] | None = None) -> dict[str, str]:
    """Placeholder values: account objects from .env (SNOWFLAKE_*), parse-layer objects
    from settings."""
    env = os.environ if env is None else env
    identifiers = {
        "ROLE": env.get("SNOWFLAKE_ROLE", ""),
        "WAREHOUSE": env.get("SNOWFLAKE_WAREHOUSE", ""),
        "DATABASE": env.get("SNOWFLAKE_DATABASE", ""),
        "SCHEMA": env.get("SNOWFLAKE_SCHEMA", ""),
        "USER": env.get("SNOWFLAKE_USER", ""),
        "RAW_STAGE": objects.raw_stage,
        "RAW_FILES": objects.raw_files,
        "PARSED_PAGES": objects.parsed_pages,
        "CHUNKS": objects.chunks,
        "SEARCH_SERVICE": objects.search_service,
    }
    values = {key: value.upper() for key, value in identifiers.items()}
    values["LOGIN_USER"] = env.get("SNOWFLAKE_LOGIN_USER", "")
    return values


def public_key(private_key_file: str, password: str | None = None) -> str:
    """Base64 body of the public key (no BEGIN/END lines), for ALTER USER ...
    SET RSA_PUBLIC_KEY. Derived from the private key, so no .pub file is needed."""
    from cryptography.hazmat.primitives import serialization

    key = serialization.load_pem_private_key(
        Path(private_key_file).expanduser().read_bytes(),
        password=password.encode() if password else None,
    )
    der = key.public_key().public_bytes(
        encoding=serialization.Encoding.DER,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    return base64.b64encode(der).decode()


def is_print_only(template: str) -> bool:
    return PRINT_ONLY in template


def render(template: str, values: dict[str, str]) -> str:
    used = set(PLACEHOLDER.findall(template))
    missing = sorted(used - values.keys())
    if missing:
        raise ValueError(f"unknown placeholders: {missing}")
    bad = sorted(key for key in used if not PATTERNS.get(key, IDENTIFIER).match(values[key]))
    if bad:
        raise ValueError(f"empty or invalid value (check .env / settings): {bad}")
    return PLACEHOLDER.sub(lambda match: values[match.group(1)], template)
