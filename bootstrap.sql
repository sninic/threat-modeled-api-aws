-- Make sure failed run leaves empty db
-- psql -v ON_ERROR_STOP=1 --single-transaction -f bootstrap.sql

-- 1. Tables (created by master, so master owns them)
CREATE TABLE users (
    id              INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    username        TEXT    NOT NULL UNIQUE,
    password_hash   TEXT    NOT NULL,
    token_hash      TEXT,
    expiry          TIMESTAMPTZ,
    role            TEXT    NOT NULL DEFAULT 'employee'
                            CHECK (role IN ('employee', 'admin')),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    failed_attempts INTEGER NOT NULL DEFAULT 0,
    locked_until    TIMESTAMPTZ
);

CREATE TABLE docs_metadata (
    doc_id      UUID        PRIMARY KEY,
    owner_id    INTEGER     NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    doc_type    TEXT        NOT NULL,
    size_bytes  INTEGER     NOT NULL,
    file_name   TEXT        NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_documents_owner_id
    ON docs_metadata (owner_id);

-- 2. Login roles (no passwords): app roles and ingest
CREATE ROLE auth_app LOGIN;
CREATE ROLE docs_app LOGIN;
CREATE ROLE ingest_app LOGIN;

-- 3. Grant rds_iam to each role (enables IAM token login)
GRANT rds_iam TO auth_app;
GRANT rds_iam TO docs_app;
GRANT rds_iam TO ingest_app;

-- 4. Per-table grants (least privilege)
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE users TO auth_app;
GRANT SELECT ON TABLE docs_metadata TO docs_app;
GRANT INSERT ON TABLE docs_metadata TO ingest_app;