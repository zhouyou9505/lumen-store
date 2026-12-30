"""Entry point: `python3 -m server.main` (from the project root)."""
from __future__ import annotations

import argparse
import os
import sys
from dataclasses import replace
from pathlib import Path

from .api import AppContext, create_server
from .config import Config
from .database import Database
from .sync import SyncManager
from .websearch import WebSearchManager


def build_context(config: Config | None = None) -> AppContext:
    cfg = config or Config.from_env()
    cfg.data_dir.mkdir(parents=True, exist_ok=True)
    cfg.icons_dir.mkdir(parents=True, exist_ok=True)
    db = Database(cfg.db_path)
    db.init()
    sync = SyncManager(cfg, db)
    websearch = WebSearchManager(cfg, db, sync)
    return AppContext(config=cfg, db=db, sync=sync, websearch=websearch)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Lumen Store — Linux 软件源同步与资源管理服务")
    parser.add_argument("--host", default=None, help="监听地址（默认读取 LUMEN_HOST 或 0.0.0.0）")
    parser.add_argument("--port", type=int, default=None, help="监听端口（默认 8787）")
    parser.add_argument("--data-dir", default=None, help="数据目录（默认 ./data）")
    parser.add_argument("--sync-interval", type=int, default=None, help="自动同步间隔秒数（默认 1800）")
    parser.add_argument("--no-sync-on-start", action="store_true", help="启动时不立即同步，仅等待定时任务")
    args = parser.parse_args(argv)

    cfg = Config.from_env()
    overrides = {}
    if args.host:
        overrides["host"] = args.host
    if args.port:
        overrides["port"] = args.port
    if args.data_dir:
        data_dir = os.path.abspath(os.path.expanduser(args.data_dir))
        overrides.update(data_dir=Path(data_dir), db_path=Path(data_dir) / "lumen.db",
                         icons_dir=Path(data_dir) / "icons")
    if args.sync_interval:
        overrides["sync_interval"] = max(60, args.sync_interval)
    if args.no_sync_on_start:
        overrides["sync_on_start"] = False
    if overrides:
        cfg = replace(cfg, **overrides)

    ctx = build_context(cfg)
    server = create_server(ctx)
    ctx.sync.start()

    display_host = "127.0.0.1" if cfg.host in ("0.0.0.0", "::") else cfg.host
    print("", flush=True)
    print("  Lumen Store  ·  Linux 应用商店 & 资源管理器", flush=True)
    print(f"  管理端      http://{display_host}:{cfg.port}", flush=True)
    print(f"  数据目录    {cfg.data_dir}", flush=True)
    print(f"  自动同步    每 {cfg.sync_interval // 60} 分钟；启动同步 {'开启' if cfg.sync_on_start else '关闭'}", flush=True)
    print(f"  客户端安装  curl -fsSL http://{display_host}:{cfg.port}/install.sh | bash", flush=True)
    print("", flush=True)
    try:
        server.serve_forever(poll_interval=0.4)
    except KeyboardInterrupt:
        print("\n正在停止 Lumen Store...", flush=True)
    finally:
        ctx.sync.stop()
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
