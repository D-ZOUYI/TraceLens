# 增长看板数据接入

## 网站流量

现有 `lens.js` 会采集 UTM 和浏览器提供的外部来源。增长看板会把它们归到搜索、AI 助手、邮件、社交、网站引荐、广告和直接访问等类别。旧数据中已保存的来源也会参与分类。

邮件客户端经常省略来源。发出邮件前，在链接上加来源和媒介。示例 URL 为 `https://example.com/guide?utm_source=product-news&utm_medium=email&utm_campaign=january`。站点只需在注册成功处上报一次 `signup`，就能查看首次来源注册归因。

访客所在地与来源平台归属各有一张统计。部署在受信反向代理后时，可用 `python scripts/run.py serve --trust-edge-country` 接收 `CF-IPCountry`。代理必须先清除访客传入的同名头，再写入自己的国家值，且采集服务应只接受这条受信路径。你也可以在页面配置里传访客的国家代码或 `CN-上海` 这样的地区值。配置或代理头没有可靠位置时，保留「未知」。以前按站点统一写入 `CN` 的事件继续保留其原始值。 [Cloudflare 请求头说明](https://developers.cloudflare.com/fundamentals/reference/http-headers/#cf-ipcountry)

## AI 助手取页与爬虫

导入网站反向代理或 CDN 的访问日志。每行一个 UTF-8 JSON 对象，含稳定的请求 ID、时间、路径和 User-Agent。Cloudflare Logpush 可使用 `RayID`、`EdgeStartTimestamp`、`ClientRequestURI`、`ClientRequestUserAgent`、`ClientRequestMethod`、`EdgeResponseStatus` 字段。通用格式如下。 [Cloudflare HTTP 日志字段](https://developers.cloudflare.com/logs/logpush/logpush-job/datasets/zone/http_requests/)

```json
{"id":"edge-001","timestamp":"2026-12-30T09:15:00Z","path":"/guide","user_agent":"ChatGPT-User/1.0","method":"GET","status":200}
```

```bash
python scripts/run.py import-crawlers access.ndjson
```

时间可使用含时区的 ISO 时间戳，或当前年代的 Unix 秒、毫秒、微秒、纳秒整数。导入按请求去重，只保存命中名单且成功读到的请求，路径去掉查询串。AI 助手取页按 User-Agent 中的产品标识统计，表示曾读取该路径。Googlebot、Bingbot 和模型训练或索引爬虫另列。

## Google、Bing、体检与热词

用站点自己的报表、提交记录或体检脚本生成 JSON。每次可以只提交已更新的部分，界面按模块显示最近一次快照。Google 检查数应与已收录数属于同一批页面。`coverage` 是完整的本站案例清单，`id` 使用模型目录的标识，所以近期模型中没有匹配项时才能判为暂无案例。`bing_recent` 和 `bing_previous` 可选，使用同一种指标统计相邻两个 30 天。

```json
{
  "as_of": "2026-12-30",
  "google": {"checked": 100, "indexed": 72, "clicks": 39},
  "bing": {"indexed": 61, "submitted": 76, "clicks": 17},
  "keywords": {"tracked": 20, "gaps": 1, "matched_pages": 8, "items": [
    {"query": "自托管流量分析", "impressions": 37, "clicks": 0}
  ]},
  "submission": {"indexnow_urls": 12, "bing_urls": 7},
  "health": {"checked": 100, "errors": 0, "warnings": 1, "items": [
    {"path": "/guide", "issue": "缺少页面描述"}
  ]},
  "coverage": [{"id": "provider/model", "path": "/guides/model", "bing_recent": 12, "bing_previous": 3}]
}
```

```bash
python scripts/run.py import-seo seo-snapshot.json
python scripts/run.py refresh-models
```

`refresh-models` 会从 models.dev 和 OpenRouter 读取公开目录。它以 models.dev 的发布日期优先，OpenRouter 的上架时间用于补充。每个目录独立更新，失败时保留该目录上次成功同步的数据。离线环境可在快照中提供 `models`，每项含 `id`、`name` 和 `released`（`YYYY-MM-DD`）。 [models.dev 目录](https://github.com/anomalyco/models.dev#api) · [OpenRouter 模型接口](https://www.openrouter.ai/docs/api/api-reference/models/list-all-models-and-their-properties)

导入和同步命令均支持 `--db`。站点已有定期导出任务时，可在任务结束后执行相应的导入命令。搜索收录、热词和体检由导入快照驱动，模型目录由同步命令更新。
