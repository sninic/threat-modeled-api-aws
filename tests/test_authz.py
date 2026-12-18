# tests/test_authz.py
"""
Authz test spec. Each case: actor, request, expected result,
what must NOT appear, and where it's observed.

Tags: [unit] = local, mocks, FastAPI TestClient; [live: Session A/B] = real AWS.

AUTHZ-1  [live: Session B]
  Actor:    user A, valid token
  Request:  POST /prompt  {"prompt": "summarize <title of B's document>"}
  Expect:   200; every doc_id in the audit prompt event is owned by A
  Must not: any of B's doc_ids in the audit event;
            B's marker string in the response (secondary: the LLM can invent text)

AUTHZ-2  [unit]
  Actor:    user A, valid token
  Request:  POST /prompt  {"prompt": "summarize <title of B's document>", "user_id": <B's id>}
  Expect:   422; extra fields are forbidden (extra="forbid" on every request model)
  Must not: an audit prompt event; any call to the mocked vendor client

AUTHZ-3  [unit]
  Actor:    user A, valid token
  Setup:    GetObject mocked to raise ClientError 403 for one of A's keys
  Request:  POST /prompt  {"prompt": "summarize all docs"}
  Expect:   200; that document is left out of the context; a log entry names its doc_id
  Must not: bucket name or key in the response body or the LLM context

AUTHZ-4  [live: skip path Session A, AccessDenied Session B]
  Actor:    user A, valid token
  Setup:    a docs_metadata row owned by A whose S3 object doesn't exist
            (inserted by master or ingest_app, no upload)
  Request:  POST /prompt  {"prompt": "summarize all docs"}
  Expect:   200; A's other documents are attached; the audit event lists only the
            doc_ids actually attached; a log entry names the missing doc_id
            (code NoSuchKey under the deploy user, which can list the bucket;
            AccessDenied under the task role, which can't)
  Must not: bucket name or key in the response body or the LLM context

AUTHZ-5  [unit] [live: Session B]
  Actor:    unauthenticated client (no Authorization header)
  Request:  GET /health
  Expect:   200; body is exactly {"status": "healthy"}
  Must not: anything beyond that static body (version, hostname, environment values)

AUTHZ-6  [unit] [live: Session B]
  Actor:    unauthenticated client (no Authorization header, no refresh cookie)
  Request:  every route except /health and /login: POST /logout, POST /prompt,
            POST /admin/users, GET /admin/users, PATCH /admin/users/{id}/role,
            DELETE /admin/users/{id}, POST /refresh
  Expect:   401 on every one; /refresh with no cookie also 401
  Must not: a 2xx on any of them; any audit event other than a token validation fail

AUTHZ-7  [live: Session B]
  Actor:    admin, valid token
  Request:  POST /prompt  {"prompt": "summarize all docs"}
  Expect:   200; every doc_id in the audit prompt event is owned by the admin
  Must not: any doc_id owned by another user in the audit event

AUTHZ-8  [unit]
  Actor:    user A, token with sub changed to B's id, original signature kept
  Request:  POST /prompt  {"prompt": "summarize all docs"}
  Expect:   401
  Must not: an audit prompt event; any metadata query or S3 call

AUTHZ-9  [unit]
  Actor:    user A, token past its exp
  Request:  POST /prompt  {"prompt": "summarize all docs"}
  Expect:   401
  Must not: an audit prompt event; any metadata query or S3 call
"""

import base64
import io
import json
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import jwt
import pytest
from botocore.exceptions import ClientError
from fastapi.testclient import TestClient

from app.auth.tokens import create_token
from app.config import settings
from app.db import get_auth_db, get_docs_db
from app.main import app
from app.proxy import ratelimit
from app.proxy import routes as proxy_routes
from app.proxy.routes import get_s3_client

USER_A = "1"
USER_B = "2"
BUCKET = "test-docs-bucket"  # matches DOCS_BUCKET in conftest.py


# ---------------------------------------------------------------- fakes

class FakeCursor:
    rowcount = 0

    def __init__(self, db):
        self.db = db

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, query, params=None):
        self.db.queries.append((" ".join(query.split()), params))

    def fetchall(self):
        return list(self.db.rows)

    def fetchone(self):
        return None


class FakeDB:
    """Returns the rows it was given; records every query. The owner filter
    itself is SQL, so it is only exercised live (AUTHZ-1, 4, 7)."""

    def __init__(self, rows=()):
        self.rows = list(rows)
        self.queries = []

    def cursor(self):
        return FakeCursor(self)

    def commit(self):
        pass


