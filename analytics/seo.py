"""Store site SEO snapshots and join model catalogs to site coverage."""
import json
from datetime import date, datetime, timedelta, timezone
from urllib.error import URLError
from urllib.request import Request, urlopen

from collector import store


SECTIONS = {
    "google": ("indexed", "checked", "impressions", "clicks"),
    "bing": ("indexed", "submitted", "impressions", "clicks"),
    "keywords": ("tracked", "gaps", "matched_pages"),
    "health": ("checked", "errors", "warnings"),
    "submission": ("indexnow_urls", "bing_urls"),
}
CATALOG_URLS = {
    "models.dev": "https://models.dev/models.json",
    "OpenRouter": "https://openrouter.ai/api/v1/models?sort=newest&limit=500",
}


def _date(value):
    parsed = date.fromisoformat(str(value))
    if parsed.isoformat() != value:
        raise ValueError("日期必须为 YYYY-MM-DD")
    return parsed


def _count(value):
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 2**53 - 1:
        raise ValueError("统计项必须是非负整数")
    return value


def _text(value, limit=200):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError("必填文字字段缺失或过长")
    return value.strip().encode("utf-8", "replace").decode()


def _records(items, fields, counts):
    if not isinstance(items, list) or len(items) > 10000:
        raise ValueError("明细必须是数组，最多 10,000 条")
    result = []
    for item in items:
        if not isinstance(item, dict):
            raise ValueError("明细项必须是对象")
        row = {key: _text(item.get(key)) for key in fields}
        row.update({key: _count(item[key]) for key in counts if key in item})
        result.append(row)
    return result


def import_snapshot(conn, payload):
    if not isinstance(payload, dict):
        raise ValueError("SEO 数据必须是 JSON 对象")
    as_of = _date(payload.get("as_of")).isoformat()
    snapshot = {}
    for section, fields in SECTIONS.items():
        if section not in payload:
            continue
        raw = payload[section]
        if not isinstance(raw, dict):
            raise ValueError(f"{section} 必须是对象")
        data = {key: _count(raw[key]) for key in fields if key in raw}
        if section == "keywords" and "items" in raw:
            data["items"] = _records(raw["items"], ("query",), ("impressions", "clicks"))
        if section == "health" and "items" in raw:
            data["items"] = _records(raw["items"], ("path", "issue"), ())
        if not data:
            raise ValueError(f"{section} 缺少可识别的统计项")
        if section == "google" and data.get("indexed", 0) > data.get("checked", float("inf")):
            raise ValueError("Google 已收录数不能超过已检查数")
        snapshot[section] = data
    if "coverage" in payload:
        snapshot["coverage"] = _records(payload["coverage"], ("id", "path"), ("bing_recent", "bing_previous"))
    if "models" in payload:
        snapshot["models"] = _records(payload["models"], ("id", "name", "released"), ())
        for model in snapshot["models"]:
            _date(model["released"])
    if not snapshot:
        raise ValueError("导入至少一组 SEO 或模型数据")
    with conn:
        # The write statement also serializes merges of disjoint same-day sections.
        conn.execute("""
            INSERT INTO seo_snapshots VALUES (?, ?)
            ON CONFLICT(as_of) DO UPDATE SET payload = json_patch(seo_snapshots.payload, excluded.payload)
        """, (as_of, json.dumps(snapshot, ensure_ascii=True)))
        saved = json.loads(conn.execute("SELECT payload FROM seo_snapshots WHERE as_of = ?", (as_of,)).fetchone()[0])
        google = saved.get("google", {})
        if google.get("indexed", 0) > google.get("checked", float("inf")):
            raise ValueError("Google 已收录数不能超过已检查数")
    return {"as_of": as_of, "sections": list(snapshot)}


def _catalog(source, payload):
    if source == "models.dev":
        if not isinstance(payload, dict) or not payload or not all(isinstance(m, dict) for m in payload.values()):
            raise ValueError("无法识别 models.dev 模型数据")
        return [{"id": identifier, "name": model.get("name"), "released": model["release_date"]}
                for identifier, model in payload.items() if model.get("release_date")]
    if not isinstance(payload, dict) or not isinstance(payload.get("data"), list) or not payload["data"]:
        raise ValueError("无法识别 OpenRouter 模型数据")
    return [
        {"id": row["canonical_slug"] if row.get("canonical_slug") else row["id"], "name": row["name"],
         "released": datetime.fromtimestamp(row["created"], timezone.utc).date().isoformat()}
        for row in payload["data"] if row.get("created")
    ]


def refresh_models(conn, today=None):
    """Refresh public catalogs independently and keep the last successful copy on errors."""
    today = today or datetime.now(timezone.utc).date()
    results = {}
    for source, url in CATALOG_URLS.items():
        try:
            request = Request(url, headers={"User-Agent": "TraceLens/0.2", "Accept": "application/json"})
            with urlopen(request, timeout=15) as response:
                models = _catalog(source, json.load(response))
            if not models:
                raise ValueError("模型目录为空")
            recent = _recent_models(models, today)
        except (ValueError, TypeError, KeyError, AttributeError, OverflowError, OSError, URLError) as exc:
            results[source] = {"error": str(exc)}
            continue
        with conn:
            store.set_meta(conn, f"seo_catalog:{source}", json.dumps({"as_of": today.isoformat(), "models": recent}))
        results[source] = {"models": len(recent)}
    return results


def _recent_models(rows, today):
    start = today - timedelta(days=59)
    models = []
    for model in rows:
        released = model["released"]
        # Catalogs also publish month-level dates. A full date is required for a 60-day window.
        if not isinstance(released, str) or len(released) != 10:
            continue
        date_value = _date(released)
        if start <= date_value <= today and model.get("name") and model.get("id"):
            models.append(model)
    return models


def report(conn, today=None):
    today = today or datetime.now(timezone.utc).date()
    snapshot = {}
    section_dates = {}
    for row in conn.execute("SELECT as_of, payload FROM seo_snapshots ORDER BY as_of DESC"):
        snapshot.setdefault("as_of", row["as_of"])
        for key, value in json.loads(row["payload"]).items():
            snapshot.setdefault(key, value)
            section_dates.setdefault(key, row["as_of"])
        if len(section_dates) == len(SECTIONS) + 2:
            break

    models = {}
    catalogs = {}
    # OpenRouter creation is a listing date. Prefer the model's release date when available.
    for source in ("OpenRouter", "models.dev", "导入"):
        if source == "导入":
            data = {"as_of": section_dates.get("models"), "models": snapshot.pop("models", [])}
        else:
            data = json.loads(store.get_meta(conn, f"seo_catalog:{source}", "{}"))
        if not data.get("as_of"):
            continue
        catalogs[source] = data["as_of"]
        for model in _recent_models(data.get("models", []), today):
            identifier = model["id"].lower()
            previous = models.get(identifier, {})
            models[identifier] = {**model, "sources": list(dict.fromkeys([*previous.get("sources", []), source]))}
    coverage = snapshot.pop("coverage", None)
    by_id = {row["id"].lower(): row for row in coverage or []}
    for identifier, model in models.items():
        model["coverage"] = by_id.get(identifier)
    radar = sorted(models.values(), key=lambda row: (row["released"], row["id"]), reverse=True)
    return {"snapshot": snapshot or None, "section_dates": section_dates, "models": radar,
            "catalogs": catalogs, "has_coverage": coverage is not None}
