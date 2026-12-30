"""SQLite persistence layer for Lumen Store."""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from .catalog import CATALOG
from .util import clean_text, now_iso

SCHEMA = """
CREATE TABLE IF NOT EXISTS apps (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    slug TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    summary TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    homepage TEXT NOT NULL DEFAULT '',
    icon_url TEXT,
    category TEXT NOT NULL DEFAULT '其他',
    source TEXT NOT NULL,
    source_ref TEXT NOT NULL,
    publisher TEXT NOT NULL DEFAULT '',
    license TEXT NOT NULL DEFAULT '',
    accent TEXT NOT NULL DEFAULT '#3D5AFE',
    featured INTEGER NOT NULL DEFAULT 0,
    latest_version TEXT,
    previous_version TEXT,
    latest_tag TEXT,
    latest_release_url TEXT,
    latest_published_at TEXT,
    release_notes TEXT NOT NULL DEFAULT '',
    installs_total INTEGER NOT NULL DEFAULT 0,
    sync_status TEXT NOT NULL DEFAULT 'pending',
    sync_error TEXT,
    source_etag TEXT,
    last_synced_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS releases (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    app_id INTEGER NOT NULL REFERENCES apps(id) ON DELETE CASCADE,
    version TEXT NOT NULL,
    name TEXT NOT NULL DEFAULT '',
    tag TEXT NOT NULL DEFAULT '',
    release_url TEXT NOT NULL DEFAULT '',
    published_at TEXT,
    notes TEXT NOT NULL DEFAULT '',
    is_current INTEGER NOT NULL DEFAULT 0,
    fetched_at TEXT NOT NULL,
    UNIQUE(app_id, version)
);
CREATE INDEX IF NOT EXISTS idx_releases_app ON releases(app_id, is_current);

CREATE TABLE IF NOT EXISTS resources (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    app_id INTEGER NOT NULL REFERENCES apps(id) ON DELETE CASCADE,
    release_id INTEGER REFERENCES releases(id) ON DELETE SET NULL,
    version TEXT NOT NULL,
    name TEXT NOT NULL,
    kind TEXT NOT NULL,
    arch TEXT NOT NULL DEFAULT 'any',
    url TEXT NOT NULL,
    size INTEGER NOT NULL DEFAULT 0,
    sha256 TEXT,
    checksum_source TEXT NOT NULL DEFAULT 'none',
    status TEXT NOT NULL DEFAULT 'ready',
    download_count INTEGER,
    is_current INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(app_id, url)
);
CREATE INDEX IF NOT EXISTS idx_resources_app ON resources(app_id, is_current);
CREATE INDEX IF NOT EXISTS idx_resources_kind ON resources(kind, is_current);

CREATE TABLE IF NOT EXISTS sync_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    trigger TEXT NOT NULL DEFAULT 'manual',
    started_at TEXT NOT NULL,
    finished_at TEXT,
    duration_ms INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'running',
    apps_total INTEGER NOT NULL DEFAULT 0,
    apps_ok INTEGER NOT NULL DEFAULT 0,
    apps_failed INTEGER NOT NULL DEFAULT 0,
    resources_total INTEGER NOT NULL DEFAULT 0,
    new_releases INTEGER NOT NULL DEFAULT 0,
    new_apps INTEGER NOT NULL DEFAULT 0,
    changes TEXT NOT NULL DEFAULT '[]',
    errors TEXT NOT NULL DEFAULT '[]'
);

CREATE TABLE IF NOT EXISTS install_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    client_id TEXT NOT NULL DEFAULT '',
    client_os TEXT NOT NULL DEFAULT '',
    app_slug TEXT NOT NULL DEFAULT '',
    app_name TEXT NOT NULL DEFAULT '',
    version TEXT NOT NULL DEFAULT '',
    resource_name TEXT NOT NULL DEFAULT '',
    kind TEXT NOT NULL DEFAULT '',
    action TEXT NOT NULL DEFAULT 'install',
    status TEXT NOT NULL DEFAULT 'success',
    message TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_events_created ON install_events(created_at);

CREATE TABLE IF NOT EXISTS web_searches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    query TEXT NOT NULL,
    url TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT '',
    client_id TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending',
    message TEXT NOT NULL DEFAULT '',
    candidates TEXT NOT NULL DEFAULT '[]',
    resolved_slug TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_web_searches_status ON web_searches(status, created_at);
"""


