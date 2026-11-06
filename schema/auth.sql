CREATE TABLE IF NOT EXISTS users (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    username        TEXT    NOT NULL UNIQUE,
    password_hash   TEXT    NOT NULL,
    token_hash      TEXT    ,
    expiry          TEXT    ,
    role            TEXT    NOT NULL DEFAULT 'employee'
                            CHECK (role IN ('employee','admin')),
    created_at      TEXT    NOT NULL DEFAULT (datetime('now')),
    failed_attempts INTEGER NOT NULL DEFAULT 0,
    locked_until    TEXT
);