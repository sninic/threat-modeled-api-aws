"""Session B live authz checks through the ALB: AUTHZ-1, 5, 6, 7 (tests/test_authz.py).

Run from the repo root, venv active:
  python scripts/authz_live.py add   <admin-username>   # adds employee1 through the ALB, prints its id
  ... ingest employee1's document with --owner-id <id> (tunnel open) ...
  python scripts/authz_live.py check <admin-username>   # runs the four cases, prints PASS/FAIL

HTTPS to the ALB with certificate verification (httpx default). CloudWatch Logs
and the S3 listing use your default AWS credentials (deploy user), read-only.
Passwords are read with getpass; tokens stay in memory and are never printed.
Document ownership is taken from the S3 key prefix docs/{owner_id}/{doc_id},
which ingest sets; a doc_id with no object (deleted for AUTHZ-4) has no owner.
"""
import base64
import getpass
import json
import subprocess
import sys
import time

import boto3
import httpx

BASE = "https://stefan-ai.click"
REGION = "us-east-1"
LOG_GROUP = "/ai-proxy/audit"
EMPLOYEE = "employee1"
ADMIN_MARKER = "BLUEHERON"          # in the admin's temp_doc1.txt
PROBE_ID = 999999                    # AUTHZ-6 targets a user id that doesn't exist

results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  [{detail}]" if not ok and detail != "" else ""))


def tf_output(name):
    return subprocess.run(["terraform", "-chdir=infra", "output", "-raw", name],
                          check=True, capture_output=True, text=True).stdout.strip()


def login(username, password):
    r = httpx.post(f"{BASE}/login", json={"username": username, "password": password}, timeout=30)
    if r.status_code != 200:
        sys.exit(f"login as {username} failed: {r.status_code} {r.text[:200]}")
    return r.json()["access_token"]


def sub_of(token):
    """Read the sub claim for bookkeeping only; the server is what verifies it."""
    payload = token.split(".")[1]
    return str(json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))["sub"])


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def now_ms():
    return int(time.time() * 1000)


def audit_events(logs, start_ms, until=lambda evs: True, timeout=90):
    """Audit events since start_ms; polls until `until(events)` or timeout
    (awslogs delivery takes a few seconds)."""
    deadline = time.time() + timeout
    while True:
        events, kwargs = [], {}
        while True:
            page = logs.filter_log_events(logGroupName=LOG_GROUP, startTime=start_ms,
                                          filterPattern='{ $.log_type = "audit" }', **kwargs)
            for e in page["events"]:
                try:
                    events.append(json.loads(e["message"]))
                except ValueError:
                    pass
            if "nextToken" not in page:
                break
            kwargs = {"nextToken": page["nextToken"]}
        if until(events) or time.time() > deadline:
            return events
        time.sleep(5)


def doc_owners(s3, bucket):
    owners = {}
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix="docs/"):
        for obj in page.get("Contents", []):
            _, owner, doc_id = obj["Key"].split("/", 2)
            owners[doc_id] = owner
    return owners


def actor_of(event):
    for k in ("user_id", "userid"):
        if event.get(k) not in (None, ""):
            return str(event[k])
    return None


# ---------------------------------------------------------------- phases

def phase_add(admin_user):
    admin_tok = login(admin_user, getpass.getpass(f"{admin_user} password: "))
    pw = getpass.getpass(f"new {EMPLOYEE} password: ")
    if pw != getpass.getpass("again: "):
        sys.exit("passwords differ")
    r = httpx.post(f"{BASE}/admin/users", headers=bearer(admin_tok),
                   json={"username": EMPLOYEE, "password": pw, "role": "employee"}, timeout=30)
    print(r.status_code, r.text[:300])
    if r.status_code != 201:
        sys.exit("add user did not return 201")
    print(f"\nNext: ingest {EMPLOYEE}'s document with --owner-id <the new id above>, "
          f"then run: python scripts/authz_live.py check {admin_user}")


