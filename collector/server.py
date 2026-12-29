"""HTTP servers: dashboard + collector API on one port, demo site on another."""
import json
import threading
import webbrowser
from functools import partial
from http.server import BaseHTTPRequestHandler, SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from . import store
from .collect import parse_collect
from analytics import attribution, definitions, metrics
from simulator.generate import generate_events

REPO_ROOT = Path(__file__).resolve().parent.parent
DASHBOARD_DIR = REPO_ROOT / "dashboard"
SNIPPET_DIR = REPO_ROOT / "snippet"
DEMO_DIR = REPO_ROOT / "demo_site"

MAX_BODY_BYTES = 1024 * 1024
MAX_DRAIN_BYTES = 8 * MAX_BODY_BYTES
DRAIN_CHUNK = 65536

# Endpoints whose `from`/`to` query params must be valid YYYY-MM-DD dates.
DATE_ENDPOINTS = ("/api/overview", "/api/acquisition", "/api/behavior", "/api/attribution")

CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
}


class ApiHandler(BaseHTTPRequestHandler):
    db_path = None
    demo_port = 8788
    server_version = "TraceLens/0.1"

    def log_message(self, fmt, *args):
        pass

    def _connect(self):
        conn = store.connect(self.db_path)
        store.init_db(conn)
        return conn

    def _cors(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")

    _responded = False

    def _json(self, obj, status=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self._responded = True
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self._cors()
        self.end_headers()
        self.wfile.write(body)

    def _error(self, status, message):
        """Send a JSON error unless a response has already started."""
        if not self._responded:
            self._json({"error": message}, status)

    def _no_content(self):
        self._responded = True
        self.send_response(204)
        self._cors()
        self.end_headers()

    def _text(self, text, content_type="text/plain; charset=utf-8", status=200):
        body = text.encode("utf-8")
        self._responded = True
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _file(self, path):
        path = Path(path)
        if not path.is_file():
            self._json({"error": "not found"}, 404)
            return
        ctype = CONTENT_TYPES.get(path.suffix.lower(), "application/octet-stream")
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            self._json({"error": "not found"}, 404)
            return
        self._text(text, ctype)

    def _query(self):
        qs = parse_qs(urlsplit(self.path).query)
        return {k: v[-1] for k, v in qs.items()}

    def do_OPTIONS(self):
        self._no_content()

    def _insert(self, event):
        """Store one collect event; return None on success or an error message."""
        if not event["client_id"]:
            return "missing cid"
        if not event.get("session_id"):
            event["session_id"] = None
        conn = self._connect()
        try:
            store.insert_event(conn, event)
            conn.commit()
        finally:
            conn.close()
        return None

    def _handle_collect(self, query_string, body):
        try:
            error = self._insert(parse_collect(query_string, body))
        except Exception:
            error = "bad request"
        if error == "missing cid":
            self._json({"error": "missing cid"}, 400)
        elif error:
            self._json({"error": "bad request"}, 400)
        else:
            self._no_content()

    def do_GET(self):
        parts = urlsplit(self.path)
        path = parts.path
        q = self._query()
        if path == "/g/collect":
            self._handle_collect(parts.query, "")
            return
        if path == "/lens.js":
            self._file(SNIPPET_DIR / "lens.js")
            return
        if path in ("/", "/index.html"):
            self._file(DASHBOARD_DIR / "index.html")
            return
        if path in ("/app.js", "/styles.css"):
            self._file(DASHBOARD_DIR / path.lstrip("/"))
            return
        if path.startswith("/api/"):
            self._api_get(path, q)
            return
        self._json({"error": "not found"}, 404)

    def _api_get(self, path, q):
        try:
            self._api_get_inner(path, q)
        except ValueError as exc:
            self._error(400, str(exc))
        except Exception:
            self._error(500, "internal error")

    def _api_get_inner(self, path, q):
        if path in DATE_ENDPOINTS:
            self._check_dates(q.get("from"), q.get("to"))
        conn = self._connect()
        try:
            if path == "/api/status":
                self._json(metrics.status(conn))
            elif path == "/api/overview":
                self._json(metrics.overview(conn, q.get("from"), q.get("to")))
            elif path == "/api/realtime":
                self._json(metrics.realtime(conn, self._int_param(q, "window", 30, 1, 1440)))
            elif path == "/api/acquisition":
                self._json(metrics.acquisition(conn, q.get("from"), q.get("to")))
            elif path == "/api/behavior":
                self._json(metrics.behavior(conn, q.get("from"), q.get("to")))
            elif path == "/api/retention":
                self._json(metrics.retention(conn, self._int_param(q, "weeks", 8, 1, 52)))
            elif path == "/api/definitions":
                self._json({
                    "metrics": definitions.METRIC_DEFINITIONS,
                    "funnel_steps": definitions.FUNNEL_STEPS,
                    "conversion_events": list(definitions.CONVERSION_EVENTS),
                })
            elif path == "/api/events":
                self._json({"events": metrics.raw_events(conn, self._int_param(q, "limit", 100, 1, 1000))})
            elif path == "/api/attribution":
                half_life = self._half_life_param(q)
                from_date, to_date, start_ms, end_ms = metrics.resolve_range(conn, q.get("from"), q.get("to"))
                rows = conn.execute("SELECT * FROM events ORDER BY event_ts").fetchall()
                result = attribution.compute_attribution(
                    [dict(r) for r in rows],
                    conversion_event=q.get("event") or "signup",
                    from_ms=start_ms,
                    to_ms=end_ms,
                    half_life_days=half_life,
                    include_direct=q.get("include_direct", "1").lower() not in ("0", "false", "no"),
                )
                result["range"] = {"from": from_date, "to": to_date}
                self._json(result)
            else:
                self._json({"error": "not found"}, 404)
        finally:
            conn.close()

    def _int_param(self, q, name, default, low, high):
        raw = q.get(name)
        if raw is None or raw == "":
            return default
        try:
            value = int(raw)
        except ValueError:
            raise ValueError(f"invalid {name}")
        return max(low, min(high, value))

    def _half_life_param(self, q):
        raw = q.get("half_life")
        if raw is None:
            return 7.0
        try:
            value = float(raw)
        except (TypeError, ValueError):
            raise ValueError("half_life must be a positive finite number")
        if not (value > 0 and value != float("inf")):
            raise ValueError("half_life must be a positive finite number")
        return value

    def _check_dates(self, from_date, to_date):
        for name, value in (("from", from_date), ("to", to_date)):
            if value:
                try:
                    metrics.date_to_ms(value)
                except (TypeError, ValueError):
                    raise ValueError(f"invalid {name} date (expected YYYY-MM-DD)")

    @staticmethod
    def _int_field(payload, name, default):
        value = payload.get(name, default)
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError(f"invalid {name}")
        return value

    def _content_length(self):
        raw = self.headers.get("Content-Length")
        if raw is None or raw.strip() == "":
            return 0
        try:
            length = int(raw)
        except (TypeError, ValueError):
            return None
        return length if length >= 0 else None

    def _discard_body(self, length):
        """Drain an oversized request body so the client receives the 413 cleanly."""
        if length > MAX_DRAIN_BYTES:
            self.close_connection = True
            return
        remaining = length
        while remaining > 0:
            chunk = self.rfile.read(min(DRAIN_CHUNK, remaining))
            if not chunk:
                break
            remaining -= len(chunk)

    def do_POST(self):
        parts = urlsplit(self.path)
        path = parts.path
        length = self._content_length()
        if length is None:
            self._json({"error": "invalid Content-Length"}, 400)
            return
        if length > MAX_BODY_BYTES:
            self._discard_body(length)
            self._json({"error": "payload too large"}, 413)
            return
        body = self.rfile.read(length).decode("utf-8", "replace") if length else ""
        if path == "/g/collect":
            self._handle_collect(parts.query, body)
            return
        if path == "/api/simulate":
            try:
                payload = json.loads(body) if body.strip() else {}
                if not isinstance(payload, dict):
                    raise ValueError("payload must be an object")
                weeks = self._int_field(payload, "weeks", 12)
                if not 1 <= weeks <= 52:
                    raise ValueError("weeks must be between 1 and 52")
                seed = self._int_field(payload, "seed", 42)
            except (ValueError, TypeError):
                self._json({"error": "invalid simulate payload"}, 400)
                return
            try:
                conn = self._connect()
                try:
                    store.clear_events(conn, "simulated")
                    events = generate_events(weeks=weeks, seed=seed)
                    store.insert_events(conn, events)
                finally:
                    conn.close()
            except Exception:
                self._error(500, "simulate failed")
                return
            self._json({"inserted": len(events), "weeks": weeks, "seed": seed})
            return
        if path == "/api/reset":
            try:
                payload = json.loads(body) if body.strip() else {}
                if not isinstance(payload, dict):
                    raise ValueError("payload must be an object")
            except (ValueError, TypeError):
                self._json({"error": "invalid reset payload"}, 400)
                return
            try:
                conn = self._connect()
                try:
                    store.clear_events(conn)
                finally:
                    conn.close()
            except Exception:
                self._error(500, "reset failed")
                return
            self._json({"ok": True})
            return
        self._json({"error": "not found"}, 404)


class DemoHandler(SimpleHTTPRequestHandler):
    api_port = 8787

    def log_message(self, fmt, *args):
        pass

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def _text(self, text, content_type):
        body = text.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/config.js":
            cfg = {"endpoint": f"http://127.0.0.1:{self.api_port}/g/collect",
                   "site": "WL-DEMO", "region": "CN"}
            self._text("window.TRACELENS_CONFIG = " + json.dumps(cfg) + ";",
                       "application/javascript; charset=utf-8")
            return
        if path == "/lens.js":
            snippet = SNIPPET_DIR / "lens.js"
            if not snippet.is_file():
                self.send_error(404)
                return
            self._text(snippet.read_text(encoding="utf-8"),
                       "application/javascript; charset=utf-8")
            return
        super().do_GET()


def create_servers(db_path=None, port=8787, demo_port=8788):
    conn = store.connect(db_path)
    store.init_db(conn)
    conn.close()
    api_cls = type("BoundApiHandler", (ApiHandler,), {"db_path": db_path, "demo_port": demo_port})
    api_server = ThreadingHTTPServer(("127.0.0.1", port), api_cls)
    demo_cls = type("BoundDemoHandler", (DemoHandler,),
                    {"api_port": api_server.server_address[1]})
    demo_server = ThreadingHTTPServer(
        ("127.0.0.1", demo_port), partial(demo_cls, directory=str(DEMO_DIR)))
    return api_server, demo_server


def serve(db_path=None, port=8787, demo_port=8788, open_browser=False):
    api_server, demo_server = create_servers(db_path, port, demo_port)
    api_port = api_server.server_address[1]
    demo_port = demo_server.server_address[1]
    demo_thread = threading.Thread(target=demo_server.serve_forever, daemon=True)
    demo_thread.start()
    print(f"TraceLens 看板: http://127.0.0.1:{api_port}/")
    print(f"演示站点: http://127.0.0.1:{demo_port}/")
    if open_browser:
        webbrowser.open(f"http://127.0.0.1:{api_port}/")
    try:
        api_server.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止")
    finally:
        api_server.server_close()
        demo_server.shutdown()
        demo_server.server_close()


if __name__ == "__main__":
    serve()
