"""HTTP API + static hosting for Lumen Store.

Implemented with the Python standard library only, so the whole service can be
started on any Linux box with `python3 -m server.main` and no pip installs.
"""
from __future__ import annotations

import html
import json
import mimetypes
import re
import time
import urllib.parse
from dataclasses import dataclass
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from .catalog import CATALOG, SOURCES
from .config import Config
from .database import Database
from .sync import SyncManager
from .util import clean_text, now_iso, to_iso, utcnow
from .websearch import WebSearchManager

KIND_ORDER = ("deb", "rpm", "pkg", "appimage", "flatpak", "archive", "other")
CATEGORY_ORDER = list(dict.fromkeys(item["category"] for item in CATALOG))
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
HOST_RE = re.compile(r"^[A-Za-z0-9.\-:\[\]]{1,120}$")
_JSON_ERROR = "application/json; charset=utf-8"


@dataclass
class AppContext:
    config: Config
    db: Database
    sync: SyncManager
    websearch: WebSearchManager


# ───────────────────────────── query helpers ─────────────────────────────
def _icon_version(last_synced_at: str | None) -> str:
    if not last_synced_at:
        return "0"
    return re.sub(r"[^0-9]", "", last_synced_at)[:14] or "0"


def serialize_app(row: Any, detail: bool = False) -> dict[str, Any]:
    formats = [f for f in (row["formats"] or "").split(",") if f]
    formats.sort(key=lambda k: KIND_ORDER.index(k) if k in KIND_ORDER else 99)
    data: dict[str, Any] = {
        "slug": row["slug"],
        "name": row["name"],
        "summary": row["summary"],
        "description": row["description"],
        "category": row["category"],
        "source": row["source"],
        "publisher": row["publisher"],
        "accent": row["accent"],
        "featured": row["featured"],
        "version": row["latest_version"],
        "previous_version": row["previous_version"],
        "tag": row["latest_tag"],
        "published_at": row["latest_published_at"],
        "release_url": row["latest_release_url"],
        "installs_total": row["installs_total"],
        "sync_status": row["sync_status"],
        "sync_error": row["sync_error"],
        "last_synced_at": row["last_synced_at"],
        "icon": f"/api/icon/{row['slug']}?v={_icon_version(row['last_synced_at'])}",
        "resource_count": row["resource_count"] or 0,
        "total_size": row["total_size"] or 0,
        "formats": formats,
        "updated_at": row["updated_at"],
        "detail_url": f"/api/apps/{row['slug']}",
    }
    if detail:
        data.update({
            "homepage": row["homepage"],
            "license": row["license"],
            "release_notes": row["release_notes"],
            "source_ref": row["source_ref"],
            "source_name": SOURCES.get(row["source"], {}).get("name", row["source"]),
            "install_command": f"lumen install {row['slug']}",
        })
    return data


def serialize_resource(row: Any) -> dict[str, Any]:
    if row["sha256"]:
        verification = "sha256"
    elif row["checksum_source"] in ("flatpak-gpg", "gpg"):
        verification = "signed"
    else:
        verification = "none"
    return {
        "id": row["id"],
        "app_slug": row["app_slug"],
        "app_name": row["app_name"],
        "app_icon": f"/api/icon/{row['app_slug']}?v={_icon_version(row['app_last_synced_at'])}",
        "app_accent": row["app_accent"],
        "source": row["app_source"],
        "category": row["app_category"],
        "version": row["version"],
        "name": row["name"],
        "kind": row["kind"],
        "arch": row["arch"],
        "url": row["url"],
        "size": row["size"],
        "sha256": row["sha256"],
        "checksum_source": row["checksum_source"],
        "verification": verification,
        "status": row["status"],
        "download_count": row["download_count"],
        "published_at": row["app_published_at"],
        "updated_at": row["updated_at"],
    }


APP_SELECT = """
    SELECT a.*,
           (SELECT COUNT(*) FROM resources r WHERE r.app_id = a.id AND r.is_current = 1) AS resource_count,
           (SELECT COALESCE(SUM(r.size), 0) FROM resources r WHERE r.app_id = a.id AND r.is_current = 1) AS total_size,
           (SELECT GROUP_CONCAT(DISTINCT r.kind) FROM resources r WHERE r.app_id = a.id AND r.is_current = 1) AS formats
    FROM apps a
"""

RESOURCE_SELECT = """
    SELECT r.*, a.slug AS app_slug, a.name AS app_name, a.accent AS app_accent,
           a.source AS app_source, a.category AS app_category,
           a.latest_published_at AS app_published_at, a.last_synced_at AS app_last_synced_at
    FROM resources r JOIN apps a ON a.id = r.app_id
"""


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


def _first(qs: dict[str, list[str]], key: str, default: str = "") -> str:
    values = qs.get(key)
    return values[0].strip() if values and values[0] is not None else default


def _int_param(qs: dict[str, list[str]], key: str, default: int, low: int, high: int) -> int:
    raw = _first(qs, key)
    try:
        value = int(raw) if raw else default
    except ValueError:
        value = default
    return max(low, min(high, value))


