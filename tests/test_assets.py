import os
import tempfile
import threading
import unittest
import urllib.request

from collector.server import create_servers


class AssetsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.api, cls.demo = create_servers(os.path.join(cls.tmp.name, "assets.db"), port=0, demo_port=0, site="WL-DEMO")
        cls.api_port = cls.api.server_address[1]
        cls.demo_port = cls.demo.server_address[1]
        threading.Thread(target=cls.api.serve_forever, daemon=True).start()
        threading.Thread(target=cls.demo.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.api_port}"
        cls.demo_base = f"http://127.0.0.1:{cls.demo_port}"

    @classmethod
    def tearDownClass(cls):
        cls.api.shutdown()
        cls.demo.shutdown()
        cls.api.server_close()
        cls.demo.server_close()
        cls.tmp.cleanup()

    def _get(self, url):
        with urllib.request.urlopen(url, timeout=10) as resp:
            return resp.read().decode("utf-8")

    def test_demo_pages_include_lens_and_track_calls(self):
        for page in ["/", "/features", "/pricing", "/blog",
                     "/signup-success", "/checkout-success",
                     "/features.html", "/pricing.html", "/blog.html",
                     "/signup-success.html", "/checkout-success.html"]:
            body = self._get(self.demo_base + page)
            self.assertIn("/config.js", body, page)
            self.assertIn("/lens.js", body, page)
        self.assertIn('data-track="signup_cta"', self._get(self.demo_base + "/pricing"))
        self.assertIn('lens.track("signup"', self._get(self.demo_base + "/signup-success"))
        self.assertIn('lens.track("purchase"', self._get(self.demo_base + "/checkout-success"))

    def test_dashboard_contains_tabs_and_attribution_view(self):
        body = self._get(self.base + "/")
        for tab in ["概览", "实时", "获客", "行为", "留存", "归因对比", "数据质量", "数据与口径"]:
            self.assertIn(tab, body)
        self.assertIn("/api/attribution", self._get(self.base + "/app.js"))
        self.assertIn("id=\"beh-funnel-title\"", body)
        self.assertIn("id=\"cfg-conversions\"", body)
        self.assertIn("id=\"cfg-save\"", body)
        self.assertIn("id=\"cfg-steps\"", body)
        self.assertIn('<select id="attr-event"></select>', body)
        self.assertIn("id=\"cfg-templates\"", body)

    def test_dashboard_brand_asset(self):
        self.assertIn('rel="icon" type="image/png" href="/tracelens-mark.png"', self._get(self.base + "/"))
        with urllib.request.urlopen(self.base + "/tracelens-mark.png", timeout=10) as response:
            self.assertEqual(response.headers.get_content_type(), "image/png")
            self.assertEqual(response.read(8), b"\x89PNG\r\n\x1a\n")

    def test_config_and_snippet(self):
        cfg = self._get(self.demo_base + "/config.js")
        self.assertIn(f"http://127.0.0.1:{self.api_port}/g/collect", cfg)
        js = self._get(self.demo_base + "/lens.js")
        self.assertIn("sendBeacon", js)
        self.assertIn("WL1.", js)
        self.assertIn("_wl", js)
        self.assertIn("eid", js)
        self.assertIn("_wl_queue", js)
        self.assertIn("online", js)

    def test_basic_accessibility(self):
        html = self._get(self.base + "/")
        self.assertIn('<html lang="zh-CN">', html)
        self.assertGreaterEqual(html.count("<label"), 4)
        for page in ["/", "/pricing", "/signup-success"]:
            body = self._get(self.demo_base + page)
            self.assertIn('<html lang="zh-CN">', body)


if __name__ == "__main__":
    unittest.main()
