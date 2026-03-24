"""
database.py — SQLite job tracking for DataForge
"""
import sqlite3
import json
import uuid
from datetime import datetime
from pathlib import Path

DB_PATH = Path("dataforge.db")


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db()
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS jobs (
            id TEXT PRIMARY KEY,
            template TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',
            filename TEXT,
            total_items INTEGER DEFAULT 0,
            processed_items INTEGER DEFAULT 0,
            created_at TEXT NOT NULL,
            completed_at TEXT,
            error TEXT,
            results TEXT
        );

        CREATE TABLE IF NOT EXISTS stats_daily (
            date TEXT PRIMARY KEY,
            items_processed INTEGER DEFAULT 0,
            jobs_completed INTEGER DEFAULT 0
        );
    """)
    conn.commit()
    conn.close()


def create_job(template: str, filename: str, total_items: int) -> str:
    job_id = str(uuid.uuid4())
    conn = get_db()
    conn.execute(
        "INSERT INTO jobs (id, template, status, filename, total_items, created_at) VALUES (?, ?, 'pending', ?, ?, ?)",
        (job_id, template, filename, total_items, datetime.utcnow().isoformat())
    )
    conn.commit()
    conn.close()
    return job_id


def update_job(job_id: str, status: str, processed_items: int = None,
               results: list = None, error: str = None):
    conn = get_db()
    fields = ["status = ?"]
    values = [status]

    if processed_items is not None:
        fields.append("processed_items = ?")
        values.append(processed_items)

    if results is not None:
        fields.append("results = ?")
        values.append(json.dumps(results))

    if error is not None:
        fields.append("error = ?")
        values.append(error)

    if status in ("completed", "failed"):
        fields.append("completed_at = ?")
        values.append(datetime.utcnow().isoformat())

    values.append(job_id)
    conn.execute(f"UPDATE jobs SET {', '.join(fields)} WHERE id = ?", values)

    if status == "completed" and processed_items:
        today = datetime.utcnow().date().isoformat()
        conn.execute("""
            INSERT INTO stats_daily (date, items_processed, jobs_completed)
            VALUES (?, ?, 1)
            ON CONFLICT(date) DO UPDATE SET
                items_processed = items_processed + excluded.items_processed,
                jobs_completed = jobs_completed + 1
        """, (today, processed_items))

    conn.commit()
    conn.close()


def get_job(job_id: str) -> dict | None:
    conn = get_db()
    row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    conn.close()
    if row is None:
        return None
    d = dict(row)
    if d.get("results"):
        d["results"] = json.loads(d["results"])
    return d


def list_jobs(limit: int = 50) -> list[dict]:
    conn = get_db()
    rows = conn.execute(
        "SELECT * FROM jobs ORDER BY created_at DESC LIMIT ?", (limit,)
    ).fetchall()
    conn.close()
    result = []
    for row in rows:
        d = dict(row)
        if d.get("results"):
            d["results"] = json.loads(d["results"])
        result.append(d)
    return result


def get_stats() -> dict:
    conn = get_db()
    totals = conn.execute("""
        SELECT
            COUNT(*) as total_jobs,
            SUM(CASE WHEN status='completed' THEN 1 ELSE 0 END) as completed_jobs,
            SUM(CASE WHEN status='failed' THEN 1 ELSE 0 END) as failed_jobs,
            SUM(processed_items) as total_items
        FROM jobs
    """).fetchone()

    daily = conn.execute(
        "SELECT date, items_processed, jobs_completed FROM stats_daily ORDER BY date DESC LIMIT 30"
    ).fetchall()
    conn.close()

    return {
        "total_jobs": totals["total_jobs"] or 0,
        "completed_jobs": totals["completed_jobs"] or 0,
        "failed_jobs": totals["failed_jobs"] or 0,
        "total_items": totals["total_items"] or 0,
        "daily": [dict(r) for r in daily]
    }
