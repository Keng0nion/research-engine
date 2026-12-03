"""Add 'book' to the documents.doc_type CHECK constraint.

Rationale: the engine now registers ``uei_books``, a provider that returns
edition-level book records. The original constraint allowed only
paper/preprint/webpage/pdf/news/dataset/code/other, so book hits failed with
``IntegrityError: CHECK constraint failed`` and the whole search aborted.

SQLite cannot ALTER a CHECK constraint, so the documented rebuild procedure
is used: create the replacement table, copy rows verbatim (preserving ids so
``doc_hits.document_id`` references stay valid), drop the old table, rename.

The script is idempotent: if the constraint already permits 'book' it exits
without touching anything.

Usage:
    python engine/migrate_doc_type_book.py [--db PATH] [--dry-run]
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path

DEFAULT_DB = Path(__file__).resolve().parents[1] / "research" / "research.db"

DOCUMENTS_DDL = """
CREATE TABLE documents_new (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    canonical_url  TEXT UNIQUE,
    doi            TEXT,
    arxiv_id       TEXT,
    pmid           TEXT,
    title          TEXT,
    authors_json   TEXT,
    published_at   TEXT,
    platform       TEXT,
    doc_type       TEXT CHECK (doc_type IN ('paper','preprint','webpage','pdf','news','dataset','code','book','other') OR doc_type IS NULL),
    first_seen_at  TEXT NOT NULL,
    access_status  TEXT NOT NULL DEFAULT 'UNKNOWN',
    fulltext_path  TEXT,
    abstract       TEXT,
    metadata_json  TEXT
)
"""

COLUMNS = (
    "id, canonical_url, doi, arxiv_id, pmid, title, authors_json, published_at, "
    "platform, doc_type, first_seen_at, access_status, fulltext_path, abstract, metadata_json"
)

INDEXES = (
    "CREATE INDEX IF NOT EXISTS idx_documents_doi ON documents(doi)",
    "CREATE INDEX IF NOT EXISTS idx_documents_arxiv ON documents(arxiv_id)",
    "CREATE INDEX IF NOT EXISTS idx_documents_pmid ON documents(pmid)",
)


def constraint_allows_book(conn: sqlite3.Connection) -> bool:
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='documents'"
    ).fetchone()
    if not row or not row[0]:
        return False
    return "'book'" in row[0]


def migrate(db_path: Path, dry_run: bool = False) -> int:
    if not db_path.exists():
        print(f"error: database not found: {db_path}", file=sys.stderr)
        return 2

    conn = sqlite3.connect(str(db_path))
    try:
        if constraint_allows_book(conn):
            print("already migrated: documents.doc_type permits 'book'")
            return 0

        before = conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
        print(f"rows before: {before}")

        if dry_run:
            print("dry run: would rebuild documents with book in CHECK constraint")
            return 0

        conn.commit()
        conn.execute("PRAGMA foreign_keys=OFF")
        conn.isolation_level = None
        conn.execute("BEGIN")

        conn.execute("DROP TABLE IF EXISTS documents_new")
        conn.execute(DOCUMENTS_DDL)
        conn.execute(
            f"INSERT INTO documents_new ({COLUMNS}) SELECT {COLUMNS} FROM documents"
        )
        after_copy = conn.execute("SELECT COUNT(*) FROM documents_new").fetchone()[0]
        if after_copy != before:
            conn.execute("ROLLBACK")
            print(
                f"error: row count mismatch ({after_copy} != {before}); rolled back",
                file=sys.stderr,
            )
            return 1

        conn.execute("DROP TABLE documents")
        conn.execute("ALTER TABLE documents_new RENAME TO documents")
        for statement in INDEXES:
            conn.execute(statement)
        conn.execute("COMMIT")
        conn.execute("PRAGMA foreign_keys=ON")

        after = conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
        check = conn.execute("PRAGMA integrity_check").fetchone()[0]
        print(f"rows after: {after}; integrity: {check}")

        # Prove the constraint now accepts book records.
        conn.execute(
            "INSERT INTO documents (canonical_url, title, platform, doc_type, first_seen_at) "
            "VALUES ('uei://migration-probe', 'probe', 'uei_books', 'book', datetime('now'))"
        )
        conn.execute("DELETE FROM documents WHERE canonical_url='uei://migration-probe'")
        conn.commit()
        print("verified: doc_type='book' accepted, probe row removed")

        if after != before:
            print("error: row count changed after migration", file=sys.stderr)
            return 1
        return 0
    finally:
        conn.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default=str(DEFAULT_DB))
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    return migrate(Path(args.db), args.dry_run)


if __name__ == "__main__":
    raise SystemExit(main())
