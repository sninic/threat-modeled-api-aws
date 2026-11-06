import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
AUTH_DB_PATH = BASE_DIR / "auth.db"
DOCS_DB_PATH = BASE_DIR / "docs.db"
SCHEMA_DIR = BASE_DIR / "schema"

def init_db():
    # applies schema/auth.sql and schema/docs.sql on startup
    with sqlite3.connect(AUTH_DB_PATH) as conn:
        conn.executescript((SCHEMA_DIR / "auth.sql").read_text())
    with sqlite3.connect(DOCS_DB_PATH) as conn:
        conn.executescript((SCHEMA_DIR / "docs.sql").read_text())

def get_auth_db():
    conn = sqlite3.connect(AUTH_DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()

def get_docs_db():
    conn = sqlite3.connect(DOCS_DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()