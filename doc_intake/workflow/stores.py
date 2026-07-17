"""SQLite stores — the local stand-in for a managed relational database.

Physical realisation of the two-store design:

    * ``records`` — the CLEAN store. Only valid, cleared-to-proceed records. status machine
                    STAGED -> COMMITTED -> FAILED. This *is* the outbox a committer polls.
    * ``review``  — the NEEDS-HUMAN store. Incomplete / ambiguous / flagged / quarantined.
    * ``audit``   — the append-only ledger: decision records for every document.

All terminal writes are idempotent UPSERTs keyed on ``document_id``, so a redelivered
document overwrites its own row rather than duplicating.
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from . import config

_SCHEMA = """
CREATE TABLE IF NOT EXISTS records (
    document_id     TEXT PRIMARY KEY,      -- idempotency key
    status          TEXT NOT NULL,          -- STAGED | COMMITTED | FAILED
    op              TEXT NOT NULL DEFAULT 'create',  -- create | amend | cancel
    record_json     TEXT NOT NULL,
    downstream_id   TEXT,
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS review (
    document_id     TEXT PRIMARY KEY,
    status          TEXT NOT NULL,          -- NEEDS_REVIEW | CLARIFY | QUARANTINED | RESOLVED
    reason          TEXT NOT NULL,          -- REVIEW | CLARIFY | QUARANTINE
    draft_json      TEXT NOT NULL,          -- extracted draft + evidence + reviewer verdict
    resolution      TEXT,                   -- operator decision once actioned
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id     TEXT NOT NULL,
    record_json     TEXT NOT NULL,
    created_at      TEXT NOT NULL
);
"""


@contextmanager
def _conn(db_path: Path | None = None):
    path = db_path or config.STORE_DB
    path.parent.mkdir(parents=True, exist_ok=True)
    # timeout + WAL make the store safe under MLflow's parallel predict_fn (many graph runs
    # write concurrently during evaluation). Without this, concurrent writers hit
    # "database is locked" and rows fail nondeterministically. In production this is a
    # real relational database with row locks; WAL is the local stand-in.
    con = sqlite3.connect(path, timeout=30.0)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA busy_timeout=30000")
    try:
        yield con
        con.commit()
    finally:
        con.close()


def init_db(db_path: Path | None = None) -> None:
    with _conn(db_path) as con:
        con.executescript(_SCHEMA)


def reset_db(db_path: Path | None = None) -> None:
    """Drop everything — handy for a clean re-run."""
    path = db_path or config.STORE_DB
    if path.exists():
        path.unlink()
    init_db(db_path)


def _now() -> str:
    import datetime as dt

    return dt.datetime.now(dt.timezone.utc).isoformat()


# --------------------------------------------------------------------------------------
# Terminal writes (idempotent upserts)
# --------------------------------------------------------------------------------------
def stage_record(document_id: str, record_row: dict, op: str = "create", db_path: Path | None = None) -> None:
    """Idempotent upsert into the CLEAN store (status=STAGED)."""
    now = _now()
    with _conn(db_path) as con:
        con.execute(
            """INSERT INTO records (document_id, status, op, record_json, created_at, updated_at)
               VALUES (?, 'STAGED', ?, ?, ?, ?)
               ON CONFLICT(document_id) DO UPDATE SET
                 status='STAGED', op=excluded.op, record_json=excluded.record_json, updated_at=excluded.updated_at""",
            (document_id, op, json.dumps(record_row, default=str), now, now),
        )


def route_to_review(document_id: str, reason: str, draft: dict, db_path: Path | None = None) -> None:
    """Idempotent upsert into the NEEDS-HUMAN store."""
    status = {"REVIEW": "NEEDS_REVIEW", "CLARIFY": "CLARIFY", "QUARANTINE": "QUARANTINED"}[reason]
    now = _now()
    with _conn(db_path) as con:
        con.execute(
            """INSERT INTO review (document_id, status, reason, draft_json, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?)
               ON CONFLICT(document_id) DO UPDATE SET
                 status=excluded.status, reason=excluded.reason,
                 draft_json=excluded.draft_json, updated_at=excluded.updated_at""",
            (document_id, status, reason, json.dumps(draft, default=str), now, now),
        )


def append_audit(document_id: str, records: list[dict], db_path: Path | None = None) -> None:
    """Persist the append-only decision records."""
    now = _now()
    with _conn(db_path) as con:
        con.executemany(
            "INSERT INTO audit (document_id, record_json, created_at) VALUES (?, ?, ?)",
            [(document_id, json.dumps(r, default=str), now) for r in records],
        )


def already_processed(document_id: str, db_path: Path | None = None) -> bool:
    """Dedup check: has this exact document_id already landed in either store?

    A missing table means the store hasn't been written to yet, which is the same thing as
    "not seen" — so a standalone node demo (no prior reset_db()/init_db()) works the same as
    a fully-initialized one, instead of raising on the first query of a fresh DB file.
    """
    with _conn(db_path) as con:
        for table in ("records", "review"):
            try:
                if con.execute(f"SELECT 1 FROM {table} WHERE document_id=?", (document_id,)).fetchone():
                    return True
            except sqlite3.OperationalError:
                continue
    return False


def count_for_document(document_id: str, db_path: Path | None = None) -> int:
    """Total rows across BOTH stores for a document_id — used to assert dedup (should be 1)."""
    with _conn(db_path) as con:
        n = 0
        for table in ("records", "review"):
            n += con.execute(f"SELECT COUNT(*) FROM {table} WHERE document_id=?", (document_id,)).fetchone()[0]
        return n


# --------------------------------------------------------------------------------------
# Read helpers (for the notebook chapters + a Review-Service stand-in)
# --------------------------------------------------------------------------------------
def _fetch(query: str, params=(), db_path: Path | None = None) -> list[dict]:
    with _conn(db_path) as con:
        return [dict(r) for r in con.execute(query, params).fetchall()]


def list_records(status: str | None = None, db_path: Path | None = None) -> list[dict]:
    if status:
        return _fetch("SELECT * FROM records WHERE status=? ORDER BY created_at", (status,), db_path)
    return _fetch("SELECT * FROM records ORDER BY created_at", (), db_path)


def list_review(reason: str | None = None, db_path: Path | None = None) -> list[dict]:
    if reason:
        return _fetch("SELECT * FROM review WHERE reason=? ORDER BY created_at", (reason,), db_path)
    return _fetch("SELECT * FROM review ORDER BY created_at", (), db_path)


def list_audit(document_id: str, db_path: Path | None = None) -> list[dict]:
    return _fetch("SELECT * FROM audit WHERE document_id=? ORDER BY id", (document_id,), db_path)


def mark_record_committed(document_id: str, downstream_id: str, db_path: Path | None = None) -> None:
    with _conn(db_path) as con:
        con.execute(
            "UPDATE records SET status='COMMITTED', downstream_id=?, updated_at=? WHERE document_id=?",
            (downstream_id, _now(), document_id),
        )


def mark_record_failed(document_id: str, db_path: Path | None = None) -> None:
    with _conn(db_path) as con:
        con.execute("UPDATE records SET status='FAILED', updated_at=? WHERE document_id=?", (_now(), document_id))


def promote_review_to_record(document_id: str, record_row: dict, operator: str, db_path: Path | None = None) -> None:
    """Review Service action: approve/edit promotes a review row into the clean store."""
    stage_record(document_id, record_row, db_path=db_path)
    with _conn(db_path) as con:
        con.execute(
            "UPDATE review SET status='RESOLVED', resolution=?, updated_at=? WHERE document_id=?",
            (json.dumps({"action": "promote", "operator": operator}), _now(), document_id),
        )
