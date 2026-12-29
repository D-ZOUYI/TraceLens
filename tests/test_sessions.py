import sqlite3
import unittest
from collections.abc import Mapping
from copy import deepcopy

from analytics.sessions import SESSION_TIMEOUT_MS, derive_sessions, should_start_new_session, source_tuple


def ev(ts, client="c1", source="google", medium="organic", campaign=""):
    return {
        "client_id": client,
        "event_ts": ts,
        "source": source,
        "medium": medium,
        "campaign": campaign,
        "event_name": "page_view",
    }


class SessionsTest(unittest.TestCase):
    def test_first_event_starts_session(self):
        self.assertTrue(should_start_new_session(None, ev(0)))

    def test_gap_equal_to_timeout_same_session(self):
        self.assertFalse(should_start_new_session(ev(0), ev(SESSION_TIMEOUT_MS)))

    def test_gap_over_timeout_new_session(self):
        self.assertTrue(should_start_new_session(ev(0), ev(SESSION_TIMEOUT_MS + 1)))

    def test_campaign_change_new_session(self):
        self.assertTrue(should_start_new_session(ev(0, campaign="a"), ev(1000, campaign="b")))

    def test_source_change_new_session(self):
        self.assertTrue(should_start_new_session(ev(0, source="google"), ev(1000, source="xiaohongshu")))

    def test_derive_sessions_assigns_ids_per_client(self):
        events = [
            ev(0, "c1"),
            ev(1000, "c1"),
            ev(1000, "c2"),
            ev(SESSION_TIMEOUT_MS + 2000, "c1"),
        ]
        out = derive_sessions(events)
        by = {(e["client_id"], e["event_ts"]): e["derived_session_id"] for e in out}
        self.assertEqual(by[("c1", 0)], by[("c1", 1000)])
        self.assertEqual(by[("c1", 0)], "c1:0")
        self.assertEqual(by[("c2", 1000)], "c2:1")
        self.assertEqual(by[("c1", SESSION_TIMEOUT_MS + 2000)],
                         f"c1:{(SESSION_TIMEOUT_MS + 2000) // 1000}")


