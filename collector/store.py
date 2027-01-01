"""SQLite storage for TraceLens events and derived tables."""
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
    params TEXT,
    event_id TEXT,
    user_agent TEXT
);
CREATE TABLE IF NOT EXISTS sessions (
    client_id TEXT NOT NULL,
    session_id TEXT NOT NULL,
    start_ts INTEGER NOT NULL,
    end_ts INTEGER NOT NULL,
    source TEXT,
    medium TEXT,
    campaign TEXT,
    landing_page TEXT,
    device TEXT,
    region TEXT,
    page_views INTEGER NOT NULL DEFAULT 0,
    conversions INTEGER NOT NULL DEFAULT 0,
    engagement_ms INTEGER NOT NULL DEFAULT 0,
    engaged INTEGER NOT NULL DEFAULT 0,
    bot_suspect INTEGER NOT NULL DEFAULT 0,
    sid_mismatch INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (client_id, session_id)
);
CREATE TABLE IF NOT EXISTS daily_rollups (
    date TEXT PRIMARY KEY,
    pv INTEGER NOT NULL DEFAULT 0,
    uv INTEGER NOT NULL DEFAULT 0,
    sessions INTEGER NOT NULL DEFAULT 0,
    conversion_events INTEGER NOT NULL DEFAULT 0,
    conversion_sessions INTEGER NOT NULL DEFAULT 0,
    engaged_sessions INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT
);
CREATE TABLE IF NOT EXISTS collect_counters (
    name TEXT PRIMARY KEY,
    value INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS crawler_requests (
    request_id TEXT NOT NULL,
    request_ts INTEGER NOT NULL,
    agent TEXT NOT NULL,
    kind TEXT NOT NULL,
    path TEXT NOT NULL,
    PRIMARY KEY (request_id, request_ts, agent, path)
);
CREATE TABLE IF NOT EXISTS seo_snapshots (
    as_of TEXT PRIMARY KEY,
    payload TEXT NOT NULL
);
"""

INDEXES = """
CREATE INDEX IF NOT EXISTS idx_events_ts ON events(event_ts);
CREATE INDEX IF NOT EXISTS idx_events_client ON events(client_id);
CREATE INDEX IF NOT EXISTS idx_events_name ON events(event_name);
CREATE INDEX IF NOT EXISTS idx_events_source ON events(source_type);
CREATE INDEX IF NOT EXISTS idx_events_source_ts ON events(source_type, event_ts);
CREATE UNIQUE INDEX IF NOT EXISTS uq_events_event_id ON events(event_id) WHERE event_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_events_name_ts ON events(event_name, event_ts, page_path, client_id);
CREATE INDEX IF NOT EXISTS idx_events_ts_name ON events(event_ts, event_name, client_id);
CREATE INDEX IF NOT EXISTS idx_sessions_start ON sessions(start_ts);
CREATE INDEX IF NOT EXISTS idx_sessions_client ON sessions(client_id);
CREATE INDEX IF NOT EXISTS idx_crawler_requests_ts ON crawler_requests(request_ts);
"""

INSERT_SQL = """INSERT OR IGNORE INTO events (
    received_at, source_type, event_name, client_id, session_id, event_ts,
    page_path, page_title, referrer, source, medium, campaign, landing_page,
    device, browser, os, region, engagement_time_msec, params, event_id, user_agent
) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"""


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
        conn.execute("PRAGMA temp_store=MEMORY")
        conn.execute("PRAGMA cache_size=-64000")
        try:
            conn.execute("PRAGMA mmap_size=268435456")
        except sqlite3.OperationalError:
            pass
    return conn


def _migrate(conn):
    cols = {row[1] for row in conn.execute("PRAGMA table_info(events)").fetchall()}
    if "event_id" not in cols:
        conn.execute("ALTER TABLE events ADD COLUMN event_id TEXT")
    if "user_agent" not in cols:
        conn.execute("ALTER TABLE events ADD COLUMN user_agent TEXT")


def init_db(conn):
    conn.executescript(SCHEMA)
    _migrate(conn)
    conn.executescript(INDEXES)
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
        event.get("event_id") or None,
        event.get("user_agent") or None,
    )


def insert_event(conn, event):
    """Insert one event. Returns True when inserted, False when it was a duplicate event_id."""
    cur = conn.execute(INSERT_SQL, _row(event))
    inserted = cur.rowcount > 0
    if inserted:
        set_meta(conn, "event_count", get_event_count(conn) + 1)
    return inserted


def insert_events(conn, events):
    """Bulk insert; duplicates (same event_id) are ignored. Returns number inserted."""
    rows = [_row(e) for e in events]
    if not rows:
        return 0
    cur = conn.executemany(INSERT_SQL, rows)
    inserted = cur.rowcount if cur.rowcount is not None else len(rows)
    set_meta(conn, "event_count", get_event_count(conn) + inserted)
    conn.commit()
    return inserted


def clear_events(conn, source_type=None):
    if source_type is None:
        conn.execute("DELETE FROM events")
    else:
        conn.execute("DELETE FROM events WHERE source_type = ?", (source_type,))
    set_meta(conn, "event_count", count_events(conn))
    conn.commit()


def get_event_count(conn):
    """O(1) cached event count kept in meta; computed once for legacy databases."""
    cached = get_meta(conn, "event_count")
    if cached is not None:
        try:
            return int(cached)
        except ValueError:
            pass
    n = count_events(conn)
    set_meta(conn, "event_count", n)
    return n


def count_events(conn, source_type=None):
    if source_type is None:
        return conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
    return conn.execute("SELECT COUNT(*) FROM events WHERE source_type = ?", (source_type,)).fetchone()[0]


def bump_counter(conn, name, n=1):
    conn.execute(
        "INSERT INTO collect_counters(name, value) VALUES (?, ?) "
        "ON CONFLICT(name) DO UPDATE SET value = value + excluded.value",
        (name, n),
    )


def get_counter(conn, name):
    row = conn.execute("SELECT value FROM collect_counters WHERE name = ?", (name,)).fetchone()
    return row["value"] if row else 0


def get_counters(conn):
    return {row["name"]: row["value"] for row in conn.execute("SELECT name, value FROM collect_counters").fetchall()}


def reset_counters(conn):
    conn.execute("DELETE FROM collect_counters")


def get_meta(conn, key, default=None):
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def set_meta(conn, key, value):
    conn.execute(
        "INSERT INTO meta(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, str(value)),
    )
