"""Server-authoritative sessionization and materialized rollups.

Raw events are the source of truth. `sessions` and `daily_rollups` are derived
tables that can always be rebuilt from `events`; late or out-of-order events
only require rebuilding the affected client (sessions) and affected dates
(rollups).
"""
import bisect
import re
from functools import lru_cache
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from collector.crawler_logs import identify_agent
from . import config
from .sessions import derive_sessions

BOT_RE = re.compile(
    r"bot|crawler|spider|slurp|headless|python-urllib|curl/|wget|httpclient|scrapy",
    re.IGNORECASE,
)
ENGAGED_MS = 10000
SESSION_RULES_VERSION = "4"

# The database row ID breaks timestamp ties in the same order as derive_sessions.
EVENT_SESSION_ROWID = """(
    SELECT s.rowid FROM sessions s
    WHERE s.client_id = e.client_id AND s.source_type = e.source_type AND s.end_ts >= e.event_ts
      AND (s.start_ts, s.start_event_id) <= (e.event_ts, e.id)
    ORDER BY s.start_ts DESC, s.start_event_id DESC LIMIT 1
)"""


def is_bot_ua(user_agent):
    return bool(user_agent and (BOT_RE.search(user_agent) or identify_agent(user_agent)))


@lru_cache(maxsize=32)
def get_zone(tz_name):
    if not tz_name or tz_name == "UTC":
        return timezone.utc
    try:
        return ZoneInfo(tz_name)
    except ZoneInfoNotFoundError as exc:
        raise ValueError(f"时区 {tz_name} 不可用。请核对时区名称。缺少时区数据时，可运行 "
                         "python -m pip install tzdata，或使用 --tz UTC 启动。") from exc


def local_date(ms, tz_name="UTC"):
    return datetime.fromtimestamp(ms / 1000, get_zone(tz_name)).strftime("%Y-%m-%d")


def local_day_bounds_ms(date_str, tz_name="UTC"):
    """Return [start_ms, end_ms] of a local calendar day in a timezone."""
    zone = get_zone(tz_name)
    start = datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=zone)
    end = start + timedelta(days=1)
    return int(start.timestamp() * 1000), int(end.timestamp() * 1000) - 1


def _fetch_events(conn, client_id=None):
    cols = (
        "id, event_name, client_id, session_id, event_ts, page_path, landing_page, "
        "source, medium, campaign, device, region, engagement_time_msec, user_agent, source_type"
    )
    if client_id is None:
        rows = conn.execute(f"SELECT {cols} FROM events ORDER BY client_id, event_ts, id").fetchall()
    else:
        rows = conn.execute(
            f"SELECT {cols} FROM events WHERE client_id = ? ORDER BY client_id, event_ts, id", (client_id,)
        ).fetchall()
    return [dict(r) for r in rows]


def rebuild_sessions(conn, client_id=None, *, commit=True):
    """(Re)derive the sessions table from raw events.

    With `client_id=None` the whole table is rebuilt; otherwise only that
    client's sessions are replaced (used for live ingestion, including late
    and out-of-order events).
    """
    if client_id is None:
        conn.execute("DELETE FROM sessions")
    else:
        conn.execute("DELETE FROM sessions WHERE client_id = ?", (client_id,))
    events = _fetch_events(conn, client_id)
    conv_set = set(config.get_conversion_events(conn))

    by_client = defaultdict(list)
    for e in events:
        by_client[e["client_id"]].append(e)

    rows = []
    for cid, evs in by_client.items():
        derived = derive_sessions(evs)
        groups = defaultdict(list)
        raw_sids_by_session = defaultdict(set)
        sessions_by_raw_sid = defaultdict(set)
        for e in derived:
            sid = e["derived_session_id"]
            groups[sid].append(e)
            raw_sid = e.get("session_id")
            if raw_sid:
                raw_sids_by_session[sid].add(raw_sid)
                sessions_by_raw_sid[raw_sid].add(sid)
        for sid, items in groups.items():
            first = items[0]
            page_views = sum(1 for e in items if e["event_name"] == "page_view")
            conversions = sum(1 for e in items if e["event_name"] in conv_set)
            engagement_ms = sum(int(e.get("engagement_time_msec") or 0) for e in items)
            engaged = 1 if (engagement_ms >= ENGAGED_MS or page_views >= 2 or conversions > 0) else 0
            bot = 1 if any(is_bot_ua(e.get("user_agent")) for e in items) else 0
            raw_sids = raw_sids_by_session.get(sid, set())
            mismatch = 1 if (
                len(raw_sids) > 1 or any(len(sessions_by_raw_sid[s]) > 1 for s in raw_sids)
            ) else 0
            rows.append((
                cid, sid, min(e["event_ts"] for e in items), max(e["event_ts"] for e in items),
                first["id"], first["source_type"],
                first.get("source"), first.get("medium"), first.get("campaign"),
                first.get("landing_page") or first.get("page_path"),
                first.get("device"), first.get("region"),
                page_views, conversions, engagement_ms, engaged, bot, mismatch,
            ))
    conn.executemany(
        "INSERT OR REPLACE INTO sessions (client_id, session_id, start_ts, end_ts, start_event_id, source_type, source, medium, campaign, "
        "landing_page, device, region, page_views, conversions, engagement_ms, engaged, bot_suspect, sid_mismatch) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        rows,
    )
    from collector import store
    total = conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0]
    store.set_meta(conn, "session_count", total)
    if commit:
        conn.commit()
    return len(rows)


