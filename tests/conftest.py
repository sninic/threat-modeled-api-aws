# tests/conftest.py
#
# app.config runs Settings() at import, so every required setting must exist
# before any test module imports the app. Values are forced (not setdefault)
# so a real shell or .env value can never reach a test. Nothing here talks to
# AWS: every test overrides the DB, S3, and vendor dependencies.

import os
import tempfile

_ca = tempfile.NamedTemporaryFile(prefix="test-ca-", suffix=".pem", delete=False)
_ca.write(b"not a real CA bundle; tests never open a DB connection\n")
_ca.close()

os.environ.update({
    "JWT_SECRET": "test-only-jwt-secret-not-used-anywhere-else-0123456789",
    "ANTHROPIC_API_KEY": "test-only-not-a-key",
    "AWS_REGION": "us-east-1",
    "DB_HOST": "db.invalid",
    "DB_CA_BUNDLE": _ca.name,
    "DOCS_BUCKET": "test-docs-bucket",
})