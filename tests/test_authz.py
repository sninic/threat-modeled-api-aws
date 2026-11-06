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

AUTHZ-4  [live: Session A]
  Actor:    user A, valid token
  Setup:    a docs_metadata row owned by A whose S3 object doesn't exist
            (inserted by master or ingest_app, no upload)
  Request:  POST /prompt  {"prompt": "summarize all docs"}
  Expect:   200; A's other documents are attached; the audit event lists only the
            doc_ids actually attached; a log entry names the missing doc_id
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
  Must not: a 2xx on any of them; any audit event for a protected action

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