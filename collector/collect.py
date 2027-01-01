"""Parse TraceLens /g/collect payloads into normalized event records."""
import json
import math
import time
from urllib.parse import parse_qs, unquote, urlsplit

# ep.* keys that are promoted to dedicated columns and removed from `params`.
PROMOTED_EP_KEYS = {
    "source", "medium", "campaign", "landing_page", "page_path",
    "referrer", "page_title", "engagement_time_msec",
    "device", "browser", "os", "region",
}

# Output fields that must always be valid UTF-8 text (or None for session_id).
STRING_FIELDS = (
    "event_name", "client_id", "session_id", "page_path", "page_title",
    "referrer", "source", "medium", "campaign", "landing_page",
    "device", "browser", "os", "region",
)

INT64_MAX = 2 ** 63 - 1
MAX_EVENT_TS = 4102444800000  # 2100-01-01T00:00:00Z in milliseconds
MAX_CLOCK_SKEW_MS = 5 * 60 * 1000
MAX_ENGAGEMENT_MSEC = 86400000  # 24 hours


def parse_int(value, default=0):
    """Parse a permissive number into an int within SQLite's signed 64-bit range."""
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    if not math.isfinite(number):
        return default
    result = int(number)
    if abs(result) > INT64_MAX:
        return default
    return result


def _clean_str(value):
    """Replace lone surrogates so the result is always UTF-8 encodable."""
    if not isinstance(value, str):
        value = str(value)
    return value.encode("utf-8", "replace").decode("utf-8")


def normalize_site(value):
    site = (value or "").strip()
    if site and (len(site) > 128 or not site.isprintable()):
        raise ValueError("tid must be at most 128 printable characters")
    return site or None


def _stringify(value):
    """Convert a JSON value to the string form stored in the raw param map."""
    if isinstance(value, str):
        return value
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def _page_path_from_dl(dl):
    try:
        path = urlsplit(dl).path
    except ValueError:
        path = ""
    return unquote(path) or "/"


def _flatten(query_string, body):
    raw = {}
    for source in (query_string, body):
        if not source:
            continue
        text = source.strip()
        if not text:
            continue
        if text.startswith("{"):
            try:
                data = json.loads(text)
            except ValueError:
                continue
            if isinstance(data, dict):
                for k, v in data.items():
                    raw[str(k)] = _stringify(v)
            continue
        for k, values in parse_qs(text, keep_blank_values=True).items():
            raw[k] = values[-1]
    return raw


def normalize(raw):
    ep = {k[3:]: v for k, v in raw.items() if k.startswith("ep.")}
    en = raw.get("en") or "page_view"
    event_ts = parse_int(raw.get("_ts"), 0)
    if not (0 < event_ts <= MAX_EVENT_TS):
        event_ts = int(time.time() * 1000)
    dl = raw.get("dl") or ""
    page_path = ep.get("page_path") or _page_path_from_dl(dl)
    params = {k: v for k, v in ep.items() if k not in PROMOTED_EP_KEYS}
    engagement = parse_int(raw.get("_et"), 0) or parse_int(ep.get("engagement_time_msec"), 0)
    engagement = max(0, min(engagement, MAX_ENGAGEMENT_MSEC))
    event_id = (raw.get("eid") or "").strip()[:64] or None
    event = {
        "event_name": en,
        "client_id": raw.get("cid") or "",
        "site": normalize_site(raw.get("tid")),
        "session_id": raw.get("sid"),
        "event_id": _clean_str(event_id) if event_id else None,
        "event_ts": event_ts,
        "page_path": page_path,
        "page_title": raw.get("dt") or ep.get("page_title") or "",
        "referrer": raw.get("dr") or ep.get("referrer") or "",
        "source": ep.get("source") or raw.get("cs") or "(direct)",
        "medium": ep.get("medium") or raw.get("cm") or "(none)",
        "campaign": ep.get("campaign") or raw.get("cn") or "",
        "landing_page": ep.get("landing_page") or page_path,
        "device": ep.get("device") or "",
        "browser": ep.get("browser") or "",
        "os": ep.get("os") or "",
        "region": ep.get("region") or "",
        "engagement_time_msec": engagement,
        "params": {_clean_str(k): _clean_str(v) for k, v in params.items()},
        "source_type": "live",
    }
    for key in STRING_FIELDS:
        if event[key] is not None:
            event[key] = _clean_str(event[key])
    return event


def parse_collect(query_string="", body=""):
    """Parse a /g/collect request from query string and/or body into an event dict."""
    return normalize(_flatten(query_string, body))