def _run_to_dict(row: Any) -> dict[str, Any]:
    def _load(text: str, fallback: Any) -> Any:
        try:
            return json.loads(text or "")
        except Exception:  # noqa: BLE001
            return fallback

    return {
        "id": row["id"],
        "trigger": row["trigger"],
        "started_at": row["started_at"],
        "finished_at": row["finished_at"],
        "duration_ms": row["duration_ms"],
        "status": row["status"],
        "apps_total": row["apps_total"],
        "apps_ok": row["apps_ok"],
        "apps_failed": row["apps_failed"],
        "resources_total": row["resources_total"],
        "new_releases": row["new_releases"],
        "new_apps": row["new_apps"],
        "changes": _load(row["changes"], []),
        "errors": _load(row["errors"], []),
    }


# ───────────────────────────── endpoint logic ─────────────────────────────
class Api:
    def __init__(self, ctx: AppContext):
        self.ctx = ctx

    # ── status / health ──
    def status(self) -> dict[str, Any]:
        with self.ctx.db.tx() as conn:
            apps = conn.execute("SELECT * FROM apps").fetchall()
            resources = conn.execute(
                "SELECT r.*, a.slug AS app_slug, a.name AS app_name, a.accent AS app_accent, "
                "a.source AS app_source, a.category AS app_category, "
                "a.latest_published_at AS app_published_at, a.last_synced_at AS app_last_synced_at "
                "FROM resources r JOIN apps a ON a.id = r.app_id WHERE r.is_current = 1"
            ).fetchall()
            last_run = conn.execute("SELECT * FROM sync_runs ORDER BY id DESC LIMIT 1").fetchone()
            run_count = conn.execute("SELECT COUNT(*) FROM sync_runs").fetchone()[0]
            install_count = conn.execute(
                "SELECT COUNT(*) FROM install_events WHERE action='install'"
            ).fetchone()[0]
            week_ago = (utcnow() - timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%SZ")
            recent_updates = conn.execute(
                "SELECT COUNT(*) FROM apps WHERE latest_version IS NOT NULL AND latest_published_at >= ?",
                (week_ago,),
            ).fetchone()[0]
        sources: dict[str, dict[str, Any]] = {}
        for source_id, meta in SOURCES.items():
            sources[source_id] = {
                "id": source_id, "name": meta["name"], "color": meta["color"],
                "apps": 0, "resources": 0, "errors": 0, "ok": 0, "last_synced_at": None,
            }
        for app in apps:
            item = sources.setdefault(app["source"], {
                "id": app["source"], "name": app["source"], "color": "#666666",
                "apps": 0, "resources": 0, "errors": 0, "ok": 0, "last_synced_at": None,
            })
            item["apps"] += 1
            if app["sync_status"] == "ok":
                item["ok"] += 1
            elif app["sync_status"] == "error":
                item["errors"] += 1
            if app["last_synced_at"] and (item["last_synced_at"] is None or app["last_synced_at"] > item["last_synced_at"]):
                item["last_synced_at"] = app["last_synced_at"]
        verified = sha_verified = signed_verified = 0
        total_size = 0
        for res in resources:
            sources.setdefault(res["app_source"], {"id": res["app_source"], "name": res["app_source"],
                                                    "color": "#666666", "apps": 0, "resources": 0,
                                                    "errors": 0, "ok": 0, "last_synced_at": None})
            sources[res["app_source"]]["resources"] += 1
            total_size += int(res["size"] or 0)
            if res["sha256"]:
                sha_verified += 1
                verified += 1
            elif res["checksum_source"] in ("flatpak-gpg", "gpg"):
                signed_verified += 1
                verified += 1
        return {
            "name": "Lumen Store",
            "version": "1.0.0",
            "server_time": now_iso(),
            "counts": {
                "apps": len(apps),
                "catalog_apps": len(CATALOG),
                "resources": len(resources),
                "total_size": total_size,
                "sha256_verified": sha_verified,
                "signed_verified": signed_verified,
                "verified": verified,
                "verification_ratio": round(verified / len(resources), 4) if resources else 0.0,
                "sync_runs": run_count,
                "install_events": install_count,
                "recent_updates": recent_updates,
            },
            "sync": self.ctx.sync.state(),
            "last_sync": _run_to_dict(last_run) if last_run else None,
            "sources": list(sources.values()),
            "websearch": self.ctx.db.web_search_stats(),
            "install_bootstrap": "curl -fsSL <server>/install.sh | bash",
        }

    # ── apps ──
    def apps(self, qs: dict[str, list[str]]) -> dict[str, Any]:
        q = _first(qs, "q")[:80]
        category = _first(qs, "category")[:40]
        source = _first(qs, "source")[:20]
        sort = _first(qs, "sort", "featured")
        limit = _int_param(qs, "limit", 24, 1, 100)
        offset = _int_param(qs, "offset", 0, 0, 100000)

        where = ["1=1"]
        params: list[Any] = []
        if category:
            where.append("a.category = ?")
            params.append(category)
        if source:
            where.append("a.source = ?")
            params.append(source)
        if q:
            like = f"%{q.lower()}%"
            where.append(
                "(lower(a.name) LIKE ? OR lower(a.summary) LIKE ? OR lower(a.description) LIKE ? "
                "OR lower(a.publisher) LIKE ? OR lower(a.slug) LIKE ? OR lower(a.category) LIKE ?)"
            )
            params.extend([like] * 6)
        where_sql = " AND ".join(where)
        order_sql = {
            "featured": "CASE WHEN a.featured > 0 THEN 0 ELSE 1 END, a.featured ASC, a.installs_total DESC, a.name COLLATE NOCASE",
            "updated": "COALESCE(a.latest_published_at, '') DESC, a.installs_total DESC, a.name COLLATE NOCASE",
            "popular": "a.installs_total DESC, a.name COLLATE NOCASE",
            "name": "a.name COLLATE NOCASE",
            "new": "CASE WHEN a.latest_version IS NULL THEN 1 ELSE 0 END, a.updated_at DESC, a.name COLLATE NOCASE",
        }.get(sort, "CASE WHEN a.featured > 0 THEN 0 ELSE 1 END, a.featured ASC, a.installs_total DESC, a.name COLLATE NOCASE")

        with self.ctx.db.tx() as conn:
            total = conn.execute(f"SELECT COUNT(*) FROM apps a WHERE {where_sql}", params).fetchone()[0]
            rows = conn.execute(
                f"{APP_SELECT} WHERE {where_sql} ORDER BY {order_sql} LIMIT ? OFFSET ?",
                params + [limit, offset],
            ).fetchall()
            cat_rows = conn.execute(
                "SELECT category, COUNT(*) AS n FROM apps GROUP BY category"
            ).fetchall()
            src_rows = conn.execute(
                "SELECT source, COUNT(*) AS n FROM apps GROUP BY source"
            ).fetchall()

        cat_counts = {r["category"]: r["n"] for r in cat_rows}
        categories = [
            {"name": name, "count": cat_counts.get(name, 0)}
            for name in CATEGORY_ORDER + sorted(set(cat_counts) - set(CATEGORY_ORDER))
            if cat_counts.get(name, 0) > 0
        ]
        src_counts = {r["source"]: r["n"] for r in src_rows}
        sources = [
            {"id": sid, "name": meta["name"], "color": meta["color"], "count": src_counts.get(sid, 0)}
            for sid, meta in SOURCES.items()
        ]
        return {
            "items": [serialize_app(r) for r in rows],
            "total": total,
            "limit": limit,
            "offset": offset,
            "facets": {"categories": categories, "sources": sources},
        }

    def app_detail(self, slug: str) -> dict[str, Any]:
        with self.ctx.db.tx() as conn:
            row = conn.execute(f"{APP_SELECT} WHERE a.slug = ?", (slug,)).fetchone()
            if row is None:
                raise ApiError(404, "app_not_found", "未找到该应用")
            resources = conn.execute(
                f"{RESOURCE_SELECT} WHERE r.app_id = ? AND r.is_current = 1 "
                "ORDER BY CASE r.kind WHEN 'deb' THEN 0 WHEN 'rpm' THEN 1 WHEN 'pkg' THEN 2 "
                "WHEN 'appimage' THEN 3 WHEN 'flatpak' THEN 4 WHEN 'archive' THEN 5 ELSE 6 END, "
                "CASE r.arch WHEN 'amd64' THEN 0 WHEN 'arm64' THEN 1 WHEN 'armhf' THEN 2 ELSE 3 END, r.name",
                (row["id"],),
            ).fetchall()
            releases = conn.execute(
                "SELECT * FROM releases WHERE app_id = ? ORDER BY is_current DESC, "
                "COALESCE(published_at, '') DESC, id DESC LIMIT 8",
                (row["id"],),
            ).fetchall()
        return {
            "app": serialize_app(row, detail=True),
            "resources": [serialize_resource(r) for r in resources],
            "releases": [
                {
                    "version": r["version"], "name": r["name"], "tag": r["tag"],
                    "release_url": r["release_url"], "published_at": r["published_at"],
                    "notes": r["notes"], "is_current": bool(r["is_current"]),
                    "fetched_at": r["fetched_at"],
                }
                for r in releases
            ],
        }

    # ── resources ──
    def resources(self, qs: dict[str, list[str]]) -> dict[str, Any]:
        q = _first(qs, "q")[:80]
        source = _first(qs, "source")[:20]
        kind = _first(qs, "kind")[:20]
        arch = _first(qs, "arch")[:12]
        category = _first(qs, "category")[:40]
        app_slug = _first(qs, "app")[:64]
        sort = _first(qs, "sort", "recent")
        limit = _int_param(qs, "limit", 12, 1, 100)
        offset = _int_param(qs, "offset", 0, 0, 100000)

        where = ["r.is_current = 1"]
        params: list[Any] = []
        if source:
            where.append("a.source = ?")
            params.append(source)
        if kind:
            where.append("r.kind = ?")
            params.append(kind)
        if arch:
            if arch == "any":
                where.append("r.arch = 'any'")
            else:
                where.append("r.arch IN (?, 'any')")
                params.append(arch)
        if category:
            where.append("a.category = ?")
            params.append(category)
        if app_slug:
            where.append("a.slug = ?")
            params.append(app_slug)
        if q:
            like = f"%{q.lower()}%"
            where.append(
                "(lower(r.name) LIKE ? OR lower(a.name) LIKE ? OR lower(r.version) LIKE ? "
                "OR lower(a.summary) LIKE ? OR lower(a.category) LIKE ?)"
            )
            params.extend([like] * 5)
        where_sql = " AND ".join(where)
        order_sql = {
            "recent": "COALESCE(a.latest_published_at, '') DESC, a.featured DESC, a.name COLLATE NOCASE, "
                      "CASE r.kind WHEN 'deb' THEN 0 WHEN 'rpm' THEN 1 WHEN 'appimage' THEN 3 "
                      "WHEN 'flatpak' THEN 4 WHEN 'archive' THEN 5 ELSE 6 END, r.arch, r.name",
            "name": "a.name COLLATE NOCASE, r.kind, r.arch, r.name",
            "size_desc": "r.size DESC, a.name COLLATE NOCASE, r.name",
            "size_asc": "CASE WHEN r.size = 0 THEN 1 ELSE 0 END, r.size ASC, a.name COLLATE NOCASE",
        }.get(sort, "COALESCE(a.latest_published_at, '') DESC, a.name COLLATE NOCASE, r.name")

        with self.ctx.db.tx() as conn:
            total = conn.execute(
                f"SELECT COUNT(*) FROM resources r JOIN apps a ON a.id = r.app_id WHERE {where_sql}",
                params,
            ).fetchone()[0]
            rows = conn.execute(
                f"{RESOURCE_SELECT} WHERE {where_sql} ORDER BY {order_sql} LIMIT ? OFFSET ?",
                params + [limit, offset],
            ).fetchall()
            stats_rows = conn.execute(
                "SELECT r.kind, r.arch, r.size, r.sha256, r.checksum_source, a.source, a.category "
                "FROM resources r JOIN apps a ON a.id = r.app_id WHERE r.is_current = 1"
            ).fetchall()

        by_kind: dict[str, int] = {}
        by_arch: dict[str, int] = {}
        by_source: dict[str, int] = {}
        by_category: dict[str, int] = {}
        total_size = 0
        verified = sha_verified = signed_verified = 0
        for r in stats_rows:
            by_kind[r["kind"]] = by_kind.get(r["kind"], 0) + 1
            by_arch[r["arch"]] = by_arch.get(r["arch"], 0) + 1
            by_source[r["source"]] = by_source.get(r["source"], 0) + 1
            by_category[r["category"]] = by_category.get(r["category"], 0) + 1
            total_size += int(r["size"] or 0)
            if r["sha256"]:
                sha_verified += 1
                verified += 1
            elif r["checksum_source"] in ("flatpak-gpg", "gpg"):
                signed_verified += 1
                verified += 1
        total_resources = len(stats_rows)
        with self.ctx.db.tx() as conn:
            covered_apps = conn.execute(
                "SELECT COUNT(DISTINCT app_id) FROM resources WHERE is_current = 1"
            ).fetchone()[0]

        return {
            "items": [serialize_resource(r) for r in rows],
            "total": total,
            "limit": limit,
            "offset": offset,
            "stats": {
                "resources": total_resources,
                "apps": covered_apps,
                "total_size": total_size,
                "sha256_verified": sha_verified,
                "signed_verified": signed_verified,
                "verified": verified,
                "verification_ratio": round(verified / total_resources, 4) if total_resources else 0.0,
            },
            "facets": {
                "kinds": [{"id": k, "count": by_kind[k]} for k in KIND_ORDER if k in by_kind],
                "arches": [{"id": a, "count": c} for a, c in sorted(by_arch.items())],
                "sources": [
                    {"id": sid, "name": meta["name"], "color": meta["color"], "count": by_source.get(sid, 0)}
                    for sid, meta in SOURCES.items() if by_source.get(sid)
                ],
                "categories": [
                    {"name": name, "count": by_category[name]}
                    for name in CATEGORY_ORDER if name in by_category
                ],
            },
        }

    # ── updates ──
    def updates(self, qs: dict[str, list[str]]) -> dict[str, Any]:
        limit = _int_param(qs, "limit", 12, 1, 100)
        offset = _int_param(qs, "offset", 0, 0, 100000)
        with self.ctx.db.tx() as conn:
            total = conn.execute("SELECT COUNT(*) FROM apps WHERE latest_version IS NOT NULL").fetchone()[0]
            rows = conn.execute(
                f"{APP_SELECT} WHERE a.latest_version IS NOT NULL "
                "ORDER BY COALESCE(a.latest_published_at, '') DESC, a.installs_total DESC, a.name COLLATE NOCASE "
                "LIMIT ? OFFSET ?",
                (limit, offset),
            ).fetchall()
            week_ago = (utcnow() - timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%SZ")
            week_count = conn.execute(
                "SELECT COUNT(*) FROM apps WHERE latest_version IS NOT NULL AND latest_published_at >= ?",
                (week_ago,),
            ).fetchone()[0]
        items = []
        for r in rows:
            app = serialize_app(r)
            app["change"] = "new" if not r["previous_version"] else "update"
            items.append(app)
        return {"items": items, "total": total, "limit": limit, "offset": offset, "week_count": week_count}

    # ── activity ──
    def activity(self, qs: dict[str, list[str]]) -> dict[str, Any]:
        limit = _int_param(qs, "limit", 12, 1, 50)
        with self.ctx.db.tx() as conn:
            runs = conn.execute("SELECT * FROM sync_runs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
            events = conn.execute("SELECT * FROM install_events ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
            event_total = conn.execute("SELECT COUNT(*) FROM install_events").fetchone()[0]
            run_total = conn.execute("SELECT COUNT(*) FROM sync_runs").fetchone()[0]
        return {
            "sync_runs": [_run_to_dict(r) for r in runs],
            "installs": [dict(e) for e in events],
            "totals": {"sync_runs": run_total, "installs": event_total},
        }

    # ── mutations ──
    def trigger_sync(self, payload: dict[str, Any], admin_token: str | None) -> tuple[int, dict[str, Any]]:
        required = self.ctx.config.admin_token
        if required and (admin_token or "").strip() != required:
            raise ApiError(401, "unauthorized", "需要有效的管理令牌才能触发同步")
        trigger = str(payload.get("trigger") or "manual")[:24]
        if trigger not in ("manual", "schedule", "startup", "websearch"):
            trigger = "manual"
        started = self.ctx.sync.trigger(trigger)
        self.ctx.sync.state()  # noqa: B018 - ensure state thread-safe snapshot
        if started:
            return 202, {"accepted": True, "running": True, "message": "同步任务已启动"}
        return 200, {"accepted": False, "running": True, "message": "已有同步任务在运行"}

    def record_install(self, payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        if not isinstance(payload, dict):
            raise ApiError(400, "bad_request", "请求体必须是 JSON 对象")
        for key in ("client_id", "client_os", "app_slug", "app_name", "version", "resource_name",
                    "kind", "action", "status", "message"):
            value = payload.get(key)
            if value is not None and not isinstance(value, (str, int, float)):
                raise ApiError(400, "bad_request", f"字段 {key} 必须是字符串")
        slug = str(payload.get("app_slug") or "").strip()[:80]
        with self.ctx.db.tx() as conn:
            known = conn.execute("SELECT name, latest_version FROM apps WHERE slug = ?", (slug,)).fetchone() if slug else None
        if known:
            payload = dict(payload)
            payload["app_name"] = known["name"]
            payload["version"] = str(payload.get("version") or known["latest_version"] or "")
        action = str(payload.get("action") or "install").strip().lower()
        status = str(payload.get("status") or "success").strip().lower()
        if action not in ("install", "download", "uninstall"):
            action = "install"
        if status not in ("success", "failed", "started"):
            status = "success"
        payload["action"] = action
        payload["status"] = status
        event = self.ctx.db.record_install_event(payload)
        return 201, {"ok": True, "event": event}

    # ── web search (全网搜索) ──
    def web_search_list(self, qs: dict[str, list[str]]) -> dict[str, Any]:
        status = _first(qs, "status")[:20]
        since = _first(qs, "since")[:32]
        limit = _int_param(qs, "limit", 50, 1, 200)
        if status and status not in ("pending", "searching", "exists", "imported", "candidates",
                                     "not_found", "failed", "dismissed"):
            status = ""
        stats = self.ctx.db.web_search_stats()
        return {
            "items": self.ctx.websearch.list(status=status, limit=limit, since=since),
            "total": stats["total"],
            "stats": stats,
        }

    def web_search_detail(self, search_id: int) -> dict[str, Any]:
        try:
            return {"search": self.ctx.websearch.get(search_id)}
        except KeyError:
            raise ApiError(404, "websearch_not_found", "未找到该搜索记录") from None

    def web_search_create(self, payload: dict[str, Any], client_ip: str = "") -> tuple[int, dict[str, Any]]:
        if not isinstance(payload, dict):
            raise ApiError(400, "bad_request", "请求体必须是 JSON 对象")
        for key in ("query", "url", "note", "client_id"):
            value = payload.get(key)
            if value is not None and not isinstance(value, str):
                raise ApiError(400, "bad_request", f"字段 {key} 必须是字符串")
        query = clean_text(payload.get("query"), 80) or ""
        url = clean_text(payload.get("url"), 500) or ""
        note = clean_text(payload.get("note"), 300) or ""
        client_id = clean_text(payload.get("client_id"), 80) or ""
        if len(query) < 1:
            raise ApiError(400, "bad_request", "请填写要搜索的软件名称或描述")
        if url and not (url.startswith(("http://", "https://"))
                        or re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", url)
                        or re.fullmatch(r"[A-Za-z0-9_-]+(\.[A-Za-z0-9_-]+)+", url)):
            raise ApiError(400, "bad_request", "链接格式不正确：请填写 GitHub 仓库、Flathub 应用页或安装包直链")
        key = client_id or client_ip or "anonymous"
        if not self.ctx.websearch.allow_submit(key):
            raise ApiError(429, "too_many_searches", "全网搜索太频繁了，请稍等几分钟再试")
        record, created = self.ctx.websearch.submit(query, url=url, note=note, client_id=client_id)
        if not created:
            return 200, {"ok": True, "created": False, "search": record,
                         "message": "已经有一条相同的搜索正在处理，直接返回结果"}
        return 202, {"ok": True, "created": True, "search": record,
                     "message": "已开始全网搜索：本地目录 → Flathub → GitHub"}

    def web_search_resolve(self, search_id: int, payload: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise ApiError(400, "bad_request", "请求体必须是 JSON 对象")
        for key in ("url", "source", "ref"):
            value = payload.get(key)
            if value is not None and not isinstance(value, str):
                raise ApiError(400, "bad_request", f"字段 {key} 必须是字符串")
        if payload.get("candidate_index") is not None and not isinstance(payload.get("candidate_index"), int):
            raise ApiError(400, "bad_request", "candidate_index 必须是整数")
        try:
            record = self.ctx.websearch.resolve(search_id, payload)
        except KeyError:
            raise ApiError(404, "websearch_not_found", "未找到该搜索记录") from None
        return {"ok": True, "search": record, "message": "正在导入并同步最新资源"}

    def web_search_action(self, search_id: int, action: str) -> dict[str, Any]:
        try:
            if action == "retry":
                record = self.ctx.websearch.retry(search_id)
            else:
                record = self.ctx.websearch.dismiss(search_id)
        except KeyError:
            raise ApiError(404, "websearch_not_found", "未找到该搜索记录") from None
        return {"ok": True, "search": record}


# ───────────────────────────── HTTP layer ─────────────────────────────
def _monogram_svg(name: str, accent: str) -> bytes:
    letter = ""
    for ch in name.strip():
        if ch.isalnum():
            letter = ch.upper()
            break
    letter = letter or "A"
    color = accent if re.fullmatch(r"#[0-9a-fA-F]{6}", accent or "") else "#3D5AFE"
    r, g, b = int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16)
    lum = (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255
    fg = "#141713" if lum > 0.66 else "#FFFFFF"
    safe_letter = html.escape(letter)
    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="128" height="128" viewBox="0 0 128 128">
<defs>
  <linearGradient id="g" x1="0" y1="0" x2="1" y2="1">
    <stop offset="0" stop-color="{color}"/>
    <stop offset="1" stop-color="#111311" stop-opacity="0.32"/>
  </linearGradient>
</defs>
<rect width="128" height="128" rx="30" fill="{color}"/>
<rect width="128" height="128" rx="30" fill="url(#g)"/>
<circle cx="104" cy="24" r="42" fill="#FFFFFF" fill-opacity="0.14"/>
<circle cx="18" cy="112" r="30" fill="#000000" fill-opacity="0.10"/>
<text x="64" y="84" text-anchor="middle" font-family="'Manrope','Noto Sans SC','Noto Sans CJK SC',Arial,sans-serif" font-size="62" font-weight="800" fill="{fg}" letter-spacing="-2">{safe_letter}</text>
</svg>"""
    return svg.encode("utf-8")


def _cache_headers(ctype: str, cache: str | None = None) -> dict[str, str]:
    return {"Content-Type": ctype, "Cache-Control": cache or "no-cache"}


class LumenHandler(BaseHTTPRequestHandler):
    server_version = "LumenStore/1.0"
    protocol_version = "HTTP/1.1"
    api: Api  # injected by make_handler

    # Keep the default access log compact but informative.
    def log_message(self, fmt: str, *args: Any) -> None:  # noqa: A003
        try:
            print(f"[lumen] {self.address_string()} {fmt % args}", flush=True)
        except Exception:  # noqa: BLE001
            pass

    # ── primitives ──
    def _send(self, status: int, body: bytes, headers: dict[str, str], *, head: bool = False) -> None:
        self.send_response(status)
        for key, value in headers.items():
            self.send_header(key, value)
        if not any(k.lower() == "access-control-allow-origin" for k in headers):
            self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        self.send_header("Connection", "close")
        self.end_headers()
        if not head and body:
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass
        self.close_connection = True

    def _json(self, status: int, data: Any, *, head: bool = False) -> None:
        body = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self._send(status, body, _cache_headers(_JSON_ERROR), head=head)

    def _error_json(self, exc: ApiError) -> None:
        self._json(exc.status, {"error": {"code": exc.code, "message": exc.message}})

    def _read_json(self, limit: int = 64 * 1024) -> dict[str, Any]:
        raw_len = self.headers.get("Content-Length") or "0"
        try:
            length = int(raw_len)
        except ValueError:
            raise ApiError(400, "bad_request", "无效的 Content-Length") from None
        if length < 0 or length > limit:
            raise ApiError(413, "payload_too_large", "请求体过大")
        raw = self.rfile.read(length) if length else b""
        if not raw:
            return {}
        if "application/json" not in (self.headers.get("Content-Type") or "").lower() and raw[:1] not in (b"{", b"["):
            raise ApiError(415, "unsupported_media_type", "请求体需为 JSON")
        try:
            data = json.loads(raw.decode("utf-8"))
        except Exception:  # noqa: BLE001
            raise ApiError(400, "bad_json", "请求体不是合法的 JSON") from None
        if not isinstance(data, dict):
            raise ApiError(400, "bad_json", "请求体必须是 JSON 对象")
        return data

    def _send_file(self, path: Path, ctype: str | None = None, cache: str | None = None, *, head: bool = False) -> None:
        try:
            data = path.read_bytes()
        except OSError:
            raise ApiError(404, "not_found", "文件不存在") from None
        ctype = ctype or mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript", "application/json", "image/svg+xml"):
            ctype += "; charset=utf-8"
        self._send(200, data, _cache_headers(ctype, cache), head=head)

    # ── GET ──
    def do_GET(self) -> None:  # noqa: N802
        self._handle("GET")

    def do_HEAD(self) -> None:  # noqa: N802
        self._handle("HEAD")

    def _handle(self, method: str) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
        head = method == "HEAD"
        try:
            if path in ("/api/health", "/healthz"):
                self._json(200, {"status": "ok", "service": "lumen-store", "time": now_iso()}, head=head)
                return
            if path == "/api/status":
                self._json(200, self.api.status(), head=head)
                return
            if path == "/api/apps":
                self._json(200, self.api.apps(qs), head=head)
                return
            m = re.fullmatch(r"/api/apps/([a-z0-9][a-z0-9-]{0,63})", path)
            if m:
                self._json(200, self.api.app_detail(m.group(1)), head=head)
                return
            if path == "/api/resources":
                self._json(200, self.api.resources(qs), head=head)
                return
            if path == "/api/updates":
                self._json(200, self.api.updates(qs), head=head)
                return
            if path == "/api/activity":
                self._json(200, self.api.activity(qs), head=head)
                return
            if path == "/api/websearch":
                self._json(200, self.api.web_search_list(qs), head=head)
                return
            m = re.fullmatch(r"/api/websearch/(\d{1,9})", path)
            if m:
                self._json(200, self.api.web_search_detail(int(m.group(1))), head=head)
                return
            m = re.fullmatch(r"/api/icon/([a-z0-9][a-z0-9-]{0,63})", path)
            if m:
                self._serve_icon(m.group(1), head=head)
                return
            if path == "/install.sh":
                self._serve_install_script(head=head)
                return
            if path == "/client/lumen.py":
                self._send_file(self.api.ctx.config.client_dir / "lumen.py", "text/x-python; charset=utf-8",
                                "no-cache", head=head)
                return
            if path == "/favicon.ico":
                self._send_file(self.api.ctx.config.web_dir / "favicon.svg", "image/svg+xml", "public, max-age=86400", head=head)
                return
            if path.startswith("/api/"):
                raise ApiError(404, "not_found", "接口不存在")
            self._serve_static(path, head=head)
        except ApiError as exc:
            self._error_json(exc)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as exc:  # noqa: BLE001
            self.log_message("unhandled error on %s: %r", self.path, exc)
            try:
                self._json(500, {"error": {"code": "internal_error", "message": "服务器内部错误"}})
            except Exception:  # noqa: BLE001
                pass

    def _client_ip(self) -> str:
        fwd = self.headers.get("X-Forwarded-For") or ""
        first = fwd.split(",")[0].strip()
        if first:
            return first[:64]
        return str(self.client_address[0]) if self.client_address else "unknown"

    def _serve_icon(self, slug: str, *, head: bool = False) -> None:
        with self.api.ctx.db.tx() as conn:
            row = conn.execute("SELECT name, accent FROM apps WHERE slug = ?", (slug,)).fetchone()
        if row is None:
            raise ApiError(404, "icon_not_found", "应用不存在")
        icon = self.api.ctx.sync.icon_path(slug)
        if icon is not None and icon.is_file():
            ctype = mimetypes.guess_type(icon.name)[0] or "application/octet-stream"
            self._send_file(icon, ctype, "public, max-age=86400", head=head)
            return
        body = _monogram_svg(row["name"], row["accent"])
        self._send(200, body, _cache_headers("image/svg+xml; charset=utf-8", "public, max-age=300"), head=head)

    def _origin(self) -> str:
        raw_host = self.headers.get("X-Forwarded-Host") or self.headers.get("Host") or ""
        host = raw_host.split(",")[0].strip()
        if not host or not HOST_RE.fullmatch(host):
            host = f"127.0.0.1:{self.api.ctx.config.port}"
        proto = (self.headers.get("X-Forwarded-Proto") or "").split(",")[0].strip().lower()
        if proto not in ("http", "https"):
            proto = "http"
        return f"{proto}://{host}"

    def _serve_install_script(self, *, head: bool = False) -> None:
        origin = self._origin()
        script = INSTALL_SH.replace("__LUMEN_SERVER__", origin)
        self._send(200, script.encode("utf-8"), _cache_headers("text/x-shellscript; charset=utf-8"), head=head)

    def _serve_static(self, path: str, *, head: bool = False) -> None:
        web_dir = self.api.ctx.config.web_dir
        rel = "index.html" if path in ("", "/") else path.lstrip("/")
        candidate = (web_dir / rel).resolve()
        try:
            candidate.relative_to(web_dir.resolve())
        except ValueError:
            raise ApiError(403, "forbidden", "禁止访问") from None
        if candidate.is_dir():
            candidate = candidate / "index.html"
        if not candidate.is_file():
            raise ApiError(404, "not_found", "页面不存在")
        cache = "public, max-age=300" if candidate.suffix in (".woff2", ".svg", ".png") else "no-cache"
        self._send_file(candidate, None, cache, head=head)

    # ── POST ──
    def do_POST(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        try:
            if path == "/api/sync":
                payload = self._read_json()
                status, data = self.api.trigger_sync(payload, self.headers.get("X-Admin-Token"))
                self._json(status, data)
                return
            if path == "/api/install-events":
                payload = self._read_json(16 * 1024)
                status, data = self.api.record_install(payload)
                self._json(status, data)
                return
            if path == "/api/websearch":
                payload = self._read_json(16 * 1024)
                status, data = self.api.web_search_create(payload, client_ip=self._client_ip())
                self._json(status, data)
                return
            m = re.fullmatch(r"/api/websearch/(\d{1,9})/(resolve|retry|dismiss)", path)
            if m:
                search_id, action = int(m.group(1)), m.group(2)
                payload = self._read_json(8 * 1024) if action == "resolve" else {}
                if action == "resolve":
                    self._json(200, self.api.web_search_resolve(search_id, payload))
                else:
                    self._json(200, self.api.web_search_action(search_id, action))
                return
            raise ApiError(404, "not_found", "接口不存在")
        except ApiError as exc:
            self._error_json(exc)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as exc:  # noqa: BLE001
            self.log_message("unhandled POST error on %s: %r", self.path, exc)
            try:
                self._json(500, {"error": {"code": "internal_error", "message": "服务器内部错误"}})
            except Exception:  # noqa: BLE001
                pass

    def do_OPTIONS(self) -> None:  # noqa: N802
        self._send(204, b"", {
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
            "Access-Control-Allow-Headers": "Content-Type, X-Admin-Token",
            "Access-Control-Max-Age": "600",
        })


INSTALL_SH = r"""#!/usr/bin/env bash
# Lumen Store client installer — downloads the single-file CLI into ~/.local/bin.
set -euo pipefail

SERVER_URL="${LUMEN_SERVER:-__LUMEN_SERVER__}"
INSTALL_DIR="${LUMEN_INSTALL_DIR:-$HOME/.local/bin}"
BIN_PATH="$INSTALL_DIR/lumen"

mkdir -p "$INSTALL_DIR"
TMP_FILE="$(mktemp)"
trap 'rm -f "$TMP_FILE"' EXIT

printf '→ 从 %s 下载 Lumen 客户端...\n' "$SERVER_URL"
if command -v curl >/dev/null 2>&1; then
  curl -fsSL "$SERVER_URL/client/lumen.py" -o "$TMP_FILE"
elif command -v wget >/dev/null 2>&1; then
  wget -qO "$TMP_FILE" "$SERVER_URL/client/lumen.py"
else
  echo "✗ 需要 curl 或 wget 才能下载客户端" >&2
  exit 1
fi

install -m 0755 "$TMP_FILE" "$BIN_PATH"

# Remember the server address the client was installed from.
CONF_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/lumen"
mkdir -p "$CONF_DIR"
printf '%s\n' "$SERVER_URL" > "$CONF_DIR/server"

if [ "${LUMEN_NO_LAUNCHER:-0}" != "1" ]; then
  "$BIN_PATH" app --install-launcher --server "$SERVER_URL" >/dev/null 2>&1 || true
fi

echo "✓ Lumen 客户端已安装：$BIN_PATH"
echo "  服务器地址：$SERVER_URL"
case ":$PATH:" in
  *":$INSTALL_DIR:"*) ;;
  *) echo "提示：把 $INSTALL_DIR 加入 PATH 后，即可直接运行 lumen 命令。" ;;
esac
if [ "${LUMEN_NO_LAUNCHER:-0}" != "1" ]; then
  echo "  ✓ 已添加到应用菜单：搜索「Lumen 应用商店」即可打开桌面窗口（不用记域名）"
fi
echo
echo "下一步："
echo "  lumen app                  # 打开桌面窗口（像原生客户端）"
echo "  lumen list                 # 浏览应用"
echo "  lumen install obsidian     # 下载、校验并安装"
"""


def make_handler(ctx: AppContext) -> type[LumenHandler]:
    api = Api(ctx)

    class BoundHandler(LumenHandler):
        pass

    BoundHandler.api = api
    return BoundHandler


class LumenHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def create_server(ctx: AppContext) -> LumenHTTPServer:
    return LumenHTTPServer((ctx.config.host, ctx.config.port), make_handler(ctx))
