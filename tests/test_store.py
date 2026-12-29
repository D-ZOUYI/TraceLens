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
