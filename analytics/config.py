"""Runtime configuration: funnel steps, funnel title and conversion events.

Defaults live in `analytics/definitions.py`; user overrides are stored in the
SQLite `meta` table so they survive restarts and can be changed from the
dashboard without editing code.
"""
import copy
import json

from collector import store
from . import definitions

KEY_FUNNEL = "config_funnel_steps"
KEY_TITLE = "config_funnel_title"
KEY_CONVERSIONS = "config_conversion_events"

MAX_STEPS = 10
MAX_EVENTS = 10


def default_conversion_events():
    return list(definitions.CONVERSION_EVENTS)


def default_funnel_steps():
    return copy.deepcopy(definitions.FUNNEL_STEPS)


def default_funnel_title(steps):
    return " → ".join(s.get("label") or s.get("event", "") for s in steps)


def validate_funnel_steps(steps):
    if not isinstance(steps, list) or not 1 <= len(steps) <= MAX_STEPS:
        raise ValueError(f"漏斗步骤必须是 1–{MAX_STEPS} 个对象的数组")
    out = []
    for i, raw in enumerate(steps, 1):
        if not isinstance(raw, dict):
            raise ValueError(f"第 {i} 步必须是对象")
        event = raw.get("event")
        if not isinstance(event, str) or not event.strip():
            raise ValueError(f"第 {i} 步缺少 event")
        label = raw.get("label")
        label = label.strip() if isinstance(label, str) and label.strip() else event.strip()
        item = {"label": label[:80], "event": event.strip()[:64]}
        page_path = raw.get("page_path")
        if page_path not in (None, ""):
            if not isinstance(page_path, str):
                raise ValueError(f"第 {i} 步 page_path 必须是字符串")
            item["page_path"] = page_path.strip()[:200]
        params = raw.get("params")
        if params not in (None, {}):
            if not isinstance(params, dict):
                raise ValueError(f"第 {i} 步 params 必须是对象")
            clean = {}
            for k, v in params.items():
                if not isinstance(k, str) or not k.strip():
                    raise ValueError(f"第 {i} 步 params 键必须是非空字符串")
                if isinstance(v, (dict, list)) or v is None:
                    raise ValueError(f"第 {i} 步 params.{k} 必须是标量")
                clean[k.strip()[:64]] = str(v)[:200]
            if clean:
                item["params"] = clean
        out.append(item)
    return out


def validate_conversion_events(events):
    if not isinstance(events, list) or not 1 <= len(events) <= MAX_EVENTS:
        raise ValueError(f"转化事件必须是 1–{MAX_EVENTS} 个字符串的数组")
    out = []
    for e in events:
        if not isinstance(e, str) or not e.strip():
            raise ValueError("转化事件必须是非空字符串")
        e = e.strip()[:64]
        if e not in out:
            out.append(e)
    return out


def get_funnel_steps(conn):
    raw = store.get_meta(conn, KEY_FUNNEL)
    if raw is None:
        return default_funnel_steps()
    try:
        return validate_funnel_steps(json.loads(raw))
    except (ValueError, TypeError):
        return default_funnel_steps()


def get_conversion_events(conn):
    raw = store.get_meta(conn, KEY_CONVERSIONS)
    if raw is None:
        return default_conversion_events()
    try:
        return validate_conversion_events(json.loads(raw))
    except (ValueError, TypeError):
        return default_conversion_events()


def get_funnel_title(conn, steps=None):
    title = store.get_meta(conn, KEY_TITLE)
    if title:
        return title
    return default_funnel_title(steps if steps is not None else get_funnel_steps(conn))


def get_config(conn):
    steps = get_funnel_steps(conn)
    return {
        "funnel_title": get_funnel_title(conn, steps),
        "funnel_steps": steps,
        "conversion_events": get_conversion_events(conn),
    }


def conversion_signature(conn):
    return json.dumps(get_conversion_events(conn), ensure_ascii=False)


