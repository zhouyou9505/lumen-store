"""Live source adapters: GitHub Releases and Flathub.

Nothing here is hard-coded release data. Every sync asks the upstream service
for its latest release and converts the response into a normalised payload that
``Database.apply_release`` can persist.
"""
from __future__ import annotations

import json
import re
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from .util import clean_text, to_iso

USER_AGENT = "LumenStore/1.0 (Linux desktop software catalogue; +https://github.com/)"
GITHUB_RELEASE_URL = "https://api.github.com/repos/{repo}/releases/latest"
FLATHUB_APPSTREAM_URL = "https://flathub.org/api/v2/appstream/{app_id}?locale=zh-CN"
FLATHUB_STATS_URL = "https://flathub.org/api/v2/stats/{app_id}"
FLATHUB_REF_URL = "https://dl.flathub.org/repo/appstream/{app_id}.flatpakref"
FLATHUB_APP_URL = "https://flathub.org/apps/{app_id}"

KIND_ORDER = {"deb": 0, "rpm": 1, "pkg": 2, "appimage": 3, "flatpak": 4, "archive": 5, "other": 6}


class UpstreamError(RuntimeError):
    """A source could not be reached or returned something unusable."""


def normalize_version(raw: Any) -> str:
    text = str(raw or "").strip()
    if re.match(r"^[vV]\d", text):
        text = text[1:]
    return text[:80]


def _request(url: str, headers: dict[str, str] | None = None, timeout: float = 20.0,
             retries: int = 1) -> tuple[int, bytes, dict[str, str]]:
    """HTTP GET with small retry on transient network errors (never on 4xx)."""
    hdrs = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    if headers:
        hdrs.update(headers)
    last_error: Exception | None = None
    for attempt in range(retries + 1):
        req = urllib.request.Request(url, headers=hdrs, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body = resp.read(8 * 1024 * 1024)
                return resp.status, body, {k.lower(): v for k, v in resp.headers.items()}
        except urllib.error.HTTPError as exc:
            if exc.code == 304:
                return 304, b"", {k.lower(): v for k, v in (exc.headers or {}).items()}
            body = b""
            try:
                body = exc.read(64 * 1024)
            except Exception:  # noqa: BLE001 - error body is best effort
                pass
            detail = _extract_api_message(body) or exc.reason
            if exc.code in (403, 429) and "rate limit" in str(detail).lower():
                raise UpstreamError(
                    f"GitHub API 速率已达上限，将于 {_rate_reset_text(exc.headers)} 重置"
                ) from exc
            if 400 <= exc.code < 500:
                raise UpstreamError(f"上游返回 HTTP {exc.code}：{detail}") from exc
            last_error = UpstreamError(f"上游返回 HTTP {exc.code}：{detail}")
        except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError, OSError) as exc:
            reason = getattr(exc, "reason", exc)
            last_error = UpstreamError(f"网络请求失败：{reason}")
        if attempt < retries:
            time.sleep(0.8 * (attempt + 1))
    raise last_error or UpstreamError("网络请求失败")


def _extract_api_message(body: bytes) -> str:
    try:
        data = json.loads(body.decode("utf-8", "replace"))
    except Exception:  # noqa: BLE001
        return ""
    if isinstance(data, dict):
        return str(data.get("message") or data.get("error") or "")[:200]
    return ""


def _rate_reset_text(headers: Any) -> str:
    try:
        reset = int(headers.get("x-ratelimit-reset", "0"))
        if reset:
            return time.strftime("%H:%M UTC", time.gmtime(reset))
    except Exception:  # noqa: BLE001
        pass
    return "稍后"


def _rate_info(headers: dict[str, str]) -> dict[str, int] | None:
    try:
        if "x-ratelimit-remaining" in headers:
            return {
                "limit": int(headers.get("x-ratelimit-limit", "60")),
                "remaining": int(headers.get("x-ratelimit-remaining", "0")),
                "reset": int(headers.get("x-ratelimit-reset", "0")),
            }
    except (TypeError, ValueError):
        return None
    return None


