"""SQLite tables keyed by job_id.

jobs, chunks, brief, scripts, claims, reports, events, outputs.
See docs/PROJECT_OVERVIEW.md for the fields.
"""

from __future__ import annotations

import json
import os
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

DB_PATH = Path(os.getenv("JOBSTORE_DB", Path(__file__).resolve().parent / "data" / "jobs.db"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    job_id TEXT PRIMARY KEY, status TEXT NOT NULL, urls TEXT NOT NULL,
    length_sec INTEGER NOT NULL, audience TEXT NOT NULL, angle TEXT NOT NULL DEFAULT 'technical',
    error TEXT, created_at REAL NOT NULL, updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS brief (job_id TEXT PRIMARY KEY, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS chunks (
    chunk_id TEXT NOT NULL, job_id TEXT NOT NULL, url TEXT NOT NULL, text TEXT NOT NULL,
    start_offset INTEGER, end_offset INTEGER, PRIMARY KEY (job_id, chunk_id)
);
CREATE TABLE IF NOT EXISTS scripts (
    job_id TEXT NOT NULL, version INTEGER NOT NULL, data TEXT NOT NULL,
    PRIMARY KEY (job_id, version)
);
CREATE TABLE IF NOT EXISTS claims (
    job_id TEXT NOT NULL, claim_id TEXT NOT NULL, version INTEGER NOT NULL, text TEXT NOT NULL,
    verdict TEXT, quote TEXT, chunk_id TEXT, reasoning TEXT,
    sentence_id TEXT, type TEXT, confidence REAL, checks TEXT,
    entity TEXT, judge_verdict TEXT, url TEXT, conflict TEXT,
    PRIMARY KEY (job_id, claim_id, version)
);
CREATE TABLE IF NOT EXISTS reports (
    job_id TEXT NOT NULL, version INTEGER NOT NULL, score REAL, data TEXT NOT NULL,
    PRIMARY KEY (job_id, version)
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT, job_id TEXT NOT NULL, ts REAL NOT NULL,
    agent TEXT NOT NULL, level TEXT NOT NULL, message TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS outputs (
    job_id TEXT NOT NULL, kind TEXT NOT NULL, value TEXT NOT NULL, PRIMARY KEY (job_id, kind)
);
"""


@contextmanager
def connect():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


# Columns added after the first release: (table, column, type). init() adds any
# that an existing database is missing, so old jobs.db files keep working.
MIGRATIONS = [
    ("claims", "sentence_id", "TEXT"),
    ("claims", "type", "TEXT"),
    ("claims", "confidence", "REAL"),
    ("claims", "checks", "TEXT"),
    # VERIFIER_SPEC §3.2: what the judge said, what code overrode, and source conflicts
    ("claims", "entity", "TEXT"),
    ("claims", "judge_verdict", "TEXT"),
    ("claims", "url", "TEXT"),
    ("claims", "conflict", "TEXT"),
]


def init() -> None:
    with connect() as c:
        c.executescript(SCHEMA)
        for table, column, kind in MIGRATIONS:
            have = {r["name"] for r in c.execute(f"PRAGMA table_info({table})")}
            if column not in have:
                c.execute(f"ALTER TABLE {table} ADD COLUMN {column} {kind}")


def create_job(job_id: str, urls: list[str], length_sec: int, audience: str) -> None:
    now = time.time()
    with connect() as c:
        c.execute(
            "INSERT INTO jobs VALUES (?,?,?,?,?,?,?,?,?)",
            (job_id, "created", json.dumps(urls), length_sec, audience, "technical", None, now, now),
        )


def job(job_id: str) -> dict | None:
    with connect() as c:
        row = c.execute("SELECT * FROM jobs WHERE job_id=?", (job_id,)).fetchone()
    if not row:
        return None
    out = dict(row)
    out["urls"] = json.loads(out["urls"])
    return out


TERMINAL = ("done", "failed")


def set_status(job_id: str, status: str, error: str | None = None) -> bool:
    """Change a running job's status. done and failed are final: returns False then."""
    with connect() as c:
        cur = c.execute(
            "UPDATE jobs SET status=?, error=COALESCE(?, error), updated_at=? "
            "WHERE job_id=? AND status NOT IN (?, ?)",
            (status, error, time.time(), job_id, *TERMINAL),
        )
        return cur.rowcount == 1


def fail_if_unchanged(job_id: str, status: str, updated_at: float, error: str) -> bool:
    """Compare-and-set: fail the job only if it is still in `status` and nothing has
    touched it since `updated_at`. Returns whether it was failed."""
    with connect() as c:
        cur = c.execute(
            "UPDATE jobs SET status='failed', error=?, updated_at=? "
            "WHERE job_id=? AND status=? AND updated_at=? AND status NOT IN (?, ?)",
            (error, time.time(), job_id, status, updated_at, *TERMINAL),
        )
        return cur.rowcount == 1


def set_angle(job_id: str, angle: str) -> None:
    with connect() as c:
        c.execute("UPDATE jobs SET angle=?, updated_at=? WHERE job_id=?",
                  (angle, time.time(), job_id))


def add_event(job_id: str, agent: str, message: str, level: str = "info") -> None:
    with connect() as c:
        c.execute(
            "INSERT INTO events (job_id, ts, agent, level, message) VALUES (?,?,?,?,?)",
            (job_id, time.time(), agent, level, message),
        )
        # an event is a heartbeat: the stage is still making progress
        c.execute("UPDATE jobs SET updated_at=? WHERE job_id=?", (time.time(), job_id))


def stale_jobs(older_than: float) -> list[dict]:
    """Running jobs whose last status change or event is older than `older_than` (epoch)."""
    with connect() as c:
        rows = c.execute(
            "SELECT job_id, status, updated_at FROM jobs "
            "WHERE status NOT IN ('done', 'failed') AND updated_at < ?", (older_than,)
        ).fetchall()
    return [dict(r) for r in rows]


def events(job_id: str, after: int = 0) -> list[dict]:
    with connect() as c:
        rows = c.execute(
            "SELECT * FROM events WHERE job_id=? AND id>? ORDER BY id", (job_id, after)
        ).fetchall()
    return [dict(r) for r in rows]


def set_brief(job_id: str, data: dict) -> None:
    with connect() as c:
        c.execute("INSERT OR REPLACE INTO brief VALUES (?,?)", (job_id, json.dumps(data)))


def brief(job_id: str) -> dict | None:
    with connect() as c:
        row = c.execute("SELECT data FROM brief WHERE job_id=?", (job_id,)).fetchone()
    return json.loads(row["data"]) if row else None


def set_chunks(job_id: str, items: list[dict]) -> None:
    with connect() as c:
        c.execute("DELETE FROM chunks WHERE job_id=?", (job_id,))
        c.executemany(
            "INSERT INTO chunks VALUES (?,?,?,?,?,?)",
            [(i["chunk_id"], job_id, i["url"], i["text"], i.get("start_offset"),
              i.get("end_offset")) for i in items],
        )


def chunks(job_id: str) -> list[dict]:
    with connect() as c:
        rows = c.execute("SELECT * FROM chunks WHERE job_id=? ORDER BY rowid", (job_id,)).fetchall()
    return [dict(r) for r in rows]


def set_script(job_id: str, version: int, data: dict) -> None:
    with connect() as c:
        c.execute("INSERT OR REPLACE INTO scripts VALUES (?,?,?)",
                  (job_id, version, json.dumps(data)))


def scripts(job_id: str) -> list[dict]:
    with connect() as c:
        rows = c.execute("SELECT version, data FROM scripts WHERE job_id=? ORDER BY version",
                         (job_id,)).fetchall()
    return [{"version": r["version"], **json.loads(r["data"])} for r in rows]


CLAIM_COLUMNS = ["job_id", "claim_id", "version", "text", "verdict", "quote", "chunk_id",
                 "reasoning", "sentence_id", "type", "confidence", "checks",
                 "entity", "judge_verdict", "url", "conflict"]


def upsert_claims(job_id: str, items: list[dict]) -> None:
    """One row per (claim_id, version). A sentence may have several atomic claims."""
    cols = ", ".join(CLAIM_COLUMNS)
    marks = ", ".join("?" for _ in CLAIM_COLUMNS)
    with connect() as c:
        c.executemany(
            f"INSERT OR REPLACE INTO claims ({cols}) VALUES ({marks})",
            [(job_id, i["claim_id"], i["version"], i["text"], i.get("verdict"), i.get("quote"),
              i.get("chunk_id"), i.get("reasoning"), i.get("sentence_id"), i.get("type"),
              i.get("confidence"), json.dumps(i.get("checks") or []), i.get("entity"),
              i.get("judge_verdict"), i.get("url"),
              json.dumps(i["conflict"]) if i.get("conflict") else None) for i in items],
        )


def claims(job_id: str) -> list[dict]:
    with connect() as c:
        rows = c.execute("SELECT * FROM claims WHERE job_id=? ORDER BY claim_id, version",
                         (job_id,)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["checks"] = json.loads(d["checks"]) if d.get("checks") else []
        d["conflict"] = json.loads(d["conflict"]) if d.get("conflict") else None
        out.append(d)
    return out


def set_report(job_id: str, version: int, score: float | None, data: dict) -> None:
    with connect() as c:
        c.execute("INSERT OR REPLACE INTO reports VALUES (?,?,?,?)",
                  (job_id, version, score, json.dumps(data)))


def reports(job_id: str) -> list[dict]:
    with connect() as c:
        rows = c.execute("SELECT * FROM reports WHERE job_id=? ORDER BY version",
                         (job_id,)).fetchall()
    return [{"version": r["version"], "score": r["score"], **json.loads(r["data"])} for r in rows]


def set_output(job_id: str, kind: str, value: str) -> None:
    with connect() as c:
        c.execute("INSERT OR REPLACE INTO outputs VALUES (?,?,?)", (job_id, kind, value))


def outputs(job_id: str) -> dict:
    with connect() as c:
        rows = c.execute("SELECT kind, value FROM outputs WHERE job_id=?", (job_id,)).fetchall()
    return {r["kind"]: r["value"] for r in rows}
