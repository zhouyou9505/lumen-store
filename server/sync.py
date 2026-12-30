"""Background sync engine: fetches latest releases and keeps the resource catalogue fresh."""
from __future__ import annotations

import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Any

from . import sources
from .config import Config
from .database import Database
from .util import to_iso

_ICON_TYPES = {
    "image/svg+xml": "svg",
    "image/png": "png",
    "image/webp": "webp",
    "image/jpeg": "jpg",
    "image/x-icon": "ico",
    "image/vnd.microsoft.icon": "ico",
}


class SyncManager:
    def __init__(self, config: Config, db: Database):
        self.config = config
        self.db = db
        self.icons_dir: Path = config.icons_dir
        self.icons_dir.mkdir(parents=True, exist_ok=True)
        self._state_lock = threading.Lock()
        self._stop = threading.Event()
        self._scheduler: threading.Thread | None = None
        self._running = False
        self._trigger = ""
        self._started_ts: float | None = None
        self._next_sync_ts: float = time.time() + (0 if config.sync_on_start else config.sync_interval)
        # 若距离上次成功同步还不到 sync_on_start_grace 秒（例如进程刚被 systemd 重启、沙盒休眠唤醒），
        # 跳过启动同步，直接沿用上次同步时间推算下一次，避免短时间内重复消耗 GitHub 配额。
        self._skip_startup = False
        if config.sync_on_start and config.sync_on_start_grace > 0:
            finished = _parse_iso_ts(db.last_sync_finished_at())
            if finished is not None and (time.time() - finished) < config.sync_on_start_grace:
                self._skip_startup = True
                self._next_sync_ts = finished + config.sync_interval
        self._progress_done = 0
        self._progress_total = 0
        self._github_rate: dict[str, int] | None = None
        self._last_error: str | None = None
        self._worker_thread: threading.Thread | None = None

    # ───────────────────────────── scheduling ─────────────────────────────
    def start(self) -> None:
        if self._scheduler and self._scheduler.is_alive():
            return
        self._scheduler = threading.Thread(target=self._scheduler_loop, name="lumen-scheduler", daemon=True)
        self._scheduler.start()

    def stop(self) -> None:
        self._stop.set()

    def _scheduler_loop(self) -> None:
        if self.config.sync_on_start and not self._skip_startup:
            self.trigger("startup")
        while not self._stop.wait(2.0):
            with self._state_lock:
                due = (not self._running) and time.time() >= self._next_sync_ts
            if due:
                self.trigger("schedule")

    def trigger(self, trigger: str = "manual") -> bool:
        """Start a background sync. Returns False if one is already running."""
        with self._state_lock:
            if self._running:
                return False
            self._running = True
            self._trigger = trigger
            self._started_ts = time.time()
            self._progress_done = 0
            self._progress_total = 0
            self._last_error = None
        self._worker_thread = threading.Thread(
            target=self._run, args=(trigger,), name="lumen-sync", daemon=True
        )
        self._worker_thread.start()
        return True

    def state(self) -> dict[str, Any]:
        with self._state_lock:
            started = self._started_ts
            return {
                "running": self._running,
                "trigger": self._trigger if self._running else "",
                "started_at": to_iso(int(started)) if started else None,
                "next_sync_at": to_iso(int(self._next_sync_ts)),
                "interval_seconds": self.config.sync_interval,
                "progress": {
                    "done": self._progress_done,
                    "total": self._progress_total,
                },
                "github_rate": self._github_rate,
                "last_error": self._last_error,
            }

    # ───────────────────────────── worker ─────────────────────────────
    def _set_progress(self, done: int, total: int) -> None:
        with self._state_lock:
            self._progress_done = done
            self._progress_total = total

    def _run(self, trigger: str) -> None:
        started = time.monotonic()
        run_id: int | None = None
        changes: list[dict[str, Any]] = []
        errors: list[dict[str, str]] = []
        apps_ok = apps_failed = 0
        new_releases = new_apps = 0
        try:
            conn = self.db.connect()
            try:
                apps = [dict(r) for r in conn.execute("SELECT * FROM apps ORDER BY id").fetchall()]
            finally:
                conn.close()
            run_id = self.db.create_sync_run(trigger, len(apps))
            total = len(apps)
            self._set_progress(0, total)

            fetched: dict[str, dict[str, Any]] = {}
            with ThreadPoolExecutor(max_workers=max(1, self.config.sync_workers)) as pool:
                futures = {pool.submit(self._fetch_one, app): app for app in apps}
                done = 0
                for future in as_completed(futures):
                    app = futures[future]
                    try:
                        fetched[app["slug"]] = future.result()
                    except Exception as exc:  # noqa: BLE001 - one bad source must not stop the sync
                        fetched[app["slug"]] = {"error": _friendly_error(exc)}
                    done += 1
                    self._set_progress(done, total)

            # Persist sequentially so each app's release + links swap atomically.
            for app in apps:
                slug = app["slug"]
                result = fetched.get(slug) or {"error": "未获得同步结果"}
                if result.get("error"):
                    message = result["error"]
                    self.db.mark_app_error(slug, message)
                    errors.append({"slug": slug, "name": app["name"], "message": message})
                    apps_failed += 1
                    continue
                payload = result["payload"]
                if result.get("rate"):
                    self._remember_rate(result["rate"])
                try:
                    outcome = self.db.apply_release(slug, payload)
                except Exception as exc:  # noqa: BLE001
                    message = _friendly_error(exc)
                    self.db.mark_app_error(slug, message)
                    errors.append({"slug": slug, "name": app["name"], "message": message})
                    apps_failed += 1
                    continue
                apps_ok += 1
                if outcome.get("first_seen"):
                    new_apps += 1
                    changes.append({
                        "slug": slug, "name": app["name"], "version": outcome.get("version"),
                        "previous": None, "change": "new",
                    })
                elif outcome.get("version_changed"):
                    new_releases += 1
                    changes.append({
                        "slug": slug, "name": app["name"], "version": outcome.get("version"),
                        "previous": app.get("latest_version"), "change": "update",
                    })

            self._cache_missing_icons()

            conn = self.db.connect()
            try:
                resources_total = int(
                    conn.execute("SELECT COUNT(*) FROM resources WHERE is_current=1").fetchone()[0]
                )
            finally:
                conn.close()

            if apps_failed == 0:
                status = "ok"
            elif apps_ok > 0:
                status = "partial"
            else:
                status = "error"
            if errors:
                self._set_last_error(errors[0]["message"])
            self.db.finish_sync_run(
                run_id,
                status=status,
                duration_ms=int((time.monotonic() - started) * 1000),
                apps_ok=apps_ok,
                apps_failed=apps_failed,
                resources_total=resources_total,
                new_releases=new_releases,
                new_apps=new_apps,
                changes=json.dumps(changes, ensure_ascii=False),
                errors=json.dumps(errors, ensure_ascii=False),
            )
        except Exception as exc:  # noqa: BLE001 - never let the scheduler thread die
            message = _friendly_error(exc)
            self._set_last_error(message)
            if run_id is not None:
                try:
                    self.db.finish_sync_run(
                        run_id,
                        status="error",
                        duration_ms=int((time.monotonic() - started) * 1000),
                        apps_ok=apps_ok,
                        apps_failed=apps_failed,
                        new_releases=new_releases,
                        new_apps=new_apps,
                        changes=json.dumps(changes, ensure_ascii=False),
                        errors=json.dumps(errors + [{"slug": "*", "name": "同步任务", "message": message}],
                                          ensure_ascii=False),
                    )
                except Exception:  # noqa: BLE001
                    pass
        finally:
            with self._state_lock:
                self._running = False
                self._trigger = ""
                self._next_sync_ts = time.time() + self.config.sync_interval
                self._started_ts = None
                if self._progress_total and self._progress_done < self._progress_total:
                    self._progress_done = self._progress_total

    def _set_last_error(self, message: str) -> None:
        with self._state_lock:
            self._last_error = message

    def _remember_rate(self, rate: dict[str, int]) -> None:
        with self._state_lock:
            current = self._github_rate
            if current and current.get("reset") == rate.get("reset"):
                # Within the same rate window keep the most recent (lowest) reading.
                if rate.get("remaining", 0) <= current.get("remaining", 0):
                    self._github_rate = dict(rate)
            else:
                self._github_rate = dict(rate)

    def _fetch_one(self, app: dict[str, Any]) -> dict[str, Any]:
        if app["source"] == "github":
            payload = sources.fetch_github(
                app, etag=app.get("source_etag"), timeout=self.config.http_timeout,
                token=self.config.github_token,
            )
            return {"payload": payload, "rate": payload.get("rate")}
        if app["source"] == "flathub":
            payload = sources.fetch_flathub(app, timeout=self.config.http_timeout)
            return {"payload": payload, "rate": None}
        if app["source"] == "vendor":
            payload = sources.fetch_vendor(app, timeout=self.config.http_timeout)
            return {"payload": payload, "rate": None}
        if app["source"] == "direct":
            payload = sources.fetch_direct(app, timeout=self.config.http_timeout)
            return {"payload": payload, "rate": None}
        raise sources.UpstreamError(f"未知软件源：{app['source']}")

    def sync_slug(self, slug: str) -> dict[str, Any]:
        """立即抓取并落库单个应用（全网搜索导入后立刻拿到版本与下载资源）。"""
        conn = self.db.connect()
        try:
            row = conn.execute("SELECT * FROM apps WHERE slug = ?", (slug,)).fetchone()
        finally:
            conn.close()
        if row is None:
            raise KeyError(slug)
        app = dict(row)
        result = self._fetch_one(app)
        if result.get("rate"):
            self._remember_rate(result["rate"])
        payload = result["payload"]
        outcome = self.db.apply_release(slug, payload)
        icon_url = payload.get("icon_url")
        if icon_url:
            self.cache_icon(slug, icon_url)
        return outcome

    # ───────────────────────────── icon cache ─────────────────────────────
    def icon_path(self, slug: str) -> Path | None:
        if not slug or any(c not in "abcdefghijklmnopqrstuvwxyz0123456789-_" for c in slug):
            return None
        matches = sorted(self.icons_dir.glob(f"{slug}.*"), key=lambda p: p.stat().st_mtime, reverse=True)
        return matches[0] if matches else None

    def _cache_missing_icons(self) -> None:
        conn = self.db.connect()
        try:
            rows = conn.execute(
                "SELECT slug, icon_url FROM apps WHERE icon_url IS NOT NULL AND icon_url <> ''"
            ).fetchall()
        finally:
            conn.close()
        pending = [(r["slug"], r["icon_url"]) for r in rows if not self.icon_path(r["slug"])]
        if not pending:
            return
        # Remote CDNs occasionally time out; give failures one more chance in a
        # later pass without blocking the sync result.
        for attempt in range(2):
            workers = min(4, len(pending))
            with ThreadPoolExecutor(max_workers=workers) as pool:
                outcomes = list(pool.map(lambda pair: self.cache_icon(*pair), pending))
            pending = [pair for pair, ok in zip(pending, outcomes) if not ok]
            if not pending:
                break
            time.sleep(0.6 * (attempt + 1))

    def cache_icon(self, slug: str, url: str) -> bool:
        if not url or not url.startswith(("http://", "https://")):
            return False
        if self.icon_path(slug):
            return True
        try:
            status, body, headers = sources._request(  # noqa: SLF001 - same package helper
                url, headers={"Accept": "image/*"}, timeout=min(self.config.http_timeout, 15), retries=0
            )
        except Exception:  # noqa: BLE001 - icons are decorative; failure falls back to a monogram
            return False
        if status != 200 or not body or len(body) > 2 * 1024 * 1024:
            return False
        ctype = headers.get("content-type", "").split(";")[0].strip().lower()
        ext = _ICON_TYPES.get(ctype)
        if not ext:
            url_path = url.split("?", 1)[0].lower()
            for suffix in (".svg", ".png", ".webp", ".jpg", ".jpeg", ".ico"):
                if url_path.endswith(suffix):
                    ext = "jpg" if suffix == ".jpeg" else suffix.lstrip(".")
                    break
        if not ext:
            return False
        target = self.icons_dir / f"{slug}.{ext}"
        tmp = target.with_suffix(target.suffix + ".tmp")
        try:
            tmp.write_bytes(body)
            tmp.replace(target)
        except OSError:
            return False
        return True


def _friendly_error(exc: Exception) -> str:
    text = str(exc).strip() or exc.__class__.__name__
    return text[:300]


def _parse_iso_ts(value: str | None) -> float | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None
