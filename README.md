# TraceLens

TraceLens 是一个轻量、自托管的网站分析工具：自带采集脚本、采集服务、SQLite 存储、分析引擎和看板，零第三方依赖，离线可运行。核心特色是「归因对比解释器」——对同一批转化并排计算四种归因模型，自动解释渠道被高估或低估的原因。

## 特性

- 自研采集脚本 `snippet/lens.js`：client id（`_wl` cookie）、会话（30 分钟超时 / 来源变化）、`session_start` / `page_view` / `user_engagement` / `scroll` / `click` 自动事件、`sendBeacon` 上报。
- 采集服务 `POST/GET /g/collect` + SQLite 存储，支持 CORS 与参数校验。
- 看板：概览（含较上期变化率）、实时、获客、行为（漏斗）、周留存、**归因对比**、数据质量、数据与口径。
- 漏斗与转化事件可在看板「数据与口径」页动态配置（存 SQLite，保存后自动重建派生数据；行为页漏斗、归因页下拉、转化率与口径说明同步更新）。
- 数据可信：事件 `eid` 幂等去重、服务端权威会话化（迟到/乱序安全）、物化日汇总、站点时区（`--tz`，默认 UTC）、对比期。
- 数据质量：`/api/quality` 与「数据质量」页（采集守恒、缺失率、到达延迟、机器人标记、会话分歧）。
- 演示站点：带 utm 渠道入口和转化页，用于真实采集。
- 固定种子合成 12 周多触点日志（`simulate`），保证演示可复现。
- 采集协议与指标口径文档：[docs/protocol.md](docs/protocol.md)、[docs/metric-definitions.md](docs/metric-definitions.md)。

## 架构

```
演示站点 (:8788) --lens.js--> 采集服务 (:8787 /g/collect) --> SQLite
                                                                  |
                                     看板 (:8787) <-- 分析引擎 <--+
```

详见 [docs/README.md](docs/README.md)（文档索引）、[docs/architecture.md](docs/architecture.md)、[docs/protocol.md](docs/protocol.md) 与 [docs/metric-definitions.md](docs/metric-definitions.md)。

## 快速开始

要求：Python 3.12+（仅标准库）。

```bash
# 1) 写入 12 周合成历史数据（可选，也可以只用演示站点真实采集）
python scripts/run.py simulate

# 2) 启动看板（:8787）与演示站点（:8788）
python scripts/run.py serve
```

打开：

- 看板：<http://127.0.0.1:8787/>
- 演示站点：<http://127.0.0.1:8788/>

在演示站点首页选择一个渠道入口进入定价页 → 点击「立即注册」→ 在注册成功页点击「去结算」；回到看板的「实时」页能看到刚刚的事件，在「行为」页看到漏斗计数增长，在「归因对比」页查看四个模型的差异与解释卡片。

## 命令

| 命令 | 作用 |
| --- | --- |
| `python scripts/run.py serve [--port 8787] [--demo-port 8788] [--tz UTC] [--open]` | 启动服务 |
| `python scripts/run.py simulate [--weeks 12] [--seed 42] [--tz UTC]` | 覆盖写入合成历史数据并重建派生表 |
| `python scripts/run.py reset` | 清空全部事件、派生数据与采集计数 |
| `python scripts/run.py rebuild [--tz UTC]` | 从原始事件重建会话表与日汇总 |
| `python scripts/run.py test` | 运行全部测试（等价于 `python -m unittest discover -s tests -v`） |

也可在「数据与口径」页直接点击按钮生成合成数据或清空事件。

## 界面截图

| 概览（含较上期变化率） | 归因对比解释器 |
| --- | --- |
| ![概览](docs/screenshots/dashboard-overview.png) | ![归因对比](docs/screenshots/dashboard-attribution.png) |
| **数据质量** | **行为（漏斗）** |
| ![数据质量](docs/screenshots/dashboard-quality.png) | ![行为](docs/screenshots/dashboard-behavior.png) |
| **周留存** | |
| ![留存](docs/screenshots/dashboard-retention.png) | |

## 目录结构

```
collector/   采集解析、SQLite 存储、HTTP 服务
analytics/   会话化、指标聚合、归因模型与解释器、指标口径
simulator/   合成日志生成器
snippet/     lens.js 采集脚本
dashboard/   看板前端（原生 HTML/CSS/JS）
demo_site/   演示站点
scripts/     run.py 命令行入口
tests/       单元测试与端到端测试
docs/        文档索引、架构、采集协议、指标口径、design/ 设计文档
```

## 测试

```bash
python scripts/run.py test
```

CI 配置见 `.github/workflows/ci.yml`。

## 开发验证脚本（可选）

- 性能基准（合成 52 周、112k 事件）：`python scripts/benchmark.py`，结果见 [docs/performance.md](docs/performance.md)。
- 真实浏览器端到端：需要 Node.js ≥ 22 与本机 Chrome/Edge，运行 `node scripts/e2e_browser.mjs`（自动起服务、无头浏览器点完演示站点漏斗并校验接口与看板）。

## 数据说明

- 所有分析数据均由本项目的演示站点与合成器自行产生，不上传任何外部服务。
- 不采集第三方站点数据，不包含任何个人数据。
- 看板与采集服务默认只监听 `127.0.0.1`。

## 许可

[MIT](LICENSE)