def clear_derived(conn):
    conn.execute("DELETE FROM sessions")
    conn.execute("DELETE FROM daily_rollups")
    conn.execute("DELETE FROM meta WHERE key LIKE 'rollup_%'")
    from collector import store
    store.set_meta(conn, "session_count", 0)
    conn.commit()


def _aggregate_rollup(conn, tz_name, dates=None):
    """Aggregate daily rollup rows from raw events and sessions."""
    conv_set = set(config.get_conversion_events(conn))
    if dates is None:
        dates = set()
        for r in conn.execute("SELECT event_ts FROM events").fetchall():
            dates.add(local_date(r["event_ts"], tz_name))
        for r in conn.execute("SELECT start_ts FROM sessions").fetchall():
            dates.add(local_date(r["start_ts"], tz_name))
    out = {}
    for d in sorted(dates):
        start, end = local_day_bounds_ms(d, tz_name)
        pv, conv_events = 0, 0
        clients = set()
        for r in conn.execute(
            "SELECT event_name, client_id FROM events WHERE event_ts BETWEEN ? AND ?", (start, end)
        ).fetchall():
            clients.add(r["client_id"])
            if r["event_name"] == "page_view":
                pv += 1
            if r["event_name"] in conv_set:
                conv_events += 1
        sess_rows = conn.execute(
            "SELECT conversions, engaged FROM sessions WHERE start_ts BETWEEN ? AND ?", (start, end)
        ).fetchall()
        out[d] = (
            d, pv, len(clients), len(sess_rows),
            conv_events,
            sum(1 for r in sess_rows if r["conversions"] > 0),
            sum(1 for r in sess_rows if r["engaged"]),
        )
    return out


def refresh_rollups(conn, tz_name="UTC", dates=None, *, commit=True):
    """Rebuild daily_rollups for the given local dates, or all dates when None."""
    rows = _aggregate_rollup(conn, tz_name, dates)
    if dates is None:
        conn.execute("DELETE FROM daily_rollups")
    for d, row in rows.items():
        if dates is not None:
            conn.execute("DELETE FROM daily_rollups WHERE date = ?", (d,))
        conn.execute(
            "INSERT INTO daily_rollups (date, pv, uv, sessions, conversion_events, conversion_sessions, engaged_sessions) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            row,
        )
    from collector import store
    store.set_meta(conn, "rollup_tz", tz_name)
    store.set_meta(conn, "rollup_event_count", store.get_event_count(conn))
    store.set_meta(conn, "rollup_config_sig", config.conversion_signature(conn))
    store.set_meta(conn, "rollup_session_rules", SESSION_RULES_VERSION)
    if commit:
        conn.commit()
    return len(rows)


def ensure_rollups(conn, tz_name="UTC"):
    """Make sure derived tables match the current raw data and timezone."""
    from collector import store
    if store.get_meta(conn, "rollup_sessions_dirty"):
        with conn:
            rebuild_sessions(conn, commit=False)
            refresh_rollups(conn, tz_name, commit=False)
            conn.execute("DELETE FROM meta WHERE key = 'rollup_sessions_dirty'")
        return
    event_count = store.get_event_count(conn)
    cached_sessions = store.get_meta(conn, "session_count")
    if cached_sessions is None:
        session_count = conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0]
        store.set_meta(conn, "session_count", session_count)
        conn.commit()
    else:
        session_count = int(cached_sessions)
    rebuilt = False
    if event_count > 0 and session_count == 0:
        rebuild_sessions(conn)
        rebuilt = True
    rules_changed = (store.get_meta(conn, "rollup_config_sig") != config.conversion_signature(conn)
                     or store.get_meta(conn, "rollup_session_rules") != SESSION_RULES_VERSION)
    if rules_changed and not rebuilt:
        rebuild_sessions(conn)
    if (rules_changed or rebuilt
            or store.get_meta(conn, "rollup_tz") != tz_name
            or store.get_meta(conn, "rollup_event_count") != str(event_count)):
        refresh_rollups(conn, tz_name)


def attach_session_ids(conn, events):
    """Return copies of events with `session_id` replaced by the authoritative session id."""
    rows = conn.execute(
        "SELECT client_id, session_id, start_ts, end_ts FROM sessions ORDER BY client_id, start_ts"
    ).fetchall()
    by_client = defaultdict(list)
    for r in rows:
        by_client[r["client_id"]].append((r["start_ts"], r["end_ts"], r["session_id"]))
    starts = {cid: [item[0] for item in items] for cid, items in by_client.items()}
    out = []
    for e in events:
        item = dict(e)
        cid = item.get("client_id")
        ts = item.get("event_ts")
        items = by_client.get(cid)
        if items and ts is not None:
            idx = bisect.bisect_right(starts[cid], ts) - 1
            if idx >= 0 and items[idx][0] <= ts <= items[idx][1]:
                item["session_id"] = items[idx][2]
        out.append(item)
    return out
