"""Metric definitions and default funnel configuration."""

CONVERSION_EVENTS = ("signup", "purchase")

FUNNEL_STEPS = [
    {"label": "访问定价页", "event": "page_view", "page_path": "/pricing"},
    {"label": "点击注册按钮", "event": "click", "params": {"link_id": "signup_cta"}},
    {"label": "完成注册", "event": "signup"},
]

METRIC_DEFINITIONS = [
    {"name": "PV（页面浏览量）", "definition": "event_name = page_view 的事件总数（按次数计）。", "source": "采集脚本自动采集 page_view（见 docs/protocol.md 第 4 节）"},
    {"name": "UV（访客数）", "definition": "时间范围内去重后的 client_id 数。", "source": "client_id 生成规则见 docs/protocol.md 第 3 节"},
    {"name": "会话", "definition": "同一 client_id 30 分钟无活动后开启新会话；来源/媒介/活动变化开启新会话；空字符串 session_id 视同缺失，回退到秒级时间戳。", "source": "会话口径见 docs/protocol.md 第 3 节"},
    {"name": "互动会话", "definition": "会话内互动时长 ≥ 10 秒，或 ≥ 2 次 page_view，或发生转化。", "source": "互动时长上报见 docs/protocol.md 第 4 节"},
    {"name": "转化事件 / 转化率", "definition": "转化事件为 signup 与 purchase；转化率 = 发生转化的会话数 / 总会话数。", "source": "事件模型见 docs/protocol.md 第 4 节"},
    {"name": "周留存 cohort", "definition": "按访客首次出现的周一划分 cohort；第 N 周留存率 = 该周内有任意事件的成员数 / cohort 规模。", "source": "计算口径见 docs/metric-definitions.md"},
    {"name": "归因模型", "definition": "触点取每个会话起始时刻的渠道（source，Direct 归一为 Direct），回溯窗口 30 天；支持 Last-Click、First-Click、Linear、Time-Decay（权重 2^(-age/半衰期)，默认 7 天）。", "source": "计算口径见 docs/metric-definitions.md"},
    {"name": "归因差异（pp）", "definition": "同一渠道在四种模型下的最大占比减最小占比，单位百分点；解释卡片按差异与触点位置规则生成。", "source": "计算口径见 docs/metric-definitions.md"},
]