# ────────────────────────────── asset classification ──────────────────────────────
_EXCLUDE_HINTS = (
    "darwin", "macos", "osx", "windows", "win64", "win32", "mingw", "android", "ios",
    "freebsd", "openbsd", "netbsd", "remote-server", "bwrap-", "nvidia", "rocm", "mlx",
    "jetpack", "cuda", "source", "symbols", "debug", "-cli-", "sdk", "checksum",
    "sha256sums", "sbom", "spdx", "ppc64", "loong64", "riscv64", "s390x", "-reh-",
    "no-web", "desktop-files", "-unsigned", "sciter", "-suse",
    # Tauri / Electron auto-update bundles (e.g. Clash.Verge_2.6.0_x64.app.tar.gz) are
    # not user-facing installers; the deb/rpm packages carry the same build.
    "app.tar.gz",
)
_ARCHIVE_SUFFIXES = (".tar.gz", ".tgz", ".tar.xz", ".txz", ".tar.zst", ".tar.bz2", ".tbz2", ".tar")
_PKG_SUFFIXES = (".pkg.tar.zst", ".pkg.tar.xz", ".pkg.tar.gz")


def classify_asset(name: str) -> str | None:
    """Map an upstream asset filename to a supported install format.

    Returns None for signatures, checksum files, other operating systems and
    helper archives we do not want cluttering the resource manager.
    """
    n = name.lower().strip()
    if not n:
        return None
    # Non-Linux and helper files first.
    for hint in _EXCLUDE_HINTS:
        if hint in n:
            return None
    # Checksum / signature / metadata sidecars.
    if n.endswith((".sha256", ".sha512", ".sha1", ".md5", ".sig", ".asc", ".zsync", ".blockmap",
                   ".yml", ".yaml", ".txt", ".json", ".zip", ".exe", ".msi", ".dmg", ".pkg",
                   ".apk", ".aab", ".flatpak", ".flatpakrepo", ".7z", ".rar", ".deb.sig", ".rpm.sig")):
        return None
    # Whole-app source bundles occasionally uploaded with a Linux-ish name.
    if re.search(r"(^|[-_.])(src|source|sources)([-_.]|$)", n):
        return None
    if n.endswith(_PKG_SUFFIXES):
        return "pkg"
    if n.endswith(".deb"):
        return "deb"
    if n.endswith(".rpm"):
        return "rpm"
    if n.endswith(".appimage"):
        return "appimage"
    if n.endswith((".flatpakref", ".flatpakrepo")):
        return "flatpak"
    if n.endswith(_ARCHIVE_SUFFIXES):
        return "archive"
    if n.endswith(".snap"):
        return None
    return None


def infer_arch(name: str, kind: str) -> str:
    n = name.lower()
    if "aarch64" in n or "arm64" in n or "arm-64" in n or "arm_64" in n:
        return "arm64"
    if any(x in n for x in ("armv7", "armhf", "arm-v7", "arm32", "armv6", "arm-32")):
        return "armhf"
    if any(x in n for x in ("x86_64", "x86-64", "amd64", "x64", "linux64", "linux-64",
                            "64bit", "64-bit", "x86_64")):
        return "amd64"
    if kind == "flatpak":
        return "any"
    if kind in ("deb", "rpm", "appimage", "pkg"):
        # The vast majority of unlabelled desktop Linux builds are amd64.
        return "amd64"
    if re.search(r"(^|[-_.])(arm|aarch)([-_.]|$)", n):
        return "arm64"
    return "any"


def _sha_from_digest(digest: Any) -> str | None:
    text = str(digest or "").strip().lower()
    if text.startswith("sha256:"):
        value = text.split(":", 1)[1]
        if re.fullmatch(r"[0-9a-f]{64}", value):
            return value
    return None


