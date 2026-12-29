# Contributing

感谢你考虑为 TraceLens 做贡献。

## 开发环境

- Python 3.12+（仅使用标准库，无需安装依赖）

## 本地运行与测试

```bash
python scripts/run.py test        # 全部单元测试
python scripts/run.py simulate    # 写入 12 周合成数据
python scripts/run.py serve       # 看板 http://127.0.0.1:8787/ ，演示站点 http://127.0.0.1:8788/
```

## 提交规范

1. 从主分支拉新分支，例如 `feat/attribution-filters`。
2. 提交前确保 `python scripts/run.py test` 通过。
3. 提交信息使用 `feat:` / `fix:` / `docs:` / `test:` / `chore:` 前缀，一次提交只做一件事。
4. 涉及指标或采集口径的改动，同步更新 `docs/protocol.md` 与 `docs/metric-definitions.md`。
5. 新增行为先写失败测试，再实现。

## 数据与合规

- 不要提交第三方站点数据或个人数据。
- 所有示例与分析数据由演示站点与合成器自行产生。
