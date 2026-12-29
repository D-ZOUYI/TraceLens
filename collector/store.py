"""SQLite storage for TraceLens events."""
import json
import os
import sqlite3
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB = REPO_ROOT / "data" / "analytics.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    received_at TEXT NOT NULL,
    source_type TEXT NOT NULL DEFAULT 'live',
    event_name TEXT NOT NULL,
    client_id TEXT NOT NULL,
    session_id TEXT,
    event_ts INTEGER NOT NULL,
    page_path TEXT,
    page_title TEXT,
    referrer TEXT,
    source TEXT,
    medium TEXT,
    campaign TEXT,
    landing_page TEXT,
    device TEXT,
    browser TEXT,
    os TEXT,
    region TEXT,
    engagement_time_msec INTEGER NOT NULL DEFAULT 0,
    params TEXT
);
CREATE INDEX IF NOT EXISTS idx_events_ts ON events(event_ts);
CREATE INDEX IF NOT EXISTS idx_events_client ON events(client_id);
CREATE INDEX IF NOT EXISTS idx_events_name ON events(event_name);
CREATE INDEX IF NOT EXISTS idx_events_source ON events(source_type);
"""

INSERT_SQL = """INSERT INTO events (
    received_at, source_type, event_name, client_id, session_id, event_ts,
    page_path, page_title, referrer, source, medium, campaign, landing_page,
    device, browser, os, region, engagement_time_msec, params
) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"""


def now_iso():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def connect(db_path=None):
    if db_path is None:
        db_path = os.environ.get("TRACELENS_DB", str(DEFAULT_DB))
    if db_path != ":memory:":
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    if db_path != ":memory:":
        conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db(conn):
    conn.executescript(SCHEMA)
    conn.commit()


def _row(event):
    return (
        event.get("received_at") or now_iso(),
        event.get("source_type", "live"),
        event["event_name"],
        event["client_id"],
        event.get("session_id"),
        int(event["event_ts"]),
        event.get("page_path"),
        event.get("page_title"),
        event.get("referrer"),
        event.get("source"),
        event.get("medium"),
        event.get("campaign"),
        event.get("landing_page"),
        event.get("device"),
        event.get("browser"),
        event.get("os"),
        event.get("region"),
        int(event.get("engagement_time_msec") or 0),
        json.dumps(event.get("params") or {}, ensure_ascii=False),
    )


def insert_event(conn, event):
    conn.execute(INSERT_SQL, _row(event))


def insert_events(conn, events):
    conn.executemany(INSERT_SQL, [_row(e) for e in events])
    conn.commit()


def clear_events(conn, source_type=None):
    if source_type is None:
        conn.execute("DELETE FROM events")
    else:
        conn.execute("DELETE FROM events WHERE source_type = ?", (source_type,))
    conn.commit()


def count_events(conn, source_type=None):
    if source_type is None:
        return conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
    return conn.execute("SELECT COUNT(*) FROM events WHERE source_type = ?", (source_type,)).fetchone()[0]
