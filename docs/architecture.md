# 架构

相关文档：[protocol.md](protocol.md) · [metric-definitions.md](metric-definitions.md) · [design/design.md](design/design.md) · [README.md](README.md)（文档索引）

## 数据流

```
演示站点 (:8788) --lens.js--> 采集服务 (:8787 /g/collect) --> SQLite (data/analytics.db)
                                                                    |
                                     看板 (:8787) <-- 分析引擎 <--+
```

- **采集脚本** `snippet/lens.js`：在浏览器内生成 client id（`_wl` cookie，`WL1.<random>.<ts>`）、维护会话（30 分钟超时 / 来源变化开新会话）、采集 `session_start`、`page_view`、`user_engagement`、`scroll`、`click`，并通过 `navigator.sendBeacon` 以 `text/plain` 上报到 `/g/collect`（不可用时降级 `fetch` GET）。
- **采集服务** `collector/server.py`：Python 标准库 `ThreadingHTTPServer`。`GET/POST /g/collect` 接收上报（支持 CORS），`/api/*` 提供只读聚合接口、配置（`GET/POST /api/config`）与模拟/重置操作，`/` 托管看板静态文件；`DemoHandler` 在另一端口托管演示站点并动态提供 `/config.js` 与 `/lens.js`。
- **存储** `collector/store.py`：SQLite。原始表 `events`（含 `event_id`、`user_agent`，见 [protocol.md](protocol.md) 第 6 节）；派生表 `sessions`（服务端权威会话化）、`daily_rollups`（日汇总）；辅助表 `meta`、`collect_counters`。原始事件是唯一事实来源，派生表可随时由 `scripts/run.py rebuild` 重建；`source_type` 区分 `live`（真实采集）与 `simulated`（合成日志）。
- **分析引擎** `analytics/`：
  - `sessions.py`：会话化规则（纯函数；同一秒内多次开新会话用 `#2`、`#3` 消歧）。
  - `session_store.py`：权威会话重建 `rebuild_sessions`（支持按 client 增量重建，迟到/乱序安全）、日汇总 `refresh_rollups`、时区工具与 `attach_session_ids`。
  - `quality.py`：数据质量报告（采集守恒、缺失率、到达延迟、机器人标记、会话分歧）。
  - `metrics.py`：概览、实时、获客、漏斗、周留存、原始事件、状态。
  - `attribution.py`：四种归因模型、基于 eligible 触点的位置分布与规则解释器。
  - `definitions.py`：转化事件、默认漏斗、指标口径文案（默认值）。
  - `config.py`：运行时配置（漏斗步骤/标题、转化事件），覆盖值存于 `meta` 表；提供校验、配置签名与动态口径说明。保存配置后服务端自动重建 `sessions` 与 `daily_rollups`；`ensure_rollups` 也会在配置签名变化时自动重建。
- **看板** `dashboard/`：原生 HTML/CSS/JS，SVG 折线图，无构建、无 CDN。
- **演示站点** `demo_site/`：多页静态站点，带 utm 渠道入口、`data-track` 埋点与转化页。
- **合成数据** `simulator/generate.py`：固定随机种子，12 周多渠道多触点日志。
- **命令行** `scripts/run.py`：`serve` / `simulate` / `reset` / `test`。

## 端口

| 端口 | 服务 |
| --- | --- |
| 8787 | 看板、`/g/collect`、`/api/*`、`/lens.js` |
| 8788 | 演示站点（`/config.js` 动态注入采集地址，`/lens.js` 转发采集脚本） |

## 请求处理流程

1. 浏览器加载演示站点页面，`/config.js` 注入采集端点，`/lens.js` 生成/读取 `_wl` client id 并按会话规则发送事件。
2. 事件以 `text/plain` 表单串经 `sendBeacon` 发到 `POST /g/collect`；服务端解析为统一事件记录后写入 SQLite，返回 `204`。
3. 看板通过 `/api/overview`、`/api/realtime`、`/api/acquisition`、`/api/behavior`、`/api/retention`、`/api/attribution` 等接口读取聚合结果，前端用原生 JS 渲染表格与 SVG 图表。
4. 「数据质量」页展示采集守恒、缺失率、到达延迟、机器人标记与会话分歧；「数据与口径」页提供合成数据生成、清空事件、指标口径与原始事件查看。
5. 每条 live 事件入库后只重建该 client 的会话并刷新受影响的本地日期汇总，因此迟到/乱序事件会得到正确的会话归属。

## 开发与验证脚本

- `python scripts/benchmark.py`：[docs/performance.md](performance.md) 的性能基准（112k 事件）。
- `node scripts/e2e_browser.mjs`：真实浏览器（headless Chrome/Edge + CDP）端到端：点完演示站点漏斗，校验采集接口、漏斗、归因、数据质量与看板渲染。
