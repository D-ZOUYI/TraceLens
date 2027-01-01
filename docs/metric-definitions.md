# 指标口径

本文件说明 TraceLens 每个指标的准确定义与计算口径（采集协议见 [protocol.md](protocol.md)）。日期按站点时区（`--tz` / `TRACELENS_TZ`，默认 UTC）划分业务日；所有接口支持在默认时区下计算，跨时区边界（含 DST）由 `zoneinfo` 处理。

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
- **会话（服务端权威）**：同一 `client_id` 的事件按 `event_ts` 排序，若间隔超过 30 分钟或来源三元组 `(source, medium, campaign)` 变化，开启新会话；会话 ID 为 `cid:会话开始秒`（同一秒内多次开新会话追加 `#2`、`#3` 消歧）。会话表由原始事件推导并物化（每插入一条 live 事件重建该 client 的会话，迟到/乱序事件因此得到正确归属）；客户端上报的 `sid` 仅作提示。会话按开始时间归属到站点时区的业务日。
- **事件幂等**：`eid` 相同的重复上报只入库一次，并计入数据质量的重复数。
- **互动会话**：会话内互动时长合计 ≥ 10 秒，或 `page_view` ≥ 2 次，或发生转化。
- **转化事件 / 转化率**：原始 `/api/overview` 和 `/api/acquisition` 的转化事件默认是 `signup` 与 `purchase`。前者的 `kpis.conversions` 按事件次数计，趋势与渠道表的 `conversions` 按发生转化的会话数计。**转化率** = 发生转化的会话数 / 总会话数。
- **漏斗**：按会话内事件时间顺序依次匹配 `page_view(/pricing)` → `click(link_id=signup_cta)` → `signup`。
- **周留存 cohort**：按访客首次会话所在周的周一划分 cohort；第 N 周留存率 = 该周（周一至周日）内有任意会话的成员数 / cohort 规模；最新一周若未过完会按已发生天数计算。
- **对比期**：`/api/overview`、`/api/acquisition`、`/api/behavior` 支持 `compare=prev`，返回上一等长周期的 `previous` 结果；`/api/overview` 另返回各 KPI 的 `deltas`（变化百分比）。
- **归因**：见下节。

## 总览与流量增长（`/api/growth/overview`、`/api/growth`）

- **疑似机器人**：增长看板排除已标记的会话，按报送时的 User-Agent 关键词及已知爬虫和 AI 助手标识判断。
- **访问会话和互动率**：会话按开始日计入日期范围，互动率以这些会话为分母。总览的独立访客按范围内事件去重，流量页的独立访客按范围内开始的会话去重。
- **新注册访客**：每个浏览器匿名访客的首次 `signup`。注册归入注册会话的地区，首次来源取该访客在库内最早一次符合条件的会话，包含筛选期之前的访问。
- **访客所在地**：`CN` 或 `CN-地区` 归中国大陆，其余有效国家或地区代码归大陆以外，缺失或未知归未知。来源平台归属按已知平台和部分地域域名后缀分类。
- **SEO / GEO**：SEO 为自然搜索来源，GEO 为可以识别来源的 AI 搜索或助手访问。流量页另有日志驱动的 AI 取页统计。各来源占比以所选日期内的人类会话数为分母。
- **日期**：支持 `days=7`、`days=30` 或自定义 `from` / `to`。默认以最新事件或日志日期为结束日。总览较上期使用相邻的等长期间。
- **总览漏斗**：使用当前配置中的非交易步骤和筛选期内的有效会话。柱宽相对首步，通过率相对上一步。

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

## 数据质量口径（`/api/quality`）

- **采集守恒**：`received = inserted + duplicates + rejected`（每次 `/g/collect` 请求恰好计入其中一类；被拒绝的请求含缺少 `cid` 或解析/入库异常）。
- **缺失字段率**：时间范围内 live 事件中，`source`、`page_path`、`device`、`region` 任一为空的比例。
- **缺失 sid 率**：时间范围内 live 事件中 `session_id` 为空的比例（不影响权威会话化，仅作观测）。
- **机器人疑似率**：live 事件的 `user_agent` 命中 `bot|crawler|spider|slurp|headless|python-urllib|curl/|wget|httpclient|scrapy` 或已知的爬虫及 AI 助手标识的比例。数据质量页统计这些标记，增长页据此过滤会话。
- **到达延迟（时钟偏差）**：`received_at − event_ts`（毫秒）的 p50 / p95，以及绝对延迟超过 5 分钟的比例；样本仅含带有效 `received_at` 的 live 事件。
- **会话分歧**：客户端 `sid` 提示与服务端权威会话化不一致的会话数（一个权威会话包含多个 raw sid，或一个 raw sid 被拆成多个权威会话）及其占比。

## 漏斗与转化配置（运行时）

漏斗步骤、漏斗标题和转化事件可以在看板「数据与口径」页的「漏斗与转化配置」面板中修改，不需要改代码：

- 存储：覆盖值保存在 SQLite `meta` 表（`config_funnel_steps`、`config_funnel_title`、`config_conversion_events`）；未设置时使用 `analytics/definitions.py` 中的默认值。
- 接口：
  - `GET /api/config` 返回 `{funnel_title, funnel_steps, conversion_events}`。
  - `POST /api/config` 接收 `funnel_title` / `funnel_steps` / `conversion_events`（或 `{"reset": true}` 恢复默认）；校验失败返回 `400`；成功后会**自动重建** `sessions` 与 `daily_rollups` 并返回 `rebuilt: {sessions, days}`。
  - `GET /api/definitions` 返回当前生效的 `funnel_steps`、`funnel_title`、`conversion_events` 与动态口径说明。
- 校验规则：漏斗 1–10 步，每步必须有非空 `event`，可选 `label`、`page_path` 与标量键值 `params`；转化事件 1–10 个非空字符串（去重）。
- 联动：行为页漏斗与标题、总览漏斗、归因页转化事件下拉框及口径说明表都由配置驱动。修改转化事件后，`sessions.conversions`、`daily_rollups.conversion_*` 与「互动会话」判定会随重建更新。
