import time
import unittest

from collector import store
from collector.collect import parse_collect


class ParseCollectTest(unittest.TestCase):
    def test_get_query_basic(self):
        qs = ("v=2&tid=WL-DEMO&cid=WL1.123.1700000000&sid=1700000000&en=page_view"
              "&dl=http%3A%2F%2F127.0.0.1%3A8788%2Fpricing%3Futm_source%3Dgoogle"
              "&dt=%E5%AE%9A%E4%BB%B7&_ts=1700000000123&_et=1500"
              "&ep.source=google&ep.medium=organic&ep.device=desktop&ep.region=CN")
        e = parse_collect(qs, "")
        self.assertEqual(e["event_name"], "page_view")
        self.assertEqual(e["client_id"], "WL1.123.1700000000")
        self.assertEqual(e["session_id"], "1700000000")
        self.assertEqual(e["page_path"], "/pricing")
        self.assertEqual(e["page_title"], "定价")
        self.assertEqual(e["source"], "google")
        self.assertEqual(e["medium"], "organic")
        self.assertEqual(e["device"], "desktop")
        self.assertEqual(e["region"], "CN")
        self.assertEqual(e["event_ts"], 1700000000123)
        self.assertEqual(e["engagement_time_msec"], 1500)
        self.assertEqual(e["source_type"], "live")

    def test_post_beacon_body_and_params(self):
        body = ("v=2&cid=WL1.9.17&sid=17&en=click"
                "&dl=http%3A%2F%2F127.0.0.1%3A8788%2Fpricing"
                "&ep.link_id=signup_cta&ep.link_text=%E6%B3%A8%E5%86%8C"
                "&ep.source=%28direct%29&ep.medium=%28none%29")
        e = parse_collect("", body)
        self.assertEqual(e["event_name"], "click")
        self.assertEqual(e["params"]["link_id"], "signup_cta")
        self.assertEqual(e["params"]["link_text"], "注册")
        self.assertNotIn("source", e["params"])
        self.assertEqual(e["source"], "(direct)")
        self.assertEqual(e["medium"], "(none)")
        self.assertEqual(e["page_path"], "/pricing")

    def test_missing_fields_defaults(self):
        e = parse_collect("cid=WL1.1.1", "")
        self.assertEqual(e["event_name"], "page_view")
        self.assertEqual(e["page_path"], "/")
        self.assertEqual(e["source"], "(direct)")
        self.assertEqual(e["medium"], "(none)")
        self.assertGreater(e["event_ts"], 0)

    def test_page_path_param_override_and_ts(self):
        e = parse_collect("cid=WL1.1.1&_ts=1700000000000&ep.page_path=/custom&dl=http://x/y", "")
        self.assertEqual(e["page_path"], "/custom")
        self.assertEqual(e["event_ts"], 1700000000000)

    def test_json_body(self):
        body = '{"cid": "WL1.5.9", "en": "signup", "ep.plan": "pro", "ep.source": "email", "dl": "http://h/signup-success"}'
        e = parse_collect("", body)
        self.assertEqual(e["event_name"], "signup")
        self.assertEqual(e["params"]["plan"], "pro")
        self.assertEqual(e["source"], "email")
        self.assertEqual(e["page_path"], "/signup-success")


