#!/usr/bin/env python3
"""TraceLens command line entry: serve, simulate, reset, rebuild, test."""
import argparse
import json
import os
import sys
import unittest
from contextlib import closing
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from analytics import seo, session_store
from collector import crawler_logs, store
from collector.server import serve

DEFAULT_TZ = os.environ.get("TRACELENS_TZ", "UTC")


def _rebuild(conn, tz):
    session_store.rebuild_sessions(conn)
    session_store.refresh_rollups(conn, tz)


def cmd_serve(args):
    try:
        serve(db_path=args.db, port=args.port, demo_port=args.demo_port,
              open_browser=args.open, tz=args.tz, trust_edge_country=args.trust_edge_country, site=args.site)
    except ValueError as exc:
        raise SystemExit(str(exc)) from None


def cmd_simulate(args):
    from simulator.generate import generate_events
    conn = store.connect(args.db)
    store.init_db(conn)
    store.clear_events(conn, "simulated")
    events = generate_events(weeks=args.weeks, seed=args.seed)
    store.insert_events(conn, events)
    _rebuild(conn, args.tz)
    conn.close()
    print(f"已写入 {len(events)} 条合成事件（{args.weeks} 周，seed={args.seed}，时区 {args.tz}）")


def cmd_reset(args):
    conn = store.connect(args.db)
    store.init_db(conn)
    store.clear_events(conn)
    session_store.clear_derived(conn)
    store.reset_counters(conn)
    conn.commit()
    conn.close()
    print("已清空所有事件")


def cmd_rebuild(args):
    conn = store.connect(args.db)
    store.init_db(conn)
    n = session_store.rebuild_sessions(conn)
    days = session_store.refresh_rollups(conn, args.tz)
    conn.close()
    print(f"已重建 {n} 个会话、{days} 天日汇总（时区 {args.tz}）")


def cmd_import(args):
    try:
        with closing(store.connect(args.db)) as conn, args.file.open(encoding="utf-8-sig") as source:
            store.init_db(conn)
            if args.command == "import-crawlers":
                result = crawler_logs.import_lines(conn, source, source_type=args.source_type, reclassify=args.reclassify)
            else:
                result = seo.import_snapshot(conn, json.load(source), source_type=args.source_type)
    except (OSError, ValueError) as exc:
        sys.exit(str(exc))
    print(json.dumps(result, ensure_ascii=False))


def cmd_refresh_models(args):
    with closing(store.connect(args.db)) as conn:
        store.init_db(conn)
        result = seo.refresh_models(conn)
    print(json.dumps(result, ensure_ascii=False))
    if all("error" in source for source in result.values()):
        sys.exit(1)


def cmd_test(_args):
    loader = unittest.TestLoader()
    suite = loader.discover(str(REPO_ROOT / "tests"), top_level_dir=str(REPO_ROOT))
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    sys.exit(0 if result.wasSuccessful() else 1)


def build_parser():
    parser = argparse.ArgumentParser(prog="run.py", description="TraceLens: lightweight self-hosted web analytics")
    sub = parser.add_subparsers(dest="command", required=True)

    s = sub.add_parser("serve", help="启动看板、采集服务与演示站点")
    s.add_argument("--db", default=None, help="SQLite 路径（默认 data/analytics.db）")
    s.add_argument("--site", default=None, help="将此数据库绑定到指定站点 ID（须与采集脚本的 site 一致）")
    s.add_argument("--port", type=int, default=8787, help="看板/采集/API 端口")
    s.add_argument("--demo-port", type=int, default=8788, help="演示站点端口")
    s.add_argument("--tz", default=DEFAULT_TZ, help="站点时区（默认 TRACELENS_TZ 或 UTC）")
    s.add_argument("--open", action="store_true", help="启动后自动打开看板")
    s.add_argument("--trust-edge-country", action="store_true", help="从受信代理的 CF-IPCountry 获取访客国家")
    s.set_defaults(func=cmd_serve)

    s = sub.add_parser("simulate", help="写入合成历史数据（覆盖旧合成数据）")
    s.add_argument("--db", default=None)
    s.add_argument("--weeks", type=int, default=12)
    s.add_argument("--seed", type=int, default=42)
    s.add_argument("--tz", default=DEFAULT_TZ)
    s.set_defaults(func=cmd_simulate)

    s = sub.add_parser("reset", help="清空全部事件与派生数据")
    s.add_argument("--db", default=None)
    s.set_defaults(func=cmd_reset)

    s = sub.add_parser("rebuild", help="从原始事件重建会话表与日汇总")
    s.add_argument("--db", default=None)
    s.add_argument("--tz", default=DEFAULT_TZ)
    s.set_defaults(func=cmd_rebuild)

    for command, help_text in (("import-crawlers", "导入 NDJSON 爬虫访问日志"),
                               ("import-seo", "导入 JSON 搜索收录、SEO 体检与模型覆盖快照")):
        s = sub.add_parser(command, help=help_text)
        s.add_argument("file", type=Path)
        s.add_argument("--db", default=None)
        s.add_argument("--source-type", choices=store.EVENT_SOURCES, default="live")
        if command == "import-crawlers":
            s.add_argument("--reclassify", action="store_true", help="将文件中已导入的请求改为指定来源")
        s.set_defaults(func=cmd_import)

    s = sub.add_parser("refresh-models", help="同步 models.dev 和 OpenRouter 最新模型")
    s.add_argument("--db", default=None)
    s.set_defaults(func=cmd_refresh_models)

    s = sub.add_parser("test", help="运行全部单元测试")
    s.set_defaults(func=cmd_test)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