# ────────────────────────────── GitHub Releases ──────────────────────────────
def normalize_github_assets(raw_assets: list[dict[str, Any]]) -> list[dict[str, Any]]:
    assets: list[dict[str, Any]] = []
    seen: set[str] = set()
    for raw in raw_assets:
        name = str(raw.get("name") or "").strip()
        kind = classify_asset(name)
        if not kind:
            continue
        url = str(raw.get("browser_download_url") or "").strip()
        if not url or url in seen:
            continue
        seen.add(url)
        sha = _sha_from_digest(raw.get("digest"))
        try:
            size = int(raw.get("size") or 0)
        except (TypeError, ValueError):
            size = 0
        try:
            downloads = int(raw.get("download_count") or 0)
        except (TypeError, ValueError):
            downloads = 0
        assets.append({
            "name": name[:240],
            "kind": kind,
            "arch": infer_arch(name, kind),
            "url": url,
            "size": max(0, size),
            "sha256": sha,
            "checksum_source": "sha256" if sha else "none",
            "download_count": downloads,
        })
    assets.sort(key=lambda a: (KIND_ORDER.get(a["kind"], 99), a["arch"] != "amd64", a["name"].lower()))
    return assets


def fetch_github(app: dict[str, Any], etag: str | None, timeout: float, token: str) -> dict[str, Any]:
    repo = app["source_ref"]
    url = GITHUB_RELEASE_URL.format(repo=repo)
    headers: dict[str, str] = {"Accept": "application/vnd.github+json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if etag:
        headers["If-None-Match"] = etag
    status, body, resp_headers = _request(url, headers=headers, timeout=timeout)
    rate = _rate_info(resp_headers)
    new_etag = resp_headers.get("etag")
    if status == 304:
        return {"not_modified": True, "etag": new_etag or etag, "rate": rate}
    try:
        data = json.loads(body.decode("utf-8"))
    except Exception as exc:  # noqa: BLE001
        raise UpstreamError("GitHub 返回了无法解析的数据") from exc
    if not isinstance(data, dict):
        raise UpstreamError("GitHub 返回的数据格式异常")
    if data.get("message") and not data.get("tag_name"):
        raise UpstreamError(f"GitHub API：{clean_text(str(data.get('message')), 160)}")
    tag = str(data.get("tag_name") or "").strip()
    if not tag:
        raise UpstreamError("该仓库尚未发布正式 Release")
    assets = normalize_github_assets(data.get("assets") or [])
    tag_clean = urllib.parse.quote(tag, safe="")
    return {
        "not_modified": False,
        "etag": new_etag,
        "rate": rate,
        "version": normalize_version(tag),
        "tag": tag,
        "release_name": clean_text(data.get("name") or tag, 200),
        "release_url": data.get("html_url") or f"https://github.com/{repo}/releases/tag/{tag_clean}",
        "published_at": to_iso(data.get("published_at") or data.get("created_at")),
        "notes": clean_text(data.get("body"), 12000),
        "assets": assets,
        "installs_total": sum(a["download_count"] or 0 for a in assets),
        "icon_url": None,
    }


# ────────────────────────────── Flathub ──────────────────────────────
def fetch_flathub(app: dict[str, Any], timeout: float) -> dict[str, Any]:
    app_id = app["source_ref"]
    quoted = urllib.parse.quote(app_id, safe="")
    status, body, _ = _request(FLATHUB_APPSTREAM_URL.format(app_id=quoted), timeout=timeout)
    if status != 200:
        raise UpstreamError(f"Flathub 返回 HTTP {status}")
    try:
        data = json.loads(body.decode("utf-8"))
    except Exception as exc:  # noqa: BLE001
        raise UpstreamError("Flathub 返回了无法解析的数据") from exc
    if not isinstance(data, dict) or not data.get("id"):
        raise UpstreamError("Flathub 未找到该应用")

    releases = [r for r in (data.get("releases") or []) if isinstance(r, dict) and r.get("version")]
    stable = [r for r in releases if str(r.get("type") or "stable").lower() in ("stable", "stable;", "")]
    candidates = stable or releases
    if not candidates:
        raise UpstreamError("Flathub 尚未提供发布版本")

    def _ts(release: dict[str, Any]) -> int:
        try:
            return int(str(release.get("timestamp") or "0"))
        except ValueError:
            return 0

    latest = max(candidates, key=_ts)
    version = normalize_version(latest.get("version"))
    if not version:
        raise UpstreamError("Flathub 版本号为空")

    installs_total: int | None = None
    try:
        s_status, s_body, _ = _request(FLATHUB_STATS_URL.format(app_id=quoted), timeout=min(timeout, 10), retries=0)
        if s_status == 200:
            stats = json.loads(s_body.decode("utf-8"))
            installs_total = int(stats.get("installs_total") or 0)
    except Exception:  # noqa: BLE001 - stats are optional decoration
        installs_total = None

    icon_url = data.get("icon") or ""
    if not icon_url and isinstance(data.get("icons"), dict):
        icon_url = data["icons"].get("128x128") or ""
    publisher = str(data.get("developer_name") or app.get("publisher") or "")
    notes = clean_text(latest.get("description") or "", 4000)
    assets = [{
        "name": f"{app_id}.flatpakref",
        "kind": "flatpak",
        "arch": "any",
        "url": FLATHUB_REF_URL.format(app_id=app_id),
        "size": 0,
        "sha256": None,
        # The flatpakref points at Flathub's OSTree repository; flatpak verifies
        # every object against the repository GPG signature during install.
        "checksum_source": "flatpak-gpg",
        "download_count": installs_total,
    }]
    return {
        "not_modified": False,
        "etag": None,
        "rate": None,
        "version": version,
        "tag": str(latest.get("version") or version),
        "release_name": f"{data.get('name') or app['name']} {version}",
        "release_url": FLATHUB_APP_URL.format(app_id=app_id),
        "published_at": to_iso(latest.get("timestamp")),
        "notes": notes,
        "assets": assets,
        "installs_total": installs_total,
        "icon_url": icon_url,
        "publisher": publisher,
    }


# ────────────────────────────── vendor (official download channels) ──────────────────────────────
# Some popular apps are not published on GitHub Releases or Flathub. Their vendors
# expose a small JSON endpoint that returns the latest version and installer URLs;
# we normalise those responses exactly like the other sources so the rest of the
# pipeline (web UI, CLI, resource manager) treats them uniformly.
CURSOR_API = "https://www.cursor.com/api/download?platform={platform}&releaseTrack=stable"
WORKBUDDY_API = "https://www.codebuddy.cn/v2/update?platform={platform}"
CURSOR_PLATFORMS = (("linux-x64", "amd64"), ("linux-arm64", "arm64"))
WORKBUDDY_PLATFORMS = (
    ("workbuddy-linux-x64-deb", "deb", "amd64"),
    ("workbuddy-linux-arm64-deb", "deb", "arm64"),
    ("workbuddy-linux-x64-rpm", "rpm", "amd64"),
    ("workbuddy-linux-arm64-rpm", "rpm", "arm64"),
)


def _json_get(url: str, timeout: float) -> Any:
    status, body, _headers = _request(url, timeout=timeout)
    if status != 200:
        raise UpstreamError(f"上游返回 HTTP {status}")
    try:
        return json.loads(body.decode("utf-8"))
    except Exception as exc:  # noqa: BLE001
        raise UpstreamError("上游返回了无法解析的数据") from exc


def _url_basename(url: str) -> str:
    name = urllib.parse.unquote(urllib.parse.urlparse(url).path.rsplit("/", 1)[-1])
    return name[:240]


def _vendor_asset(name: str, kind: str, arch: str, url: str, sha: str | None) -> dict[str, Any]:
    return {
        "name": name,
        "kind": kind,
        "arch": arch,
        "url": url,
        "size": 0,
        "sha256": sha,
        "checksum_source": "sha256" if sha else "none",
        "download_count": 0,
    }


def fetch_cursor(timeout: float) -> dict[str, Any]:
    assets: list[dict[str, Any]] = []
    version = ""
    seen: set[str] = set()
    for platform, arch in CURSOR_PLATFORMS:
        try:
            data = _json_get(CURSOR_API.format(platform=platform), timeout=timeout)
        except UpstreamError:
            if assets:
                continue  # one architecture is enough to publish; keep what worked
            raise
        if not isinstance(data, dict):
            continue
        version = version or normalize_version(data.get("version"))
        for key, kind in (("downloadUrl", "appimage"), ("debUrl", "deb"), ("rpmUrl", "rpm")):
            url = str(data.get(key) or "").strip()
            if not url.startswith(("https://", "http://")) or url in seen:
                continue
            seen.add(url)
            assets.append(_vendor_asset(_url_basename(url), kind, arch, url, None))
    if not assets:
        raise UpstreamError("Cursor 未返回可用的 Linux 安装包")
    assets.sort(key=lambda a: (KIND_ORDER.get(a["kind"], 99), a["arch"] != "amd64", a["name"].lower()))
    if not version:
        raise UpstreamError("Cursor 未返回版本号")
    return {
        "not_modified": False,
        "etag": None,
        "rate": None,
        "version": version,
        "tag": version,
        "release_name": f"Cursor {version}",
        "release_url": "https://www.cursor.com/changelog",
        "published_at": None,
        "notes": "Cursor 最新稳定版。安装包地址由 Cursor 官方下载接口（www.cursor.com/api/download）实时返回，覆盖 AppImage / deb / rpm 与 x64 / arm64。",
        "assets": assets,
        "installs_total": 0,
        "icon_url": None,
    }


def fetch_workbuddy(timeout: float) -> dict[str, Any]:
    assets: list[dict[str, Any]] = []
    versions: list[str] = []
    published: str | None = None
    for platform, kind, arch in WORKBUDDY_PLATFORMS:
        try:
            data = _json_get(WORKBUDDY_API.format(platform=platform), timeout=timeout)
        except UpstreamError:
            if assets:
                continue
            raise
        if not isinstance(data, dict) or not data.get("url"):
            continue
        url = str(data["url"]).strip()
        if not url.startswith(("https://", "http://")):
            continue
        version = normalize_version(data.get("version") or data.get("productVersion") or "")
        if version and version not in versions:
            versions.append(version)
        sha = str(data.get("sha256hash") or "").strip().lower()
        if not re.fullmatch(r"[0-9a-f]{64}", sha):
            sha = None
        assets.append(_vendor_asset(_url_basename(url), kind, arch, url, sha))
        if published is None and data.get("timestamp"):
            published = to_iso(data.get("timestamp"))
    if not assets:
        raise UpstreamError("WorkBuddy 未返回可用的 Linux 安装包")
    assets.sort(key=lambda a: (KIND_ORDER.get(a["kind"], 99), a["arch"] != "amd64", a["name"].lower()))
    version = versions[0] if versions else "latest"
    return {
        "not_modified": False,
        "etag": None,
        "rate": None,
        "version": version,
        "tag": version,
        "release_name": f"WorkBuddy {version}",
        "release_url": "https://www.codebuddy.cn/downloads/",
        "published_at": published,
        "notes": "WorkBuddy 桌面端 Linux 版。版本号、安装包地址与 SHA-256 由 WorkBuddy 官方更新接口（www.codebuddy.cn/v2/update）实时返回，提供 deb 与 rpm、x64 与 arm64。",
        "assets": assets,
        "installs_total": 0,
        "icon_url": None,
    }


def fetch_vendor(app: dict[str, Any], timeout: float) -> dict[str, Any]:
    ref = app.get("source_ref") or ""
    if ref == "cursor":
        return fetch_cursor(timeout)
    if ref == "workbuddy":
        return fetch_workbuddy(timeout)
    raise UpstreamError(f"未知的官方渠道：{ref}")
