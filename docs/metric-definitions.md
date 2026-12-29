# 指标口径

本文件说明 TraceLens 每个指标的准确定义与计算口径（采集协议见 [protocol.md](protocol.md)）。日期统一按 UTC 计算。

## 事件与字段

| 事件 | 触发时机 | 关键参数 |
| --- | --- | --- |
| `session_start` | 新会话的第一个事件 | 会话来源、落地页 |
| `page_view` | 页面加载（每次导航） | 页面路径、标题、来源、设备、地区 |
| `user_engagement` | 页面隐藏 / 离开时，可见时长 ≥ 1 秒 | `_et` 互动毫秒数 |
| `scroll` | 滚动深度首次达到 90% | `percent_scrolled=90` |
| `click` | 点击带 `data-track` 的链接 | `link_id`、`link_text`、`link_url` |
| `signup` | 注册成功页加载 | `plan` |
| `purchase` | 结算成功页加载 | `plan`、`value` |

## 核心指标

- **PV**：`event_name = page_view` 的事件数。
- **UV**：去重 `client_id` 数；`client_id` 存于访客浏览器的 `_wl` cookie，格式 `WL1.<random>.<timestamp>`。
- **会话**：同一 `client_id` 的事件，若间隔超过 30 分钟或来源三元组 `(source, medium, campaign)` 变化，开启新会话；`session_id` 为会话开始的 Unix 秒；空字符串 `session_id` 视同缺失，回退到秒级时间戳。会话键为 `client_id | session_id`。
- **互动会话**：会话内互动时长合计 ≥ 10 秒，或 `page_view` ≥ 2 次，或发生转化。
- **转化事件 / 转化率**：转化事件为 `signup` 与 `purchase`；总览的「转化事件」按事件次数计，趋势与渠道表的 conversions 按发生转化的会话数计；**转化率** = 发生转化的会话数 / 总会话数。
- **漏斗**：按会话内事件时间顺序依次匹配 `page_view(/pricing)` → `click(link_id=signup_cta)` → `signup`。
- **周留存 cohort**：按访客首次出现日期所在周的周一划分 cohort；第 N 周留存率 = 该周（周一至周日）内有任意事件的成员数 / cohort 规模；最新一周若未过完会按已发生天数计算。
- **归因**：见下节。

## 归因模型与解释器

- 触点：每个会话的起始时刻 + 渠道（取事件 `source`；`(direct)`/`direct`/空 归一为 `Direct`）。
- 转化路径：转化事件所在会话及其之前 30 天内的所有会话，按时间排序；窗口含边界（恰好 30 天前计入）。
- 模型（对路径内 eligible 触点分配 100% 权重）：
  - **Last-Click**：100% 给最后一个触点。
  - **First-Click**：100% 给第一个触点。
  - **Linear**：路径内触点均分。
  - **Time-Decay**：权重 `2^(-age / 半衰期)`，`age = 转化时刻 - 触点时刻`，默认半衰期 7 天（必须为有限正数，否则返回 400），归一化到 100%；计算时半衰期下限 0.01 天防下溢。
- `include_direct = false`：去掉 Direct 触点；若路径全为 Direct，则回退计入最后一个触点（Direct），保证转化总数守恒。
- 触点位置统计（基于 eligible 触点）：对每个渠道统计其在全部触达次数中作为首触 / 中段 / 末触出现的比例；单触点路径同时计入首触与末触（各占 50%）；`occurrences` / `total` 为真实触达次数（每个触点计 1）。
- 解释规则（依次匹配，阈值 5pp，用未舍入的原始份额判断）：
  1. 首触占比 ≥ 50% 且 First-Click − Last-Click ≥ 5pp → `last_click_underestimate`（被 Last-Click 低估）。
  2. 末触占比 ≥ 50% 且 Last-Click − First-Click ≥ 5pp → `last_click_overestimate`（被 Last-Click 高估）。
  3. 中段占比 ≥ 40% 且 max(Linear, Time-Decay) − Last-Click ≥ 5pp → `assist`（助攻渠道；文案只写两者中更高的模型）。
  4. 其他 → `stable`（原始差异 < 5pp 时文案说"归因较稳定"；≥ 5pp 时说明未命中位置规则、建议结合路径明细判断）。
- 差异 `spread_pp` = 渠道在四种模型下占比最大值 − 最小值（百分点）；`explanations` 只包含非 `stable` 的渠道，按差异降序、最多 6 条。`channels[].explain` 对每个渠道都有 `{tag, text}`。
- 数值精度：`credit` 保留 6 位小数，`share` / `spread_pp` 保留 1 位小数；展示文案用与输出一致的小数位数格式化。
