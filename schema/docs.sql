CREATE TABLE IF NOT EXISTS documents (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id    INTEGER NOT NULL,          -- logical ref to auth.db users.id
    doc_type    TEXT    NOT NULL,
    size_bytes  INTEGER NOT NULL,
    file_name   TEXT    NOT NULL,
    content     TEXT    NOT NULL,          -- inline
    created_at  TEXT    NOT NULL DEFAULT (datetime('now'))
);