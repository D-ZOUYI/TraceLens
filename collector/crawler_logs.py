"""Import human-triggered AI fetches and index crawlers from access logs."""
import json
import re
from datetime import datetime, timezone
from urllib.parse import urlsplit


AGENT_TYPES = {
    "ChatGPT-User": "answer", "Claude-User": "answer", "Perplexity-User": "answer",
    "DuckAssistBot": "answer", "MistralAI-User": "answer",
    "OAI-SearchBot": "ai_index", "PerplexityBot": "ai_index", "Claude-SearchBot": "ai_index",
    "GPTBot": "ai_crawler", "ClaudeBot": "ai_crawler", "Meta-ExternalAgent": "ai_crawler",
    "Amazonbot": "ai_crawler", "Bytespider": "ai_crawler",
    "Googlebot": "search", "bingbot": "search", "Baiduspider": "search", "YandexBot": "search",
    "DuckDuckBot": "search", "Sogou web spider": "search", "360Spider": "search",
}
AGENT_NAMES = {name.lower(): name for name in AGENT_TYPES}
AGENT_PATTERN = re.compile(r"(?<![\w-])(?:" + "|".join(map(re.escape, AGENT_TYPES)) + r")(?![\w-])", re.I)


def identify_agent(user_agent):
    match = AGENT_PATTERN.search(user_agent or "")
    return AGENT_NAMES[match[0].lower()] if match else None


def _timestamp_ms(value):
    if isinstance(value, str) and not value.isdecimal():
        dt = datetime.fromisoformat(value)
        if dt.tzinfo is None:
            raise ValueError("timestamp must include a timezone")
        return int(dt.timestamp() * 1000)
    if isinstance(value, bool) or not (isinstance(value, int) or isinstance(value, str)):
        raise ValueError("missing or invalid timestamp")
    value = int(value)
    if value >= 10**17:
        return value // 10**6
    if value >= 10**14:
        return value // 10**3
    return value if value >= 10**11 else value * 1000


def _record(record):
    if not isinstance(record, dict):
        raise ValueError("expected a JSON object")
    user_agent = record.get("ClientRequestUserAgent", record.get("user_agent"))
    if not isinstance(user_agent, str):
        raise ValueError("missing user agent")
    agent = identify_agent(user_agent)
    if agent is None or record.get("ClientRequestMethod", record.get("method", "GET")) != "GET":
        return None
    status = int(record.get("EdgeResponseStatus", record.get("status", 200)))
    if not (200 <= status < 300 or status == 304):
        return None
    identifier = record.get("RayID") or record.get("id")
    raw_path = record.get("ClientRequestPath") or record.get("ClientRequestURI") or record.get("path")
    ts = _timestamp_ms(record.get("EdgeStartTimestamp", record.get("timestamp")))
    if not isinstance(identifier, str) or not identifier.strip() or len(identifier) > 200:
        raise ValueError("missing or invalid request id")
    if not isinstance(raw_path, str) or not 0 < ts < 4102444800000:
        raise ValueError("missing path or invalid timestamp")
    path = urlsplit(raw_path).path or "/"
    if not path.startswith("/") or len(path) > 2048:
        raise ValueError("invalid request path")
    identifier.encode("utf-8")
    path.encode("utf-8")
    return identifier.strip(), ts, agent, AGENT_TYPES[agent], path


def import_lines(conn, lines):
    """Atomically import a stream of NDJSON. Request IDs make retries idempotent."""
    counts = {"inserted": 0, "duplicates": 0, "ignored": 0}
    with conn:
        for line_no, line in enumerate(lines, 1):
            if not line.strip():
                continue
            try:
                record = _record(json.loads(line))
            except (ValueError, OverflowError, TypeError) as exc:
                raise ValueError(f"日志第 {line_no} 行格式有误") from exc
            if record is None:
                counts["ignored"] += 1
                continue
            added = conn.execute("INSERT OR IGNORE INTO crawler_requests VALUES (?, ?, ?, ?, ?)", record)
            counts["inserted" if added.rowcount else "duplicates"] += 1
        if sum(counts.values()):
            from .store import set_meta
            set_meta(conn, "crawler_imported_at", datetime.now(timezone.utc).isoformat(timespec="seconds"))
    return counts


def report(conn, start_ms, end_ms):
    from .store import get_meta
    agents = [dict(r) for r in conn.execute("""
        SELECT agent, kind, COUNT(*) AS requests FROM crawler_requests
        WHERE request_ts >= ? AND request_ts < ? GROUP BY agent, kind ORDER BY requests DESC, agent
    """, (start_ms, end_ms))]
    pages = [dict(r) for r in conn.execute("""
        SELECT path, GROUP_CONCAT(DISTINCT agent) AS agents, COUNT(*) AS requests
        FROM crawler_requests WHERE kind = 'answer' AND request_ts >= ? AND request_ts < ?
        GROUP BY path ORDER BY requests DESC, path LIMIT 20
    """, (start_ms, end_ms))]
    for page in pages:
        page["agents"] = "、".join(sorted(page["agents"].split(",")))
    return {"imported_at": get_meta(conn, "crawler_imported_at"), "agents": agents, "answer_pages": pages}
