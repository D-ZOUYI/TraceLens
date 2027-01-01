"""Non-payment growth metrics based on human sessions and first registration."""
from collections import Counter
import re

from . import channels, config, metrics, session_store
from collector import crawler_logs


REGION_ORDER = ("domestic", "overseas", "unknown")
BUSINESS_EVENTS = re.compile(r"purchase|payment|checkout|refund|(?:^|_)orders?(?:_|$)|支付|结账|付费|订单|退款", re.I)
COMMERCE_PATH = re.compile(r"(?:^|/)(?:checkout|order|purchase|payment|refund)s?(?:$|[/_-])", re.I)

# Resolve ties at session boundaries using the event's source tuple first.
EVENT_SESSION = """COALESCE((
    SELECT s.rowid FROM sessions s
    WHERE s.client_id = e.client_id AND e.event_ts BETWEEN s.start_ts AND s.end_ts
      AND s.source IS e.source AND s.medium IS e.medium AND s.campaign IS e.campaign
    ORDER BY s.start_ts DESC, s.rowid DESC LIMIT 1
), (
    SELECT s.rowid FROM sessions s
    WHERE s.client_id = e.client_id AND e.event_ts BETWEEN s.start_ts AND s.end_ts
    ORDER BY s.start_ts DESC, s.rowid DESC LIMIT 1
))"""


def _window(conn, from_date, to_date, tz_name, days):
    session_store.ensure_rollups(conn, tz_name)
    if not to_date:
        latest = conn.execute("SELECT MAX(request_ts) FROM crawler_requests").fetchone()[0]
        if latest is not None:
            event_latest = conn.execute("SELECT MAX(event_ts) FROM events").fetchone()[0]
            to_date = metrics.ms_to_date(max(event_latest or 0, latest), tz_name)
    resolved = metrics.resolve_range(conn, from_date, to_date, default_days=days, tz_name=tz_name)
    if resolved[2] > resolved[3]:
        raise ValueError("结束日期必须晚于或等于开始日期")
    return resolved


def _registrations(conn, start, end):
    return conn.execute(f"""
        WITH signup_clients AS (
            SELECT DISTINCT client_id FROM events WHERE event_name = 'signup' AND event_ts BETWEEN ? AND ?
        ), ranked AS (
            SELECT e.client_id, e.event_ts, COALESCE(NULLIF(s.region, ''), e.region) AS region,
                   ROW_NUMBER() OVER (PARTITION BY e.client_id ORDER BY e.event_ts, e.id) AS rn
            FROM signup_clients c JOIN events e ON e.client_id = c.client_id
            JOIN sessions s ON s.rowid = {EVENT_SESSION}
            WHERE e.event_name = 'signup' AND e.event_ts <= ? AND s.bot_suspect = 0
        )
        SELECT r.client_id, r.event_ts, r.region, first.source, first.medium
        FROM ranked r JOIN sessions first ON first.rowid = (
            SELECT f.rowid FROM sessions f WHERE f.client_id = r.client_id AND f.bot_suspect = 0
            ORDER BY f.start_ts, f.rowid LIMIT 1
        ) WHERE r.rn = 1 AND r.event_ts BETWEEN ? AND ?
    """, (start, end, end, start, end)).fetchall()


def _share(count, total):
    return round(count * 100 / total, 1) if total else 0.0


def _ranked(counter):
    return sorted(counter.items(), key=lambda entry: (-entry[1], entry[0]))


