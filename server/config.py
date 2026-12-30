"""Runtime configuration for Lumen Store (all values can be overridden by env vars)."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def _as_bool(value: str | None, default: bool) -> bool:
    if value is None:
        return default
    return value.strip().lower() not in {"0", "false", "no", "off", ""}


@dataclass(frozen=True)
class Config:
    base_dir: Path
    web_dir: Path
    client_dir: Path
    data_dir: Path
    db_path: Path
    icons_dir: Path
    host: str
    port: int
    sync_interval: int
    sync_on_start: bool
    github_token: str
    admin_token: str
    http_timeout: float
    sync_workers: int
    sync_on_start_grace: int = 600
    wish_search: bool = True

    @classmethod
    def from_env(cls) -> "Config":
        data_dir = Path(os.environ.get("LUMEN_DATA_DIR", str(BASE_DIR / "data"))).expanduser().resolve()
        # Hosted sandboxes usually inject PORT; LUMEN_PORT keeps precedence for local use.
        raw_port = os.environ.get("LUMEN_PORT") or os.environ.get("PORT") or "8787"
        try:
            port = int(raw_port)
        except ValueError:
            port = 8787
        return cls(
            base_dir=BASE_DIR,
            web_dir=BASE_DIR / "web",
            client_dir=BASE_DIR / "client",
            data_dir=data_dir,
            db_path=data_dir / "lumen.db",
            icons_dir=data_dir / "icons",
            host=os.environ.get("LUMEN_HOST", "0.0.0.0"),
            port=port,
            sync_interval=max(60, int(os.environ.get("LUMEN_SYNC_INTERVAL", "1800"))),
            sync_on_start=_as_bool(os.environ.get("LUMEN_SYNC_ON_START"), True),
            github_token=os.environ.get("GITHUB_TOKEN", "").strip(),
            admin_token=os.environ.get("LUMEN_ADMIN_TOKEN", "").strip(),
            http_timeout=float(os.environ.get("LUMEN_HTTP_TIMEOUT", "20")),
            sync_workers=int(os.environ.get("LUMEN_SYNC_WORKERS", "6")),
            sync_on_start_grace=max(0, int(os.environ.get("LUMEN_SYNC_ON_START_GRACE", "600"))),
            wish_search=_as_bool(os.environ.get("LUMEN_WISH_SEARCH"), True),
        )
