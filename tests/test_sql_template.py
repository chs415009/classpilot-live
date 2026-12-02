"""SQL templates render with plain identifiers only; no SQL is executed."""

from pathlib import Path

import pytest

from classpilot.settings import ObjectNames
from classpilot.sql_template import (
    PLACEHOLDER,
    is_print_only,
    object_names,
    public_key,
    render,
)

SQL_DIR = Path(__file__).parents[1] / "sql"
ENV = {
    "SNOWFLAKE_ROLE": "TEST_ROLE",
    "SNOWFLAKE_WAREHOUSE": "TEST_WH",
    "SNOWFLAKE_DATABASE": "TEST_DB",
    "SNOWFLAKE_SCHEMA": "agent",
    "SNOWFLAKE_USER": "TEST_SVC",
    "SNOWFLAKE_LOGIN_USER": "First.Last123",
}
KEY = "MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEAtest+/key=="


@pytest.mark.parametrize("name", ["04_parse_objects.sql", "05_search_service_v2.sql"])
def test_templates_render_completely(name):
    sql = render((SQL_DIR / name).read_text(encoding="utf-8"), object_names(ObjectNames(), ENV))
    assert not PLACEHOLDER.search(sql)
    assert "USE SCHEMA TEST_DB.AGENT;" in sql


def test_parse_objects_use_the_configured_names():
    objects = ObjectNames(raw_stage="MY_STAGE", chunks="MY_CHUNKS")
    sql = render(
        (SQL_DIR / "04_parse_objects.sql").read_text(encoding="utf-8"), object_names(objects, ENV)
    )
    assert "CREATE STAGE IF NOT EXISTS MY_STAGE" in sql
    assert "CREATE TABLE IF NOT EXISTS MY_CHUNKS" in sql
    assert "ENCRYPTION = (TYPE = 'SNOWFLAKE_SSE')" in sql


@pytest.mark.parametrize("bad", ["X; DROP TABLE Y", "a.b", "", "1ABC"])
def test_non_identifiers_are_rejected(bad):
    with pytest.raises(ValueError, match="invalid value"):
        render("USE ROLE {{ROLE}};", object_names(ObjectNames(), {**ENV, "SNOWFLAKE_ROLE": bad}))


def test_unknown_placeholder_is_rejected():
    with pytest.raises(ValueError, match="unknown placeholders"):
        render("SELECT {{NOPE}}", object_names(ObjectNames(), ENV))


def test_setup_objects_use_only_env_names():
    values = {**object_names(ObjectNames(), ENV), "PUBLIC_KEY": KEY}
    sql = render((SQL_DIR / "01_setup_objects.sql").read_text(encoding="utf-8"), values)
    assert not PLACEHOLDER.search(sql)
    assert "CLASSPILOT" not in sql
    assert "CREATE ROLE IF NOT EXISTS TEST_ROLE;" in sql
    assert "CREATE SCHEMA IF NOT EXISTS TEST_DB.AGENT;" in sql
    assert "CREATE STAGE" in sql  # sql/04 needs it on a new account
    assert 'GRANT ROLE TEST_ROLE TO USER "First.Last123";' in sql  # case kept, quoted
    assert "CREATE USER IF NOT EXISTS TEST_SVC" in sql
    assert f"SET RSA_PUBLIC_KEY = '{KEY}';" in sql


def test_check_account_uses_env_warehouse():
    sql = render(
        (SQL_DIR / "00_check_account.sql").read_text(encoding="utf-8"),
        object_names(ObjectNames(), ENV),
    )
    assert "USE WAREHOUSE TEST_WH;" in sql
    assert "CLASSPILOT" not in sql


def test_account_setup_templates_are_print_only():
    assert is_print_only((SQL_DIR / "00_check_account.sql").read_text(encoding="utf-8"))
    assert is_print_only((SQL_DIR / "01_setup_objects.sql").read_text(encoding="utf-8"))
    assert not is_print_only((SQL_DIR / "04_parse_objects.sql").read_text(encoding="utf-8"))
    assert not is_print_only((SQL_DIR / "05_search_service_v2.sql").read_text(encoding="utf-8"))


@pytest.mark.parametrize("bad", ['a"; DROP USER X; --', "", "a b"])
def test_bad_login_user_is_rejected(bad):
    with pytest.raises(ValueError, match="LOGIN_USER"):
        render(
            'GRANT ROLE R TO USER "{{LOGIN_USER}}";',
            object_names(ObjectNames(), {**ENV, "SNOWFLAKE_LOGIN_USER": bad}),
        )


def test_public_key_matches_the_private_key(tmp_path):
    serialization = pytest.importorskip("cryptography.hazmat.primitives.serialization")
    rsa = pytest.importorskip("cryptography.hazmat.primitives.asymmetric.rsa")
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    path = tmp_path / "rsa_key.p8"
    path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    pem = key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    body = "".join(line for line in pem.decode().splitlines() if "-----" not in line)
    assert public_key(str(path)) == body
    render("SET RSA_PUBLIC_KEY = '{{PUBLIC_KEY}}';", {"PUBLIC_KEY": body})
