#!/usr/bin/env python3
"""Lumen Store — Linux 命令行客户端（单文件、零第三方依赖）。

流程：从 Lumen 服务读取应用与最新资源清单 → 按本机发行版/架构挑选最合适的
安装包 → 断点续传下载 → 校验 SHA-256 → 调用系统包管理器或安装到用户目录 →
把安装结果回传给服务的「同步与安装动态」。

常用命令：
    lumen list                         浏览应用
    lumen search <关键词>              搜索应用
    lumen show <slug>                  查看版本说明与全部下载资源
    lumen install <slug>               下载、校验并安装（--dry-run 预览）
    lumen doctor                       检查本机环境与服务连通性
    lumen sync --wait                  手动触发一次服务端同步
"""
from __future__ import annotations

import argparse
import getpass
import hashlib
import http.client
import json
import os
import platform
import re
import shlex
import shutil
import socket
import subprocess
import sys
import tarfile
import tempfile
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Optional

VERSION = "1.0.0"
USER_AGENT = f"LumenCLI/{VERSION} (+linux)"
DEFAULT_SERVER = "http://127.0.0.1:8787"

KIND_LABELS = {"deb": "DEB", "rpm": "RPM", "pkg": "PKG", "appimage": "AppImage", "flatpak": "Flatpak", "archive": "归档"}
KIND_LONG = {
    "deb": "Debian / Ubuntu 安装包", "rpm": "Fedora / RHEL 安装包", "pkg": "Arch Linux 安装包",
    "appimage": "免安装 AppImage 镜像", "flatpak": "Flathub 沙盒应用", "archive": "压缩归档（自动解压安装）",
}
ARCH_LABELS = {"amd64": "x86_64", "arm64": "ARM64", "armhf": "ARMhf", "any": "通用"}
FAMILY_LABELS = {"debian": "Debian / Ubuntu 系", "rpm": "Fedora / RHEL 系", "arch": "Arch Linux 系", "unknown": "通用 Linux"}
CATEGORY_MAP = {
    "开发工具": "Development;", "图形图像": "Graphics;", "办公效率": "Office;", "影音娱乐": "AudioVideo;",
    "社交通讯": "Network;", "游戏娱乐": "Game;", "系统工具": "System;", "安全隐私": "Utility;",
    "网络工具": "Network;", "AI 工具": "Development;", "实用工具": "Utility;",
}
TERMINAL_APPS = {"nvim", "hx", "helix", "zellij", "lazygit", "helix-editor"}
FLATHUB_APP_URL = "https://flathub.org/apps/{app_id}"
FLATHUB_REF_URL = "https://dl.flathub.org/repo/appstream/{app_id}.flatpakref"
APP_LAUNCHER_NAME = "lumen-store"
APP_BROWSERS = (
    "google-chrome", "google-chrome-stable", "chromium", "chromium-browser",
    "microsoft-edge", "microsoft-edge-stable", "brave-browser", "brave", "vivaldi-stable",
)
APP_ICON_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">
  <rect width="64" height="64" rx="18" fill="#141713"/>
  <path d="M14 43a18 18 0 0 1 36 0" fill="none" stroke="#C8F250" stroke-width="6.4" stroke-linecap="round"/>
  <circle cx="32" cy="22.5" r="4.4" fill="#C8F250"/>
  <path d="M32 11v2.6M18.4 16.6l1.8 1.8M45.6 16.6l-1.8 1.8" stroke="#C8F250" stroke-width="3.8" stroke-linecap="round"/>
