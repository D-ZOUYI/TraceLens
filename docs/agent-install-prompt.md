# 让 AI Agent 安装 TraceLens 的提示词

把下面两段分别复制给对应环境里的 agent：提示词 1 给运行服务的机器，提示词 2 给目标网站仓库。把 `<...>` 换成真实信息。

## 提示词 1：下载并启动 TraceLens

```text
在本机安装并启动 TraceLens，需要 Python 3.12+。有代码在 <本地路径> 就进入，否则 git clone https://github.com/D-ZOUYI/TraceLens.git TraceLens && cd TraceLens。
后台运行 python scripts/run.py serve --db <数据库路径> --site <站点ID> --port 8787 --demo-port 8788 --tz Asia/Shanghai。每个站点用一个数据库，站点 ID 与提示词 2 的 site 一致。
如果系统缺少 Asia/Shanghai 的时区数据，运行 python -m pip install tzdata 后再启动。使用默认 UTC 时区只需 Python 标准库。
可按需在演示数据库生成模拟数据做验收。保留现有源码和已采集数据。
验收 curl http://127.0.0.1:8787/api/status 有 JSON、/ 与 /lens.js 可访问；报告目录、数据库路径、采集端点与脚本地址；只监听 127.0.0.1，不暴露公网。
```

## 提示词 2：把 TraceLens 接入网站

```text
在网站公共模板设置 window.TRACELENS_CONFIG={endpoint:"<采集端点>", site:"<MY-SITE，勿用 WL-DEMO>"}，再引入 <script src="<采集脚本地址>"></script>。生产环境使用访客可访问的 HTTPS 地址。
只有站点能可靠取得每位访客的国家代码时，才为该访客填写 region。否则省略该字段，看板会显示「未知」。如果采集服务只经会覆盖 CF-IPCountry 的受信代理接收请求，可启用 --trust-edge-country。
转化成功处只调一次 window.lens.track("signup",{plan:"pro"})，CTA 链接加 data-track 自动记 click（默认只统计 signup/purchase）。
打开网站无报错后查 /api/status 的 live 增长或看板「实时」页；只改网站代码、不传个人信息、不伪造请求；127.0.0.1 访客访问不到时提醒我换可访问地址。
```

## 占位符

| 占位符 | 填什么 | 默认值 |
| --- | --- | --- |
| `<本地路径>` | 本机已有的 TraceLens 目录（可选） | — |
| `<仓库地址>` | TraceLens 的 Git clone 地址 | `https://github.com/D-ZOUYI/TraceLens.git` |
| `endpoint` | 采集端点 | `http://127.0.0.1:8787/g/collect` |
| `脚本地址` | 采集脚本 | `http://127.0.0.1:8787/lens.js` |
| `site` | 与服务端 `--site` 一致的站点标识 | 演示站点为 `WL-DEMO` |
| `<数据库路径>` | 该站点的 SQLite 文件 | `data/analytics.db` |
| `region` | 可选。由站点可靠取得的访客国家或地区代码 | 留空，显示「未知」 |
| 时区 | `--tz` 参数 | `UTC` |
