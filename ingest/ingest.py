#!/usr/bin/env python3
"""Ingest one document: a docs_metadata row and its S3 object.

Stands in for a connector sync job (cloud_design_decisions.md, Local ingest).
Run from the workstation, bastion tunnel open, under the ingest role through
an AWS CLI profile. Write order (decided 2026-12-07): open a transaction and
INSERT the metadata row as ingest_app, then S3 PutObject tagged owner_id, then
COMMIT. FK and PK checks run before anything reaches S3, and the row is not
visible until the object exists.

Usage:
  python ingest/ingest.py --owner-id 7 path/to/report.md
  # retry after a failed COMMIT (object written, row state unknown):
  python ingest/ingest.py --owner-id 7 --doc-id <uuid> path/to/report.md

Settings come from flags, or from the same env var names as the root .env:
  DOCS_BUCKET, DB_HOST, DB_CA_BUNDLE, DB_HOSTADDR, DB_CONNECT_PORT, AWS_REGION

Standalone on purpose: it does not import app.config, whose Settings() would
demand the JWT secret and vendor key.
"""
from __future__ import annotations

import argparse
import os
import sys
import uuid
from pathlib import Path
from urllib.parse import urlencode

import boto3
import psycopg
from botocore.exceptions import BotoCoreError, ClientError

MAX_DOC_BYTES = 65_536  # must equal MAX_DOC_BYTES in app/proxy/routes.py
ALLOWED_DOC_TYPES = frozenset({"txt", "md", "csv", "json", "xml", "rst", "log", "html"})
INGEST_ROLE_NAME = "ingest_app_role"
DEFAULT_PROFILE = "ai-proxy-ingest"
DB_USER = "ingest_app"
DB_NAME = "postgres"
DB_PORT = 5432  # the token is signed for the real RDS port, never the tunnel port


class IngestError(Exception):
    """A check failed; message is safe to print."""


def read_document(path: Path) -> tuple[bytes, str]:
    """Local checks. Returns the exact bytes that will be uploaded."""
    if not path.is_file():
        raise IngestError(f"not a regular file: {path}")
    doc_type = path.suffix.lstrip(".").lower()
    if doc_type not in ALLOWED_DOC_TYPES:
        raise IngestError(f"document type not accepted: {doc_type!r}")
    # Read once and check the bytes we read (no stat-then-read gap).
    with path.open("rb") as f:
        data = f.read(MAX_DOC_BYTES + 1)
    if len(data) > MAX_DOC_BYTES:
        raise IngestError(f"file is over the {MAX_DOC_BYTES}-byte limit")
    try:
        data.decode("utf-8")
    except UnicodeDecodeError as e:
        raise IngestError(f"file is not valid UTF-8 (byte {e.start})") from None
    return data, doc_type


def assert_ingest_identity(session: boto3.Session) -> None:
    """Refuse to run under any identity other than the ingest role.

    Without this, a profile that resolves to the deploy key (--profile default,
    or a profile with keys but no role_arn) runs with AdministratorAccess and
    the role's scoping never applies, with no error.
    """
    arn = session.client("sts").get_caller_identity()["Arn"]
    if f":assumed-role/{INGEST_ROLE_NAME}/" not in arn:
        raise IngestError(
            f"not running as {INGEST_ROLE_NAME} (caller is {arn}); check --profile"
        )


def put_document(s3, bucket: str, key: str, data: bytes, owner_id: int) -> None:
    # Tagging on upload needs s3:PutObject and s3:PutObjectTagging.
    s3.put_object(
        Bucket=bucket,
        Key=key,
        Body=data,
        Tagging=urlencode({"owner_id": str(owner_id)}),
    )


def connect_ingest_db(
    session: boto3.Session,
    *,
    region: str,
    db_host: str,
    db_hostaddr: str | None,
    db_connect_port: int,
    ca_bundle: Path,
) -> psycopg.Connection:
    token = session.client("rds", region_name=region).generate_db_auth_token(
        DBHostname=db_host, Port=DB_PORT, DBUsername=DB_USER, Region=region
    )
    conninfo = {
        "host": db_host,  # certificate is checked against this name
        "hostaddr": db_hostaddr,  # tunnel: 127.0.0.1; None drops it
        "port": db_connect_port,
        "dbname": DB_NAME,
        "user": DB_USER,
        "password": token,
        "sslmode": "verify-full",  # hardcoded, not a flag
        "sslrootcert": str(ca_bundle),
        "connect_timeout": 5,
    }
    # autocommit stays off (psycopg default): the INSERT opens a transaction
    # that only COMMIT makes visible.
    return psycopg.connect(**{k: v for k, v in conninfo.items() if v is not None})