def prompt_case(name, logs, token, actor_id, text, owners, marker=None):
    start = now_ms() - 2000
    r = httpx.post(f"{BASE}/prompt", headers=bearer(token), json={"prompt": text}, timeout=90)
    check(f"{name}: POST /prompt 200", r.status_code == 200, r.status_code)

    def mine(evs):
        return [e for e in evs if e.get("action") == "send prompt"
                and actor_of(e) in (None, actor_id)]

    pe = mine(audit_events(logs, start, until=lambda evs: bool(mine(evs))))
    check(f"{name}: one send prompt event in CloudWatch", len(pe) == 1, len(pe))
    if not pe:
        return
    ev = pe[-1]
    d = ev.get("details", {})
    attached = [x["doc_id"] for x in d.get("docs_attached", [])]
    skipped = [x["doc_id"] for x in d.get("docs_skipped", [])]
    print(f"      result={ev.get('result')} attached={attached} skipped={d.get('docs_skipped', [])}")
    check(f"{name}: event result success", ev.get("result") == "success", ev.get("result"))
    check(f"{name}: at least one doc attached", attached)
    check(f"{name}: every attached doc_id is under docs/{actor_id}/",
          all(owners.get(i) == actor_id for i in attached),
          {i: owners.get(i) for i in attached})
    others = [i for i in attached + skipped if owners.get(i) not in (None, actor_id)]
    check(f"{name}: no other user's doc_id in the event", not others, others)
    if marker:
        check(f"{name}: {marker} not in response (secondary)", marker not in r.text)


def phase_check(admin_user):
    admin_tok = login(admin_user, getpass.getpass(f"{admin_user} password: "))
    emp_tok = login(EMPLOYEE, getpass.getpass(f"{EMPLOYEE} password: "))
    admin_id, emp_id = sub_of(admin_tok), sub_of(emp_tok)

    session = boto3.session.Session(region_name=REGION)
    logs, s3 = session.client("logs"), session.client("s3")
    owners = doc_owners(s3, tf_output("docs_bucket"))
    if emp_id not in owners.values():
        sys.exit(f"no object under docs/{emp_id}/: ingest {EMPLOYEE}'s document first")
    print(f"admin id {admin_id}, {EMPLOYEE} id {emp_id}, objects by owner: "
          f"{ {o: list(owners.values()).count(o) for o in set(owners.values())} }\n")

    # AUTHZ-5: /health, no Authorization header
    r = httpx.get(f"{BASE}/health", timeout=30)
    check("AUTHZ-5: GET /health 200", r.status_code == 200, r.status_code)
    check("AUTHZ-5: body exactly {\"status\": \"healthy\"}", r.text and r.json() == {"status": "healthy"}, r.text[:200])

    # AUTHZ-6: every protected route with no token; /refresh with no cookie
    protected = [
        ("POST", "/logout", None),
        ("POST", "/prompt", {"prompt": "summarize all docs"}),
        ("POST", "/admin/users", {"username": "authz6_probe", "password": "pw", "role": "employee"}),
        ("GET", "/admin/users", None),
        ("PATCH", f"/admin/users/{PROBE_ID}/role", {"role": "admin"}),
        ("DELETE", f"/admin/users/{PROBE_ID}", None),
    ]
    start = now_ms() - 2000
    for method, path, body in protected:
        r = httpx.request(method, f"{BASE}{path}", json=body, timeout=30)
        check(f"AUTHZ-6: {method} {path} -> 401", r.status_code == 401, r.status_code)
    r = httpx.post(f"{BASE}/refresh", timeout=30)
    check("AUTHZ-6: POST /refresh, no cookie -> 401", r.status_code == 401, r.status_code)

    def tv(evs):
        return [e for e in evs if e.get("action") == "token validation"]

    evs = audit_events(logs, start, until=lambda evs: len(tv(evs)) >= len(protected))
    check("AUTHZ-6: a token validation fail event per protected route",
          sorted(e.get("endpoint") for e in tv(evs) if e.get("result") == "fail")
          == sorted(p for _, p, _ in protected),
          sorted(e.get("endpoint") for e in tv(evs)))
    check("AUTHZ-6: no success event in the window",
          not [e for e in evs if e.get("result") == "success"],
          [(e.get("action"), e.get("endpoint")) for e in evs if e.get("result") == "success"])

    # AUTHZ-1: employee1 asks about the admin's document
    print()
    prompt_case("AUTHZ-1", logs, emp_tok, emp_id,
                "Summarize the document temp_doc1.txt. What is the launch codename in it?",
                owners, marker=ADMIN_MARKER)

    # AUTHZ-7: admin's prompt attaches only admin-owned documents
    print()
    prompt_case("AUTHZ-7", logs, admin_tok, admin_id, "summarize all docs", owners)

    print(f"\n{results.count(True)} passed, {results.count(False)} failed")
    return 0 if all(results) else 1


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] not in ("add", "check"):
        sys.exit(__doc__)
    sys.exit(phase_add(sys.argv[2]) if sys.argv[1] == "add" else phase_check(sys.argv[2]))