# Changelog

本项目遵循 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/) 与语义化版本。

## [Unreleased]

- 改版总览和核心漏斗，新增流量与增长、SEO 收录与新模型雷达。
- 增长看板识别 SEO、GEO、邮件、社交和国内外网站引荐，并展示访客国家、平台归属和首次来源注册归因。
- 支持导入爬虫访问日志和 SEO 快照，按需同步公开模型目录。

## [0.3.1] - 2026-12-30

### Added

- 数据与口径页的「漏斗与转化配置」新增示例模板按钮（新客首访 → 注册转化 / 内容种草 → 付费转化 / 默认：注册漏斗），点一下把整套配置填入表单；新增 `GET /api/config/templates`。

## [0.3.0] - 2026-12-30

### Added

- 运行时配置：漏斗步骤/标题与转化事件存入 SQLite `meta`，新增 `GET/POST /api/config`（含校验与 `reset`），保存后自动重建 `sessions` 与 `daily_rollups`。
- 看板「数据与口径」页新增「漏斗与转化配置」面板（增删步骤、编辑标签/事件/页面路径/参数、转化事件、恢复默认）。
- 行为页漏斗标题、归因页转化事件下拉框、概览/获客转化口径与口径说明全部由当前配置动态生成。
- `ensure_rollups` 在转化事件配置变化时自动检测并重建派生表。

## [0.2.0] - 2026-12-30

### Added

- 事件幂等：`eid` 事件 ID 唯一约束，重复上报幂等忽略并计入质量统计。
- 服务端权威会话化：派生表 `sessions` 从原始事件重建（按 client 增量、迟到/乱序安全），分析口径统一读取。
- 物化日汇总 `daily_rollups` 与缓存计数；`scripts/benchmark.py` 与 `docs/performance.md`。
- 站点时区（`--tz` / `TRACELENS_TZ`，默认 UTC）：业务日、周 cohort、归因窗口按本地时区计算。
- 对比期：`/api/overview|acquisition|behavior?compare=prev`，概览页展示较上期变化率。
- 数据质量：`/api/quality` 与看板「数据质量」页（采集守恒、缺失率、到达延迟、机器人标记、会话分歧）。
- 采集可靠性：`lens.js` 生成 `eid`，`sendBeacon` 被拒或离线时写入本地队列（上限 50）并在上线后重试。
- 演示站点统一无后缀路径（`/pricing`、`/signup-success` 等）。
- 真实浏览器端到端脚本 `scripts/e2e_browser.mjs`（headless Chrome/Edge CDP）。

### Changed

- 指标与会话查询改为读取派生表；SQLite 启用 `temp_store=MEMORY`、缓存与 mmap 提速。
- 新增 `run.py rebuild` 命令；`simulate` / `reset` 同步维护派生表与计数器。

## [0.1.0] - 2026-12-29

### Added

- 采集脚本 `snippet/lens.js` 与 `/g/collect` 采集服务（GET/POST、CORS、SQLite 存储）。
- 零依赖分析引擎：概览、实时、获客、行为/漏斗、周留存。
- 归因对比解释器：Last-Click / First-Click / Linear / Time-Decay 并排对比与规则解释。
- 原生 JS 看板与演示站点。
- 固定种子合成 12 周多触点访问日志生成器。
- 单元测试、端到端测试与 GitHub Actions CI。