def insert_metadata(
    conn: psycopg.Connection,
    *,
    doc_id: uuid.UUID,
    owner_id: int,
    doc_type: str,
    size_bytes: int,
    file_name: str,
) -> None:
    # No RETURNING: it would need SELECT, which ingest_app doesn't hold.
    conn.execute(
        "INSERT INTO docs_metadata (doc_id, owner_id, doc_type, size_bytes, file_name)"
        " VALUES (%s, %s, %s, %s, %s)",
        (doc_id, owner_id, doc_type, size_bytes, file_name),
    )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    env = os.environ.get
    p = argparse.ArgumentParser(description="Ingest one document into S3 + docs_metadata")
    p.add_argument("file", type=Path)
    p.add_argument("--owner-id", type=int, required=True, help="users.id of the owner")
    p.add_argument("--doc-id", type=uuid.UUID, help="reuse the doc_id printed after a failed COMMIT, to retry")
    p.add_argument("--profile", default=DEFAULT_PROFILE, help="AWS CLI profile that assumes the ingest role")
    p.add_argument("--region", default=env("AWS_REGION"))
    p.add_argument("--bucket", default=env("DOCS_BUCKET"))
    p.add_argument("--db-host", default=env("DB_HOST"))
    p.add_argument("--db-hostaddr", default=env("DB_HOSTADDR"))
    p.add_argument("--db-connect-port", type=int, default=int(env("DB_CONNECT_PORT") or DB_PORT))
    p.add_argument("--ca-bundle", type=Path, default=env("DB_CA_BUNDLE"))
    args = p.parse_args(argv)
    missing = [
        flag for flag, val in (
            ("--region/AWS_REGION", args.region),
            ("--bucket/DOCS_BUCKET", args.bucket),
            ("--db-host/DB_HOST", args.db_host),
            ("--ca-bundle/DB_CA_BUNDLE", args.ca_bundle),
        ) if not val
    ]
    if missing:
        p.error("missing: " + ", ".join(missing))
    if args.owner_id <= 0:
        p.error("--owner-id must be a positive integer")
    if not Path(args.ca_bundle).is_file():
        p.error(f"CA bundle not found: {args.ca_bundle}")
    return args


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        data, doc_type = read_document(args.file)
    except IngestError as e:
        print(f"rejected: {e}", file=sys.stderr)
        return 2

    session = boto3.Session(profile_name=args.profile, region_name=args.region)
    try:
        assert_ingest_identity(session)
    except IngestError as e:
        print(f"refused: {e}", file=sys.stderr)
        return 3

    doc_id = args.doc_id or uuid.uuid4()
    key = f"docs/{args.owner_id}/{doc_id}"
    s3 = session.client("s3", region_name=args.region)

    try:
        conn = connect_ingest_db(
            session,
            region=args.region,
            db_host=args.db_host,
            db_hostaddr=args.db_hostaddr,
            db_connect_port=args.db_connect_port,
            ca_bundle=Path(args.ca_bundle),
        )
    except psycopg.Error as e:
        print(f"db connect failed ({_describe(e)}); nothing written", file=sys.stderr)
        return 5

    # Any exit before conn.commit() leaves the transaction uncommitted, and
    # close() discards it: no metadata row.
    try:
        # 1. INSERT in the open transaction. FK and PK are checked here,
        #    before anything reaches S3.
        try:
            insert_metadata(
                conn,
                doc_id=doc_id,
                owner_id=args.owner_id,
                doc_type=doc_type,
                size_bytes=len(data),
                file_name=args.file.name,
            )
        except psycopg.errors.ForeignKeyViolation:
            print(f"rejected by FK: no user with id {args.owner_id}; nothing written", file=sys.stderr)
            return 4
        except psycopg.errors.UniqueViolation:
            print(f"doc_id {doc_id} already has a metadata row; nothing written", file=sys.stderr)
            return 4
        except psycopg.Error as e:
            print(f"metadata insert failed ({_describe(e)}); nothing written", file=sys.stderr)
            return 5

        # 2. S3. On failure the row is discarded; the object normally isn't
        #    there, but a lost response can leave one (orphan, never fetched).
        try:
            put_document(s3, args.bucket, key, data, args.owner_id)
        except (BotoCoreError, ClientError) as e:
            print(f"s3 write failed ({_describe(e)}); metadata row discarded", file=sys.stderr)
            return 6
        print(f"s3: wrote {key} ({len(data)} bytes, tag owner_id={args.owner_id})")

        # 3. COMMIT. A failure here leaves the object and an unknown row state.
        try:
            conn.commit()
        except psycopg.Error as e:
            print(
                f"commit failed ({_describe(e)}); object is at {key}, row state unknown.\n"
                f"retry with: --owner-id {args.owner_id} --doc-id {doc_id}\n"
                f"(a 'doc_id already has a metadata row' result means the commit had succeeded)",
                file=sys.stderr,
            )
            return 5
    finally:
        conn.close()

    print(f"db: committed docs_metadata row doc_id={doc_id}")
    return 0


def _describe(e: Exception) -> str:
    first_line = str(e).splitlines()[0] if str(e) else ""
    return f"{type(e).__name__}: {first_line}"


if __name__ == "__main__":
    sys.exit(main())