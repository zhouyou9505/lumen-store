#!/usr/bin/env python3
"""Read-mostly API checks against an isolated Lumen Store instance.

Starts its own server in a temp data dir (no network sync, no effect on the
real data dir) and verifies the REST API, static delivery and install-event
reporting.

Run from the project root:  python3 tests/server_checks.py
"""
from __future__ import annotations

import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PASS = 0
FAIL = 0
FAILURES: list[str] = []
ADMIN_TOKEN = "test-admin-token"


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ✓ {name}")
    else:
        FAIL += 1
        FAILURES.append(name)
        print(f"  ✗ {name}" + (f"\n      {detail}" if detail else ""))


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def request(base: str, path: str, method: str = "GET", body: dict | None = None,
            headers: dict | None = None, timeout: float = 8.0) -> tuple[int, dict, bytes]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(base + path, data=data, method=method)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    for key, value in (headers or {}).items():
        req.add_header(key, value)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=timeout) as resp:
            return resp.status, dict(resp.headers), resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers), exc.read()


def jget(base: str, path: str, **kwargs):
    status, headers, raw = request(base, path, **kwargs)
    try:
        return status, json.loads(raw.decode("utf-8")), headers
    except Exception:  # noqa: BLE001
        return status, {"_raw": raw[:400]}, headers


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="lumen-api-checks-"))
    data_dir = tmp / "data"
    port = free_port()
    log_path = tmp / "server.log"
    env = os.environ.copy()
    env["LUMEN_ADMIN_TOKEN"] = ADMIN_TOKEN
    env["LUMEN_SYNC_ON_START"] = "0"
    # 全网搜索测试不访问外网：关闭在线检索，只验证记录、本地命中、直链导入与候选确认流程。
    env["LUMEN_WEB_SEARCH"] = "0"
    env.pop("GITHUB_TOKEN", None)
    log = log_path.open("w")
    proc = subprocess.Popen(
        [sys.executable, "-m", "server.main", "--host", "127.0.0.1", "--port", str(port),
         "--data-dir", str(data_dir), "--no-sync-on-start", "--sync-interval", "3600"],
        cwd=str(ROOT), env=env, stdout=log, stderr=subprocess.STDOUT,
    )
    base = f"http://127.0.0.1:{port}"
    try:
        ready = False
        for _ in range(80):
            try:
                status, data, _ = jget(base, "/api/health")
                if status == 200 and data.get("status") == "ok":
                    ready = True
                    break
            except Exception:  # noqa: BLE001
                time.sleep(0.15)
        if not ready:
            print(log_path.read_text())
            raise RuntimeError("isolated server did not start")

        # Insert one known app + resource directly so pagination/filter checks are deterministic.
        now = "2026-12-25T00:00:00Z"
        con = sqlite3.connect(str(data_dir / "lumen.db"))
        con.execute("PRAGMA foreign_keys = ON")
        cur = con.execute(
            "INSERT INTO apps (slug,name,summary,description,homepage,category,source,source_ref,publisher,license,"
            "accent,featured,latest_version,latest_tag,latest_release_url,latest_published_at,release_notes,"
            "installs_total,sync_status,last_synced_at,created_at,updated_at) VALUES "
            "('fixture-app','Fixture App','夹具应用','描述','https://example.invalid','开发工具','github','demo/demo',"
            "'Demo','MIT','#3D5AFE',0,'1.2.3','v1.2.3','https://example.invalid/v1.2.3',?, '',0,'ok',?,?,?)",
            (now, now, now, now),
        )
        app_id = int(cur.lastrowid)
        rel = con.execute(
            "INSERT INTO releases (app_id,version,name,tag,release_url,published_at,notes,is_current,fetched_at) "
            "VALUES (?, '1.2.3', 'Fixture App 1.2.3', 'v1.2.3', 'https://example.invalid/v1.2.3', ?, '说明', 1, ?)",
            (app_id, now, now),
        )
        release_id = int(rel.lastrowid)
        con.execute(
            "INSERT INTO resources (app_id,release_id,version,name,kind,arch,url,size,sha256,checksum_source,status,"
            "download_count,is_current,created_at,updated_at) VALUES "
            "(?, ?, '1.2.3', 'fixture_1.2.3_amd64.deb', 'deb', 'amd64', 'https://example.invalid/f.deb', 1024, ?, "
            "'github-digest', 'ready', 5, 1, ?, ?)",
            (app_id, release_id, "a" * 64, now, now),
        )
        con.execute(
            "INSERT INTO resources (app_id,release_id,version,name,kind,arch,url,size,sha256,checksum_source,status,"
            "download_count,is_current,created_at,updated_at) VALUES "
            "(?, ?, '1.2.3', 'fixture_1.2.3.AppImage', 'appimage', 'amd64', 'https://example.invalid/f.AppImage', "
            "4096, NULL, 'flatpak-gpg', 'ready', 2, 1, ?, ?)",
            (app_id, release_id, now, now),
        )
        con.commit()
        con.close()

        print("① 健康检查与状态")
        status, health, _ = jget(base, "/api/health")
        check("GET /api/health 返回 200 ok", status == 200 and health.get("status") == "ok", str(health)[:200])
        status, data, _ = jget(base, "/api/status")
        counts = data.get("counts") or {}
        check("GET /api/status 统计应用与资源", status == 200 and counts.get("apps") == 54 and counts.get("catalog_apps") == 53
              and counts.get("resources") == 2, json.dumps(counts, ensure_ascii=False)[:300])
        check("状态包含校验覆盖率与同步状态", counts.get("sha256_verified") == 1 and counts.get("signed_verified") == 1
              and counts.get("verified") == 2 and "sync" in data, json.dumps(counts, ensure_ascii=False)[:300])

        print("\n② 应用与详情接口")
        status, data, _ = jget(base, "/api/apps?limit=100&sort=name")
        check("GET /api/apps 返回目录与夹具应用", status == 200 and data.get("total") == 54 and len(data.get("items") or []) == 54,
              f"total={data.get('total')} items={len(data.get('items') or [])}")
        check("应用列表带 facets 分类与来源", bool((data.get("facets") or {}).get("categories")) and bool((data.get("facets") or {}).get("sources")))
        status, data, _ = jget(base, "/api/apps?q=fixture")
        check("应用搜索 q 命中夹具应用", status == 200 and data.get("total") == 1 and data["items"][0]["slug"] == "fixture-app",
              str(data.get("total")))
        status, data, _ = jget(base, "/api/apps?category=%E5%BC%80%E5%8F%91%E5%B7%A5%E5%85%B7&limit=100")
        check("按分类筛选生效", status == 200 and any(item["slug"] == "fixture-app" for item in data["items"]), str(data.get("total")))
        status, data, _ = jget(base, "/api/apps?source=flathub&limit=100")
        check("按来源筛选生效", status == 200 and data["total"] >= 1 and all(item["source"] == "flathub" for item in data["items"]))
        status, data, _ = jget(base, "/api/apps/fixture-app")
        resource_list = data.get("resources") or []
        check("GET /api/apps/{slug} 返回详情与资源", status == 200 and data["app"]["version"] == "1.2.3"
              and len(resource_list) == 2 and data["app"]["source_name"] == "GitHub Releases", str(data)[:300])
        kinds = [r["kind"] for r in resource_list]
        check("资源按 deb 优先、appimage 其次排序", kinds == ["deb", "appimage"], str(kinds))
        check("资源校验方式标注正确", resource_list[0]["verification"] == "sha256" and resource_list[1]["verification"] == "signed",
              str([r["verification"] for r in resource_list]))
        status, data, _ = jget(base, "/api/apps/no-such-app")
        check("不存在的应用返回 404 与中文错误", status == 404 and "未找到" in data.get("error", {}).get("message", ""), str(data)[:200])

        print("\n③ 资源管理器接口")
        status, data, _ = jget(base, "/api/resources?kind=deb")
        check("资源按格式筛选", status == 200 and data["total"] == 1 and data["items"][0]["name"] == "fixture_1.2.3_amd64.deb",
              str(data.get("total")))
        status, data, _ = jget(base, "/api/resources?arch=arm64")
        check("资源按架构筛选（无匹配返回空）", status == 200 and data["total"] == 0, str(data.get("total")))
        status, data, _ = jget(base, "/api/resources?sort=size_desc&limit=100")
        sizes = [item["size"] for item in data["items"]]
        check("资源按体积排序", status == 200 and sizes == sorted(sizes, reverse=True), str(sizes[:5]))
        status, data, _ = jget(base, "/api/resources?sort=size_asc&limit=1")
        check("资源分页 limit 生效", status == 200 and len(data["items"]) == 1 and data["total"] == 2, str(data.get("total")))
        stats = data.get("stats") or {}
        check("资源统计返回总数与校验计数", stats.get("resources") == 2 and stats.get("verified") == 2
              and stats.get("sha256_verified") == 1 and stats.get("signed_verified") == 1, json.dumps(stats)[:200])
        status, data, _ = jget(base, "/api/resources?q=AppImage")
        check("资源搜索 q 命中文件名", status == 200 and data["total"] == 1 and data["items"][0]["kind"] == "appimage",
              str(data.get("total")))

        print("\n④ 最近更新与动态")
        status, data, _ = jget(base, "/api/updates?limit=5")
        updates = data.get("items") or []
        check("GET /api/updates 返回夹具应用", status == 200 and any(item["slug"] == "fixture-app" for item in updates),
              str([u.get("slug") for u in updates]))
        fixture_item = next((u for u in updates if u["slug"] == "fixture-app"), {})
        check("新应用标记为 change=new", fixture_item.get("change") == "new", str(fixture_item.get("change")))
        check("更新页返回近 7 天计数", isinstance(data.get("week_count"), int), str(data.get("week_count")))
        status, data, _ = jget(base, "/api/activity")
        check("GET /api/activity 初始无安装事件", status == 200 and data.get("installs") == [] and data.get("totals", {}).get("installs") == 0,
              str(data.get("totals")))

        print("\n⑤ 安装事件上报")
        event = {"client_id": "tester@host", "client_os": "Ubuntu 26.04 LTS (x86_64)", "app_slug": "fixture-app",
                 "version": "1.2.3", "resource_name": "fixture_1.2.3_amd64.deb", "kind": "deb", "action": "install",
                 "status": "success", "message": "DEB 安装完成"}
        status, data, _ = jget(base, "/api/install-events", method="POST", body=event)
        check("POST /api/install-events 返回 201", status == 201 and data.get("ok") is True, str(data)[:200])
        check("上报后补全应用名", data.get("event", {}).get("app_name") == "Fixture App", str(data.get("event")))
        status, data, _ = jget(base, "/api/activity?limit=5")
        installs = data.get("installs") or []
        check("安装事件出现在动态中", status == 200 and len(installs) == 1 and installs[0]["client_id"] == "tester@host"
              and installs[0]["status"] == "success", str(installs)[:300])
        status, data, _ = jget(base, "/api/install-events", method="POST", body={"action": "install", "status": "started"})
        ev = data.get("event") or {}
        check("缺省字段上报按默认值安全落库", status == 201 and ev.get("app_slug") == "" and ev.get("status") == "started",
              str(data)[:200])
        status, data, _ = jget(base, "/api/install-events", method="POST", body={"app_slug": "fixture-app", "action": "drop-table"})
        ev = data.get("event") or {}
        check("非法 action 被收敛为 install", status == 201 and ev.get("action") == "install", str(data)[:200])
        status, data, _ = jget(base, "/api/install-events", method="POST", body={"app_slug": ["not", "a", "string"]})
        check("字段类型错误返回 400", status == 400, str(data)[:200])

        print("\n⑥ 触发同步的权限保护")
        status, data, _ = jget(base, "/api/sync", method="POST", body={"trigger": "manual"})
        check("未携带管理令牌返回 401", status == 401 and "令牌" in data.get("error", {}).get("message", ""), str(data)[:200])
        status, data, _ = jget(base, "/api/sync", method="POST", body={"trigger": "manual"},
                               headers={"X-Admin-Token": "wrong"})
        check("错误管理令牌返回 401", status == 401, str(data)[:200])

        print("\n⑦ 全网搜索")
        def wait_websearch(search_id: int, timeout: float = 12.0) -> dict:
            deadline = time.time() + timeout
            record: dict = {}
            while time.time() < deadline:
                w_status, w_data, _ = jget(base, f"/api/websearch/{search_id}")
                record = w_data.get("search") or {}
                if w_status == 200 and record.get("status") not in ("pending", "searching", None):
                    return record
                time.sleep(0.15)
            return record

        status, data, _ = jget(base, "/api/websearch", method="POST", body={"query": "微信"})
        check("POST /api/websearch 创建搜索记录返回 202", status == 202 and data.get("created") is True
              and data.get("search", {}).get("status") in ("pending", "searching"), str(data)[:200])
        search_id = int((data.get("search") or {}).get("id") or 0)
        record = wait_websearch(search_id)
        check("本地目录已收录的软件直接命中", record.get("status") == "exists" and record.get("resolved_slug") == "wechat",
              str(record)[:250])
        check("处理完成后带中文状态与结果说明", record.get("status_label") == "平台已收录" and "lumen install wechat" in (record.get("message") or ""),
              str(record.get("message")))

        status, data, _ = jget(base, "/api/websearch", method="POST", body={"query": "  "})
        check("空搜索内容返回 400", status == 400, str(data)[:160])
        status, data, _ = jget(base, "/api/websearch", method="POST", body={"query": "BadLink", "url": "javascript:alert(1)"})
        check("非法链接返回 400", status == 400, str(data)[:160])

        status, data, _ = jget(base, "/api/websearch", method="POST",
                               body={"query": "DemoTool", "url": "https://example.com/demo_1.0_amd64.deb"})
        record = wait_websearch(int((data.get("search") or {}).get("id") or 0))
        check("直链安装包自动导入并同步", record.get("status") == "imported" and record.get("resolved_slug") == "demo-1-0",
              str(record)[:260])
        status, data, _ = jget(base, "/api/apps/demo-1-0")
        app = data.get("app") or {}
        res = data.get("resources") or []
        check("导入的应用带版本、来源与下载资源", status == 200 and app.get("name") == "DemoTool" and app.get("source") == "direct"
              and app.get("version") == "1.0" and app.get("source_name") == "直链导入" and app.get("category") == "全网搜索"
              and len(res) == 1
              and res[0].get("kind") == "deb" and res[0].get("arch") == "amd64", str(data)[:300])

        status, data, _ = jget(base, "/api/websearch", method="POST", body={"query": "离线未收录软件"})
        nf_id = int((data.get("search") or {}).get("id") or 0)
        record = wait_websearch(nf_id)
        check("关闭在线搜索时未找到给出明确状态", record.get("status") == "not_found" and "补充" in (record.get("message") or ""),
              str(record)[:220])
        status, data, _ = jget(base, f"/api/websearch/{nf_id}/resolve", method="POST",
                               body={"url": "https://example.com/another_2.0_x86_64.AppImage"})
        check("POST /api/websearch/{id}/resolve 接受补充链接", status == 200 and data.get("ok") is True, str(data)[:200])
        record = wait_websearch(nf_id)
        check("确认后导入 AppImage 直链", record.get("status") == "imported" and record.get("resolved_slug") == "another-2-0",
              str(record)[:260])
        status, data, _ = jget(base, "/api/apps/another-2-0")
        res = data.get("resources") or []
        check("AppImage 直链资源格式与架构识别正确", status == 200 and len(res) == 1
              and res[0].get("kind") == "appimage" and res[0].get("arch") == "amd64", str(res)[:220])

        status, data, _ = jget(base, "/api/websearch", method="POST", body={"query": "随手一搜"})
        dis_id = int((data.get("search") or {}).get("id") or 0)
        wait_websearch(dis_id)
        status, data, _ = jget(base, f"/api/websearch/{dis_id}/dismiss", method="POST", body={})
        check("POST /api/websearch/{id}/dismiss 可忽略记录", status == 200 and data.get("search", {}).get("status") == "dismissed",
              str(data)[:200])

        status, data, _ = jget(base, "/api/websearch")
        stats = data.get("stats") or {}
        check("GET /api/websearch 返回记录列表与统计", status == 200 and len(data.get("items") or []) == 4
              and stats.get("total") == 4 and stats.get("imported") == 2 and stats.get("exists") == 1
              and stats.get("dismissed") == 1, str(stats))
        status, data, _ = jget(base, "/api/websearch?status=imported")
        check("搜索记录按状态筛选", status == 200 and len(data.get("items") or []) == 2
              and all(w.get("status") == "imported" for w in data.get("items") or []), str(data.get("total")))
        status, data, _ = jget(base, "/api/websearch?since=2999-01-01T00:00:00Z")
        check("since 参数支持本地任务增量拉取", status == 200 and len(data.get("items") or []) == 0,
              str(len(data.get("items") or [])))
        status, data, _ = jget(base, "/api/websearch/99999")
        check("不存在的搜索记录返回 404", status == 404 and "未找到" in data.get("error", {}).get("message", ""), str(data)[:160])
        status, data, _ = jget(base, "/api/status")
        check("状态接口汇总搜索记录数量", (data.get("websearch") or {}).get("total") == 4 and (data.get("websearch") or {}).get("imported") == 2,
              str(data.get("websearch")))
        status, data, _ = jget(base, "/api/apps?q=DemoTool")
        check("导入的应用可被应用搜索命中", status == 200 and data.get("total") == 1
              and data["items"][0]["slug"] == "demo-1-0", str(data.get("total")))

        print("\n⑧ 静态资源、图标与客户端分发")
        status, headers, raw = request(base, "/")
        body = raw.decode("utf-8", "replace")
        check("GET / 返回管理端页面", status == 200 and "Lumen" in body and "/app.js" in body, f"status={status} len={len(raw)}")
        status, headers, raw = request(base, "/install.sh")
        script = raw.decode("utf-8", "replace")
        check("GET /install.sh 内嵌当前服务地址", status == 200 and base in script and "client/lumen.py" in script, script[:120])
        status, headers, raw = request(base, "/client/lumen.py")
        check("GET /client/lumen.py 返回客户端脚本", status == 200 and b"Lumen Store" in raw and len(raw) > 20000, f"status={status} len={len(raw)}")
        status, headers, raw = request(base, "/manifest.webmanifest")
        manifest = json.loads(raw.decode("utf-8")) if status == 200 else {}
        check("GET /manifest.webmanifest 返回 PWA 清单", status == 200
              and "manifest+json" in (headers.get("Content-Type") or "")
              and manifest.get("display") == "standalone" and manifest.get("start_url", "").startswith("/")
              and len(manifest.get("icons") or []) == 3, f"status={status} ct={headers.get('Content-Type')}")
        status, headers, raw = request(base, "/sw.js")
        check("GET /sw.js 返回 Service Worker", status == 200 and b"lumen-shell" in raw
              and "javascript" in (headers.get("Content-Type") or ""), f"status={status} ct={headers.get('Content-Type')}")
        status, headers, raw = request(base, "/icons/icon-192.png")
        check("GET 192px 应用图标", status == 200 and raw[:8] == b"\x89PNG\r\n\x1a\n"
              and (headers.get("Content-Type") or "") == "image/png", f"status={status} ct={headers.get('Content-Type')}")
        check("首页引用 manifest 与安装按钮", 'rel="manifest"' in body and 'id="install-app-btn"' in body, "missing")
        status, headers, raw = request(base, "/api/icon/fixture-app")
        check("GET /api/icon/{slug} 回退为 SVG monogram", status == 200 and raw.lstrip().startswith(b"<svg"), f"status={status} {raw[:60]!r}")
        status, headers, raw = request(base, "/%2e%2e/server/config.py")
        check("路径穿越被拒绝", status in (403, 404) and b"ADMIN_TOKEN" not in raw, f"status={status}")
        status, headers, raw = request(base, "/api/health")
        check("API 响应带 CORS 头", "Access-Control-Allow-Origin" in headers, str(headers)[:200])
        status, headers, raw = request(base, "/api/health", method="OPTIONS")
        check("OPTIONS 预检返回 204/200", status in (200, 204), f"status={status}")

        print("\n" + "─" * 60)
        if FAIL == 0:
            print(f"✓ PASSED — {PASS}/{PASS} checks passed")
            return 0
        print(f"✗ FAILED — {PASS} passed, {FAIL} failed")
        for name in FAILURES:
            print("  - " + name)
        return 1
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        log.close()
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
