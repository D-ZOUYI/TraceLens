#!/usr/bin/env python3
"""TraceLens command line entry: serve, simulate, reset, test."""
import argparse
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from collector import store
from collector.server import serve


def cmd_serve(args):
    serve(db_path=args.db, port=args.port, demo_port=args.demo_port, open_browser=args.open)


def cmd_simulate(args):
    from simulator.generate import generate_events
    conn = store.connect(args.db)
    store.init_db(conn)
    store.clear_events(conn, "simulated")
    events = generate_events(weeks=args.weeks, seed=args.seed)
    store.insert_events(conn, events)
    conn.close()
    print(f"已写入 {len(events)} 条合成事件（{args.weeks} 周，seed={args.seed}）")


def cmd_reset(args):
    conn = store.connect(args.db)
    store.init_db(conn)
    store.clear_events(conn)
    conn.close()
    print("已清空所有事件")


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
    s.add_argument("--port", type=int, default=8787, help="看板/采集/API 端口")
    s.add_argument("--demo-port", type=int, default=8788, help="演示站点端口")
    s.add_argument("--open", action="store_true", help="启动后自动打开看板")
    s.set_defaults(func=cmd_serve)

    s = sub.add_parser("simulate", help="写入合成历史数据（覆盖旧合成数据）")
    s.add_argument("--db", default=None)
    s.add_argument("--weeks", type=int, default=12)
    s.add_argument("--seed", type=int, default=42)
    s.set_defaults(func=cmd_simulate)

    s = sub.add_parser("reset", help="清空全部事件")
    s.add_argument("--db", default=None)
    s.set_defaults(func=cmd_reset)

    s = sub.add_parser("test", help="运行全部单元测试")
    s.set_defaults(func=cmd_test)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
