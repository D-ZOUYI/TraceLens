import sqlite3
import tempfile
import unittest
from pathlib import Path

from collector import store


def make_event(**overrides):
    event = {
        "event_name": "page_view",
        "client_id": "WL1.1.1",
        "session_id": "1",
        "event_ts": 1700000000000,
        "page_path": "/",
        "page_title": "首页",
        "referrer": "",
        "source": "google",
        "medium": "organic",
        "campaign": "",
        "landing_page": "/",
        "device": "desktop",
        "browser": "Chrome",
        "os": "Windows",
        "region": "CN",
        "engagement_time_msec": 0,
        "params": {},
        "source_type": "live",
    }
    event.update(overrides)
    return event


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.conn = store.connect(":memory:")
        store.init_db(self.conn)

    def tearDown(self):
        self.conn.close()

    def test_insert_and_count(self):
        store.insert_event(self.conn, make_event())
        self.conn.commit()
        self.assertEqual(store.count_events(self.conn), 1)

    def test_insert_events_bulk_and_source_type(self):
        store.insert_events(self.conn, [
            make_event(source_type="simulated"),
            make_event(source_type="simulated"),
            make_event(source_type="live", event_ts=1700000001000),
        ])
        self.assertEqual(store.count_events(self.conn), 3)
        self.assertEqual(store.count_events(self.conn, "simulated"), 2)
        self.assertEqual(store.count_events(self.conn, "live"), 1)

    def test_params_roundtrip_and_defaults(self):
        store.insert_events(self.conn, [make_event(params={"link_id": "signup_cta"})])
        row = self.conn.execute("SELECT * FROM events").fetchone()
        self.assertEqual(row["params"], '{"link_id": "signup_cta"}')
        self.assertTrue(row["received_at"])
        self.assertEqual(row["source_type"], "live")

    def test_clear_events_by_source_type(self):
        store.insert_events(self.conn, [make_event(source_type="simulated"), make_event(source_type="live")])
        store.clear_events(self.conn, "simulated")
        self.assertEqual(store.count_events(self.conn), 1)
        store.clear_events(self.conn)
        self.assertEqual(store.count_events(self.conn), 0)

    def test_file_db_creates_parent_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "nested" / "analytics.db"
            conn = store.connect(str(path))
            store.init_db(conn)
            store.insert_events(conn, [make_event()])
            self.assertEqual(store.count_events(conn), 1)
            conn.close()
            self.assertTrue(path.exists())


class StoreUpgradeTest(unittest.TestCase):
    def setUp(self):
        self.conn = store.connect(":memory:")
        store.init_db(self.conn)

    def tearDown(self):
        self.conn.close()

    def test_event_id_dedup(self):
        self.assertTrue(store.insert_event(self.conn, make_event(event_id="evt-1")))
        self.conn.commit()
        self.assertFalse(store.insert_event(self.conn, make_event(event_id="evt-1")))
        self.conn.commit()
        self.assertEqual(store.count_events(self.conn), 1)
        store.insert_events(self.conn, [make_event(), make_event()])
        self.assertEqual(store.count_events(self.conn), 3)

    def test_insert_events_reports_inserted_count(self):
        n = store.insert_events(self.conn, [
            make_event(event_id="a"), make_event(event_id="a"), make_event(event_id="b")])
        self.assertEqual(n, 2)
        self.assertEqual(store.count_events(self.conn), 2)

    def test_migration_from_old_schema(self):
        conn = sqlite3.connect(":memory:")
        conn.executescript("""
        CREATE TABLE events (
            id INTEGER PRIMARY KEY AUTOINCREMENT, received_at TEXT NOT NULL,
            source_type TEXT NOT NULL DEFAULT 'live', event_name TEXT NOT NULL,
            client_id TEXT NOT NULL, session_id TEXT, event_ts INTEGER NOT NULL,
            page_path TEXT, page_title TEXT, referrer TEXT, source TEXT, medium TEXT,
            campaign TEXT, landing_page TEXT, device TEXT, browser TEXT, os TEXT,
            region TEXT, engagement_time_msec INTEGER NOT NULL DEFAULT 0, params TEXT);
        """)
        conn.execute(
            "INSERT INTO events (received_at, event_name, client_id, event_ts, params) "
            "VALUES ('2026-01-01T00:00:00Z','page_view','c1',1000,'{}')")
        conn.row_factory = sqlite3.Row
        store.init_db(conn)
        cols = {r[1] for r in conn.execute("PRAGMA table_info(events)")}
        self.assertIn("event_id", cols)
        self.assertIn("user_agent", cols)
        self.assertIsNone(conn.execute("SELECT client_event_ts FROM events").fetchone()[0])
        sess_cols = {r[1] for r in conn.execute("PRAGMA table_info(sessions)")}
        self.assertIn("sid_mismatch", sess_cols)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM events").fetchone()[0], 1)
        conn.close()

    def test_counters_and_meta(self):
        store.bump_counter(self.conn, "received")
        store.bump_counter(self.conn, "received")
        store.bump_counter(self.conn, "inserted", 1)
        self.assertEqual(store.get_counter(self.conn, "received"), 2)
        self.assertEqual(store.get_counters(self.conn), {"received": 2, "inserted": 1})
        store.set_meta(self.conn, "rollup_tz", "UTC")
        store.set_meta(self.conn, "rollup_tz", "Asia/Shanghai")
        self.assertEqual(store.get_meta(self.conn, "rollup_tz"), "Asia/Shanghai")
