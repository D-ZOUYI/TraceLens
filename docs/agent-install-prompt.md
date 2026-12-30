# 让 AI Agent 安装 TraceLens 的提示词

把下面两段分别复制给对应环境里的 agent：提示词 1 给运行服务的机器，提示词 2 给目标网站仓库。把 `<...>` 换成真实信息。

## 提示词 1：下载并启动 TraceLens

```text
在本机安装并启动 TraceLens（仅需 Python 3.12+，零依赖、不用 pip install）：有代码在 <本地路径> 就进入，否则 git clone https://github.com/D-ZOUYI/TraceLens.git TraceLens && cd TraceLens。
后台运行 python scripts/run.py serve --port 8787 --demo-port 8788 --tz Asia/Shanghai（可选先 simulate；不要 reset 或改源码）。
验收 curl http://127.0.0.1:8787/api/status 有 JSON、/ 与 /lens.js 可访问；报告目录、数据库路径、采集端点与脚本地址；只监听 127.0.0.1，不暴露公网。
```

## 提示词 2：把 TraceLens 接入网站

```text
把 TraceLens 分析接入当前网站：在公共模板先设 window.TRACELENS_CONFIG={endpoint:"<http://127.0.0.1:8787/g/collect>", site:"<MY-SITE，勿用 WL-DEMO>", region:"CN"}，再引入 <script src="<http://127.0.0.1:8787/lens.js>"></script>。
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
| `site` | 站点标识 | 演示站点为 `WL-DEMO` |
| `region` | 地区 | `CN` |
| 时区 | `--tz` 参数 | `UTC` |