class SessionEdgeCasesTest(unittest.TestCase):
    def test_same_second_source_changes_get_distinct_ids(self):
        out = derive_sessions([
            ev(0, source="google"),
            ev(400, source="xiaohongshu"),
            ev(900, source="google"),
        ])
        self.assertEqual(
            [e["derived_session_id"] for e in out],
            ["c1:0", "c1:0#2", "c1:0#3"],
        )

    def test_same_second_counters_are_per_client(self):
        out = derive_sessions([
            ev(1000, "c1", source="google"),
            ev(1100, "c1", source="xiaohongshu"),
            ev(1200, "c2", source="google"),
            ev(1300, "c2", source="xiaohongshu"),
        ])
        ids = {(e["client_id"], e["source"]): e["derived_session_id"] for e in out}
        self.assertEqual(ids[("c1", "google")], "c1:1")
        self.assertEqual(ids[("c1", "xiaohongshu")], "c1:1#2")
        self.assertEqual(ids[("c2", "google")], "c2:1")
        self.assertEqual(ids[("c2", "xiaohongshu")], "c2:1#2")

    def test_same_timestamp_order_follows_input_order(self):
        events = [
            ev(1000, source="xiaohongshu"),
            ev(1000, source="google"),
        ]
        out = derive_sessions(events)
        self.assertEqual([e["source"] for e in out], ["xiaohongshu", "google"])
        self.assertEqual([e["derived_session_id"] for e in out], ["c1:1", "c1:1#2"])

        reversed_out = derive_sessions(list(reversed(events)))
        self.assertEqual([e["source"] for e in reversed_out], ["google", "xiaohongshu"])
        self.assertEqual([e["derived_session_id"] for e in reversed_out], ["c1:1", "c1:1#2"])

    def test_source_tuple_defaults_for_missing_or_none(self):
        self.assertEqual(source_tuple({}), ("(direct)", "(none)", ""))
        self.assertEqual(
            source_tuple({"source": None, "medium": None, "campaign": None}),
            ("(direct)", "(none)", ""),
        )
        self.assertEqual(
            source_tuple({"source": "", "medium": "", "campaign": ""}),
            ("(direct)", "(none)", ""),
        )
        self.assertEqual(
            source_tuple({"source": "google", "medium": "organic", "campaign": "c"}),
            ("google", "organic", "c"),
        )
        self.assertEqual(source_tuple({"source": "google", "medium": "organic"}),
                         ("google", "organic", ""))

    def test_medium_only_change_new_session(self):
        self.assertTrue(should_start_new_session(ev(0, medium="organic"), ev(1000, medium="cpc")))
        self.assertFalse(should_start_new_session(ev(0), ev(1000)))

    def test_campaign_only_change_new_session(self):
        self.assertTrue(should_start_new_session(ev(0, campaign="a"), ev(1000, campaign="b")))

    def test_derive_sessions_custom_timeout(self):
        events = [ev(0), ev(10_000), ev(20_000)]
        tight = derive_sessions(events, timeout_ms=5_000)
        self.assertEqual([e["derived_session_id"] for e in tight], ["c1:0", "c1:10", "c1:20"])
        default = derive_sessions(events)
        self.assertEqual({e["derived_session_id"] for e in default}, {"c1:0"})

    def test_unsorted_input_is_sorted_by_event_ts(self):
        out = derive_sessions([ev(5000), ev(0), ev(1000)])
        self.assertEqual([e["event_ts"] for e in out], [0, 1000, 5000])
        self.assertEqual([e["derived_session_id"] for e in out], ["c1:0", "c1:0", "c1:0"])

    def test_empty_input_returns_empty_list(self):
        self.assertEqual(derive_sessions([]), [])

    def test_input_not_mutated_and_output_are_copies(self):
        events = [ev(0), ev(SESSION_TIMEOUT_MS + 1000, campaign="b")]
        snapshot = deepcopy(events)
        out = derive_sessions(events)
        self.assertEqual(events, snapshot)
        self.assertTrue(all("derived_session_id" not in e for e in events))
        self.assertTrue(all(o is not e for o in out for e in events))

    def test_consecutive_sessions_a_then_b_b(self):
        out = derive_sessions([
            ev(0, campaign="A"),
            ev(1000, campaign="B"),
            ev(2000, campaign="B"),
        ])
        self.assertEqual([e["derived_session_id"] for e in out], ["c1:0", "c1:1", "c1:1"])

    def test_sqlite3_row_inputs(self):
        conn = sqlite3.connect(":memory:")
        self.addCleanup(conn.close)
        conn.row_factory = sqlite3.Row
        conn.execute(
            "CREATE TABLE events "
            "(client_id TEXT, event_ts INTEGER, source TEXT, medium TEXT, campaign TEXT)"
        )
        conn.executemany(
            "INSERT INTO events VALUES (?, ?, ?, ?, ?)",
            [
                ("c1", 0, "google", "organic", ""),
                ("c1", 400, "xiaohongshu", "organic", ""),
                ("c1", 900, "google", "organic", ""),
            ],
        )
        rows = conn.execute("SELECT * FROM events ORDER BY rowid").fetchall()
        self.assertTrue(should_start_new_session(rows[0], rows[1]))
        self.assertFalse(should_start_new_session(rows[0], rows[0]))
        self.assertEqual(source_tuple(rows[0]), ("google", "organic", ""))
        out = derive_sessions(rows)
        self.assertEqual(
            [e["derived_session_id"] for e in out],
            ["c1:0", "c1:0#2", "c1:0#3"],
        )
        self.assertIsInstance(out[0], dict)

    def test_custom_mapping_inputs(self):
        class RowMapping(Mapping):
            def __init__(self, data):
                self._data = data

            def __getitem__(self, key):
                return self._data[key]

            def __iter__(self):
                return iter(self._data)

            def __len__(self):
                return len(self._data)

        mapped = [RowMapping(ev(0)), RowMapping(ev(10_000, medium="cpc"))]
        self.assertTrue(should_start_new_session(mapped[0], mapped[1]))
        self.assertFalse(should_start_new_session(mapped[0], mapped[0]))
        out = derive_sessions(mapped)
        self.assertEqual([e["derived_session_id"] for e in out], ["c1:0", "c1:10"])
        self.assertTrue(all(isinstance(e, dict) for e in out))