</svg>
"""


# ─────────────────────────────── errors ───────────────────────────────
class LumenError(RuntimeError):
    """Base class for expected, user-facing failures."""


class ApiError(LumenError):
    pass


class SelectionError(LumenError):
    pass


class DownloadError(LumenError):
    pass


class VerificationError(LumenError):
    pass


class InstallError(LumenError):
    pass


class PrivilegeError(InstallError):
    pass


# ─────────────────────────────── terminal UI ───────────────────────────────
def _color_enabled(stream: Any = None) -> bool:
    stream = stream or sys.stdout
    return bool(getattr(stream, "isatty", lambda: False)()) and os.environ.get("NO_COLOR") is None and os.environ.get("TERM") != "dumb"


def _paint(text: str, code: str, stream: Any = None) -> str:
    if not _color_enabled(stream):
        return text
    return f"\033[{code}m{text}\033[0m"


def bold(text: str) -> str:
    return _paint(text, "1")


def dim(text: str) -> str:
    return _paint(text, "2")


def green(text: str) -> str:
    return _paint(text, "32")


def red(text: str) -> str:
    return _paint(text, "31", sys.stderr)


def yellow(text: str) -> str:
    return _paint(text, "33")


def cyan(text: str) -> str:
    return _paint(text, "36")


def say(text: str = "") -> None:
    print(text, flush=True)


def warn(text: str) -> None:
    print(text, file=sys.stderr, flush=True)


def human_size(num: float) -> str:
    value = float(num or 0)
    if value <= 0:
        return "0 B"
    units = ["B", "KB", "MB", "GB", "TB"]
    idx = 0
    while value >= 1024 and idx < len(units) - 1:
        value /= 1024.0
        idx += 1
    if idx == 0:
        return f"{int(value)} B"
    return f"{value:.1f} {units[idx]}" if value < 100 else f"{value:.0f} {units[idx]}"


def dwidth(text: str) -> int:
    total = 0
    for ch in text:
        total += 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
    return total


def dtruncate(text: str, width: int) -> str:
    if width <= 1:
        return ""
    if dwidth(text) <= width:
        return text
    out: list[str] = []
    used = 0
    for ch in text:
        w = 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
        if used + w > width - 1:
            break
        out.append(ch)
        used += w
    return "".join(out) + "…"


def pad(text: str, width: int) -> str:
    return text + " " * max(0, width - dwidth(text))


# ─────────────────────────────── paths & config ───────────────────────────────
def home_dir() -> Path:
    return Path.home()


def _xdg(env_name: str, fallback: str) -> Path:
    raw = os.environ.get(env_name)
    base = Path(raw).expanduser() if raw else home_dir() / fallback
    return base


def config_dir() -> Path:
    return _xdg("XDG_CONFIG_HOME", ".config") / "lumen"


def cache_dir() -> Path:
    return _xdg("XDG_CACHE_HOME", ".cache") / "lumen"


def data_dir() -> Path:
    return _xdg("XDG_DATA_HOME", ".local/share")


def log_file() -> Path:
    return cache_dir() / "lumen.log"


def log_line(message: str) -> None:
    """Best-effort local audit trail; never interferes with command output."""
    try:
        path = cache_dir() / "lumen.log"
        path.parent.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y-%m-%d %H:%M:%S")
        with path.open("a", encoding="utf-8") as fh:
            fh.write(f"[{stamp}] {message}\n")
    except OSError:
        pass


def resolve_server(cli_value: Optional[str]) -> str:
    raw = (cli_value or os.environ.get("LUMEN_SERVER") or "").strip()
    if not raw:
        conf = config_dir() / "server"
        try:
            raw = conf.read_text(encoding="utf-8").strip()
        except OSError:
            raw = ""
    raw = raw or DEFAULT_SERVER
    if "://" not in raw:
        raw = "http://" + raw
    parsed = urllib.parse.urlparse(raw)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise LumenError(f"服务地址无效：{raw}（示例：http://127.0.0.1:8787）")
    return raw.rstrip("/")


# ─────────────────────────────── API ───────────────────────────────
def _api_error_message(body: bytes) -> str:
    try:
        data = json.loads(body.decode("utf-8", "replace"))
        if isinstance(data, dict):
            err = data.get("error")
            if isinstance(err, dict) and err.get("message"):
                return str(err["message"])
            if isinstance(err, str):
                return err
            if data.get("message"):
                return str(data["message"])
    except Exception:  # noqa: BLE001
        pass
    return ""


_DIRECT_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _is_loopback_url(url: str) -> bool:
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    return host in ("localhost", "::1") or host.startswith("127.")


def _open_url(req: Any, timeout: float) -> Any:
    """Never send loopback traffic (local Lumen server) through an HTTP proxy."""
    url = req.full_url if isinstance(req, urllib.request.Request) else str(req)
    if _is_loopback_url(url):
        return _DIRECT_OPENER.open(req, timeout=timeout)
    return urllib.request.urlopen(req, timeout=timeout)


def api_request(server: str, path: str, method: str = "GET", payload: Optional[dict[str, Any]] = None,
                token: Optional[str] = None, timeout: float = 20.0) -> Any:
    url = server + path
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json; charset=utf-8"
    if token:
        headers["X-Admin-Token"] = token
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with _open_url(req, timeout=timeout) as resp:
            raw = resp.read(16 * 1024 * 1024)
    except urllib.error.HTTPError as exc:
        body = b""
        try:
            body = exc.read(64 * 1024)
        except Exception:  # noqa: BLE001
            pass
        message = _api_error_message(body) or f"HTTP {exc.code}"
        raise ApiError(f"服务端返回错误（{exc.code}）：{message}") from exc
    except urllib.error.URLError as exc:
        raise ApiError(f"无法连接 Lumen 服务 {server}：{getattr(exc, 'reason', exc)}") from exc
    except (socket.timeout, TimeoutError) as exc:
        raise ApiError(f"连接 Lumen 服务超时：{server}") from exc
    try:
        return json.loads(raw.decode("utf-8"))
    except Exception as exc:  # noqa: BLE001
        raise ApiError("服务端返回了无法解析的数据") from exc


def api_get(server: str, path: str, params: Optional[dict[str, Any]] = None) -> Any:
    if params:
        clean = {k: v for k, v in params.items() if v not in (None, "")}
        path = f"{path}?{urllib.parse.urlencode(clean)}"
    return api_request(server, path)


def report_event(server: str, payload: dict[str, Any]) -> bool:
    if os.environ.get("LUMEN_NO_REPORT") == "1":
        return True
    try:
        api_request(server, "/api/install-events", method="POST", payload=payload, timeout=8.0)
        return True
    except Exception:  # noqa: BLE001 - telemetry must never break an install
        return False


# ─────────────────────────────── local environment ───────────────────────────────
@dataclass
class LocalEnv:
    arch: str
    machine: str
    distro_id: str
    distro_like: str
    distro_name: str
    distro_version: str
    pretty_name: str
    family: str
    tools: dict[str, bool] = field(default_factory=dict)

    @property
    def family_label(self) -> str:
        return FAMILY_LABELS.get(self.family, FAMILY_LABELS["unknown"])

    @property
    def os_text(self) -> str:
        return f"{self.pretty_name} ({ARCH_LABELS.get(self.arch, self.arch)})"


def _parse_os_release() -> dict[str, str]:
    data: dict[str, str] = {}
    for candidate in ("/etc/os-release", "/usr/lib/os-release"):
        try:
            text = Path(candidate).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for line in text.splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            value = value.strip().strip('"').strip("'")
            data.setdefault(key.strip(), value)
        if data:
            break
    return data


def detect_arch(machine: Optional[str] = None) -> str:
    raw = (machine or platform.machine() or "").lower()
    if raw in ("x86_64", "amd64", "x64"):
        return "amd64"
    if raw in ("aarch64", "arm64"):
        return "arm64"
    if raw.startswith("armv7") or raw.startswith("armv6") or raw in ("armhf", "arm"):
        return "armhf"
    return raw or "amd64"


def detect_family(distro_id: str, distro_like: str) -> str:
    tokens = set(re.split(r"[\s,]+", f"{distro_id} {distro_like}".lower().strip()))
    if tokens & {"debian", "ubuntu", "linuxmint", "pop", "elementary", "zorin", "kali", "raspbian", "deepin", "neon", "devuan"}:
        return "debian"
    if tokens & {"fedora", "rhel", "centos", "rocky", "almalinux", "ol", "opensuse", "opensuse-leap", "opensuse-tumbleweed", "suse", "sles", "mageia"}:
        return "rpm"
    if tokens & {"arch", "manjaro", "endeavouros", "garuda", "arcolinux", "cachyos", "artix"}:
        return "arch"
    return "unknown"


def detect_env() -> LocalEnv:
    osr = _parse_os_release()
    distro_id = osr.get("ID", "").lower()
    distro_like = osr.get("ID_LIKE", "").lower()
    machine = platform.machine()
    arch = detect_arch(machine)
    tools = {name: bool(shutil.which(name)) for name in ("apt-get", "dpkg", "dnf", "yum", "zypper", "rpm", "pacman", "flatpak", "pkexec", "sudo", "zstd", "tar", "curl", "wget")}
    return LocalEnv(
        arch=arch,
        machine=machine or arch,
        distro_id=distro_id,
        distro_like=distro_like,
        distro_name=osr.get("NAME", "Linux"),
        distro_version=osr.get("VERSION_ID", ""),
        pretty_name=osr.get("PRETTY_NAME", osr.get("NAME", "Linux")),
        family=detect_family(distro_id, distro_like),
        tools=tools,
    )


def client_id() -> str:
    explicit = os.environ.get("LUMEN_CLIENT_ID", "").strip()
    if explicit:
        return explicit[:80]
    try:
        user = getpass.getuser()
    except Exception:  # noqa: BLE001
        user = "user"
    host = socket.gethostname() or "linux"
    return f"{user}@{host}"[:80]


def is_kind_available(kind: str, env: LocalEnv) -> bool:
    if kind == "deb":
        return bool(env.tools.get("apt-get") or env.tools.get("dpkg"))
    if kind == "rpm":
        return bool(env.tools.get("dnf") or env.tools.get("yum") or env.tools.get("zypper") or env.tools.get("rpm"))
    if kind == "pkg":
        return bool(env.tools.get("pacman"))
    if kind == "flatpak":
        return bool(env.tools.get("flatpak"))
    if kind in ("appimage", "archive"):
        return True
    return False


def format_preferences(env: LocalEnv) -> list[str]:
    base = {
        "debian": ["deb", "flatpak", "appimage", "archive"],
        "rpm": ["rpm", "flatpak", "appimage", "archive"],
        "arch": ["pkg", "flatpak", "appimage", "archive"],
        "unknown": ["flatpak", "appimage", "archive", "deb", "rpm"],
    }[env.family]
    return [k for k in base if is_kind_available(k, env)]


def missing_tool_hint(kind: str, env: LocalEnv) -> str:
    if kind == "flatpak":
        return ("本机未安装 flatpak，无法安装 Flatpak 资源。\n"
                "  可先安装：Ubuntu/Debian `sudo apt install flatpak`，Fedora `sudo dnf install flatpak`，Arch `sudo pacman -S flatpak`。")
    if kind == "deb":
        return "本机未检测到 apt-get 或 dpkg，无法安装 DEB 包。"
    if kind == "rpm":
        return "本机未检测到 dnf、yum、zypper 或 rpm，无法安装 RPM 包。"
    if kind == "pkg":
        return "本机未检测到 pacman，无法安装 Arch 软件包。"
    return f"当前系统不支持安装 {KIND_LABELS.get(kind, kind)} 资源。"


# ─────────────────────────────── resource scoring ───────────────────────────────
def _name_score(resource: dict[str, Any], env: LocalEnv, arch_pref: str) -> int:
    kind = resource.get("kind", "")
    name = resource.get("name", "").lower()
    score = 0
    arch = resource.get("arch", "any")
    if arch == arch_pref:
        score += 80
    elif arch == "any":
        score += 22 if kind == "flatpak" else 8
    else:
        score -= 40

    # Prefer the exact distribution/version build when the upstream ships several.
    ver = env.distro_version.lower()
    distro = env.distro_id.lower()
    name_compact = re.sub(r"[^a-z0-9.]", "", name)
    if kind in ("deb", "rpm"):
        matched_distro = False
        if distro and distro in name:
            matched_distro = True
            score += 12
            if ver and ver in name:
                score += 30
        if distro == "ubuntu" and "debian" in name:
            score += 8
        if distro == "debian" and "debian" in name:
            matched_distro = True
            score += 12
            if ver and ver in name:
                score += 25
        if "ubuntu" in name and distro and distro != "ubuntu":
            score -= 6
        if "debian" in name and distro == "fedora":
            score -= 6
        if not matched_distro:
            # Generic packages that carry no distro hint are usually a safe universal pick.
            if not any(tag in name for tag in ("ubuntu", "debian", "centos", "el8", "el9", "suse", "fc")):
                score += 3

    if any(tag in name for tag in ("sciter", "unsigned", "debug", "symbol", "nightly")):
        score -= 45
    if kind == "archive":
        if "musl" in name:
            score += 7
        if "no-web" in name:
            score -= 30
    if kind == "appimage" and name.endswith(".appimage"):
        score += 2
    # Popular assets within the same format win ties.
    try:
        score += min(5, int(resource.get("download_count") or 0) // 5000)
    except (TypeError, ValueError):
        pass
    return score


def choose_resource(resources: list[dict[str, Any]], env: LocalEnv, fmt: Optional[str] = None,
                    arch: Optional[str] = None, resource_id: Optional[int] = None) -> tuple[dict[str, Any], str]:
    """Pick the best installable resource for this machine.

    Preference: native package for the running distribution, then Flatpak (when
    installed), AppImage, and finally a self-contained archive. All choices are
    filtered by architecture first.
    """
    if not resources:
        raise SelectionError("该应用最新版本暂时没有可用的下载资源，请稍后在资源管理器中重试同步。")
    by_id = {int(r["id"]): r for r in resources if r.get("id") is not None}

    if resource_id is not None:
        resource = by_id.get(int(resource_id))
        if resource is None:
            ids = "、".join(str(i) for i in sorted(by_id))
            raise SelectionError(f"该应用没有 ID 为 {resource_id} 的资源（可用 ID：{ids}）。")
        if resource.get("kind") == "flatpak" and not env.tools.get("flatpak"):
            raise SelectionError(missing_tool_hint("flatpak", env))
        arch_note = ""
        if resource.get("arch") not in (arch or env.arch, "any"):
            arch_note = f"；注意：该资源架构为 {resource['arch']}，与本机 {env.arch} 不同"
        return resource, f"按资源 ID {resource_id} 指定{arch_note}"

    arch_pref = arch or env.arch
    if fmt:
        if fmt not in KIND_LABELS:
            raise SelectionError(f"不支持的格式：{fmt}（可选：{', '.join(KIND_LABELS)}）")
        if not is_kind_available(fmt, env):
            raise SelectionError(missing_tool_hint(fmt, env))
        kinds = [fmt]
    else:
        kinds = format_preferences(env)
        if arch_pref not in ("amd64", "arm64", "armhf"):
            # Unknown architecture: do not guess native binaries.
            kinds = [k for k in kinds if k != "deb" and k != "rpm" and k != "pkg"]
        if not kinds:
            kinds = ["appimage", "archive"]

    scored: list[tuple[int, int, dict[str, Any]]] = []
    available_kinds: set[str] = set()
    for idx, resource in enumerate(resources):
        kind = resource.get("kind", "")
        available_kinds.add(kind)
        if kind not in kinds:
            continue
        r_arch = resource.get("arch", "any")
        if r_arch not in (arch_pref, "any"):
            continue
        if kind == "flatpak" and not env.tools.get("flatpak"):
            continue
        # Avoid unknown-architecture non-universal files unless nothing else exists.
        score = (len(kinds) - kinds.index(kind)) * 100 + _name_score(resource, env, arch_pref)
        scored.append((score, -idx, resource))

    if not scored:
        # Build a helpful message that lists what is actually available.
        available = []
        for r in resources:
            label = f"{KIND_LABELS.get(r['kind'], r['kind'])}/{r['arch']}"
            if label not in available:
                available.append(label)
        # If the only candidates were ruled out because a tool is missing
        # (typically flatpak), say so directly instead of blaming the arch.
        blocked: list[str] = []
        for r in resources:
            kind = r.get("kind", "")
            if kind in blocked:
                continue
            if fmt and kind != fmt:
                continue
            if not is_kind_available(kind, env) and r.get("arch", "any") in (arch_pref, "any"):
                blocked.append(kind)
        if blocked:
            hints = "\n".join(missing_tool_hint(kind, env) for kind in blocked)
            raise SelectionError(
                f"{hints}\n"
                f"该应用现有资源：{', '.join(available)}。\n"
                "安装缺失的工具后重试，或用 `lumen show <应用>` 查看全部资源。"
            )
        requested = f"{KIND_LABELS.get(fmt, fmt)} / {arch_pref}" if fmt else f"架构 {arch_pref}"
        raise SelectionError(
            f"没有匹配当前系统（{env.pretty_name} · {ARCH_LABELS.get(arch_pref, arch_pref)}）的 {requested} 资源。\n"
            f"该应用现有资源：{', '.join(available)}。\n"
            "可用 --format 或 --arch 手动指定，或先运行 `lumen show <应用>` 查看全部资源。"
        )

    best_score, _, best = max(scored, key=lambda item: (item[0], item[1]))
    kind_label = KIND_LABELS.get(best["kind"], best["kind"])
    reason = f"按 {env.family_label} 优先 {kind_label}，架构匹配 {ARCH_LABELS.get(arch_pref, arch_pref)}"
    return best, reason


# ─────────────────────────────── download & verify ───────────────────────────────
def safe_filename(name: str, fallback: str = "download.bin") -> str:
    base = Path(str(name or "").replace("\\", "/")).name.strip()
    base = re.sub(r"[\x00-\x1f\x7f]", "", base)
    if base in ("", ".", ".."):
        base = fallback
    return base[:180]


def artifact_path(app: dict[str, Any], resource: dict[str, Any]) -> Path:
    safe_slug = re.sub(r"[^a-z0-9._-]", "-", str(app.get("slug") or "app").lower())
    return cache_dir() / "downloads" / safe_slug / safe_filename(resource.get("name", ""), f"resource-{resource.get('id', 0)}.bin")


def _validate_download_url(url: str) -> None:
    parsed = urllib.parse.urlparse(str(url or ""))
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise DownloadError("下载地址无效（仅支持 http / https 官方链接）。")


def download_resource(server: str, app: dict[str, Any], resource: dict[str, Any]) -> Path:
    """Download the selected resource into the user cache, resuming when possible."""
    url = str(resource.get("url") or "")
    _validate_download_url(url)
    dest = artifact_path(app, resource)
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(dest.parent, 0o700)
    except OSError:
        pass
    part = dest.with_name(dest.name + ".part")
    try:
        expected = int(resource.get("size") or 0)
    except (TypeError, ValueError):
        expected = 0
    filename = dest.name
    is_tty = sys.stdout.isatty()
    started = time.monotonic()
    say(f"↓ 正在下载 {bold(filename)}" + (f"（{human_size(expected)}）" if expected else ""))

    last_error: Optional[Exception] = None
    for attempt in range(2):
        existing = part.stat().st_size if part.exists() else 0
        headers = {"User-Agent": USER_AGENT, "Accept": "*/*"}
        if existing > 0:
            headers["Range"] = f"bytes={existing}-"
            say(dim(f"  发现未完成的下载（{human_size(existing)}），尝试断点续传…"))
        try:
            req = urllib.request.Request(url, headers=headers)
            resp = urllib.request.urlopen(req, timeout=45)
        except urllib.error.HTTPError as exc:
            if exc.code == 416 and existing > 0:
                part.unlink(missing_ok=True)
                continue
            detail = f"HTTP {exc.code} {exc.reason}"
            if exc.code == 403:
                detail += "（链接可能已过期或上游限流）"
            raise DownloadError(f"下载失败：{detail}") from exc
        except (urllib.error.URLError, socket.timeout, TimeoutError, OSError) as exc:
            last_error = exc
            if attempt == 0:
                time.sleep(0.8)
                continue
            raise DownloadError(f"下载失败：{getattr(exc, 'reason', exc)}") from exc

        try:
            with resp:
                code = getattr(resp, "status", resp.getcode())
                if existing > 0 and code == 206:
                    mode = "ab"
                    downloaded = existing
                else:
                    mode = "wb"
                    downloaded = 0
                clen_raw = resp.headers.get("Content-Length")
                try:
                    clen = int(clen_raw) if clen_raw is not None else 0
                except ValueError:
                    clen = 0
                total = expected or (downloaded + clen if clen > 0 else 0)
                last_draw = [0.0]
                speed_mark = [time.monotonic(), downloaded]

                def draw(force: bool = False) -> None:
                    if not is_tty:
                        return
                    now = time.monotonic()
                    if not force and now - last_draw[0] < 0.12:
                        return
                    last_draw[0] = now
                    elapsed = max(now - speed_mark[0], 0.001)
                    speed = (downloaded - speed_mark[1]) / elapsed if now - speed_mark[0] > 0.6 else None
                    if total > 0:
                        pct = min(100.0, downloaded * 100.0 / total)
                        filled = int(22 * pct / 100)
                        bar = "█" * filled + "░" * (22 - filled)
                        line = f"  {bar} {pct:5.1f}%  {human_size(downloaded)} / {human_size(total)}"
                    else:
                        line = f"  ↓ {human_size(downloaded)}"
                    if speed is not None:
                        line += f"  {human_size(speed)}/s"
                    sys.stdout.write("\r" + line + " " * 6)
                    sys.stdout.flush()

                with part.open(mode) as fh:
                    while True:
                        chunk = resp.read(64 * 1024)
                        if not chunk:
                            break
                        fh.write(chunk)
                        downloaded += len(chunk)
                        draw()
                if is_tty:
                    draw(force=True)
                    sys.stdout.write("\n")
                    sys.stdout.flush()
            # A short read without exception would silently truncate; compare against expected size below.
            break
        except (http.client.IncompleteRead, socket.timeout, TimeoutError, ConnectionError, OSError) as exc:
            last_error = exc
            if is_tty:
                sys.stdout.write("\n")
            if attempt == 0:
                say(dim("  网络中断，正在尝试续传…"))
                time.sleep(0.6)
                continue
            raise DownloadError(f"下载中断：{exc}") from exc

    if not part.exists():
        raise DownloadError("下载失败：未收到任何数据。")
    downloaded = part.stat().st_size
    if expected and downloaded != expected:
        if downloaded > expected:
            part.unlink(missing_ok=True)
            raise DownloadError(f"下载文件大小异常：期望 {expected} 字节，实际 {downloaded} 字节，请重试。")
        raise DownloadError(
            f"下载不完整：期望 {expected} 字节，实际 {downloaded} 字节。已保留临时文件，重新运行命令可断点续传。"
        )
    try:
        os.replace(part, dest)
    except OSError as exc:
        raise DownloadError(f"无法保存下载文件：{exc}") from exc
    elapsed = max(time.monotonic() - started, 0.001)
    say(green("✓") + f" 下载完成 {human_size(downloaded)} · {elapsed:.1f}s · {human_size(downloaded / elapsed)}/s")
    log_line(f"downloaded {filename} ({downloaded} bytes) from {url}")
    return dest


def verify_resource(resource: dict[str, Any], artifact: Path) -> None:
    """Check the downloaded file before anything is installed."""
    sha = str(resource.get("sha256") or "").strip().lower()
    source = str(resource.get("checksum_source") or "none")
    if sha:
        say("… 正在校验 SHA-256")
        digest = hashlib.sha256()
        with artifact.open("rb") as fh:
            for chunk in iter(lambda: fh.read(256 * 1024), b""):
                digest.update(chunk)
        actual = digest.hexdigest()
        if actual != sha:
            try:
                artifact.unlink()
            except OSError:
                pass
            raise VerificationError(
                "SHA-256 校验失败：下载文件与上游摘要不一致，可能已损坏或被篡改，已删除该文件。\n"
                f"  期望 {sha}\n  实际 {actual}"
            )
        say(green("✓") + f" SHA-256 校验通过（{sha[:12]}…{sha[-6:]}）")
        return
    if source in ("flatpak-gpg", "gpg"):
        say("• Flatpak 资源不含独立摘要；安装时由 Flatpak 校验 Flathub 仓库的 GPG 签名")
        return
    say(yellow("! 上游未提供校验摘要，跳过完整性校验"))


# ─────────────────────────────── installation helpers ───────────────────────────────
def privilege_prefix(env: LocalEnv, soft: bool = False) -> list[str]:
    if os.geteuid() == 0:
        return []
    if env.tools.get("pkexec") and (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")) and os.environ.get("LUMEN_NO_PKEXEC") is None:
        return ["pkexec"]
    if env.tools.get("sudo"):
        return ["sudo"]
    if soft:
        return ["sudo"]
    raise PrivilegeError("需要管理员权限，但本机没有可用的 sudo 或 pkexec。请以 root 身份重新运行此命令。")


def package_manager_command(kind: str, artifact: Path, env: LocalEnv) -> tuple[list[str], str]:
    """Return ([command, ...], note) for native package formats."""
    if kind == "deb":
        if env.tools.get("apt-get"):
            return ["env", "DEBIAN_FRONTEND=noninteractive", "apt-get", "install", "-y", str(artifact)], "使用 apt-get 安装并自动补齐依赖"
        if env.tools.get("dpkg"):
            return ["dpkg", "-i", str(artifact)], "使用 dpkg 安装（不会自动补齐依赖）"
        raise InstallError(missing_tool_hint("deb", env))
    if kind == "rpm":
        if env.tools.get("dnf"):
            return ["dnf", "install", "-y", str(artifact)], "使用 dnf 安装并自动补齐依赖"
        if env.tools.get("yum"):
            return ["yum", "install", "-y", str(artifact)], "使用 yum 安装并自动补齐依赖"
        if env.tools.get("zypper"):
            return ["zypper", "--non-interactive", "install", str(artifact)], "使用 zypper 安装并自动补齐依赖"
        if env.tools.get("rpm"):
            return ["rpm", "-Uvh", str(artifact)], "使用 rpm 安装（不会自动补齐依赖）"
        raise InstallError(missing_tool_hint("rpm", env))
    if kind == "pkg":
        if env.tools.get("pacman"):
            return ["pacman", "-U", "--noconfirm", str(artifact)], "使用 pacman 安装"
        raise InstallError(missing_tool_hint("pkg", env))
    raise InstallError(f"{KIND_LABELS.get(kind, kind)} 不使用系统包管理器")


def _format_cmd(cmd: Iterable[str]) -> str:
    return " ".join(shlex.quote(str(part)) for part in cmd)


def run_command(cmd: list[str], env: Optional[dict[str, str]] = None, what: str = "命令") -> None:
    say(dim("→ 执行：") + cyan(_format_cmd(cmd)))
    sys.stdout.flush()
    try:
        proc = subprocess.run(cmd, env=env)
    except FileNotFoundError as exc:
        raise InstallError(f"找不到可执行文件 {cmd[0]}，可能尚未安装。") from exc
    except PermissionError as exc:
        raise InstallError(f"没有权限执行 {cmd[0]}：{exc}") from exc
    if proc.returncode != 0:
        raise InstallError(f"{what}执行失败（退出码 {proc.returncode}）。")


def _desktop_quote(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"').replace("`", "\\`").replace("$", "\\$") + '"'


def fetch_icon(server: str, app: dict[str, Any]) -> Optional[Path]:
    icon_path = str(app.get("icon") or "")
    if not icon_path.startswith("/"):
        return None
    url = server + icon_path
    try:
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "image/*"})
        with _open_url(req, timeout=12) as resp:
            data = resp.read(2 * 1024 * 1024)
            ctype = (resp.headers.get("Content-Type") or "").lower()
        if not data:
            return None
        ext = "svg" if "svg" in ctype else "png"
        target = data_dir() / "icons" / "hicolor" / "128x128" / "apps" / f"lumen-{app['slug']}.{ext}"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        # Clean up an icon in the other format from an earlier install.
        other = target.with_suffix(".png" if ext == "svg" else ".svg")
        if other.exists():
            try:
                other.unlink()
            except OSError:
                pass
        return target
    except Exception:  # noqa: BLE001 - icons are optional polish
        return None


def write_desktop_entry(server: str, app: dict[str, Any], exec_path: Path, terminal: bool = False) -> Path:
    apps_dir = data_dir() / "applications"
    apps_dir.mkdir(parents=True, exist_ok=True)
    icon_path = fetch_icon(server, app)
    lines = [
        "[Desktop Entry]",
        "Type=Application",
        "Version=1.0",
        f"Name={app.get('name') or app.get('slug')}",
        f"Comment={app.get('summary') or ''}",
        f"Exec={_desktop_quote(str(exec_path))}",
    ]
    if icon_path is not None:
        lines.append(f"Icon={icon_path}")
    lines.extend([
        f"Terminal={'true' if terminal else 'false'}",
        f"Categories={CATEGORY_MAP.get(str(app.get('category', '')), 'Utility;')}",
        "StartupNotify=false",
        f"X-Lumen-Slug={app.get('slug', '')}",
        f"X-Lumen-Version={app.get('version', '')}",
    ])
    target = apps_dir / f"lumen-{app['slug']}.desktop"
    tmp = target.with_name(target.name + ".tmp")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.chmod(tmp, 0o644)
    os.replace(tmp, target)
    updater = shutil.which("update-desktop-database")
    if updater:
        try:
            subprocess.run([updater, str(apps_dir)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10, check=False)
        except Exception:  # noqa: BLE001
            pass
    return target


# ─────────────────────────────── desktop launcher ───────────────────────────────
def _lumen_exec_desktop() -> str:
    """Return the Exec= command that re-opens this client's `app` command."""
    raw = sys.argv[0] if sys.argv else ""
    candidate = Path(raw).expanduser()
    if raw and not candidate.is_absolute():
        found = shutil.which(raw)
        if found:
            candidate = Path(found)
    if raw and candidate.is_file():
        if os.access(candidate, os.X_OK):
            return _desktop_quote(str(candidate.resolve()))
        return f"{_desktop_quote(sys.executable)} {_desktop_quote(str(candidate.resolve()))}"
    found = shutil.which("lumen")
    if found:
        return _desktop_quote(found)
    return f"{_desktop_quote(sys.executable)} {_desktop_quote(str(Path(__file__).resolve()))}"


