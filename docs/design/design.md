# TraceLens 设计文档

- 版本：v0.1.0
- 日期：2026-12-29
- 交付形式：GitHub 开源项目标准（本地完整 git 仓库）

## 1. 背景与目标

TraceLens 是一个轻量、自托管的网站分析工具：自带采集脚本、采集服务、SQLite 存储、分析引擎和看板，零第三方依赖、离线可运行。目标：

1. **采集链路**：自研采集脚本 `snippet/lens.js` + 采集服务 `/g/collect`，口径清晰、可追溯。
2. **分析能力**：概览、实时、获客、行为（漏斗）、周留存，以及核心创新点「归因对比解释器」。
3. **可复现演示**：演示站点真实采集 + 固定种子合成 12 周日志，开箱即有数据。
4. **开源交付**：README、LICENSE、CONTRIBUTING、CHANGELOG、docs、tests、CI 齐全。

非目标（本期不做）：多租户、登录鉴权、移动端 SDK、真实第三方数据接入。

## 2. 架构

```
演示站点 (:8788) --lens.js--> 采集服务 (:8787 /g/collect) --> SQLite
                                                                  |
                                     看板 (:8787) <-- 分析引擎 <--+
```

| 目录 | 职责 |
| --- | --- |
| `snippet/` | 自研采集脚本 `lens.js`（原生 JS、无依赖） |
| `collector/` | Python 标准库 HTTP 服务：接收 `/g/collect`、落库 SQLite、只读 `/api/*`、托管看板 |
| `analytics/` | 会话化、来源归因、漏斗、留存 cohort、归因模型与解释器 |
| `dashboard/` | 看板前端：原生 HTML/CSS/JS + SVG 图表，无 CDN、离线可跑 |
| `demo_site/` | 演示站点（多页静态站），嵌入 `lens.js`，带 utm 链接模拟各渠道 |
| `simulator/` | 合成日志生成器：固定随机种子，12 周历史，含多渠道多触点转化路径 |
| `scripts/` | 统一命令行入口 `run.py`：`serve`、`simulate`、`reset`、`test` |
| `docs/` | 架构、协议、指标口径、设计文档 |
| `tests/` | 单元测试与端到端测试 |

技术栈：Python 3.12 标准库（`http.server`、`sqlite3`、`json` 等），前端零构建、零外部资源。单进程双端口：`127.0.0.1:8787` 看板 + 采集 + API；`127.0.0.1:8788` 演示站点。

## 3. 数据模型

SQLite 单表 `events`，19 个业务列（`received_at`、`source_type`、`event_name`、`client_id`、`session_id`、`event_ts`、`page_path`、`page_title`、`referrer`、`source`、`medium`、`campaign`、`landing_page`、`device`、`browser`、`os`、`region`、`engagement_time_msec`、`params`）+ `id` 主键；索引 `event_ts`、`client_id`、`event_name`、`source_type`。采集协议详见 `docs/protocol.md`。

## 4. 指标口径

- PV、UV、会话（30 分钟无活动或来源变更开新会话）、互动会话（时长 ≥ 10 秒或 ≥ 2 次 page_view 或转化）、转化事件/转化率、漏斗、周留存 cohort。详见 `docs/metric-definitions.md`。

## 5. 创新点：归因对比解释器

对同一转化事件在选定时间范围内，按转化路径（同一 `client_id` 在 30 天内的触点序列）计算各渠道贡献：

- **Last-Click**：100% 归最后触点（默认包含 Direct；页面提供开关）。
- **First-Click**：100% 归首次触点。
- **Linear**：路径内触点均分。
- **Time-Decay**：按距转化时间指数衰减 `2^(-Δt / 半衰期)`，默认半衰期 7 天，可配置。

差异分析：每个渠道输出各模型贡献、占比、跨模型占比极差 `spread_pp`；按极差排序，结合触点位置分布（首触 / 中段 / 末触占比）用确定性规则模板生成大白话解释卡片（`last_click_underestimate`、`last_click_overestimate`、`assist`、`stable`）。边界情况（单触点、全 Direct、无转化、并列）均有确定处理。

## 6. 看板页面

| 页签 | 内容 |
| --- | --- |
| 概览 | PV/UV/会话/转化/转化率 KPI 卡、趋势折线、渠道占比、设备与地域分布 |
| 实时 | 最近 30 分钟在线人数、事件流、热门页面，自动刷新 |
| 获客 | source/medium 表（会话、转化、转化率）、落地页表 |
| 行为 | 热门页面、事件排行、三步漏斗 |
| 留存 | 周 cohort 留存热力图 |
| 归因对比 | 模型并排对比、差异排行、位置分布、解释卡片 |
| 数据与口径 | 生成/重置合成数据、原始事件、指标口径说明 |

## 7. 演示站点与合成数据

- 演示站点页面：首页、功能、定价、博客、注册成功、结算成功；页面内带 utm 渠道链接互相跳转，嵌入 `lens.js`。
- 合成数据：固定随机种子，12 周（84 天）历史；覆盖 direct、google、xiaohongshu、wechat、zhihu、email、bing 等渠道；设备、地域、页面路径；转化事件带 1–5 个触点的多触点路径，使四种归因模型结果存在可解释的差异。

## 8. 开源交付标准

`README.md`、`LICENSE`（MIT）、`CONTRIBUTING.md`、`CHANGELOG.md`、`docs/`、`tests/`、`.github/workflows/ci.yml`、`.gitignore`；版本号 v0.1.0。

## 9. 测试与验收

- 单元测试：采集参数解析（GET/POST/JSON、畸形输入加固）、SQLite 存储、会话化（30 分钟边界、来源变更、同秒消歧）、指标聚合（概览/实时/获客/漏斗/留存）、归因模型与解释器（手工可算样例、阈值边界、include_direct、确定性）、合成器（确定性、日期边界、字段契约）。
- 端到端：HTTP 服务路由/状态码/参数校验/模拟与重置、静态资源与演示站点埋点检查。
- 验收：`python scripts/run.py test` 全部通过（104 个测试）；`python scripts/run.py simulate` 后启动 `serve`，各页签有数据且归因对比输出解释卡片。
