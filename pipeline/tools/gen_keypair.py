"""Create the RSA key pair for a pipeline Snowflake service user.

  CLASSPILOT_PIPELINE_SVC  ingest API (default)
  CLASSPILOT_DBT_SVC       dbt (pipeline/dbt), owner role

Writes the private key OUTSIDE the repo (default: <home>/.snowflake/<user>_key.p8),
readable only by the current user (mode 600)
and prints:
  - the ALTER USER statement that registers the public key (run it as ACCOUNTADMIN)
  - the .env lines that point the API at the private key

Usage:  python pipeline/tools/gen_keypair.py [--user CLASSPILOT_DBT_SVC] [path/to/private_key.p8]
Never commit the private key. The public key is not secret.
"""
import argparse
import getpass
import os
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

USERS = {
    # user: (.env variable for the user, .env variable for the key file, role line or None)
    "CLASSPILOT_PIPELINE_SVC": ("PIPELINE_SNOWFLAKE_USER", "PIPELINE_SNOWFLAKE_PRIVATE_KEY_FILE",
                                "PIPELINE_SNOWFLAKE_ROLE=CLASSPILOT_PIPELINE_ROLE"),
    "CLASSPILOT_DBT_SVC": ("PIPELINE_DBT_USER", "PIPELINE_DBT_PRIVATE_KEY_FILE", None),
}

parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
parser.add_argument("--user", default="CLASSPILOT_PIPELINE_SVC", choices=sorted(USERS))
parser.add_argument("key_path", nargs="?", help="where to write the private key (outside the repo)")
cli = parser.parse_args()
USER = cli.user
user_var, key_var, role_line = USERS[USER]

default_name = "classpilot_pipeline_key.p8" if USER == "CLASSPILOT_PIPELINE_SVC" else "classpilot_dbt_key.p8"
key_path = Path(cli.key_path) if cli.key_path else Path.home() / ".snowflake" / default_name
key_path = key_path.expanduser().resolve()
if key_path.exists():
    raise SystemExit(f"{key_path} already exists; delete it first or pass another path")
if (Path.cwd() / ".git").exists() and key_path.is_relative_to(Path.cwd().resolve()):
    raise SystemExit("Refusing to write the private key inside the repo; choose a path outside it")

# dbt's profile (pipeline/dbt/profiles.yml) reads an unencrypted key, so no passphrase for it
if USER == "CLASSPILOT_DBT_SVC":
    passphrase = ""
else:
    passphrase = getpass.getpass("Passphrase for the private key (Enter for none): ")
encryption = (
    serialization.BestAvailableEncryption(passphrase.encode())
    if passphrase
    else serialization.NoEncryption()
)

private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
pem = private_key.private_bytes(
    encoding=serialization.Encoding.PEM,
    format=serialization.PrivateFormat.PKCS8,
    encryption_algorithm=encryption,
)
key_path.parent.mkdir(parents=True, exist_ok=True)
# Create the file with mode 600 from the start (no window where others can read it)
fd = os.open(key_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
with os.fdopen(fd, "wb") as f:
    f.write(pem)

public_pem = private_key.public_key().public_bytes(
    encoding=serialization.Encoding.PEM,
    format=serialization.PublicFormat.SubjectPublicKeyInfo,
).decode()
public_body = "".join(line for line in public_pem.splitlines() if "-----" not in line)

print(f"\nPrivate key written to: {key_path}  (keep it private, never commit it)\n")
print("1) Run in Snowflake as ACCOUNTADMIN:\n")
print(f"ALTER USER {USER} SET RSA_PUBLIC_KEY = '{public_body}';\n")
print("2) Put these in your .env:\n")
print(f"{user_var}={USER}")
if role_line:
    print(role_line)
print(f"{key_var}={key_path.as_posix()}")
if passphrase:
    print("PIPELINE_SNOWFLAKE_PRIVATE_KEY_PASSPHRASE=<the passphrase you just typed>")
