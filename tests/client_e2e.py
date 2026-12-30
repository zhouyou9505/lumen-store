#!/usr/bin/env python3
"""End-to-end checks for the Lumen Linux client (no external network needed).

Spins up:
  1. a local fixture HTTP server that serves real tar.gz / AppImage artifacts
     with Range support (and records requests);
  2. an isolated Lumen Store server (own data dir + free port);
  3. an isolated $HOME per scenario so nothing touches the real machine.

Run from the project root:  python3 tests/client_e2e.py
"""
from __future__ import annotations

import hashlib
import http.server
import io
import json
import os
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLIENT = ROOT / "client" / "lumen.py"
ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")

PASS = 0
FAIL = 0
FAILURES: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ✓ {name}")
    else:
        FAIL += 1
        FAILURES.append(f"{name}: {detail}")
        print(f"  ✗ {name}" + (f"\n      {detail}" if detail else ""))


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def clean(text: str) -> str:
    return ANSI_RE.sub("", text)


_DIRECT = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def http_json(url: str, timeout: float = 5.0) -> dict:
    with _DIRECT.open(url, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


# ───────────────────────────── fixture artifacts ─────────────────────────────
def make_tar_gz(path: Path, entries: dict[str, tuple[bytes, int]]) -> None:
    """entries: arcname -> (content bytes, mode)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(path, "w:gz") as tf:
        for name, (content, mode) in entries.items():
            info = tarfile.TarInfo(name)
            info.size = len(content)
            info.mode = mode
            info.mtime = int(time.time())
            tf.addfile(info, io.BytesIO(content))


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def script(body: str) -> bytes:
    return f"#!/bin/sh\n{body}\n".encode()


class FixtureServer:
    def __init__(self, root: Path):
        self.root = root
        self.requests: list[dict] = []
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):  # silence
                pass

            def do_GET(self):
                name = self.path.split("?", 1)[0].lstrip("/")
                target = (outer.root / name).resolve()
                if outer.root.resolve() not in target.parents and target != outer.root.resolve():
                    self.send_response(403)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                if not target.is_file():
                    outer.requests.append({"path": self.path, "range": self.headers.get("Range")})
                    self.send_response(404)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                data = target.read_bytes()
                total = len(data)
                rng = self.headers.get("Range")
                outer.requests.append({"path": self.path, "range": rng})
                start = 0
                status = 200
                if rng and rng.startswith("bytes="):
                    spec = rng[6:].split(",")[0].strip()
                    a, _, b = spec.partition("-")
                    if a == "" and b:
                        start = max(0, total - int(b))
                    elif a:
                        start = int(a)
                    if start >= total:
                        self.send_response(416)
                        self.send_header("Content-Range", f"bytes */{total}")
                        self.send_header("Content-Length", "0")
                        self.end_headers()
                        return
                    status = 206
                body = data[start:]
                self.send_response(status)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Accept-Ranges", "bytes")
                if status == 206:
                    self.send_header("Content-Range", f"bytes {start}-{total - 1}/{total}")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def url(self, name: str) -> str:
        return f"http://127.0.0.1:{self.port}/{name}"

    def stop(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()


# ───────────────────────────── database fixtures ─────────────────────────────
def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def add_app(db_path: Path, slug: str, name: str, version: str, resources: list[dict],
            summary: str = "测试应用", category: str = "测试工具", terminal: bool = False) -> int:
    con = sqlite3.connect(str(db_path))
    con.execute("PRAGMA foreign_keys = ON")
    now = now_iso()
    cur = con.execute(
        "INSERT INTO apps (slug, name, summary, description, homepage, category, source, source_ref, "
        "publisher, license, accent, featured, latest_version, latest_tag, latest_release_url, "
        "latest_published_at, release_notes, installs_total, sync_status, last_synced_at, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, 'https://example.invalid/demo', ?, 'github', 'demo/demo', 'Demo Publisher', "
        "'MIT', '#3D5AFE', 0, ?, ?, ?, ?, '本地联调夹具', 0, 'ok', ?, ?, ?)",
        (slug, name, summary, f"{name} 联调测试应用。", category, version, f"v{version}",
         f"https://example.invalid/releases/v{version}", now, now, now, now),
    )
    app_id = int(cur.lastrowid)
    rel = con.execute(
        "INSERT INTO releases (app_id, version, name, tag, release_url, published_at, notes, is_current, fetched_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?)",
        (app_id, version, f"{name} {version}", f"v{version}", f"https://example.invalid/releases/v{version}", now, "夹具版本", now),
    )
    release_id = int(rel.lastrowid)
    for r in resources:
        con.execute(
            "INSERT INTO resources (app_id, release_id, version, name, kind, arch, url, size, sha256, "
            "checksum_source, status, download_count, is_current, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'ready', 0, 1, ?, ?)",
            (app_id, release_id, version, r["name"], r["kind"], r.get("arch", "amd64"), r["url"],
             r.get("size", 0), r.get("sha256"), r.get("checksum_source", "github-digest" if r.get("sha256") else "none"),
             now, now),
        )
    con.commit()
    con.close()
    return app_id


def bump_app(db_path: Path, slug: str, version: str, resources: list[dict], drop_old_resources: bool = True) -> None:
    con = sqlite3.connect(str(db_path))
    row = con.execute("SELECT id, latest_version FROM apps WHERE slug = ?", (slug,)).fetchone()
    app_id, old_version = int(row[0]), row[1]
    now = now_iso()
    con.execute("UPDATE releases SET is_current = 0 WHERE app_id = ?", (app_id,))
    rel = con.execute(
        "INSERT INTO releases (app_id, version, name, tag, release_url, published_at, notes, is_current, fetched_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?)",
        (app_id, version, f"{slug} {version}", f"v{version}", f"https://example.invalid/releases/v{version}", now, "夹具升级版本", now),
    )
    release_id = int(rel.lastrowid)
    if drop_old_resources:
        con.execute("UPDATE resources SET is_current = 0 WHERE app_id = ?", (app_id,))
    for r in resources:
        con.execute(
            "INSERT INTO resources (app_id, release_id, version, name, kind, arch, url, size, sha256, "
            "checksum_source, status, download_count, is_current, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'ready', 0, 1, ?, ?)",
            (app_id, release_id, version, r["name"], r["kind"], r.get("arch", "amd64"), r["url"],
             r.get("size", 0), r.get("sha256"), r.get("checksum_source", "github-digest" if r.get("sha256") else "none"),
             now, now),
        )
    con.execute("UPDATE apps SET previous_version = ?, latest_version = ?, latest_tag = ?, updated_at = ? WHERE id = ?",
                (old_version, version, f"v{version}", now, app_id))
    con.commit()
    con.close()


# ───────────────────────────── client runner ─────────────────────────────
class Scenario:
    def __init__(self, name: str, base: Path, server_url: str, bin_dir: Path | None = None):
        self.home = base / name
        self.home.mkdir(parents=True, exist_ok=True)
        self.server_url = server_url
        self.env = os.environ.copy()
        for key in ("DISPLAY", "WAYLAND_DISPLAY", "XDG_CURRENT_DESKTOP"):
            self.env.pop(key, None)
        self.env.update({
            "HOME": str(self.home),
            "XDG_CONFIG_HOME": str(self.home / ".config"),
            "XDG_CACHE_HOME": str(self.home / ".cache"),
            "XDG_DATA_HOME": str(self.home / ".local" / "share"),
            "LUMEN_SERVER": server_url,
            "NO_COLOR": "1",
        })
        if bin_dir is not None:
            self.env["PATH"] = f"{bin_dir}:{self.env.get('PATH', '')}"

    def run(self, *args: str, timeout: float = 90) -> subprocess.CompletedProcess:
        proc = subprocess.run(
            [sys.executable, str(CLIENT), *args], env=self.env, cwd=str(self.home),
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=timeout,
        )
        return proc

    @property
    def cache_downloads(self) -> Path:
        return self.home / ".cache" / "lumen" / "downloads"

    @property
    def opt_dir(self) -> Path:
        return self.home / ".local" / "opt" / "lumen"

    @property
    def bin_dir(self) -> Path:
        return self.home / ".local" / "bin"

    @property
    def apps_dir(self) -> Path:
        return self.home / ".local" / "share" / "applications"


def run_shell(cmd: list[str], cwd: Path, timeout: float = 15) -> tuple[int, str]:
    proc = subprocess.run(cmd, cwd=str(cwd), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=timeout)
    return proc.returncode, proc.stdout.strip()


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="lumen-client-e2e-"))
    fixture_dir = tmp / "fixtures"
    fixture_dir.mkdir()
    lumen_proc: subprocess.Popen | None = None
    fixture: FixtureServer | None = None
    try:
        fixture = FixtureServer(fixture_dir)
        fport = fixture.port

        # ── build artifacts ──
        v1 = fixture_dir / "demoapp-1.0.tar.gz"
        make_tar_gz(v1, {
            "demoapp-1.0/demoapp": (script('echo "demoapp 1.0 ok"'), 0o755),
            "demoapp-1.0/README.txt": (b"demo readme\n", 0o644),
            "demoapp-1.0/lib/libhelper.txt": (b"not a binary\n", 0o644),
        })
        v2 = fixture_dir / "demoapp-2.0.tar.gz"
        make_tar_gz(v2, {
            "demoapp-2.0/demoapp": (script('echo "demoapp 2.0 ok"'), 0o755),
            "demoapp-2.0/README.txt": (b"demo readme v2\n", 0o644),
        })
        v3 = fixture_dir / "demoapp-3.0.tar.gz"
        make_tar_gz(v3, {
            "demoapp-3.0/README.txt": (b"this archive has no executable\n", 0o644),
            "demoapp-3.0/share/notes.txt": (b"nothing to run\n", 0o644),
        })
        arm_bogus = fixture_dir / "demoapp-1.0-arm64.tar.gz"
        make_tar_gz(arm_bogus, {"demoapp-1.0-arm64/demoapp": (script('echo "should never run on amd64"'), 0o755)})
        img = fixture_dir / "demoimg-1.0.AppImage"
        img.write_bytes(script('echo "demoimg appimage ok"'))
        bad = fixture_dir / "demobad-1.0.tar.gz"
        make_tar_gz(bad, {"demobad-1.0/demobad": (script('echo "demobad"'), 0o755)})
        resume = fixture_dir / "demoresume-1.0.tar.gz"
        make_tar_gz(resume, {
            "demoresume-1.0/demoresume": (script('echo "demoresume ok"'), 0o755),
            "demoresume-1.0/data.txt": (os.urandom(180_000), 0o644),
        })
        helper = fixture_dir / "demolib-1.0.tar.gz"
        make_tar_gz(helper, {
            "demolib-1.0/lib/helper": (script('echo "helper should be ignored"'), 0o755),
            "demolib-1.0/bin/demolib": (script('echo "demolib bin ok"'), 0o755),
        })

        # ── start isolated Lumen server ──
        lport = free_port()
        data_dir = tmp / "server-data"
        server_log = (tmp / "server.log").open("w")
        lumen_proc = subprocess.Popen(
            [sys.executable, "-m", "server.main", "--host", "127.0.0.1", "--port", str(lport),
             "--data-dir", str(data_dir), "--no-sync-on-start", "--sync-interval", "3600"],
            cwd=str(ROOT), stdout=server_log, stderr=subprocess.STDOUT,
        )
        base_url = f"http://127.0.0.1:{lport}"
        ready = False
        for _ in range(80):
            try:
                if http_json(f"{base_url}/api/health", 1.0).get("status") == "ok":
                    ready = True
                    break
            except Exception:
                time.sleep(0.15)
        if not ready:
            print((tmp / "server.log").read_text())
            raise RuntimeError("isolated Lumen server did not start")
        db_path = data_dir / "lumen.db"

        print("① 构造本地夹具（归档 / AppImage / 损坏摘要 / 断点续传）")
        add_app(db_path, "demoapp", "Demo App", "1.0", [
            {"name": "demoapp-1.0-arm64.tar.gz", "kind": "archive", "arch": "arm64",
             "url": fixture.url("demoapp-1.0-arm64.tar.gz"), "size": arm_bogus.stat().st_size,
             "sha256": sha256_of(arm_bogus)},
            {"name": "demoapp-1.0.tar.gz", "kind": "archive", "arch": "amd64",
             "url": fixture.url("demoapp-1.0.tar.gz"), "size": v1.stat().st_size, "sha256": sha256_of(v1)},
        ], summary="演示归档安装", category="开发工具")
        add_app(db_path, "demoimg", "Demo Image", "1.0", [
            {"name": "demoimg-1.0.AppImage", "kind": "appimage", "arch": "amd64",
             "url": fixture.url("demoimg-1.0.AppImage"), "size": img.stat().st_size, "sha256": sha256_of(img)},
        ], summary="演示 AppImage 安装")
        add_app(db_path, "demobad", "Demo Bad", "1.0", [
            {"name": "demobad-1.0.tar.gz", "kind": "archive", "arch": "amd64",
             "url": fixture.url("demobad-1.0.tar.gz"), "size": bad.stat().st_size, "sha256": "0" * 64},
        ], summary="摘要错误的安装包")
        add_app(db_path, "demoresume", "Demo Resume", "1.0", [
            {"name": "demoresume-1.0.tar.gz", "kind": "archive", "arch": "amd64",
             "url": fixture.url("demoresume-1.0.tar.gz"), "size": resume.stat().st_size, "sha256": sha256_of(resume)},
        ], summary="断点续传安装包")
        add_app(db_path, "demolib", "Demo Lib", "1.0", [
            {"name": "demolib-1.0.tar.gz", "kind": "archive", "arch": "amd64",
             "url": fixture.url("demolib-1.0.tar.gz"), "size": helper.stat().st_size, "sha256": sha256_of(helper)},
        ], summary="包含 lib 可执行文件的归档")

        detail = http_json(f"{base_url}/api/apps/demoapp")
        check("隔离服务返回夹具应用与资源", detail["app"]["version"] == "1.0" and len(detail["resources"]) == 2,
              str(detail)[:300])

        sc = Scenario("home-main", tmp, base_url)

        # ── doctor / show / list / search ──
        print("\n② 客户端查询命令")
        proc = sc.run("doctor")
        out = clean(proc.stdout + proc.stderr)
        check("doctor 退出码为 0", proc.returncode == 0, out[-400:])
        check("doctor 报告在线并识别本机", "在线" in out and base_url in out and "优先格式" in out, out[-500:])

        proc = sc.run("show", "demoapp")
        out = clean(proc.stdout + proc.stderr)
        check("show 展示应用详情与全部资源", proc.returncode == 0 and "demoapp-1.0.tar.gz" in out
              and "demoapp-1.0-arm64.tar.gz" in out, out[-500:])

        proc = sc.run("list", "--limit", "100")
        out = clean(proc.stdout)
        check("list 包含夹具应用与资源库应用", proc.returncode == 0 and "demoapp" in out and "obsidian" in out,
              out[-400:])

        proc = sc.run("search", "demo")
        out = clean(proc.stdout)
        check("search 命中多个夹具应用", proc.returncode == 0 and "demoapp" in out and "demoimg" in out, out[-400:])

        proc = sc.run("search", "zzz-no-such-app")
        out = clean(proc.stdout)
        check("search 无结果时友好提示", proc.returncode == 0 and "没有找到" in out and "lumen websearch" in out, out[-300:])

        proc = sc.run("websearch", "微信")
        out = clean(proc.stdout + proc.stderr)
        check("websearch 本地已收录软件直接给出安装命令", proc.returncode == 0 and "平台已收录" in out
              and "lumen install wechat" in out, out[-500:])

        proc = sc.run("websearch", "--list")
        out = clean(proc.stdout)
        check("websearch --list 展示搜索记录与状态", proc.returncode == 0 and "微信" in out and "平台已收录" in out, out[-400:])

        proc = sc.run("install", "zzz-no-such-app")
        out = clean(proc.stdout + proc.stderr)
        check("install 未收录应用时提示可以用 websearch", proc.returncode != 0 and "lumen websearch zzz-no-such-app" in out, out[-300:])

        # ── dry-run ──
        print("\n③ 安装计划（--dry-run 不产生任何文件）")
        proc = sc.run("install", "demoapp", "--dry-run")
        out = clean(proc.stdout + proc.stderr)
        check("dry-run 选中 amd64 归档并跳过 arm64 资源",
              proc.returncode == 0 and "demoapp-1.0.tar.gz" in out and "arm64" not in out.split("安装计划")[0],
              out[-600:])
        check("dry-run 列出 SHA-256 校验与安装目录", "SHA-256" in out and "~/.local/opt/lumen/demoapp" in out, out[-500:])
        check("dry-run 未创建安装目录与下载缓存",
              not (sc.opt_dir / "demoapp").exists() and not (sc.cache_downloads / "demoapp").exists(),
              f"{sc.opt_dir} / {sc.cache_downloads}")

        # ── archive install ──
        print("\n④ 归档安装（下载 → SHA-256 校验 → 解压 → 链接 → 菜单入口 → 上报）")
        proc = sc.run("install", "demoapp", "--yes")
        out = clean(proc.stdout + proc.stderr)
        print("    " + "\n    ".join(out.strip().splitlines()[-12:]))
        check("install demoapp 退出码为 0", proc.returncode == 0, out[-800:])
        exe = sc.opt_dir / "demoapp" / "demoapp"
        link = sc.bin_dir / "demoapp"
        desktop = sc.apps_dir / "lumen-demoapp.desktop"
        check("归档解压到 ~/.local/opt/lumen/demoapp", exe.is_file() and os.access(exe, os.X_OK), str(exe))
        check("~/.local/bin/demoapp 为指向安装目录的符号链接",
              link.is_symlink() and link.resolve() == exe.resolve(), f"{link} -> {link.resolve() if link.exists() else 'missing'}")
        rc, run_out = run_shell([str(link)], sc.home)
        check("已安装程序可直接运行并输出 1.0", rc == 0 and run_out == "demoapp 1.0 ok", f"rc={rc} out={run_out!r}")
        check("已生成应用菜单入口", desktop.is_file(), str(desktop))
        desk_text = desktop.read_text(encoding="utf-8") if desktop.is_file() else ""
        check("desktop 入口字段完整（Exec/Name/版本）",
              f'Exec="{link}"' in desk_text and "Name=Demo App" in desk_text and "X-Lumen-Slug=demoapp" in desk_text
              and "X-Lumen-Version=1.0" in desk_text and "Terminal=false" in desk_text, desk_text)
        check("安装完成后清理下载缓存文件",
              not (sc.cache_downloads / "demoapp" / "demoapp-1.0.tar.gz").exists(), str(sc.cache_downloads))
        check("安装过程中校验了 SHA-256", "SHA-256 校验通过" in out, out[-600:])
        check("上游无需求助 arm64 资源（未下载）",
              not any("arm64" in r["path"] for r in fixture.requests), str(fixture.requests))

        act = http_json(f"{base_url}/api/activity?limit=50")
        ev = [e for e in act["installs"] if e["app_slug"] == "demoapp"]
        check("安装成功事件已上报到服务端", any(e["status"] == "success" and e["kind"] == "archive"
              and e["version"] == "1.0" for e in ev), str(ev))
        check("上报包含客户端标识与系统信息", bool(ev and ev[0]["client_id"] and "Ubuntu" in ev[0]["client_os"]),
              str(ev[:1]))

        # ── AppImage install ──
        print("\n⑤ AppImage 安装")
        proc = sc.run("install", "demoimg")
        out = clean(proc.stdout + proc.stderr)
        target = sc.bin_dir / "demoimg.AppImage"
        check("AppImage 安装退出码为 0", proc.returncode == 0, out[-600:])
        check("AppImage 复制到 ~/.local/bin/demoimg.AppImage 且可执行",
              target.is_file() and os.access(target, os.X_OK), str(target))
        rc, run_out = run_shell([str(target)], sc.home)
        check("AppImage 可运行", rc == 0 and run_out == "demoimg appimage ok", f"rc={rc} out={run_out!r}")
        desk = sc.apps_dir / "lumen-demoimg.desktop"
        check("AppImage 生成桌面入口", desk.is_file() and f'Exec="{target}"' in desk.read_text(encoding="utf-8"),
              desk.read_text(encoding="utf-8") if desk.is_file() else "missing")
        act = http_json(f"{base_url}/api/activity?limit=50")
        check("AppImage 安装事件上报为 appimage",
              any(e["app_slug"] == "demoimg" and e["kind"] == "appimage" and e["status"] == "success" for e in act["installs"]),
              str([e for e in act["installs"] if e["app_slug"] == "demoimg"]))

        # ── checksum failure ──
        print("\n⑥ 校验失败保护（摘要不一致必须中止并删除文件）")
        proc = sc.run("install", "demobad")
        out = clean(proc.stdout + proc.stderr)
        check("摘要不一致时安装失败且退出码非 0", proc.returncode != 0 and "SHA-256 校验失败" in out, out[-600:])
        check("校验失败后未产生安装目录或命令链接",
              not (sc.opt_dir / "demobad").exists() and not (sc.bin_dir / "demobad").exists())
        bad_cache = sc.cache_downloads / "demobad"
        leftovers = list(bad_cache.iterdir()) if bad_cache.exists() else []
        check("校验失败后删除被篡改的下载文件", not leftovers, str(leftovers))
        act = http_json(f"{base_url}/api/activity?limit=50")
        failed_ev = [e for e in act["installs"] if e["app_slug"] == "demobad"]
        check("失败事件已上报（含失败原因）", any(e["status"] == "failed" and "SHA-256" in e["message"] for e in failed_ev),
              str(failed_ev))

        # ── resume ──
        print("\n⑦ 断点续传（已有 .part → Range 请求 → 完成校验与安装）")
        payload = resume.read_bytes()
        part_dir = sc.cache_downloads / "demoresume"
        part_dir.mkdir(parents=True, exist_ok=True)
        (part_dir / "demoresume-1.0.tar.gz.part").write_bytes(payload[: len(payload) // 2])
        fixture.requests.clear()
        proc = sc.run("install", "demoresume")
        out = clean(proc.stdout + proc.stderr)
        check("断点续传安装成功", proc.returncode == 0, out[-700:])
        check("输出提示发现未完成下载并续传", "断点续传" in out, out[-500:])
        range_reqs = [r for r in fixture.requests if r["path"].startswith("/demoresume-1.0.tar.gz") and r["range"]]
        check("夹具服务器收到 Range 请求", bool(range_reqs), str(fixture.requests))
        rc, run_out = run_shell([str(sc.bin_dir / "demoresume")], sc.home)
        check("续传后的归档校验通过并正确安装", rc == 0 and run_out == "demoresume ok", f"rc={rc} out={run_out!r}")
        check("续传残留 .part 已清理", not (part_dir / "demoresume-1.0.tar.gz.part").exists(), str(list(part_dir.iterdir())))

        # ── helper in lib/ ignored ──
        print("\n⑧ 归档主程序识别（忽略 lib/help 下的辅助可执行文件）")
        proc = sc.run("install", "demolib")
        out = clean(proc.stdout + proc.stderr)
        check("demolib 安装成功", proc.returncode == 0, out[-600:])
        chosen = sc.bin_dir / "demolib"
        if not chosen.exists():
            chosen = sc.bin_dir / "demolib-lumen"
        rc, run_out = run_shell([str(chosen)], sc.home) if chosen.exists() else (1, "")
        check("选中的主程序为 bin/demolib 而非 lib/helper", run_out == "demolib bin ok", f"run={run_out!r} out={out[-400:]}")

        # ── upgrade ──
        print("\n⑨ 覆盖升级到 2.0（替换旧版本并清理暂存目录）")
        bump_app(db_path, "demoapp", "2.0", [
            {"name": "demoapp-2.0.tar.gz", "kind": "archive", "arch": "amd64",
             "url": fixture.url("demoapp-2.0.tar.gz"), "size": v2.stat().st_size, "sha256": sha256_of(v2)},
        ])
        proc = sc.run("install", "demoapp")
        out = clean(proc.stdout + proc.stderr)
        check("升级安装退出码为 0", proc.returncode == 0, out[-700:])
        rc, run_out = run_shell([str(link)], sc.home)
        check("升级后运行的是 2.0 版本", rc == 0 and run_out == "demoapp 2.0 ok", f"rc={rc} out={run_out!r}")
        opt_entries = sorted(p.name for p in sc.opt_dir.iterdir())
        check("安装目录没有残留暂存/备份目录", "demoapp" in opt_entries and all(not name.startswith(".") for name in opt_entries),
              str(opt_entries))
        desk_text = desktop.read_text(encoding="utf-8")
        check("桌面入口版本更新为 2.0", "X-Lumen-Version=2.0" in desk_text, desk_text)
        check("旧名称链接未被重复创建", sorted(p.name for p in sc.bin_dir.iterdir() if "demoapp" in p.name) == ["demoapp"],
              str(list(sc.bin_dir.iterdir())))

        # ── broken upgrade keeps working old version ──
        print("\n⑩ 损坏的升级包（无主程序）不得破坏现有安装")
        bump_app(db_path, "demoapp", "3.0", [
            {"name": "demoapp-3.0.tar.gz", "kind": "archive", "arch": "amd64",
             "url": fixture.url("demoapp-3.0.tar.gz"), "size": v3.stat().st_size, "sha256": sha256_of(v3)},
        ])
        proc = sc.run("install", "demoapp")
        out = clean(proc.stdout + proc.stderr)
        check("无主程序的归档被拒绝", proc.returncode != 0 and "没有找到可执行文件" in out, out[-700:])
        rc, run_out = run_shell([str(link)], sc.home)
        check("失败升级后原有 2.0 仍可运行", rc == 0 and run_out == "demoapp 2.0 ok", f"rc={rc} out={run_out!r}")
        opt_entries = sorted(p.name for p in sc.opt_dir.iterdir())
        check("失败升级未留下暂存目录", "demoapp" in opt_entries and all(not name.startswith(".") for name in opt_entries),
              str(opt_entries))
        check("失败升级的下载文件已保留在缓存供重试（或已清理 .part）",
              not list((sc.cache_downloads / "demoapp").glob("*.part")) if (sc.cache_downloads / "demoapp").exists() else True)

        # ── explicit format errors ──
        print("\n⑪ 参数校验与错误提示")
        proc = sc.run("install", "demoapp", "--format", "deb")
        out = clean(proc.stdout + proc.stderr)
        check("强制不存在的格式时给出明确中文错误", proc.returncode != 0 and "DEB" in out and "Traceback" not in out, out[-500:])
        proc = sc.run("install", "no-such-app")
        out = clean(proc.stdout + proc.stderr)
        check("不存在的应用返回友好错误", proc.returncode != 0 and "Traceback" not in out and "未找到" in out, out[-400:])
        proc = sc.run("list", "--limit", "2", "--server", "http://127.0.0.1:1")
        out = clean(proc.stdout + proc.stderr)
        check("无法连接的服务地址给出中文错误且不崩溃", proc.returncode != 0 and "Traceback" not in out, out[-400:])
        proc = sc.run("install", "demoapp", "--resource", "999999")
        out = clean(proc.stdout + proc.stderr)
        check("无效 --resource ID 给出可用 ID 提示", proc.returncode != 0 and "可用 ID" in out, out[-400:])

        # ── install.sh bootstrap ──
        print("\n⑫ 一键安装脚本（install.sh → ~/.local/bin/lumen + 保存服务地址）")
        sc2 = Scenario("home-bootstrap", tmp, base_url)
        env2 = sc2.env.copy()
        env2.pop("LUMEN_SERVER", None)
        env2["LUMEN_SERVER"] = base_url  # script honours it; config file must equal it
        proc = subprocess.run(["bash", "-c", f"curl -fsSL {base_url}/install.sh | bash"], env=env2,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=40)
        out = clean(proc.stdout)
        check("install.sh 执行成功", proc.returncode == 0 and "客户端已安装" in out, out[-500:])
        installed = sc2.bin_dir / "lumen"
        check("客户端安装到 ~/.local/bin/lumen 且可执行", installed.is_file() and os.access(installed, os.X_OK), str(installed))
        conf = sc2.home / ".config" / "lumen" / "server"
        check("服务地址写入 ~/.config/lumen/server", conf.is_file() and conf.read_text().strip() == base_url,
              conf.read_text() if conf.is_file() else "missing")
        desktop = sc2.home / ".local" / "share" / "applications" / "lumen-store.desktop"
        desktop_text = desktop.read_text(encoding="utf-8") if desktop.is_file() else ""
        check("install.sh 自动创建桌面入口（lumen-store.desktop）",
              desktop.is_file() and "[Desktop Entry]" in desktop_text and "app --server" in desktop_text and base_url in desktop_text,
              desktop_text[-400:])
        launcher_icon = sc2.home / ".local" / "share" / "icons" / "hicolor" / "scalable" / "apps" / "lumen-store.svg"
        check("桌面入口图标写入 hicolor/scalable/apps", launcher_icon.is_file() and "<svg" in launcher_icon.read_text(encoding="utf-8"), str(launcher_icon))

        env3 = sc2.env.copy()
        env3.pop("LUMEN_SERVER", None)
        env3["PATH"] = f"{sc2.bin_dir}:{env3.get('PATH', '')}"
        proc = subprocess.run(["lumen", "show", "demoapp"], env=env3, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, text=True, timeout=30)
        out = clean(proc.stdout)
        check("已安装的 lumen 命令可读取保存的服务器地址", proc.returncode == 0 and "Demo App" in out and "v3.0" in out,
              out[-400:])
        proc = subprocess.run(["lumen", "doctor"], env=env3, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              text=True, timeout=30)
        out = clean(proc.stdout)
        check("已安装的 lumen doctor 显示在线", proc.returncode == 0 and "在线" in out and base_url in out, out[-400:])
        proc = subprocess.run(["lumen", "app", "--print-url"], env=env3, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, text=True, timeout=30)
        out = clean(proc.stdout)
        check("lumen app --print-url 读取保存的服务地址", proc.returncode == 0 and out.strip() == base_url, out[-300:])
        proc = subprocess.run(["lumen", "app"], env=env3, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, text=True, timeout=30)
        out = clean(proc.stdout)
        check("无图形环境时 lumen app 输出地址且不崩溃", proc.returncode == 0 and base_url in out and "Traceback" not in out, out[-400:])
        proc = subprocess.run(["lumen", "app", "--remove-launcher"], env=env3, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, text=True, timeout=30)
        out = clean(proc.stdout)
        check("lumen app --remove-launcher 移除桌面入口", proc.returncode == 0 and not desktop.exists() and "已移除" in out, out[-300:])

        # ── summary ──
        print("\n" + "─" * 60)
        if FAIL == 0:
            print(f"✓ PASSED — {PASS}/{PASS} checks passed")
            return 0
        print(f"✗ FAILED — {PASS} passed, {FAIL} failed")
        for item in FAILURES:
            print("  - " + item.split("\n")[0])
        return 1
    finally:
        if lumen_proc is not None:
            lumen_proc.terminate()
            try:
                lumen_proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                lumen_proc.kill()
        if fixture is not None:
            fixture.stop()
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
