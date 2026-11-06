import argparse
import sqlite3
from pathlib import Path
import sys

from app.db import DOCS_DB_PATH, AUTH_DB_PATH

MAX_BYTES = 10 * 1024  # 10 KB

def read_file(file_path: Path):
    if not file_path.exists():
        raise FileNotFoundError(f"File not found: {file_path}.")
    
    doc_type = file_path.suffix.lstrip('.').lower()
    if doc_type not in ('txt', 'md', 'csv', 'json', 'xml', 'rst', 'log', 'html'):
        raise ValueError(f"Document type not accepted: {doc_type}.")
    
    size_bytes = file_path.stat().st_size
    if size_bytes > MAX_BYTES:
        raise ValueError(f"File is larger than the 10KB limit ({size_bytes} bytes).")
    
    with file_path.open("r", encoding="utf-8") as file:
        return {
            "doc_type": doc_type, 
            "size_bytes": size_bytes, 
            "content": file.read()}

def ingest_document(file_path: Path, owner_id: int) -> None:
    
    try:
        doc_info = read_file(file_path)
    except (ValueError, FileNotFoundError, UnicodeDecodeError) as e:
        print(f"Unable to read file: {e}")
        sys.exit(1)

    doc_type = doc_info.get("doc_type", "")
    size_bytes = doc_info.get("size_bytes", 0)
    file_name = file_path.name
    content = doc_info.get("content", "")
    
    db = sqlite3.connect(DOCS_DB_PATH)
    cursor = db.cursor()

    cursor.execute(
        """
        INSERT INTO documents (owner_id, doc_type, size_bytes, file_name, content)
        VALUES (?, ?, ?, ?, ?)
        """,
        (owner_id, doc_type, size_bytes, file_name, content,)
    )

    db.commit()
    db.close()
    
    print("successfully added document")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Ingest a document into docs.db")
    parser.add_argument("file_path", type=Path, help="Path to the file to ingest")
    parser.add_argument("owner_id", type=int, help="User ID to attribute as owner")
    args = parser.parse_args()

    db = sqlite3.connect(AUTH_DB_PATH)
    cursor = db.cursor()
    cursor.execute(
        """
        SELECT username 
        FROM users
        WHERE id = ?
        LIMIT 1
        """, (args.owner_id,)
    )
    user = cursor.fetchone()
    db.close()
    
    if user:
        ingest_document(args.file_path, args.owner_id)
    else:
        print("Owner id not linked to user")