def write_app_launcher(server: str) -> Path:
    """Create an application-menu entry that opens Lumen in its own app window."""
    icon_path = data_dir() / "icons" / "hicolor" / "scalable" / "apps" / f"{APP_LAUNCHER_NAME}.svg"
    icon_path.parent.mkdir(parents=True, exist_ok=True)
    icon_path.write_text(APP_ICON_SVG, encoding="utf-8")
    apps_dir = data_dir() / "applications"
    apps_dir.mkdir(parents=True, exist_ok=True)
    lines = [
        "[Desktop Entry]",
        "Type=Application",
        "Version=1.0",
        "Name=Lumen 应用商店",
        "Name[en]=Lumen Store",
        "Comment=Linux 应用商店：实时同步最新安装包与下载资源",
        f"Exec={_lumen_exec_desktop()} app --server {_desktop_quote(server)}",
        f"Icon={icon_path}",
        "Terminal=false",
        "Categories=Utility;PackageManager;",
        "StartupNotify=true",
        "StartupWMClass=LumenStore",
        f"X-Lumen-Server={server}",
    ]
    target = apps_dir / f"{APP_LAUNCHER_NAME}.desktop"
    tmp = target.with_name(target.name + ".tmp")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.chmod(tmp, 0o644)
    os.replace(tmp, target)
    updater = shutil.which("update-desktop-database")
    if updater:
        try:
            subprocess.run([updater, str(apps_dir)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10, check=False)
        except Exception:  # noqa: BLE001
            pass
    return target


def remove_app_launcher() -> list[Path]:
    removed: list[Path] = []
    for path in (
        data_dir() / "applications" / f"{APP_LAUNCHER_NAME}.desktop",
        data_dir() / "icons" / "hicolor" / "scalable" / "apps" / f"{APP_LAUNCHER_NAME}.svg",
    ):
        try:
            path.unlink()
            removed.append(path)
        except FileNotFoundError:
            pass
        except OSError:
            pass
    return removed


def find_app_browser(override: str = "") -> Optional[str]:
    if override:
        found = shutil.which(override) or (override if Path(override).is_file() else "")
        if not found:
            raise LumenError(f"找不到指定的浏览器：{override}")
        return found
    for name in APP_BROWSERS:
        found = shutil.which(name)
        if found:
            return found
    return None


# ─────────────────────────────── archive installation ───────────────────────────────
EXCLUDED_BIN_DIRS = {"lib", "lib64", "lib32", "share", "doc", "docs", "man", "include", "resources", "locales", "locale", "node_modules", "__pycache__"}
NON_BINARY_SUFFIXES = (".so", ".a", ".o", ".h", ".hpp", ".py", ".pyc", ".pyo", ".txt", ".md", ".json", ".yml", ".yaml", ".png", ".svg", ".jpg", ".jpeg", ".gif", ".ico", ".desktop", ".pak", ".bin.dat", ".dat", ".icns", ".map", ".dll", ".dylib")


def _is_probably_executable_file(path: Path) -> bool:
    if not path.is_file() or path.is_symlink():
        return False
    try:
        if not os.access(path, os.X_OK):
            return False
        with path.open("rb") as fh:
            magic = fh.read(4)
    except OSError:
        return False
    return magic == b"\x7fELF" or magic[:2] == b"#!"


def _desktop_exec_names(root: Path) -> set[str]:
    names: set[str] = set()
    for desktop in root.rglob("*.desktop"):
        try:
            text = desktop.read_text(encoding="utf-8", errors="replace")[:8000]
        except OSError:
            continue
        for line in text.splitlines():
            if not line.startswith("Exec="):
                continue
            raw = line[5:].strip()
            try:
                parts = shlex.split(raw)
            except ValueError:
                parts = raw.split()
            for part in parts:
                if part.startswith("-") or part.startswith("%") or "=" in part:
                    continue
                names.add(Path(part).name.lower())
                break
            break
    return names


def find_archive_executable(root: Path, app: dict[str, Any]) -> Path:
    slug = re.sub(r"[^a-z0-9]", "", str(app.get("slug") or "").lower())
    name_clean = re.sub(r"[^a-z0-9]", "", str(app.get("name") or "").lower())
    desktop_names = _desktop_exec_names(root)
    candidates: list[tuple[int, int, str, Path]] = []
    for path in root.rglob("*"):
        try:
            rel = path.relative_to(root)
        except ValueError:
            continue
        if any(part.startswith(".") for part in rel.parts):
            continue
        dirs = [part.lower() for part in rel.parts[:-1]]
        if any(part in EXCLUDED_BIN_DIRS for part in dirs):
            continue
        lower_name = path.name.lower()
        if lower_name.endswith(NON_BINARY_SUFFIXES) or ".so." in lower_name:
            continue
        if not _is_probably_executable_file(path):
            continue
        # Skip helper/CPU-feature binaries that ship alongside the real application.
        if any(tag in lower_name for tag in ("sandbox", "crashpad", "chrome_crash", "helper", "ffmpeg", "vk_swiftshader")):
            continue
        compact = re.sub(r"[^a-z0-9]", "", lower_name)
        score = 0
        depth = len(rel.parts)
        if depth == 1:
            score += 26
        elif depth == 2 and rel.parts[0].lower() in ("bin", "app", "usr"):
            score += 30
        score -= max(0, depth - 2) * 3
        try:
            with path.open("rb") as fh:
                magic = fh.read(4)
        except OSError:
            magic = b""
        if magic == b"\x7fELF":
            score += 30
        if lower_name in desktop_names:
            score += 55
        if slug and (slug in compact or compact in slug):
            score += 38
        if name_clean and (name_clean in compact or compact in name_clean):
            score += 22
        if lower_name.endswith(".sh"):
            score -= 14
        # Typical main binary names for catalog apps, as a final tie-breaker.
        if lower_name in ("nvim", "zed", "codium", "obsidian", "ollama", "hx", "zellij", "lazygit", "localsend_app", "appflowy"):
            score += 18
        candidates.append((score, -depth, lower_name, path))
    if not candidates:
        raise InstallError("归档包中没有找到可执行文件，无法自动安装。你可以手动下载后解压使用。")
    candidates.sort(key=lambda item: (item[0], item[1], item[2]), reverse=True)
    return candidates[0][3]


def extract_archive_safely(archive: Path, dest: Path) -> None:
    lower = archive.name.lower()
    if lower.endswith(".tar.zst"):
        tar_bin = shutil.which("tar")
        zstd_bin = shutil.which("zstd")
        if not tar_bin or not zstd_bin:
            raise InstallError("该归档为 .tar.zst 格式，需要系统提供 tar 与 zstd 命令（Ubuntu/Debian: sudo apt install zstd）。")
        try:
            names_proc = subprocess.run(f"{shlex.quote(zstd_bin)} -dc {shlex.quote(str(archive))} | {shlex.quote(tar_bin)} -tf -", shell=True, capture_output=True, text=True, timeout=120)
        except (OSError, subprocess.SubprocessError) as exc:
            raise InstallError(f"无法读取归档目录：{exc}") from exc
        if names_proc.returncode != 0:
            raise InstallError("无法列出 .tar.zst 归档内容，文件可能已损坏。")
        for member in names_proc.stdout.splitlines():
            norm = member.strip()
            if norm.startswith("/") or ".." in Path(norm).parts:
                raise InstallError("归档中包含不安全的路径，已拒绝解压。")
        cmd = f"{shlex.quote(zstd_bin)} -dc {shlex.quote(str(archive))} | {shlex.quote(tar_bin)} -xf - -C {shlex.quote(str(dest))} --no-same-owner --no-same-permissions"
        result = subprocess.run(cmd, shell=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=600)
        if result.returncode != 0:
            raise InstallError(f"解压 .tar.zst 归档失败：{(result.stderr or '').strip()[:240]}")
        return
    if lower.endswith((".zip",)):
        raise InstallError("暂不支持直接安装 zip 归档，请选择 DEB、RPM、AppImage 或 tar 归档。")
    try:
        with tarfile.open(archive, "r:*") as tf:
            if hasattr(tarfile, "data_filter"):
                tf.extractall(path=dest, filter="data")
            else:  # pragma: no cover - Python < 3.12 fallback
                base = dest.resolve()
                for member in tf.getmembers():
                    target = (dest / member.name).resolve()
                    if base != target and base not in target.parents:
                        raise InstallError("归档中包含不安全的路径，已拒绝解压。")
                    if member.issym() or member.islnk():
                        link_target = (target.parent / member.linkname).resolve()
                        if base not in link_target.parents and link_target != base:
                            raise InstallError("归档中包含指向外部的符号链接，已拒绝解压。")
                tf.extractall(path=dest)
    except InstallError:
        raise
    except (tarfile.TarError, EOFError, OSError) as exc:
        raise InstallError(f"解压归档失败：{exc}") from exc


def _backup_and_move(tree: Path, target: Path, staging: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    backup: Optional[Path] = None
    if target.exists() or target.is_symlink():
        backup = staging / "previous"
        try:
            os.replace(target, backup)
        except OSError as exc:
            raise InstallError(f"无法替换已安装的旧版本：{exc}") from exc
    try:
        tree.replace(target)
    except OSError as exc:
        if backup is not None and backup.exists():
            try:
                os.replace(backup, target)
            except OSError:
                pass
        raise InstallError(f"写入安装目录失败：{exc}") from exc


def install_archive(server: str, env: LocalEnv, app: dict[str, Any], artifact: Path) -> tuple[str, Path, str]:
    """Extract to ~/.local/opt/lumen/<slug>, link the binary and add a menu entry."""
    slug = str(app["slug"])
    opt_parent = home_dir() / ".local" / "opt" / "lumen"
    opt_parent.mkdir(parents=True, exist_ok=True)
    bin_dir = home_dir() / ".local" / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    target = opt_parent / slug
    staging = Path(tempfile.mkdtemp(prefix=f".{slug}-stage-", dir=str(opt_parent)))
    try:
        tree = staging / "tree"
        tree.mkdir()
        say("… 正在解压归档")
        extract_archive_safely(artifact, tree)
        entries = [entry for entry in tree.iterdir() if entry.name != "__MACOSX"]
        root = entries[0] if len(entries) == 1 and entries[0].is_dir() else tree
        exe = find_archive_executable(root, app)
        exe_rel = exe.relative_to(root)
        _backup_and_move(root, target, staging)
        installed_exe = target / exe_rel
        if not installed_exe.exists():
            raise InstallError("安装后的可执行文件缺失，请重试。")
        try:
            os.chmod(installed_exe, os.stat(installed_exe).st_mode | 0o755)
        except OSError:
            pass

        # Link into ~/.local/bin without clobbering unrelated user binaries.
        desired = exe.name
        link = bin_dir / desired
        our_tree = (opt_parent.resolve())
        if link.exists() or link.is_symlink():
            replace_ok = False
            try:
                if link.is_symlink():
                    resolved = link.resolve()
                    replace_ok = our_tree == resolved or our_tree in resolved.parents
                elif link.is_file():
                    replace_ok = our_tree in link.resolve().parents
            except OSError:
                replace_ok = False
            if not replace_ok:
                for fallback in (slug, f"{slug}-lumen"):
                    alt = bin_dir / fallback
                    if not alt.exists() and not alt.is_symlink():
                        link = alt
                        break
                else:
                    raise InstallError(f"无法在 {bin_dir} 中创建启动链接：{desired}、{slug} 均已被占用。")
        tmp_link = link.with_name(link.name + f".tmp-{os.getpid()}")
        try:
            os.symlink(str(installed_exe), str(tmp_link))
            os.replace(tmp_link, link)
        except OSError as exc:
            try:
                tmp_link.unlink(missing_ok=True)
            except OSError:
                pass
            raise InstallError(f"创建启动链接失败：{exc}") from exc

        terminal = desired.lower() in TERMINAL_APPS or slug in TERMINAL_APPS
        desktop = write_desktop_entry(server, app, link, terminal=terminal)
        try:
            os.chmod(opt_parent, 0o755)
        except OSError:
            pass
        invoke = link.name
        say(green("✓") + f" 已解压并安装到 {target}")
        say(green("✓") + f" 启动命令：{bold(invoke)}（链接：{link}）")
        say(green("✓") + f" 已创建应用菜单入口：{desktop.name}")
        in_path = str(bin_dir) in os.environ.get("PATH", "").split(os.pathsep)
        if not in_path:
            warn(yellow(f"提示：{bin_dir} 不在 PATH 中，重新打开终端或将其加入 PATH 后即可直接运行 {invoke}。"))
        return (f"归档应用已安装到 {target}", link, invoke)
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def install_appimage(server: str, env: LocalEnv, app: dict[str, Any], artifact: Path) -> tuple[str, Path, str]:
    slug = str(app["slug"])
    bin_dir = home_dir() / ".local" / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    target = bin_dir / f"{slug}.AppImage"
    tmp = target.with_name(target.name + f".new-{os.getpid()}")
    try:
        shutil.copyfile(artifact, tmp)
        os.chmod(tmp, 0o755)
        os.replace(tmp, target)
    except OSError as exc:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise InstallError(f"写入 AppImage 失败：{exc}") from exc
    desktop = write_desktop_entry(server, app, target, terminal=False)
    say(green("✓") + f" AppImage 已安装到 {target}")
    say(green("✓") + f" 已创建应用菜单入口：{desktop.name}")
    return (f"AppImage 已安装到 {target}", target, target.name)


def perform_install(server: str, env: LocalEnv, app: dict[str, Any], resource: dict[str, Any], artifact: Path) -> tuple[str, str, str]:
    """Install the verified artifact. Returns (summary, location, invoke_hint)."""
    kind = resource.get("kind", "")
    slug = str(app.get("slug", ""))
    if kind in ("deb", "rpm", "pkg"):
        pkg_cmd, note = package_manager_command(kind, artifact, env)
        say(dim(f"• {note}"))
        prefix = privilege_prefix(env)
        cmd = prefix + pkg_cmd
        run_command(cmd, what=f"{KIND_LABELS.get(kind, kind)} 安装")
        say(green("✓") + f" {app.get('name', slug)} 已通过系统包管理器安装")
        return (f"{KIND_LABELS.get(kind, kind)} 安装完成", "系统软件包", "")
    if kind == "flatpak":
        if not env.tools.get("flatpak"):
            raise InstallError(missing_tool_hint("flatpak", env))
        cmd = ["flatpak", "install", "--user", "--noninteractive", "--from", str(artifact)]
        run_command(cmd, what="Flatpak 安装")
        app_id = str(resource.get("name", "")).replace(".flatpakref", "")
        ref_url = FLATHUB_REF_URL.format(app_id=app_id)
        say(green("✓") + f" {app.get('name', app_id)} 已通过 Flatpak 安装到用户空间")
        say(dim(f"• 应用标识：{app_id} · 参考地址：{ref_url}"))
        return (f"Flatpak 安装完成（{app_id}）", "Flatpak 用户空间", app_id)
    if kind == "appimage":
        summary, location, _ = install_appimage(server, env, app, artifact)
        return (summary, str(location), location.name)
    if kind == "archive":
        summary, location, invoke = install_archive(server, env, app, artifact)
        return (summary, str(location), invoke)
    raise InstallError(f"暂不支持自动安装 {kind} 类型的资源。")


def describe_plan(server: str, env: LocalEnv, app: dict[str, Any], resource: dict[str, Any], artifact: Path) -> list[tuple[str, str]]:
    """Human readable plan used by --dry-run (never executes anything)."""
    kind = resource.get("kind", "")
    slug = str(app.get("slug", ""))
    checksum = "SHA-256 " + f"{resource['sha256'][:16]}…" if resource.get("sha256") else (
        "安装时由 Flatpak 校验仓库 GPG 签名" if resource.get("checksum_source") == "flatpak-gpg" else "上游未提供校验摘要"
    )
    rows: list[tuple[str, str]] = [
        ("应用", f"{app.get('name')} {app.get('version') or ''} · {app.get('source_name') or app.get('source') or ''}"),
        ("资源", f"{resource.get('name')}（{KIND_LABELS.get(kind, kind)} · {ARCH_LABELS.get(resource.get('arch'), resource.get('arch'))} · {human_size(resource.get('size') or 0) if resource.get('size') else '按需下载'}）"),
        ("校验", checksum),
        ("下载到", str(artifact)),
    ]
    if kind in ("deb", "rpm", "pkg"):
        try:
            pkg_cmd, note = package_manager_command(kind, artifact, env)
            prefix = privilege_prefix(env, soft=True)
        except InstallError as exc:
            rows.append(("安装方式", f"当前不可用：{exc}"))
            return rows
        rows.append(("安装方式", _format_cmd(prefix + pkg_cmd)))
        rows.append(("说明", note + "；需要管理员权限，可能提示输入密码"))
    elif kind == "flatpak":
        rows.append(("安装方式", _format_cmd(["flatpak", "install", "--user", "--noninteractive", "--from", str(artifact)])))
        rows.append(("说明", "安装到当前用户的 Flatpak 空间（--user），无需管理员权限；由 Flatpak 校验签名"))
    elif kind == "appimage":
        rows.append(("安装方式", f"复制到 ~/.local/bin/{slug}.AppImage 并设为可执行，同时创建应用菜单入口"))
        rows.append(("说明", "用户级安装，无需管理员权限"))
    elif kind == "archive":
        rows.append(("安装方式", f"解压到 ~/.local/opt/lumen/{slug}，可执行文件链接到 ~/.local/bin，并创建应用菜单入口"))
        rows.append(("说明", "用户级安装，无需管理员权限；归档格式 .tar.zst 需要本机提供 zstd"))
    else:
        rows.append(("安装方式", "暂不支持自动安装"))
    return rows


# ─────────────────────────────── commands ───────────────────────────────
def _print_table_header() -> None:
    width = min(max(96, shutil.get_terminal_size((112, 24)).columns), 132)
    fixed = (14, 13, 8, 10)
    rest = max(30, width - sum(fixed) - 5)
    say("  ".join([
        bold(pad("SLUG", fixed[0])), bold(pad("VERSION", fixed[1])), bold(pad("SOURCE", fixed[2])),
        bold(pad("CATEGORY", fixed[3])), bold("应用 / 简介"),
    ]))
    say(dim("─" * min(width, 120)))


def _print_app_table(payload: dict[str, Any], limit: int) -> None:
    items = payload.get("items") or []
    total = int(payload.get("total") or 0)
    width = min(max(96, shutil.get_terminal_size((112, 24)).columns), 132)
    fixed = (14, 13, 8, 10)
    rest = max(30, width - sum(fixed) - 5)
    source_short = {"github": "GitHub", "flathub": "Flathub"}
    say(f"共 {bold(str(total))} 款应用" + (f"，当前显示 {len(items)} 款" if total > len(items) else ""))
    say("")
    _print_table_header()
    for app in items:
        version = str(app.get("version") or "—")
        src = source_short.get(app.get("source", ""), str(app.get("source") or ""))
        name_summary = f"{app.get('name', '')} — {app.get('summary', '')}"
        row = "  ".join([
            pad(dtruncate(str(app.get("slug") or ""), fixed[0]), fixed[0]),
            pad(dtruncate(version, fixed[1]), fixed[1]),
            pad(dtruncate(src, fixed[2]), fixed[2]),
            pad(dtruncate(str(app.get("category") or ""), fixed[3]), fixed[3]),
            dtruncate(name_summary, rest),
        ])
        say(row)
    if items:
        say("")
        say(dim("使用 `lumen show <slug>` 查看资源，`lumen install <slug>` 下载并安装。"))


def cmd_list(args: argparse.Namespace) -> int:
    server = resolve_server(args.server)
    payload = api_get(server, "/api/apps", {
        "sort": args.sort, "limit": args.limit, "category": None if args.category in (None, "", "全部") else args.category, "source": args.source,
    })
    if args.json:
        say(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0
    say(bold("Lumen Store") + dim(f" · {server}"))
    _print_app_table(payload, args.limit)
    return 0


def cmd_search(args: argparse.Namespace) -> int:
    server = resolve_server(args.server)
    keyword = " ".join(args.keyword).strip()
    payload = api_get(server, "/api/apps", {"q": keyword, "limit": args.limit, "sort": "featured"})
    if args.json:
        say(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0
    say(bold("Lumen Store") + dim(f" · 搜索 “{keyword}”"))
    if not payload.get("items"):
        say("")
        say(f"没有找到与 “{keyword}” 匹配的应用。")
        say(dim(f"试试更短的关键词或运行 `lumen list` 浏览全部应用；也可以 `lumen websearch {keyword}` 去全网搜索并自动收录。"))
        return 0
    _print_app_table(payload, args.limit)
    return 0


WEB_STATUS_TEXT = {
    "pending": "排队中", "searching": "全网搜索中", "exists": "平台已收录", "imported": "已收录进资源库",
    "candidates": "待确认", "not_found": "未找到", "failed": "搜索失败", "dismissed": "已忽略",
}


def _wait_websearch(server: str, search_id: int, timeout: float = 90.0) -> dict[str, Any]:
    """Poll a web-search record until the background worker finishes searching / importing."""
    seen: Optional[str] = None
    deadline = time.time() + timeout
    record: dict[str, Any] = {"id": search_id, "status": "pending"}
    while time.time() < deadline:
        record = api_get(server, f"/api/websearch/{search_id}")["search"]
        status = record.get("status") or ""
        if status != seen:
            seen = status
            label = WEB_STATUS_TEXT.get(status, status)
            detail = record.get("message") or ""
            say(dim(f"  [{label}] {detail}" if detail else f"  [{label}]"))
        if status not in ("pending", "searching"):
            return record
        time.sleep(1.0)
    return record


def _print_websearch_result(record: dict[str, Any], args: argparse.Namespace) -> int:
    if args.json:
        say(json.dumps(record, ensure_ascii=False, indent=2))
        status = record.get("status") or ""
        return 0 if status in ("exists", "imported", "candidates") else 1
    status = record.get("status") or ""
    label = WEB_STATUS_TEXT.get(status, status)
    sid = record.get("id")
    say("")
    say(bold(f"全网搜索 #{sid} · {record.get('query')}") + "  " + cyan(label))
    if record.get("message"):
        say("  " + str(record["message"]))
    slug = record.get("resolved_slug")
    if status in ("exists", "imported") and slug:
        name = record.get("resolved_name") or slug
        say("")
        say(green(f"✓ {label}：{name}") + dim(f"（{slug}）"))
        say(f"  安装到本机：{bold('lumen install ' + slug)}")
        say(f"  预览安装计划：{dim('lumen install ' + slug + ' --dry-run')}")
        return 0
    candidates = record.get("candidates") or []
    if status in ("candidates", "not_found") and candidates:
        say("")
        say(bold(f"候选项目（{len(candidates)}）"))
        for i, c in enumerate(candidates):
            src = c.get("source") or ""
            src_label = "Flathub" if src == "flathub" else ("GitHub" if src == "github" else src)
            meta = [src_label, str(c.get("ref") or "")]
            if c.get("stars"):
                meta.append(f"★{c['stars']}")
            if src == "github":
                kinds = " / ".join(str(k).upper() for k in (c.get("asset_kinds") or [])) or "无"
                meta.append(f"Linux 包：{kinds}" if c.get("has_linux_assets") else "未发现 Linux 包")
            score = int(round(float(c.get("score") or 0) * 100))
            say(f"  {i}. {bold(str(c.get('name') or c.get('ref')))}  {dim(' · '.join(meta))}  {dim(f'匹配 {score}%')}")
            if c.get("summary"):
                say(dim("     " + dtruncate(str(c["summary"]), 88)))
        say("")
        say(f"  确认导入：{bold(f'lumen websearch --resolve {sid} --pick <序号>')}")
        say(dim(f"  都不是？用直链导入：lumen websearch --resolve {sid} --url <GitHub/Flathub/安装包链接>"))
        return 0
    if status in ("not_found", "failed"):
        say("")
        say(dim(f"  补充链接后重试：lumen websearch --resolve {sid} --url <GitHub 仓库 / Flathub 页面 / 安装包直链>"))
        say(dim(f"  或重新搜索：lumen websearch --retry {sid}"))
        return 1
    if status in ("pending", "searching"):
        say(dim(f"  仍在处理中，稍后查看：lumen websearch --status {sid}"))
        return 0
    return 0


def cmd_websearch(args: argparse.Namespace) -> int:
    server = resolve_server(args.server)
    if args.list:
        payload = api_get(server, "/api/websearch", {"limit": 50})
        if args.json:
            say(json.dumps(payload, ensure_ascii=False, indent=2))
            return 0
        stats = payload.get("stats") or {}
        items = payload.get("items") or []
        say(bold("全网搜索记录") + dim(f" · {server} · 共 {stats.get('total', len(items))} 条，已收录 {stats.get('imported', 0) + stats.get('exists', 0)}，待处理 {stats.get('open', 0)}"))
        if not items:
            say("")
            say("还没有搜索记录。运行 `lumen websearch <软件名>` 触发第一条全网搜索。")
            return 0
        say("")
        say("  " + "  ".join([bold(pad("ID", 5)), bold(pad("状态", 14)), pad("搜索内容", 26), bold("结果")]))
        for w in items:
            label = WEB_STATUS_TEXT.get(w.get("status") or "", str(w.get("status") or ""))
            result = w.get("resolved_slug") or ""
            if not result and w.get("candidates"):
                result = f"{len(w['candidates'])} 个候选"
            say("  " + "  ".join([
                pad(f"#{w.get('id')}", 5), pad(label, 14), pad(dtruncate(str(w.get("query") or ""), 24), 26),
                result or dim("—"),
            ]))
        return 0
    if args.dismiss is not None:
        api_request(server, f"/api/websearch/{int(args.dismiss)}/dismiss", method="POST", payload={})
        say(green(f"✓ 已忽略搜索记录 #{args.dismiss}"))
        return 0
    if args.resolve is not None:
        search_id = int(args.resolve)
        body: dict[str, Any] = {"candidate_index": int(args.pick or 0)}
        if args.url:
            body = {"url": args.url}
        api_request(server, f"/api/websearch/{search_id}/resolve", method="POST", payload=body)
        say(dim("正在导入并同步最新资源…"))
        record = _wait_websearch(server, search_id, timeout=float(args.timeout))
        return _print_websearch_result(record, args)
    if args.retry is not None:
        search_id = int(args.retry)
        api_request(server, f"/api/websearch/{search_id}/retry", method="POST", payload={})
        record = _wait_websearch(server, search_id, timeout=float(args.timeout))
        return _print_websearch_result(record, args)
    if args.status is not None:
        record = api_get(server, f"/api/websearch/{int(args.status)}")["search"]
        if not args.no_wait and record.get("status") in ("pending", "searching"):
            record = _wait_websearch(server, int(args.status), timeout=float(args.timeout))
        return _print_websearch_result(record, args)
    query = " ".join(args.keyword).strip()
    if not query:
        warn(red("✗ 请填写要搜索的软件名称，例如：lumen websearch Zotero"))
        say(dim("  也可以：lumen websearch --list 查看搜索记录"))
        return 2
    payload = {"query": query, "url": args.url or "", "note": args.note or "", "client_id": client_id()}
    res = api_request(server, "/api/websearch", method="POST", payload=payload)
    if args.json and args.no_wait:
        say(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    record = res.get("search") or {}
    if res.get("message"):
        say(dim(str(res["message"])))
    if args.no_wait:
        sid = record.get("id")
        say(f"搜索编号 #{sid}，稍后查看：lumen websearch --status {sid}")
        return 0
    if not record.get("id"):
        warn(red("✗ 服务端未返回搜索编号"))
        return 1
    record = _wait_websearch(server, int(record["id"]), timeout=float(args.timeout))
    return _print_websearch_result(record, args)


def cmd_app(args: argparse.Namespace) -> int:
    server = resolve_server(args.server)
    if args.remove_launcher:
        removed = remove_app_launcher()
        if removed:
            say(green("✓ 已移除 Lumen 桌面入口"))
        else:
            say(dim("没有找到已安装的 Lumen 桌面入口。"))
        return 0
    if args.install_launcher:
        target = write_app_launcher(server)
        say(green(f"✓ 已安装桌面入口：{target}"))
        say(dim("  之后在应用菜单里搜索「Lumen 应用商店」即可打开，无需再记域名。"))
        say(dim(f"  服务地址：{server}"))
        return 0
    if args.print_url:
        say(server)
        return 0
    has_display = bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))
    if not args.browser and not has_display:
        say(dim("当前没有图形环境，可在浏览器打开：") + bold(server))
        say(dim("在有桌面的机器上运行 `lumen app` 会用独立窗口打开；`lumen app --install-launcher` 可添加到应用菜单。"))
        return 0
    browser = find_app_browser(args.browser or "")
    if browser:
        try:
            subprocess.Popen(
                [browser, f"--app={server}", "--class=LumenStore"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
            )
        except OSError as exc:
            raise LumenError(f"无法启动浏览器：{exc}") from None
        say(green("✓ 已打开 Lumen 桌面窗口") + dim(f"（{server}）"))
        return 0
    opener = shutil.which("xdg-open")
    if opener and has_display:
        try:
            subprocess.Popen([opener, server], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        except OSError as exc:
            raise LumenError(f"无法打开浏览器：{exc}") from None
        say(green("✓ 已在默认浏览器打开") + dim(f"（{server}）"))
        say(dim("提示：安装 Chrome / Chromium 后可用独立窗口打开；或运行 `lumen app --install-launcher` 添加到应用菜单。"))
        return 0
    say(dim("没有找到可用的浏览器，请手动打开：") + bold(server))
    return 0


def cmd_show(args: argparse.Namespace) -> int:
    server = resolve_server(args.server)
    data = api_get(server, f"/api/apps/{urllib.parse.quote(args.slug, safe='')}")
    if args.json:
        say(json.dumps(data, ensure_ascii=False, indent=2))
        return 0
    app = data["app"]
    resources = data.get("resources") or []
    say("")
    say(bold(f"{app.get('name')}") + "  " + cyan(f"v{app.get('version') or '—'}"))
    say(app.get("summary") or "")
    say("")
    if app.get("description"):
        say(app["description"])
        say("")
    meta_rows = [
        ("开发者", app.get("publisher") or "—"),
        ("分类", app.get("category") or "—"),
        ("许可", app.get("license") or "—"),
        ("来源", f"{app.get('source_name') or app.get('source')} · {app.get('source_ref') or ''}"),
        ("发布时间", str(app.get("published_at") or "—")[:10]),
        ("官网", app.get("homepage") or "—"),
    ]
    for label, value in meta_rows:
        say(f"  {dim(pad(label, 10))} {value}")
    say("")
    say(bold(f"下载资源（{len(resources)}）"))
    if not resources:
        say("  该版本暂无可用资源。")
    else:
        widths = (10, 10, 8, 12)
        say("  " + "  ".join([
            bold(pad("格式", widths[0])), bold(pad("架构", widths[1])), bold(pad("大小", widths[2])),
            bold(pad("校验", widths[3])), bold("文件名 / ID"),
        ]))
        for res in resources:
            kind = res.get("kind", "")
            verify = "SHA-256" if res.get("verification") == "sha256" else ("GPG 签名" if res.get("verification") == "signed" else "未提供")
            size = human_size(res.get("size") or 0) if res.get("size") else "按需下载"
            filename = dtruncate(str(res.get("name") or ""), 46)
            say("  " + "  ".join([
                pad(KIND_LABELS.get(kind, kind), widths[0]),
                pad(ARCH_LABELS.get(res.get("arch"), str(res.get("arch"))), widths[1]),
                pad(size, widths[2]),
                pad(verify, widths[3]),
                f"{filename}  {dim(f'#{res.get('id')}')}",
            ]))
        say("")
        say(dim(f"指定资源安装：lumen install {app.get('slug')} --resource <ID>"))
    notes = (app.get("release_notes") or "").strip()
    if notes:
        say("")
        say(bold("版本说明"))
        for line in notes.splitlines()[:24]:
            say("  " + line[:150])
        if len(notes.splitlines()) > 24:
            say(dim("  …（完整说明请查看发布页面）"))
    say("")
    say(bold("安装") + f"  lumen install {app.get('slug')}    " + dim(f"（预览：lumen install {app.get('slug')} --dry-run）"))
    return 0


def cmd_install(args: argparse.Namespace) -> int:
    server = resolve_server(args.server)
    env = detect_env()
    try:
        data = api_get(server, f"/api/apps/{urllib.parse.quote(args.slug, safe='')}")
    except ApiError as exc:
        if "未找到" in str(exc):
            warn(red(f"✗ {exc}"))
            say(dim(f"  目录里还没有这款软件？可以触发全网搜索，找到后自动收录：{bold('lumen websearch ' + args.slug)}"))
            return 1
        raise
    app = data["app"]
    resources = data.get("resources") or []
    resource, reason = choose_resource(resources, env, fmt=args.format, arch=args.arch, resource_id=args.resource)
    kind = resource.get("kind", "")
    artifact = artifact_path(app, resource)

    say("")
    say(bold(f"{app.get('name')}") + f" {cyan('v' + str(app.get('version') or '—'))}  "
        + dim(f"· {app.get('source_name') or app.get('source')} · {app.get('category') or ''}"))
    say(f"  {dim('本机')}   {env.os_text} · {env.family_label}")
    say(f"  {dim('选择')}   {bold(str(resource.get('name')))}"
        + f"  {KIND_LABELS.get(kind, kind)} · {ARCH_LABELS.get(resource.get('arch'), resource.get('arch'))} · "
        + (human_size(resource.get("size") or 0) if resource.get("size") else "按需下载"))
    say(f"  {dim('原因')}   {reason}")
    say("")

    if args.dry_run:
        say(bold("安装计划（--dry-run，不下载、不修改系统）"))
        for label, value in describe_plan(server, env, app, resource, artifact):
            say(f"  {dim(pad(label, 10))} {value}")
        say("")
        say(dim("确认无误后去掉 --dry-run 再运行一次即可自动安装。"))
        return 0

    def event(status: str, message: str) -> dict[str, Any]:
        return {
            "client_id": client_id(), "client_os": env.os_text, "app_slug": app.get("slug", ""),
            "app_name": app.get("name", ""), "version": app.get("version") or "",
            "resource_name": resource.get("name", ""), "kind": kind, "action": "install",
            "status": status, "message": message[:500],
        }

    try:
        artifact = download_resource(server, app, resource)
        verify_resource(resource, artifact)
        summary, location, invoke = perform_install(server, env, app, resource, artifact)
        # Cache is only a staging area; the installed copy lives elsewhere.
        try:
            artifact.unlink()
        except OSError:
            pass
        reported = report_event(server, event("success", summary))
        say("")
        say(bold(green(f"✓ {app.get('name')} 安装完成")))
        if invoke:
            say(f"  启动方式：{bold(invoke)}" + (f"    {dim('（如提示找不到命令，请重新打开终端或检查 ~/.local/bin 是否在 PATH 中）')}" if kind in ("appimage", "archive") else ""))
        say(f"  安装结果：{location}")
        say(f"  下载缓存：已清理下载的临时安装包")
        if reported:
            say(dim("  已把本次安装结果上报到 Lumen 的「同步与安装动态」。"))
        else:
            say(dim("  提示：安装结果未能上报到服务端（不影响本机使用）。"))
        log_line(f"install success slug={app.get('slug')} version={app.get('version')} resource={resource.get('name')} kind={kind}")
        return 0
    except KeyboardInterrupt:
        report_event(server, event("failed", "用户中断安装"))
        say("")
        warn(yellow("已取消安装。未完成的下载保留在缓存中，重新运行可断点续传。"))
        return 130
    except LumenError as exc:
        report_event(server, event("failed", str(exc)))
        say("")
        warn(red(f"✗ 安装失败：{exc}"))
        log_line(f"install failed slug={app.get('slug')} error={str(exc)[:200]}")
        return 1
    except Exception as exc:  # noqa: BLE001 - keep CLI friendly; traceback behind LUMEN_DEBUG
        report_event(server, event("failed", f"{type(exc).__name__}: {exc}"))
        say("")
        warn(red(f"✗ 安装失败：{type(exc).__name__}: {exc}"))
        if os.environ.get("LUMEN_DEBUG") == "1":
            import traceback
            traceback.print_exc()
        log_line(f"install unexpected error slug={app.get('slug')} error={type(exc).__name__}: {exc}")
        return 1


def cmd_doctor(args: argparse.Namespace) -> int:
    server = resolve_server(args.server)
    env = detect_env()
    online = False
    status: dict[str, Any] = {}
    error_text = ""
    try:
        status = api_get(server, "/api/status")
        online = True
    except LumenError as exc:
        error_text = str(exc)
    prefs = format_preferences(env)
    tools_line = "  ".join(
        f"{name} {'✓' if env.tools.get(name) else '–'}"
        for name in ("apt-get", "dpkg", "dnf", "yum", "zypper", "rpm", "pacman", "flatpak", "pkexec", "sudo", "zstd")
    )
    data = {
        "client_version": VERSION, "server": server, "online": online, "status": status if online else None,
        "local": {"os": env.os_text, "family": env.family, "arch": env.arch, "machine": env.machine,
                  "tools": env.tools, "preferred_formats": prefs},
        "paths": {"cache": str(cache_dir()), "config": str(config_dir()), "data": str(data_dir()), "log": str(log_file())},
        "client_id": client_id(),
    }
    if args.json:
        say(json.dumps(data, ensure_ascii=False, indent=2))
        return 0
    say("")
    say(bold("Lumen 客户端诊断"))
    say(f"  {dim(pad('客户端', 10))} v{VERSION} · {client_id()}")
    say(f"  {dim(pad('服务器', 10))} {server}")
    if online:
        counts = status.get("counts") or {}
        sync = status.get("sync") or {}
        say(f"  {dim(pad('连接', 10))} {green('✓ 在线')} · {status.get('name', 'Lumen Store')} v{status.get('version', '?')} · "
            f"{counts.get('apps', 0)} 个应用 / {counts.get('resources', 0)} 个资源")
        say(f"  {dim(pad('同步状态', 10))} {'正在同步' if sync.get('running') else '空闲'}"
            + (f" · 下次自动同步：{sync.get('next_sync_at')}" if sync.get('next_sync_at') else ""))
    else:
        say(f"  {dim(pad('连接', 10))} {red('✗ 离线')} · {error_text}")
    say(f"  {dim(pad('本机系统', 10))} {env.os_text} · {env.family_label}（{env.machine} → {env.arch}）")
    say(f"  {dim(pad('可用工具', 10))} {tools_line}")
    say(f"  {dim(pad('优先格式', 10))} {' → '.join(KIND_LABELS.get(k, k) for k in prefs) or '无'}")
    say(f"  {dim(pad('缓存目录', 10))} {cache_dir()}")
    say(f"  {dim(pad('配置目录', 10))} {config_dir()}")
    say(f"  {dim(pad('日志文件', 10))} {log_file()}")
    hints: list[str] = []
    if not online:
        hints.append("无法连接服务：请检查服务是否启动、地址是否正确，或用 `--server URL` 指定地址。")
    if not env.tools.get("flatpak"):
        hints.append("未安装 flatpak：Flathub 应用暂时不会出现在自动选择中；安装 flatpak 后可自动启用。")
    if env.family == "debian" and env.tools.get("apt-get"):
        hints.append("Debian/Ubuntu 系统：将优先选择 DEB 安装包，并通过 apt-get 自动补齐依赖。")
    if env.tools.get("pkexec") is None and env.tools.get("sudo") is None and os.geteuid() != 0:
        hints.append("未找到 sudo 或 pkexec：系统级安装包需要以 root 身份运行 lumen。")
    if hints:
        say("")
        for hint in hints:
            say(f"  {yellow('提示')} {hint}")
    say("")
    return 0


def _sync_summary(last: dict[str, Any]) -> None:
    if not last:
        say("  尚无同步记录。")
        return
    status = last.get("status", "?")
    status_text = {"ok": green("成功"), "partial": yellow("部分成功"), "error": red("失败"), "aborted": yellow("已中止"), "running": "进行中"}.get(status, status)
    say(f"  同步结果：{status_text} · 检查 {last.get('apps_ok', 0) + last.get('apps_failed', 0)} 个应用"
        f"（成功 {last.get('apps_ok', 0)}，失败 {last.get('apps_failed', 0)}）· 耗时 {max(0, last.get('duration_ms', 0)) / 1000:.1f}s")
    say(f"  资源库：{last.get('resources_total', 0)} 个当前资源 · 首次收录 {last.get('new_apps', 0)} 个应用 · 新版本 {last.get('new_releases', 0)} 个")
    for err in (last.get("errors") or [])[:5]:
        say(f"  {yellow('!')} {err.get('name', err.get('slug', '上游'))}：{err.get('message', '未知错误')}")
    if len(last.get("errors") or []) > 5:
        say(dim(f"  …另有 {len(last.get('errors') or []) - 5} 个错误，请在管理端「同步与安装动态」查看。"))


def cmd_sync(args: argparse.Namespace) -> int:
    server = resolve_server(args.server)
    token = args.token or os.environ.get("LUMEN_ADMIN_TOKEN") or None
    result = api_request(server, "/api/sync", method="POST", payload={"trigger": "manual"}, token=token)
    say(f"→ {result.get('message', '同步任务已提交')}")
    if not args.wait:
        return 0
    is_tty = sys.stdout.isatty()
    last_line = ""
    while True:
        status = api_get(server, "/api/status")
        sync = status.get("sync") or {}
        if sync.get("running"):
            progress = sync.get("progress") or {}
            line = f"  同步中 {progress.get('done', 0)}/{progress.get('total', '?')} 个应用…"
            if is_tty:
                sys.stdout.write("\r" + line + " " * 6)
                sys.stdout.flush()
            elif line != last_line:
                say(line)
            last_line = line
            time.sleep(1.2)
            continue
        if is_tty and last_line:
            sys.stdout.write("\r" + " " * 60 + "\r")
            sys.stdout.flush()
        last = status.get("last_sync") or {}
        _sync_summary(last)
        st = last.get("status")
        return 0 if st == "ok" else (2 if st == "partial" else 1)


# ─────────────────────────────── argument parsing ───────────────────────────────
def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--server", metavar="URL", default=None, help="Lumen 服务地址（默认读取 LUMEN_SERVER 或已保存配置）")

    parser = argparse.ArgumentParser(
        prog="lumen",
        description="Lumen Store — Linux 软件下载、校验与自动安装客户端",
        epilog="示例：\n  lumen list\n  lumen search browser\n  lumen show obsidian\n  lumen install obsidian --dry-run\n  lumen install obsidian\n  lumen websearch Zotero\n  lumen websearch --list\n  lumen app\n  lumen app --install-launcher\n  lumen doctor\n  lumen sync --wait",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--version", action="version", version=f"lumen {VERSION}")
    sub = parser.add_subparsers(dest="command", metavar="<命令>", title="可用命令")

    p_list = sub.add_parser("list", parents=[common], help="列出资源库中的应用")
    p_list.add_argument("--category", default=None, help="按分类筛选，例如 开发工具")
    p_list.add_argument("--source", choices=["github", "flathub", "vendor", "direct"], default=None, help="按软件源筛选")
    p_list.add_argument("--sort", choices=["featured", "updated", "popular", "name"], default="featured", help="排序方式（默认精选优先）")
    p_list.add_argument("--limit", type=int, default=24, help="最多显示多少条（默认 24，最大 100）")
    p_list.add_argument("--json", action="store_true", help="输出 JSON")
    p_list.set_defaults(func=cmd_list)

    p_search = sub.add_parser("search", parents=[common], help="按关键词搜索应用")
    p_search.add_argument("keyword", nargs="+", help="应用名称、简介或分类关键词")
    p_search.add_argument("--limit", type=int, default=20, help="最多显示多少条（默认 20）")
    p_search.add_argument("--json", action="store_true", help="输出 JSON")
    p_search.set_defaults(func=cmd_search)

    p_show = sub.add_parser("show", parents=[common], help="查看应用详情、版本说明与全部下载资源")
    p_show.add_argument("slug", help="应用标识，例如 obsidian（可用 lumen list 查看）")
    p_show.add_argument("--json", action="store_true", help="输出 JSON")
    p_show.set_defaults(func=cmd_show)

    p_install = sub.add_parser("install", parents=[common], help="下载、校验并安装应用")
    p_install.add_argument("slug", help="应用标识，例如 obsidian")
    p_install.add_argument("--format", choices=list(KIND_LABELS), default=None, help="强制指定资源格式（默认按系统自动选择）")
    p_install.add_argument("--arch", choices=["amd64", "arm64", "armhf"], default=None, help="强制指定目标架构（默认本机架构）")
    p_install.add_argument("--resource", type=int, default=None, metavar="ID", help="安装指定 ID 的资源（lumen show 可查看 ID）")
    p_install.add_argument("--dry-run", action="store_true", help="只展示安装计划，不下载、不修改系统")
    p_install.add_argument("--yes", "-y", action="store_true", help="兼容参数：不进行确认提示（默认即直接安装）")
    p_install.set_defaults(func=cmd_install)

    p_doctor = sub.add_parser("doctor", parents=[common], help="检查本机环境、可用安装工具与服务连通性")
    p_doctor.add_argument("--json", action="store_true", help="输出 JSON")
    p_doctor.set_defaults(func=cmd_doctor)

    p_sync = sub.add_parser("sync", parents=[common], help="手动触发服务端立即同步最新版本与资源")
    p_sync.add_argument("--token", default=None, help="管理令牌（服务端设置 LUMEN_ADMIN_TOKEN 时需要）")
    p_sync.add_argument("--wait", action="store_true", help="等待同步完成后输出摘要")
    p_sync.set_defaults(func=cmd_sync)

    p_ws = sub.add_parser("websearch", parents=[common], help="全网搜索：目录里没有的软件，去 GitHub / Flathub 搜索并自动导入")
    p_ws.add_argument("keyword", nargs="*", help="软件名称或描述，例如 Zotero、飞书")
    p_ws.add_argument("--url", default=None, help="可选：GitHub 仓库 / Flathub 页面 / 安装包直链")
    p_ws.add_argument("--note", default=None, help="可选：备注（版本、用途等）")
    p_ws.add_argument("--list", action="store_true", help="查看全部搜索记录")
    p_ws.add_argument("--status", type=int, default=None, metavar="ID", help="查看某条搜索的处理结果")
    p_ws.add_argument("--retry", type=int, default=None, metavar="ID", help="重新搜索")
    p_ws.add_argument("--resolve", type=int, default=None, metavar="ID", help="确认并导入某条搜索的候选")
    p_ws.add_argument("--pick", type=int, default=0, metavar="N", help="配合 --resolve：选择候选序号（默认 0）")
    p_ws.add_argument("--dismiss", type=int, default=None, metavar="ID", help="忽略某条搜索记录")
    p_ws.add_argument("--timeout", type=float, default=90.0, metavar="SEC", help="等待搜索 / 导入的最长秒数（默认 90）")
    p_ws.add_argument("--no-wait", action="store_true", help="提交后立即返回，不等待搜索结果")
    p_ws.add_argument("--json", action="store_true", help="输出 JSON")
    p_ws.set_defaults(func=cmd_websearch)

    p_app = sub.add_parser("app", parents=[common], help="桌面客户端：用独立应用窗口打开 Lumen，并可添加到应用菜单（不用记域名）")
    p_app.add_argument("--install-launcher", action="store_true", help="写入 ~/.local/share/applications/lumen-store.desktop 与图标，应用菜单可直接打开")
    p_app.add_argument("--remove-launcher", action="store_true", help="移除已安装的桌面入口与图标")
    p_app.add_argument("--print-url", action="store_true", help="只打印将要打开的地址，不启动窗口")
    p_app.add_argument("--browser", default=None, metavar="CMD", help="指定用于打开窗口的 Chrome/Chromium 系浏览器")
    p_app.set_defaults(func=cmd_app)

    return parser


def main(argv: Optional[list[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "command", None):
        parser.print_help()
        return 0
    try:
        return int(args.func(args) or 0)
    except ApiError as exc:
        warn(red(f"✗ {exc}"))
        warn(dim("  请检查服务是否运行，或运行 `lumen doctor` 排查。"))
        return 1
    except LumenError as exc:
        warn(red(f"✗ {exc}"))
        return 1
    except KeyboardInterrupt:
        say("")
        warn(yellow("已取消。"))
        return 130
    except BrokenPipeError:
        return 0


if __name__ == "__main__":
    sys.exit(main())
