#!/usr/bin/env python3
"""全网搜索记录汇总 —— 本地任务（定时器 / cron / 手动执行）的入口。

「全网搜索」会为每个关键词在服务端留下一条记录（web_searches 表）。本脚本把这些记录拉下来，
汇总出「搜了但还没进目录」的关键词与候选项目（Flathub / GitHub），输出一份 Markdown 清单，
并给出可直接粘贴进 server/catalog.py 的条目草稿，方便把新软件补进目录。

用法：
    python3 scripts/search_digest.py                             # 读 http://127.0.0.1:8787
    python3 scripts/search_digest.py --out ~/search-digest.md    # 写入文件（同时打印摘要）
    python3 scripts/search_digest.py --data-dir data             # 不走 HTTP，直接读本地 SQLite
    python3 scripts/search_digest.py --since 2026-12-30T00:00:00Z --json

只依赖 Python 标准库（与项目其它部分一致）。
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
OPEN_STATUSES = ("pending", "searching")
DONE_STATUSES = ("exists", "imported")
PENDING_STATUSES = ("candidates", "not_found", "failed", "dismissed")
STATUS_LABELS = {
    "pending": "排队中", "searching": "搜索中", "exists": "平台已收录", "imported": "已导入",
    "candidates": "待确认", "not_found": "未找到", "failed": "失败", "dismissed": "已忽略",
}
SOURCE_LABELS = {"flathub": "Flathub", "github": "GitHub", "direct": "直链", "vendor": "官方渠道"}


def now_local() -> str:
    return datetime.now().astimezone().strftime("%Y-%m-%d %H:%M %z")


def fetch_via_http(server: str, limit: int, since: str, timeout: float) -> list[dict[str, Any]]:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    params: dict[str, str] = {"limit": str(limit)}
    if since:
        params["since"] = since
    url = server.rstrip("/") + "/api/websearch?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "lumen-digest/1.0"})
    try:
        with opener.open(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise SystemExit(f"请求 {url} 失败：HTTP {exc.code}") from None
    except (urllib.error.URLError, OSError) as exc:
        raise SystemExit(f"请求 {url} 失败：{getattr(exc, 'reason', exc)}") from None
    items = data.get("items") if isinstance(data, dict) else None
    return items if isinstance(items, list) else []


def fetch_via_db(data_dir: Path, limit: int, since: str) -> list[dict[str, Any]]:
    db_path = data_dir / "lumen.db"
    if not db_path.exists():
        raise SystemExit(f"找不到数据库：{db_path}")
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        tables = {r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        table = "web_searches" if "web_searches" in tables else ("wishes" if "wishes" in tables else "")
        if not table:
            raise SystemExit("数据库里还没有 web_searches 表（服务端启动后会自动创建）")
        where = "1=1"
        params: list[Any] = []
        if since:
            where += " AND created_at >= ?"
            params.append(since)
        rows = conn.execute(
            f"SELECT w.* FROM {table} w WHERE {where} ORDER BY w.id DESC LIMIT ?",
            (*params, int(limit)),
        ).fetchall()
    finally:
        conn.close()
    return [dict(r) for r in rows]


def _candidates(raw: Any) -> list[dict[str, Any]]:
    if isinstance(raw, str):
        try:
            raw = json.loads(raw or "[]")
        except Exception:  # noqa: BLE001
            raw = []
    return [c for c in (raw or []) if isinstance(c, dict)]


def group_records(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """按关键词合并多条搜索记录（同一关键词被搜多次只保留一行）。"""
    groups: dict[str, dict[str, Any]] = {}
    for rec in items:
        query = str(rec.get("query") or "").strip()
        if not query:
            continue
        key = query.lower()
        g = groups.get(key)
        if g is None:
            g = {
                "query": query, "count": 0, "latest": "", "statuses": set(), "urls": [],
                "resolved_slug": "", "resolved_name": "", "candidates": {}, "ids": [],
            }
            groups[key] = g
        g["count"] += 1
        stamp = str(rec.get("updated_at") or rec.get("created_at") or "")
        if stamp > g["latest"]:
            g["latest"] = stamp
        status = str(rec.get("status") or "")
        g["statuses"].add(status)
        if rec.get("id"):
            g["ids"].append(rec.get("id"))
        if rec.get("url") and rec["url"] not in g["urls"]:
            g["urls"].append(rec["url"])
        if rec.get("resolved_slug"):
            g["resolved_slug"] = str(rec["resolved_slug"])
            g["resolved_name"] = str(rec.get("resolved_name") or rec["resolved_slug"])
        for c in _candidates(rec.get("candidates")):
            ckey = f"{c.get('source') or ''}:{c.get('ref') or ''}"
            prev = g["candidates"].get(ckey)
            if prev is None or float(c.get("score") or 0) > float(prev.get("score") or 0):
                g["candidates"][ckey] = c
    out: list[dict[str, Any]] = []
    for g in groups.values():
        cands = sorted(g["candidates"].values(),
                       key=lambda c: (float(c.get("score") or 0), int(c.get("stars") or 0)), reverse=True)
        g["candidates"] = cands
        g["statuses"] = sorted(g["statuses"])
        if g["resolved_slug"] or any(s in DONE_STATUSES for s in g["statuses"]):
            g["state"] = "done"
        elif all(s in OPEN_STATUSES for s in g["statuses"]):
            g["state"] = "open"
        else:
            g["state"] = "pending"
        out.append(g)
    out.sort(key=lambda g: (g["count"], g["latest"]), reverse=True)
    return out


def _slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", str(text or "").lower()).strip("-")
    return re.sub(r"-{2,}", "-", slug)[:48].strip("-") or "app"


def _clean_summary(text: Any) -> str:
    s = re.sub(r"\s+", " ", str(text or "")).strip().replace('"', "'")
    return s[:70] + ("…" if len(s) > 70 else "")


def catalog_snippet(g: dict[str, Any], cand: dict[str, Any]) -> str:
    source = str(cand.get("source") or "")
    helper = {"flathub": "_fh", "github": "_gh"}.get(source)
    if not helper:
        return ""
    name = str(cand.get("name") or cand.get("ref") or g["query"]).replace('"', "'")
    ref = str(cand.get("ref") or "")
    slug = _slugify(g["query"] if not re.search(r"[\u4e00-\u9fff]", g["query"]) else name)
    summary = _clean_summary(cand.get("summary") or g["query"])
    return (f'{helper}(slug="{slug}", name="{name}", source_ref="{ref}", '
            f'category="待分类", summary="{summary}")')


def render_markdown(groups: list[dict[str, Any]], source_label: str) -> str:
    pending = [g for g in groups if g["state"] == "pending"]
    open_items = [g for g in groups if g["state"] == "open"]
    done = [g for g in groups if g["state"] == "done"]
    lines: list[str] = []
    lines.append("# Lumen 全网搜索 · 待补充软件清单")
    lines.append("")
    lines.append(f"生成时间：{now_local()} · 数据来源：{source_label}")
    lines.append("")
    lines.append(f"共 {len(groups)} 个关键词：待补充 **{len(pending)}** 个 · 处理中 {len(open_items)} 个 · 已收录/已导入 {len(done)} 个。")
    lines.append("")
    if pending:
        lines.append("## 待补充（搜过但还没进目录）")
        lines.append("")
        lines.append("| 关键词 | 搜索次数 | 最近搜索 | 状态 | 候选 |")
        lines.append("| --- | --- | --- | --- | --- |")
        for g in pending:
            status = " / ".join(STATUS_LABELS.get(s, s) for s in g["statuses"])
            lines.append(f"| {g['query']} | {g['count']} | {g['latest'][:16].replace('T', ' ')} | {status} | {len(g['candidates'])} |")
        lines.append("")
        for g in pending:
            lines.append(f"### {g['query']}")
            lines.append("")
            if g["urls"]:
                for url in g["urls"]:
                    lines.append(f"- 用户补充链接：{url}")
            if not g["candidates"]:
                lines.append("- 没有可用候选：需要人工确认官网 / GitHub 仓库 / Flathub 应用页。")
            for c in g["candidates"][:5]:
                src = SOURCE_LABELS.get(str(c.get("source") or ""), str(c.get("source") or "?"))
                meta = [src, str(c.get("ref") or "")]
                if int(c.get("stars") or 0) > 0:
                    meta.append(f"★{int(c['stars'])}")
                if c.get("has_linux_assets") and c.get("asset_kinds"):
                    meta.append("Linux 包：" + "/".join(str(k) for k in c["asset_kinds"]))
                if c.get("verified"):
                    meta.append("已验证开发者")
                if c.get("score"):
                    meta.append(f"匹配 {int(round(float(c['score']) * 100))}%")
                lines.append(f"- {' · '.join(meta)}")
                if c.get("url"):
                    lines.append(f"  - 来源：{c['url']}")
                if c.get("summary"):
                    lines.append(f"  - 简介：{_clean_summary(c['summary'])}")
                snippet = catalog_snippet(g, c)
                if snippet:
                    lines.append(f"  - 目录草稿：`{snippet}`")
            lines.append("")
        lines.append("## 补充到目录")
        lines.append("")
        lines.append("1. 把上面的「目录草稿」补进 `server/catalog.py` 的 `CATALOG`（GitHub 用 `_gh`，Flathub 用 `_fh`，官网直链用 `_vd` 需在 `server/sources.py` 增加 `fetch_<vendor>`）。")
        lines.append("2. 本地运行 `python3 tests/server_checks.py`，再执行一次 `lumen sync --wait` 验证资源抓取。")
        lines.append("3. 提交推送后，服务端下一次定时同步会自动带上新软件。")
        lines.append("")
    else:
        lines.append("## 待补充（搜过但还没进目录）")
        lines.append("")
        lines.append("暂无。所有全网搜索记录都已经收录或被导入了。")
        lines.append("")
    if open_items:
        lines.append("## 处理中")
        lines.append("")
        for g in open_items:
            lines.append(f"- {g['query']}（{' / '.join(STATUS_LABELS.get(s, s) for s in g['statuses'])}）")
        lines.append("")
    if done:
        lines.append("## 已收录 / 已导入")
        lines.append("")
        for g in done:
            tail = f" → `{g['resolved_slug']}`" if g["resolved_slug"] else ""
            lines.append(f"- {g['query']}{tail}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="汇总 Lumen 全网搜索记录，生成待补充软件清单")
    parser.add_argument("--server", default="http://127.0.0.1:8787", help="Lumen 服务端地址（默认 http://127.0.0.1:8787）")
    parser.add_argument("--data-dir", default=None, help="直接读取本地数据目录（lumen.db），不走 HTTP")
    parser.add_argument("--out", default=None, help="将 Markdown 清单写入该文件")
    parser.add_argument("--limit", type=int, default=200, help="最多读取多少条搜索记录（默认 200）")
    parser.add_argument("--since", default="", help="只读取该时间之后的记录（ISO 8601）")
    parser.add_argument("--timeout", type=float, default=15.0, help="HTTP 超时秒数（默认 15）")
    parser.add_argument("--json", action="store_true", help="输出 JSON（便于其它脚本消费）")
    args = parser.parse_args(argv)

    if args.data_dir:
        root = Path(args.data_dir).resolve()
        if not (root / "lumen.db").exists() and (ROOT / args.data_dir / "lumen.db").exists():
            root = (ROOT / args.data_dir).resolve()
        items = fetch_via_db(root, args.limit, args.since)
        source_label = str(root / "lumen.db")
    else:
        items = fetch_via_http(args.server, args.limit, args.since, args.timeout)
        source_label = args.server.rstrip("/")

    groups = group_records(items)
    if args.json:
        payload = {
            "generated_at": now_local(),
            "source": source_label,
            "total_records": len(items),
            "total_keywords": len(groups),
            "pending": [
                {
                    "query": g["query"], "count": g["count"], "latest": g["latest"],
                    "statuses": g["statuses"], "urls": g["urls"],
                    "candidates": g["candidates"],
                }
                for g in groups if g["state"] == "pending"
            ],
            "open": [g["query"] for g in groups if g["state"] == "open"],
            "done": [{"query": g["query"], "slug": g["resolved_slug"]} for g in groups if g["state"] == "done"],
        }
        text = json.dumps(payload, ensure_ascii=False, indent=2)
        if args.out:
            out = Path(args.out).expanduser()
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(text + "\n", encoding="utf-8")
        print(text)
        return 0

    markdown = render_markdown(groups, source_label)
    if args.out:
        out = Path(args.out).expanduser()
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(markdown, encoding="utf-8")
        pending_n = sum(1 for g in groups if g["state"] == "pending")
        print(f"已生成全网搜索清单：{out}（关键词 {len(groups)} 个，待补充 {pending_n} 个）")
    else:
        sys.stdout.write(markdown)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