def save_config(conn, payload):
    """Validate and persist config (does not rebuild derived tables; caller does)."""
    if not isinstance(payload, dict):
        raise ValueError("payload 必须是对象")
    if payload.get("reset"):
        for key in (KEY_FUNNEL, KEY_TITLE, KEY_CONVERSIONS):
            conn.execute("DELETE FROM meta WHERE key = ?", (key,))
        conn.commit()
        return get_config(conn)
    steps = validate_funnel_steps(payload["funnel_steps"]) if "funnel_steps" in payload else get_funnel_steps(conn)
    events = (
        validate_conversion_events(payload["conversion_events"])
        if "conversion_events" in payload else get_conversion_events(conn)
    )
    title = payload.get("funnel_title", store.get_meta(conn, KEY_TITLE) or "")
    if title is None:
        title = ""
    if not isinstance(title, str):
        raise ValueError("funnel_title 必须是字符串")
    title = title.strip()[:120]
    store.set_meta(conn, KEY_FUNNEL, json.dumps(steps, ensure_ascii=False))
    store.set_meta(conn, KEY_CONVERSIONS, json.dumps(events, ensure_ascii=False))
    if title:
        store.set_meta(conn, KEY_TITLE, title)
    else:
        conn.execute("DELETE FROM meta WHERE key = ?", (KEY_TITLE,))
    conn.commit()
    return get_config(conn)


def metric_definitions(conn):
    """Metric definitions with the current conversion events and funnel filled in."""
    cfg = get_config(conn)
    events_txt = "、".join(cfg["conversion_events"])
    funnel_txt = " → ".join(s["label"] for s in cfg["funnel_steps"])
    out = []
    for item in definitions.METRIC_DEFINITIONS:
        row = dict(item)
        if row["name"].startswith("转化事件"):
            row["definition"] = f"转化事件为 {events_txt}；转化率 = 发生转化的会话数 / 总会话数。"
            row["source"] = "可在「数据与口径」页的漏斗与转化配置中修改"
        out.append(row)
    out.append({
        "name": "转化漏斗",
        "definition": f"当前漏斗：{funnel_txt}（按会话内事件顺序依次匹配，展示每步计数与转化率）。",
        "source": "可在「数据与口径」页的漏斗与转化配置中修改",
    })
    return out


EXAMPLE_TEMPLATES = [
    {
        "key": "registration",
        "name": "新客首访 → 注册转化",
        "description": "首页 → 定价页 → 点击注册按钮 → 完成注册（转化事件：signup）",
        "funnel_title": "新客首访 → 注册转化",
        "funnel_steps": [
            {"label": "进入首页", "event": "page_view", "page_path": "/"},
            {"label": "浏览定价页", "event": "page_view", "page_path": "/pricing"},
            {"label": "点击注册按钮", "event": "click", "params": {"link_id": "signup_cta"}},
            {"label": "完成注册", "event": "signup"},
        ],
        "conversion_events": ["signup"],
    },
    {
        "key": "content_to_purchase",
        "name": "内容种草 → 付费转化",
        "description": "逛博客 → 看定价页 → 点击注册 → 完成支付（转化事件：purchase）",
        "funnel_title": "内容种草 → 付费转化",
        "funnel_steps": [
            {"label": "逛博客", "event": "page_view", "page_path": "/blog"},
            {"label": "看定价", "event": "page_view", "page_path": "/pricing"},
            {"label": "点击注册", "event": "click", "params": {"link_id": "signup_cta"}},
            {"label": "完成支付", "event": "purchase"},
        ],
        "conversion_events": ["purchase"],
    },
    {
        "key": "default_registration",
        "name": "默认：注册漏斗",
        "description": "访问定价页 → 点击注册按钮 → 完成注册（转化事件：signup、purchase）",
        "funnel_title": "访问定价页 → 点击注册按钮 → 完成注册",
        "funnel_steps": default_funnel_steps(),
        "conversion_events": ["signup", "purchase"],
    },
]