def report(conn, from_date=None, to_date=None, tz_name="UTC", days=30):
    """Compare visitor countries, source platform markets and first-touch signups."""
    from_date, to_date, start, end = _window(conn, from_date, to_date, tz_name, days)
    regions = Counter()
    country_sessions = Counter()
    markets = Counter()
    source_sessions = Counter()
    source_kinds = Counter()
    raw_sources = Counter()
    landing_pages = Counter()
    users = set()
    for row in conn.execute("""
        SELECT client_id, source, medium, region, landing_page FROM sessions
        WHERE start_ts BETWEEN ? AND ? AND bot_suspect = 0
    """, (start, end)):
        country, region = channels.visitor_region(row["region"])
        source, kind, market = channels.classify(row["source"], row["medium"])
        country_sessions[country] += 1
        regions[region] += 1
        markets[market] += 1
        source_sessions[source, kind, market] += 1
        source_kinds[kind] += 1
        raw_sources[row["source"] or "(direct)", row["medium"] or "(none)"] += 1
        landing = row["landing_page"] or "(not set)"
        if not COMMERCE_PATH.search(landing):
            landing_pages[landing] += 1
        users.add(row["client_id"])

    registrations = _registrations(conn, start, end)
    country_signups = Counter()
    region_signups = Counter()
    first_touch = Counter()
    for row in registrations:
        country, region = channels.visitor_region(row["region"])
        country_signups[country] += 1
        region_signups[region] += 1
        first_touch[channels.classify(row["source"], row["medium"])] += 1

    total = regions.total()
    sources = [
        {"source": source, "kind": kind, "market": market, "sessions": count, "share": _share(count, total)}
        for (source, kind, market), count in _ranked(source_sessions)
    ]
    countries = sorted(country_sessions.keys() | country_signups.keys(),
                       key=lambda c: (-country_sessions[c], -country_signups[c], c))
    return {
        "range": {"from": from_date, "to": to_date}, "timezone": tz_name,
        "kpis": {"sessions": total, "users": len(users), "signups": len(registrations),
                 "geo_sessions": source_kinds["geo"], "seo_sessions": source_kinds["seo"]},
        "visitor_regions": [{"region": r, "sessions": regions[r], "signups": region_signups[r],
                             "share": _share(regions[r], total)} for r in REGION_ORDER],
        "source_regions": [{"region": r, "sessions": markets[r], "share": _share(markets[r], total)}
                           for r in REGION_ORDER],
        "countries": [{"country": c, "sessions": country_sessions[c], "signups": country_signups[c],
                       "share": _share(country_sessions[c], total)} for c in countries[:30]],
        "channel_groups": [{"kind": k, "sessions": n, "share": _share(n, total)}
                           for k, n in _ranked(source_kinds)],
        "sources": sources,
        "raw_sources": [{"source": s, "medium": m, "sessions": n, "share": _share(n, total)}
                        for (s, m), n in _ranked(raw_sources)],
        "landing_pages": [{"path": p, "sessions": n, "share": _share(n, total)} for p, n in _ranked(landing_pages)],
        "geo_sources": [row for row in sources if row["kind"] == "geo"],
        "first_touch": [{"source": s, "kind": k, "market": m, "signups": n,
                         "share": _share(n, len(registrations))} for (s, k, m), n in _ranked(first_touch)],
        "crawlers": crawler_logs.report(conn, start, end + 1),
    }


def overview(conn, from_date=None, to_date=None, tz_name="UTC", days=30):
    from_date, to_date, start, end = _window(conn, from_date, to_date, tz_name, days)
    trend = {date: {"date": date, "pv": 0, "sessions": 0, "engaged": 0, "signups": 0}
             for date in metrics.date_series(from_date, to_date)}
    devices = Counter()
    for row in conn.execute("SELECT start_ts, engaged, device FROM sessions WHERE start_ts BETWEEN ? AND ? AND bot_suspect = 0",
                            (start, end)):
        day = trend[metrics.ms_to_date(row["start_ts"], tz_name)]
        day["sessions"] += 1
        day["engaged"] += row["engaged"]
        devices[row["device"] or "unknown"] += 1
    users = set()
    pages = Counter()
    for row in conn.execute(f"""
        SELECT e.client_id, e.event_ts, e.event_name, e.page_path FROM events e
        JOIN sessions s ON s.rowid = {EVENT_SESSION}
        WHERE e.event_ts BETWEEN ? AND ? AND s.bot_suspect = 0
    """, (start, end)):
        users.add(row["client_id"])
        if row["event_name"] == "page_view":
            trend[metrics.ms_to_date(row["event_ts"], tz_name)]["pv"] += 1
            path = row["page_path"] or "/"
            if not COMMERCE_PATH.search(path):
                pages[path] += 1
    for row in _registrations(conn, start, end):
        trend[metrics.ms_to_date(row["event_ts"], tz_name)]["signups"] += 1
    kpis = {key: sum(d[key] for d in trend.values()) for key in ("pv", "sessions", "engaged", "signups")}
    kpis["users"] = len(users)
    kpis["engagement_rate"] = _share(kpis["engaged"], kpis["sessions"])
    return {"range": {"from": from_date, "to": to_date}, "timezone": tz_name,
            "kpis": kpis, "trend": list(trend.values()),
            "devices": [{"device": d, "sessions": n, "share": _share(n, kpis["sessions"])} for d, n in _ranked(devices)],
            "pages": [{"path": p, "pv": n} for p, n in _ranked(pages)[:6]]}


def funnel(conn, from_date, to_date, tz_name):
    steps = [step for step in config.get_funnel_steps(conn)
             if not any(BUSINESS_EVENTS.search(str(value)) for value in step.values())]
    return metrics.funnel(conn, steps, from_date, to_date, tz_name, exclude_bots=True)["steps"] if steps else []