class Database:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=20)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA busy_timeout = 8000")
        return conn

    @contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        conn = self.connect()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    # ───────────────────────────── bootstrap ─────────────────────────────
    def init(self) -> None:
        with self.tx() as conn:
            conn.execute("PRAGMA journal_mode = WAL")
            # 兼容早期版本：把旧的 wishes 表迁移为 web_searches（历史搜索记录不丢）
            old = {r["name"] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name IN ('wishes', 'web_searches')"
            ).fetchall()}
            if "wishes" in old and "web_searches" not in old:
                conn.execute("ALTER TABLE wishes RENAME TO web_searches")
                conn.execute("DROP INDEX IF EXISTS idx_wishes_status")
            conn.executescript(SCHEMA)
            conn.execute("UPDATE apps SET category = '全网搜索' WHERE category = '网友许愿'")
            # Run crash recovery: anything left "running" from a previous process is stale.
            conn.execute(
                "UPDATE sync_runs SET status='aborted', finished_at=COALESCE(finished_at, ?), "
                "errors=? WHERE status='running'",
                (now_iso(), '["服务重启，任务被中止"]'),
            )
        self.seed_catalog()

    def seed_catalog(self) -> None:
        """Insert missing catalogue entries and refresh curated metadata.

        Live fields (versions, resources, etags) are never touched here.
        """
        now = now_iso()
        with self.tx() as conn:
            for item in CATALOG:
                conn.execute(
                    """
                    INSERT INTO apps (slug, name, summary, description, homepage, icon_url, category,
                                      source, source_ref, publisher, license, accent, featured,
                                      created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(slug) DO UPDATE SET
                        name=excluded.name, summary=excluded.summary, description=excluded.description,
                        homepage=excluded.homepage, category=excluded.category,
                        source=excluded.source, source_ref=excluded.source_ref,
                        publisher=excluded.publisher, license=excluded.license,
                        accent=excluded.accent, featured=excluded.featured,
                        icon_url=COALESCE(excluded.icon_url, apps.icon_url)
                    """,
                    (
                        item["slug"], item["name"], item["summary"], item["description"],
                        item.get("homepage", ""), item.get("icon_url"), item["category"],
                        item["source"], item["source_ref"], item.get("publisher", ""),
                        item.get("license", ""), item.get("accent", "#3D5AFE"),
                        int(item.get("featured", 0)), now, now,
                    ),
                )

    # ───────────────────────────── sync writes ─────────────────────────────
    def apply_release(self, slug: str, payload: dict[str, Any]) -> dict[str, Any]:
        """Persist the latest release + its downloadable assets for one app.

        Old resources are removed from the active set so the resource manager
        only ever exposes links for the newest release. If the source reports
        "not modified" (HTTP 304) only the health fields are refreshed.
        """
        now = now_iso()
        with self.tx() as conn:
            app = conn.execute("SELECT * FROM apps WHERE slug = ?", (slug,)).fetchone()
            if app is None:
                raise KeyError(slug)
            app_id = int(app["id"])

            if payload.get("not_modified"):
                conn.execute(
                    "UPDATE apps SET sync_status='ok', sync_error=NULL, last_synced_at=?, "
                    "source_etag=COALESCE(?, source_etag) WHERE id=?",
                    (now, payload.get("etag"), app_id),
                )
                count = conn.execute(
                    "SELECT COUNT(*) FROM resources WHERE app_id=? AND is_current=1", (app_id,)
                ).fetchone()[0]
                return {"first_seen": False, "version_changed": False, "resources": count}

            version = str(payload.get("version") or "").strip()[:80]
            if not version:
                raise ValueError("missing version")
            previous = app["latest_version"]
            first_seen = previous is None
            version_changed = previous != version
            assets: list[dict[str, Any]] = payload.get("assets") or []

            # Only one release is current per app.
            conn.execute("UPDATE releases SET is_current=0 WHERE app_id=?", (app_id,))
            conn.execute(
                """
                INSERT INTO releases (app_id, version, name, tag, release_url, published_at,
                                      notes, is_current, fetched_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?)
                ON CONFLICT(app_id, version) DO UPDATE SET
                    name=excluded.name, tag=excluded.tag, release_url=excluded.release_url,
                    published_at=COALESCE(excluded.published_at, releases.published_at),
                    notes=excluded.notes, is_current=1, fetched_at=excluded.fetched_at
                """,
                (
                    app_id, version, clean_text(payload.get("release_name"), 200),
                    clean_text(payload.get("tag"), 120), payload.get("release_url") or "",
                    payload.get("published_at"), clean_text(payload.get("notes"), 12000), now,
                ),
            )
            release_id = int(
                conn.execute(
                    "SELECT id FROM releases WHERE app_id=? AND version=?", (app_id, version)
                ).fetchone()[0]
            )

            # Deactivate old links, upsert current ones (URL is the natural key).
            conn.execute("UPDATE resources SET is_current=0 WHERE app_id=?", (app_id,))
            seen_urls: set[str] = set()
            for asset in assets:
                url = str(asset.get("url") or "").strip()
                if not url or url in seen_urls:
                    continue
                seen_urls.add(url)
                size = int(asset.get("size") or 0)
                sha = (str(asset["sha256"]).lower() if asset.get("sha256") else None)
                conn.execute(
                    """
                    INSERT INTO resources (app_id, release_id, version, name, kind, arch, url, size,
                                           sha256, checksum_source, status, download_count,
                                           is_current, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'ready', ?, 1, ?, ?)
                    ON CONFLICT(app_id, url) DO UPDATE SET
                        release_id=excluded.release_id, version=excluded.version,
                        name=excluded.name, kind=excluded.kind, arch=excluded.arch,
                        size=excluded.size, sha256=excluded.sha256,
                        checksum_source=excluded.checksum_source, status='ready',
                        download_count=excluded.download_count, is_current=1,
                        updated_at=excluded.updated_at
                    """,
                    (
                        app_id, release_id, version, clean_text(asset.get("name"), 240),
                        asset.get("kind") or "other", asset.get("arch") or "any", url, size,
                        sha, asset.get("checksum_source") or ("sha256" if sha else "none"),
                        asset.get("download_count"), now, now,
                    ),
                )
            conn.execute("DELETE FROM resources WHERE app_id=? AND is_current=0", (app_id,))
            conn.execute(
                "DELETE FROM releases WHERE app_id=? AND is_current=0 AND id NOT IN "
                "(SELECT DISTINCT release_id FROM resources WHERE release_id IS NOT NULL)"
                " AND id NOT IN (SELECT id FROM releases WHERE app_id=? ORDER BY COALESCE(published_at,'') DESC, id DESC LIMIT 8)",
                (app_id, app_id),
            )

            cur = conn.execute(
                """
                UPDATE apps SET
                    latest_version=?, latest_tag=?, latest_release_url=?,
                    latest_published_at=COALESCE(?, latest_published_at),
                    previous_version=CASE WHEN latest_version IS NOT NULL AND latest_version <> ?
                                          THEN latest_version ELSE previous_version END,
                    release_notes=?, icon_url=COALESCE(?, icon_url),
                    installs_total=COALESCE(?, installs_total),
                    sync_status='ok', sync_error=NULL, last_synced_at=?,
                    source_etag=COALESCE(?, source_etag),
                    updated_at=CASE WHEN latest_version IS NULL OR latest_version <> ? OR icon_url IS NULL
                                    THEN ? ELSE updated_at END
                WHERE id=?
                """,
                (
                    version, clean_text(payload.get("tag"), 120), payload.get("release_url") or "",
                    payload.get("published_at"), version, clean_text(payload.get("notes"), 12000),
                    payload.get("icon_url"), payload.get("installs_total"), now,
                    payload.get("etag"), version, now, app_id,
                ),
            )
            if cur.rowcount == 0:
                raise RuntimeError("failed to update app")
            return {
                "first_seen": first_seen,
                "version_changed": version_changed,
                "resources": len(seen_urls),
                "version": version,
            }

    def mark_app_error(self, slug: str, message: str) -> None:
        with self.tx() as conn:
            conn.execute(
                "UPDATE apps SET sync_status='error', sync_error=? WHERE slug=?",
                (clean_text(message, 400), slug),
            )

    def create_sync_run(self, trigger: str, apps_total: int) -> int:
        with self.tx() as conn:
            cur = conn.execute(
                "INSERT INTO sync_runs (trigger, started_at, status, apps_total) VALUES (?, ?, 'running', ?)",
                (trigger, now_iso(), apps_total),
            )
            return int(cur.lastrowid)

    def finish_sync_run(self, run_id: int, **data: Any) -> None:
        with self.tx() as conn:
            conn.execute(
                """
                UPDATE sync_runs SET finished_at=?, duration_ms=?, status=?, apps_ok=?, apps_failed=?,
                    resources_total=?, new_releases=?, new_apps=?, changes=?, errors=?
                WHERE id=?
                """,
                (
                    now_iso(), int(data.get("duration_ms", 0)), data.get("status", "ok"),
                    int(data.get("apps_ok", 0)), int(data.get("apps_failed", 0)),
                    int(data.get("resources_total", 0)), int(data.get("new_releases", 0)),
                    int(data.get("new_apps", 0)), data.get("changes", "[]"),
                    data.get("errors", "[]"), run_id,
                ),
            )

    def last_sync_finished_at(self) -> str | None:
        """最近一次成功/部分成功同步的完成时间（ISO-8601 UTC）；没有则返回 None。"""
        conn = self.connect()
        try:
            row = conn.execute(
                "SELECT finished_at FROM sync_runs WHERE status IN ('ok', 'partial') "
                "AND finished_at IS NOT NULL ORDER BY id DESC LIMIT 1"
            ).fetchone()
        finally:
            conn.close()
        return row["finished_at"] if row else None

    def import_app(self, item: dict[str, Any]) -> bool:
        """Insert a web-search-imported app into the live catalogue.

        Returns False when the slug already exists (nothing is overwritten).
        """
        now = now_iso()
        with self.tx() as conn:
            exists = conn.execute("SELECT 1 FROM apps WHERE slug = ?", (item["slug"],)).fetchone()
            if exists:
                return False
            conn.execute(
                """
                INSERT INTO apps (slug, name, summary, description, homepage, icon_url, category,
                                  source, source_ref, publisher, license, accent, featured,
                                  created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
                """,
                (
                    item["slug"], item["name"], item.get("summary", ""), item.get("description", ""),
                    item.get("homepage", ""), item.get("icon_url"), item.get("category", "全网搜索"),
                    item["source"], item["source_ref"], item.get("publisher", ""),
                    item.get("license", ""), item.get("accent", "#3D5AFE"), now, now,
                ),
            )
            return True

    # ───────────────────────────── web searches ─────────────────────────────
    _WEB_SEARCH_FIELDS = ("status", "message", "candidates", "resolved_slug", "url", "note")

    def create_web_search(self, query: str, url: str = "", note: str = "", client_id: str = "") -> dict[str, Any]:
        now = now_iso()
        with self.tx() as conn:
            cur = conn.execute(
                "INSERT INTO web_searches (query, url, note, client_id, status, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, 'pending', ?, ?)",
                (query, url, note, client_id, now, now),
            )
            search_id = int(cur.lastrowid)
        row = self.get_web_search(search_id)
        assert row is not None
        return row

    def get_web_search(self, search_id: int) -> dict[str, Any] | None:
        conn = self.connect()
        try:
            row = conn.execute(
                "SELECT w.*, a.name AS resolved_name FROM web_searches w "
                "LEFT JOIN apps a ON a.slug = w.resolved_slug WHERE w.id = ?",
                (int(search_id),),
            ).fetchone()
        finally:
            conn.close()
        return dict(row) if row else None

    def list_web_searches(self, status: str = "", limit: int = 50, since: str = "") -> list[dict[str, Any]]:
        where = ["1=1"]
        params: list[Any] = []
        if status:
            where.append("w.status = ?")
            params.append(status)
        if since:
            where.append("w.created_at >= ?")
            params.append(since)
        conn = self.connect()
        try:
            rows = conn.execute(
                "SELECT w.*, a.name AS resolved_name FROM web_searches w "
                "LEFT JOIN apps a ON a.slug = w.resolved_slug "
                f"WHERE {' AND '.join(where)} ORDER BY w.id DESC LIMIT ?",
                (*params, int(limit)),
            ).fetchall()
        finally:
            conn.close()
        return [dict(r) for r in rows]

    def find_open_web_search(self, query: str) -> dict[str, Any] | None:
        conn = self.connect()
        try:
            row = conn.execute(
                "SELECT w.*, a.name AS resolved_name FROM web_searches w "
                "LEFT JOIN apps a ON a.slug = w.resolved_slug "
                "WHERE lower(w.query) = lower(?) AND w.status IN ('pending', 'searching', 'candidates') "
                "ORDER BY w.id DESC LIMIT 1",
                (query,),
            ).fetchone()
        finally:
            conn.close()
        return dict(row) if row else None

    def update_web_search(self, search_id: int, **fields: Any) -> dict[str, Any] | None:
        updates: list[str] = []
        params: list[Any] = []
        for key, value in fields.items():
            if key not in self._WEB_SEARCH_FIELDS:
                continue
            if key == "candidates" and not isinstance(value, str):
                value = json.dumps(value, ensure_ascii=False)
            updates.append(f"{key} = ?")
            params.append(value)
        if not updates:
            return self.get_web_search(search_id)
        updates.append("updated_at = ?")
        params.extend([now_iso(), int(search_id)])
        with self.tx() as conn:
            conn.execute(f"UPDATE web_searches SET {', '.join(updates)} WHERE id = ?", params)
        return self.get_web_search(search_id)

    def web_search_stats(self) -> dict[str, int]:
        conn = self.connect()
        try:
            rows = conn.execute("SELECT status, COUNT(*) AS n FROM web_searches GROUP BY status").fetchall()
        finally:
            conn.close()
        counts = {r["status"]: int(r["n"]) for r in rows}
        return {
            "total": sum(counts.values()),
            "open": counts.get("pending", 0) + counts.get("searching", 0) + counts.get("candidates", 0),
            "imported": counts.get("imported", 0),
            "exists": counts.get("exists", 0),
            "not_found": counts.get("not_found", 0),
            "failed": counts.get("failed", 0),
            "dismissed": counts.get("dismissed", 0),
            "candidates": counts.get("candidates", 0),
        }

    # ───────────────────────────── install events ─────────────────────────────
    def record_install_event(self, data: dict[str, Any]) -> dict[str, Any]:
        now = now_iso()
        row = {
            "client_id": clean_text(data.get("client_id"), 80),
            "client_os": clean_text(data.get("client_os"), 120),
            "app_slug": clean_text(data.get("app_slug"), 80),
            "app_name": clean_text(data.get("app_name"), 120),
            "version": clean_text(data.get("version"), 80),
            "resource_name": clean_text(data.get("resource_name"), 240),
            "kind": clean_text(data.get("kind"), 24),
            "action": clean_text(data.get("action") or "install", 24),
            "status": clean_text(data.get("status") or "success", 24),
            "message": clean_text(data.get("message"), 600),
            "created_at": now,
        }
        with self.tx() as conn:
            cur = conn.execute(
                """INSERT INTO install_events (client_id, client_os, app_slug, app_name, version,
                       resource_name, kind, action, status, message, created_at)
                   VALUES (:client_id, :client_os, :app_slug, :app_name, :version, :resource_name,
                           :kind, :action, :status, :message, :created_at)""",
                row,
            )
            row["id"] = cur.lastrowid
        return row
