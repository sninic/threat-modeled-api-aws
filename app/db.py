# app/db.py
import boto3
import psycopg
from psycopg.rows import dict_row

from app.config import settings

# Postgres login roles created in db/bootstrap.sql (GRANT rds_iam, no password).
AUTH_DB_USER = "auth_app"
DOCS_DB_USER = "docs_app"

# Credentials come from boto3's default chain (task role in ECS, CLI profile on
# the workstation). This code never sees or handles them.
_rds = boto3.client("rds", region_name=settings.aws_region)


def _connect(db_user: str) -> psycopg.Connection:
    # Local SigV4 presign; no AWS API call. Valid 15 minutes.
    token = _rds.generate_db_auth_token(
        DBHostname=settings.db_host,
        Port=settings.db_port,
        DBUsername=db_user,
        Region=settings.aws_region,
    )
    params = {
        "host": settings.db_host,
        "port": settings.db_connect_port or settings.db_port,
        "dbname": settings.db_name,
        "user": db_user,
        "password": token,
        "sslmode": "verify-full",
        "sslrootcert": str(settings.db_ca_bundle),
        "connect_timeout": 5,
    }
    if settings.db_hostaddr:
        params["hostaddr"] = settings.db_hostaddr
    return psycopg.connect(**params, row_factory=dict_row)


def get_auth_db():
    conn = _connect(AUTH_DB_USER)
    try:
        yield conn
    finally:
        conn.close()


def get_docs_db():
    conn = _connect(DOCS_DB_USER)
    try:
        yield conn
    finally:
        conn.close()