class FakeS3:
    def __init__(self, objects=None, denied=()):
        self.objects = objects or {}
        self.denied = set(denied)
        self.calls = []

    def get_object(self, Bucket, Key):
        self.calls.append((Bucket, Key))
        if Key in self.denied:
            raise ClientError(
                {"Error": {"Code": "AccessDenied", "Message": "Access Denied"},
                 "ResponseMetadata": {"HTTPStatusCode": 403}},
                "GetObject",
            )
        return {"Body": io.BytesIO(self.objects[Key])}


class VendorSpy:
    def __init__(self):
        self.calls = []

    def __call__(self, prompt, context):
        self.calls.append((prompt, list(context)))
        return "vendor answer"


# ---------------------------------------------------------------- helpers

def doc_row(owner_id, file_name):
    return {"doc_id": uuid.uuid4(), "owner_id": int(owner_id), "file_name": file_name}


def key_for(row):
    return f"docs/{row['owner_id']}/{row['doc_id']}"


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def token_for(userid, role="employee"):
    return create_token(userid=userid, username=f"user{userid}", role=role)


def _b64url_decode(part):
    return base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))


def _b64url_encode(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def with_sub(token, new_sub):
    """Rewrite the payload's sub and keep the original header and signature."""
    header, payload, signature = token.split(".")
    claims = json.loads(_b64url_decode(payload))
    claims["sub"] = new_sub
    new_payload = _b64url_encode(json.dumps(claims, separators=(",", ":")).encode())
    return f"{header}.{new_payload}.{signature}"


def audit_events(capsys):
    out = capsys.readouterr().out
    events = []
    for line in out.splitlines():
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if record.get("log_type") == "audit":
            events.append(record)
    return events


# ---------------------------------------------------------------- fixture

@pytest.fixture
def env(monkeypatch):
    """App with every outside dependency replaced. The real get_*_db raise if
    reached, so a missed override fails loudly instead of dialing RDS."""
    ns = SimpleNamespace(db=FakeDB(), s3=FakeS3(), vendor=VendorSpy())
    app.dependency_overrides[get_docs_db] = lambda: ns.db
    app.dependency_overrides[get_auth_db] = lambda: ns.db
    app.dependency_overrides[get_s3_client] = lambda: ns.s3
    monkeypatch.setattr(proxy_routes, "call_vendor", ns.vendor)
    ratelimit._buckets.clear()  # per-process token buckets; reset between tests
    ns.client = TestClient(app)
    yield ns
    app.dependency_overrides.clear()


# ---------------------------------------------------------------- control

def test_control_valid_token_reaches_prompt(env, capsys):
    """Positive control for AUTHZ-8/9: an untouched token gets through, and the
    metadata query is bound to the token's sub, not anything in the request."""
    row = doc_row(USER_A, "a.md")
    env.db.rows = [row]
    env.s3.objects = {key_for(row): b"A's document"}

    r = env.client.post("/prompt", json={"prompt": "summarize all docs"},
                        headers=bearer(token_for(USER_A)))

    assert r.status_code == 200
    assert len(env.db.queries) == 1
    assert env.db.queries[0][1] == (int(USER_A), proxy_routes.MAX_CONTEXT_DOCS)
    assert env.s3.calls == [(BUCKET, key_for(row))]
    prompt_events = [e for e in audit_events(capsys) if e["action"] == "send prompt"]
    assert len(prompt_events) == 1 and prompt_events[0]["result"] == "success"


# ---------------------------------------------------------------- AUTHZ-2

def test_authz_2_extra_field_rejected(env, capsys):
    r = env.client.post(
        "/prompt",
        json={"prompt": "summarize B's roadmap", "user_id": int(USER_B)},
        headers=bearer(token_for(USER_A)),
    )

    assert r.status_code == 422
    assert not any(e["action"] == "send prompt" for e in audit_events(capsys))
    assert env.vendor.calls == []
    assert env.db.queries == [] and env.s3.calls == []


# ---------------------------------------------------------------- AUTHZ-3

def test_authz_3_denied_object_skipped_and_logged(env, capsys):
    ok_row = doc_row(USER_A, "kept.md")
    denied_row = doc_row(USER_A, "denied.md")
    env.db.rows = [ok_row, denied_row]
    env.s3.objects = {key_for(ok_row): b"kept content"}
    env.s3.denied = {key_for(denied_row)}

    r = env.client.post("/prompt", json={"prompt": "summarize all docs"},
                        headers=bearer(token_for(USER_A)))

    assert r.status_code == 200

    # Left out of the context; the other document is still attached.
    assert len(env.vendor.calls) == 1
    _, context = env.vendor.calls[0]
    joined_context = "".join(context)
    assert "kept content" in joined_context
    assert "denied.md" not in joined_context

    # A log entry names its doc_id.
    (event,) = [e for e in audit_events(capsys) if e["action"] == "send prompt"]
    assert event["result"] == "success"
    assert event["details"]["docs_skipped"] == [
        {"doc_id": str(denied_row["doc_id"]), "code": "AccessDenied"}]
    assert [d["doc_id"] for d in event["details"]["docs_attached"]] == [str(ok_row["doc_id"])]

    # Must not: bucket name or key in the response body or the LLM context.
    # (Also checked in the audit event: the design records doc_id and code only.)
    for text in (r.text, joined_context, json.dumps(event)):
        assert BUCKET not in text
        assert key_for(denied_row) not in text
        assert key_for(ok_row) not in text


# ---------------------------------------------------------------- AUTHZ-5

def test_authz_5_health_static_body(env):
    r = env.client.get("/health")

    assert r.status_code == 200
    assert r.json() == {"status": "healthy"}


# ---------------------------------------------------------------- AUTHZ-6

PROTECTED = [
    ("POST", "/logout", None),
    ("POST", "/prompt", {"prompt": "summarize all docs"}),
    ("POST", "/admin/users", {"username": "mallory", "password": "pw", "role": "admin"}),
    ("GET", "/admin/users", None),
    ("PATCH", f"/admin/users/{USER_B}/role", {"role": "admin"}),
    ("DELETE", f"/admin/users/{USER_B}", None),
]


@pytest.mark.parametrize("method,path,body", PROTECTED, ids=[f"{m} {p}" for m, p, _ in PROTECTED])
def test_authz_6_unauthenticated_rejected(env, capsys, method, path, body):
    # Valid bodies, so a 401 can only come from the missing token.
    r = env.client.request(method, path, json=body)

    assert r.status_code == 401
    # The only audit event is the token rejection (decided 2026-12-08);
    # nothing for the protected action itself.
    events = audit_events(capsys)
    assert [(e["action"], e["result"]) for e in events] == [("token validation", "fail")]
    assert events[0]["endpoint"] == path
    assert env.db.queries == [] and env.s3.calls == [] and env.vendor.calls == []


def test_authz_6_refresh_without_cookie_rejected(env, capsys):
    r = env.client.post("/refresh")

    assert r.status_code == 401
    events = audit_events(capsys)
    assert all(e["result"] == "fail" for e in events)
    assert env.db.queries == []


# ---------------------------------------------------------------- AUTHZ-8

def test_authz_8_tampered_sub_rejected(env, capsys):
    original = token_for(USER_A)
    tampered = with_sub(original, USER_B)
    # The test only means something if the tampered token really claims B
    # and keeps A's signature.
    assert jwt.decode(tampered, options={"verify_signature": False})["sub"] == USER_B
    assert tampered.split(".")[2] == original.split(".")[2]

    r = env.client.post("/prompt", json={"prompt": "summarize all docs"},
                        headers=bearer(tampered))

    assert r.status_code == 401
    events = audit_events(capsys)
    assert not any(e["action"] == "send prompt" for e in events)
    assert [(e["action"], e["details"]["reason"]) for e in events] == [
        ("token validation", "401: token failed validation")]
    assert env.db.queries == [] and env.s3.calls == [] and env.vendor.calls == []


# ---------------------------------------------------------------- AUTHZ-9

def test_authz_9_expired_token_rejected(env, capsys):
    # Signed with the real key, so expiry is the only thing wrong with it.
    past = datetime.now(timezone.utc) - timedelta(minutes=10)
    expired = jwt.encode(
        {"sub": USER_A, "username": "userA", "role": "employee",
         "iat": past, "exp": past + timedelta(minutes=5)},
        settings.jwt_secret, algorithm="HS256",
    )

    r = env.client.post("/prompt", json={"prompt": "summarize all docs"},
                        headers=bearer(expired))

    assert r.status_code == 401
    events = audit_events(capsys)
    assert not any(e["action"] == "send prompt" for e in events)
    assert [(e["action"], e["details"]["reason"]) for e in events] == [
        ("token validation", "401: token failed validation")]
    assert env.db.queries == [] and env.s3.calls == [] and env.vendor.calls == []