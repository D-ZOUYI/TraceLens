<p align="center">
  <img src="dashboard/tracelens-mark.png" alt="" width="72" height="72">
</p>

<h1 align="center">TraceLens</h1>

<p align="center">自托管的网站分析工具，追踪访客从哪里来，又在哪一步完成注册或离开。</p>

<p align="center">
  <a href="README.md">English</a> ·
  <a href="#快速开始">快速开始</a> ·
  <a href="#接入自己的网站">接入自己的网站</a> ·
  <a href="docs/README.md">文档</a>
</p>

<p align="center">
  <a href="https://github.com/D-ZOUYI/TraceLens/actions/workflows/ci.yml"><img alt="CI" src="https://img.shields.io/github/actions/workflow/status/D-ZOUYI/TraceLens/ci.yml"></a>
  <img alt="Python 3.12+" src="https://img.shields.io/badge/python-3.12%2B-blue.svg">
  <a href="LICENSE"><img alt="MIT 许可" src="https://img.shields.io/github/license/D-ZOUYI/TraceLens"></a>
</p>

<p align="center">
  <img src="docs/screenshots/growth-overview.jpg" alt="TraceLens 总览，展示指标卡、逐日趋势和注册漏斗" width="1160"><br>
  <sub>TraceLens 总览，图中为模拟网站流量</sub>
</p>

TraceLens 把采集脚本、HTTP 采集服务、SQLite 和中文看板放在同一个仓库。核心功能可以离线运行，只用 Python 标准库和原生 HTML、CSS、JavaScript。

## 看板能回答什么

| 页面 | 可以看到什么 |
| --- | --- |
| **数据总览与漏斗** | 访问、互动和注册较上期怎么变。趋势图可逐日查看，漏斗显示每一步的通过率和流失数。 |
| **流量与增长** | SEO、GEO、邮件、社交和国内外网站分别带来多少流量。可以按渠道筛选平台排行，对照访客所在地和平台归属，追溯注册访客的首次来源。 |
| **SEO 收录与 AI 取页** | 导入 Google、Bing、热词缺口、收录提交和网站体检快照。用访问日志查看 AI 助手取页，并从公开目录同步新模型。 |
| **归因对比** | 对同一批转化比较首次触点、末次触点、线性和时间衰减四种归因模型，并解释渠道之间的分配差异。 |
| **实时、留存与数据质量** | 查看刚发生的事件、周留存和采集问题。漏斗步骤和转化事件可在看板内配置，保存后自动重建派生数据。 |

<p align="center">
  <img src="docs/screenshots/dashboard-growth.jpg" alt="流量渠道环图、平台排行及首次来源注册归因" width="1160"><br>
  <sub>流量渠道与首次来源归因，图中为模拟网站数据</sub>
</p>

## 快速开始

使用 **Python 3.12+**。以下命令在独立的 `data/demo.db` 中生成 12 周的演示事件。

默认 `UTC` 时区只需 Python 标准库。系统缺少时区数据且需要使用 `Asia/Shanghai` 等时区时，运行 `python -m pip install tzdata`。

```bash
git clone https://github.com/D-ZOUYI/TraceLens.git
cd TraceLens
python scripts/run.py simulate --db data/demo.db
python scripts/run.py serve --db data/demo.db --site WL-DEMO
```

- 打开[数据看板](http://127.0.0.1:8787/)，选择「模拟数据」浏览示例趋势和渠道。
- 打开[演示站点](http://127.0.0.1:8788/)，选一个带渠道标签的入口并完成注册。回到「实时」页就能看到刚从浏览器采集的事件。

## 接入自己的网站

运行 `python scripts/run.py serve` 使用默认的 `data/analytics.db`，也可以用 `--db` 指定文件。服务默认监听 `127.0.0.1`。部署时，让反向代理为 `/lens.js` 和 `/g/collect` 提供访客可访问的 HTTPS 地址。

每个站点使用自己的数据库。生产服务可用 `python scripts/run.py serve --db data/my-site.db --site MY-SITE` 预先绑定，采集脚本中的 `site` 填同一个值。演示站继续使用独立的演示数据库。

升级前备份原 SQLite 数据库。已有实际采集事件且尚未绑定的数据库，首次启动须用 `--site` 指定原站点 ID。演示采集使用独立数据库和 `--site WL-DEMO`。升级日志来源和模型缓存的步骤见 [v0.4.0 更新说明](CHANGELOG.md)。

在网站公共模板中加入下面的代码。把域名换成采集服务地址，并填入自己的站点标识。

```html
<script>
  window.TRACELENS_CONFIG = {
    endpoint: "https://analytics.example.com/g/collect",
    site: "MY-SITE"
  };
</script>
<script src="https://analytics.example.com/lens.js" defer></script>
```

注册成功后调用一次 `window.lens.track("signup")`。邮件链接加上 `utm_medium=email` 和 `utm_source`，看板便可把来访归到对应来源。访客国家或地区可以由受信代理头或站点配置提供。

| 数据 | 接入方式 |
| --- | --- |
| 网站访问、事件和注册归因 | `lens.js` 和 `/g/collect` |
| 爬虫请求和 AI 助手取页 | `python scripts/run.py import-crawlers access.ndjson` |
| Google/Bing 收录、热词缺口、网站体检和案例覆盖 | `python scripts/run.py import-seo seo-snapshot.json` |
| 新发布的公开 AI 模型 | `python scripts/run.py refresh-models`，从 models.dev 和 OpenRouter 同步 |

浏览器事件用来统计 AI 引流，访问日志用来统计 AI 助手取页，SEO 数字来自导入的站点快照。日志字段、快照格式和国家来源配置详见[增长数据接入](docs/growth-data.md)。

## 数据如何流转

```text
网站 → lens.js → /g/collect → SQLite 原始事件
                                  ↓
                           会话与日汇总 → 看板和 JSON API
```

采集端按事件 ID 去重，服务端根据事件时间重建会话，可以纳入迟到或乱序的事件。报告支持站点时区和对比期。「数据质量」页可查看缺失字段、上报延迟、疑似机器人，以及浏览器会话和服务端会话的差异。[架构](docs/architecture.md) · [指标口径](docs/metric-definitions.md)

## 开发与测试

```bash
python scripts/run.py test
node scripts/e2e_browser.mjs
```

浏览器端到端测试需要 Node.js 22+ 和本机的 Chrome 或 Edge。运行 `python scripts/run.py --help` 可查看模拟、重建和导入等命令。

[文档索引](docs/README.md) · [采集协议](docs/protocol.md) · [用 AI Agent 接入](docs/agent-install-prompt.md) · [贡献指南](CONTRIBUTING.md) · [更新日志](CHANGELOG.md) · [MIT 许可](LICENSE)
