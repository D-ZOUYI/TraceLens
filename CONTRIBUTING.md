# Contributing

感谢你考虑为 TraceLens 做贡献。

## 开发环境

- 默认 UTC 使用 Python 3.12+ 标准库。其他时区在系统缺少时区数据时需要 `tzdata`。
- 浏览器回归需要 Node.js 22+ 与本机 Chrome 或 Edge。

## 本地运行与测试

```bash
python scripts/run.py test
node scripts/e2e_browser.mjs
python scripts/run.py simulate --db data/demo.db
python scripts/run.py serve --db data/demo.db --site WL-DEMO
```

## 提交规范

1. 从主分支拉新分支，例如 `feat/attribution-filters`。
2. 提交前运行 `python scripts/run.py test` 和 `node scripts/e2e_browser.mjs`。
3. 提交信息使用 `feat:` / `fix:` / `docs:` / `test:` / `chore:` 前缀，一次提交只做一件事。
4. 涉及指标或采集口径的改动，同步更新 `docs/protocol.md` 与 `docs/metric-definitions.md`。
5. 新增行为先写失败测试，再实现。

## 数据与合规

- 不要提交第三方站点数据或个人数据。
- 所有示例与分析数据由演示站点与合成器自行产生。