class ParseCollectHardeningTest(unittest.TestCase):
    def test_malformed_dl_url_does_not_raise(self):
        e = parse_collect("cid=WL1.1.1&dl=http://[", "")
        self.assertEqual(e["page_path"], "/")

    def test_dl_path_is_unquoted(self):
        e = parse_collect("cid=WL1.1.1&dl=http%3A%2F%2Fh%2Fa%2520b", "")
        self.assertEqual(e["page_path"], "/a b")

    def test_non_finite_and_overflow_numbers_fall_back(self):
        for bad in ("inf", "-inf", "nan", "1e309", "1e19"):
            before = int(time.time() * 1000)
            e = parse_collect("cid=WL1.1.1&_ts=%s&_et=%s" % (bad, bad), "")
            after = int(time.time() * 1000)
            self.assertGreaterEqual(e["event_ts"], before, bad)
            self.assertLessEqual(e["event_ts"], after, bad)
            self.assertEqual(e["engagement_time_msec"], 0, bad)

    def test_event_ts_range_and_engagement_clamp(self):
        e = parse_collect("cid=WL1.1.1&_ts=4102444800000&_et=999999999999", "")
        self.assertEqual(e["event_ts"], 4102444800000)
        self.assertEqual(e["engagement_time_msec"], 86400000)

        before = int(time.time() * 1000)
        for bad_ts in ("4102444800001", "-1", "0"):
            e = parse_collect("cid=WL1.1.1&_ts=" + bad_ts, "")
            self.assertGreaterEqual(e["event_ts"], before, bad_ts)
            self.assertLessEqual(e["event_ts"], 4102444800000, bad_ts)

        e = parse_collect("cid=WL1.1.1&_et=-500", "")
        self.assertEqual(e["engagement_time_msec"], 0)

        e = parse_collect("cid=WL1.1.1&ep.engagement_time_msec=1e19", "")
        self.assertEqual(e["engagement_time_msec"], 0)

    def test_broken_json_body_is_ignored(self):
        e = parse_collect("", '{"cid": "WL1.1.1", "en": "click"')
        self.assertEqual(e["client_id"], "")
        self.assertEqual(e["event_name"], "page_view")
        e = parse_collect("", "[1, 2, 3]")
        self.assertEqual(e["client_id"], "")
        self.assertEqual(e["event_name"], "page_view")

    def test_json_null_values(self):
        e = parse_collect("", '{"cid": null, "en": null, "ep.source": null, "sid": null}')
        self.assertEqual(e["client_id"], "")
        self.assertEqual(e["event_name"], "page_view")
        self.assertEqual(e["source"], "(direct)")
        self.assertEqual(e["medium"], "(none)")
        self.assertEqual(e["params"], {})

    def test_json_booleans(self):
        body = '{"cid": "WL1.1.1", "en": "consent", "ep.ads": true, "ep.personalized": false}'
        e = parse_collect("", body)
        self.assertEqual(e["params"]["ads"], "true")
        self.assertEqual(e["params"]["personalized"], "false")

    def test_surrogates_are_sanitized_and_storable(self):
        body = '{"cid": "WL1.\\ud800", "en": "click\\udfff", "ep.note": "a\\ud800b"}'
        e = parse_collect("", body)
        outputs = [e[key] for key in ("client_id", "event_name")] + list(e["params"].items())
        for item in outputs:
            for part in item if isinstance(item, tuple) else (item,):
                self.assertFalse(any(0xD800 <= ord(ch) <= 0xDFFF for ch in part), repr(part))
                part.encode("utf-8")
        conn = store.connect(":memory:")
        store.init_db(conn)
        store.insert_event(conn, e)
        conn.commit()
        row = conn.execute("SELECT client_id, event_name, params FROM events").fetchone()
        self.assertEqual(row["client_id"], e["client_id"])
        self.assertEqual(row["event_name"], e["event_name"])
        self.assertIn("note", row["params"])

    def test_fallback_columns_cs_cm_cn_dr_dt(self):
        qs = ("cid=WL1.1.1&cs=google&cm=cpc&cn=spring&dr=https%3A%2F%2Fref.example%2F"
              "&dt=Home&dl=http%3A%2F%2Fh%2F")
        e = parse_collect(qs, "")
        self.assertEqual(e["source"], "google")
        self.assertEqual(e["medium"], "cpc")
        self.assertEqual(e["campaign"], "spring")
        self.assertEqual(e["referrer"], "https://ref.example/")
        self.assertEqual(e["page_title"], "Home")
        self.assertEqual(e["landing_page"], "/")

    def test_ep_source_medium_campaign_override_cs_cm_cn(self):
        qs = ("cid=WL1.1.1&cs=google&cm=cpc&cn=spring"
              "&ep.source=email&ep.medium=newsletter&ep.campaign=launch")
        e = parse_collect(qs, "")
        self.assertEqual(e["source"], "email")
        self.assertEqual(e["medium"], "newsletter")
        self.assertEqual(e["campaign"], "launch")
        self.assertEqual(e["params"], {})

    def test_dt_dr_primary_with_ep_fallback(self):
        e = parse_collect("cid=WL1.1.1&dt=Home&dr=https://ref/&ep.page_title=EpTitle&ep.referrer=https://ep/", "")
        self.assertEqual(e["page_title"], "Home")
        self.assertEqual(e["referrer"], "https://ref/")
        e = parse_collect("cid=WL1.1.1&ep.page_title=EpTitle&ep.referrer=https://ep/", "")
        self.assertEqual(e["page_title"], "EpTitle")
        self.assertEqual(e["referrer"], "https://ep/")
        self.assertEqual(e["params"], {})

    def test_engagement_from_ep_param(self):
        e = parse_collect("cid=WL1.1.1&ep.engagement_time_msec=2500", "")
        self.assertEqual(e["engagement_time_msec"], 2500)
        self.assertNotIn("engagement_time_msec", e["params"])
        e = parse_collect("cid=WL1.1.1&_et=1500&ep.engagement_time_msec=2500", "")
        self.assertEqual(e["engagement_time_msec"], 1500)

    def test_query_and_body_merge_body_wins(self):
        e = parse_collect("cid=WL1.1.1&en=page_view&ep.a=1&ep.source=query",
                          "cid=WL1.2.2&ep.b=2&ep.source=body&ep.a=9")
        self.assertEqual(e["client_id"], "WL1.2.2")
        self.assertEqual(e["event_name"], "page_view")
        self.assertEqual(e["source"], "body")
        self.assertEqual(e["params"], {"a": "9", "b": "2"})

    def test_ep_page_path_overrides_dl(self):
        e = parse_collect("cid=WL1.1.1&dl=http%3A%2F%2Fh%2Ffrom-dl&ep.page_path=%2Ffrom-ep", "")
        self.assertEqual(e["page_path"], "/from-ep")
        self.assertNotIn("page_path", e["params"])


class ParseCollectEventIdTest(unittest.TestCase):
    def test_event_id_from_eid(self):
        e = parse_collect("cid=WL1.1.1&eid=abc-123", "")
        self.assertEqual(e["event_id"], "abc-123")
        self.assertNotIn("eid", e["params"])

    def test_event_id_missing_and_truncated(self):
        self.assertIsNone(parse_collect("cid=WL1.1.1", "")["event_id"])
        long = parse_collect("cid=WL1.1.1&eid=" + "x" * 100, "")
        self.assertEqual(len(long["event_id"]), 64)
