"""Wish fulfilment ("许愿池"): ask for software that is not in the catalogue yet.

Flow:
1. A wish is stored in SQLite (so it survives restarts and is visible to the
   management UI / CLI / API).
2. A background worker checks the local catalogue, then searches Flathub and
   GitHub for matching projects.
3. A confident match (Linux packages available) is imported into the live
   catalogue and synced immediately; otherwise the candidates are stored for a
   human to confirm with one click.

No LLM / API key is required: search uses the public Flathub and GitHub APIs,
and the final data (version, download links, checksums) still comes from the
normal sync pipeline.
"""
from __future__ import annotations

import json
import math
import re
import threading
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from difflib import SequenceMatcher
from typing import Any

from . import sources
from .config import Config
from .database import Database
from .sync import SyncManager
from .util import clean_text

WISH_CATEGORY = "网友许愿"
STATUS_LABELS = {
    "pending": "排队中",
    "searching": "搜索 / 导入中",
    "exists": "平台已收录",
    "imported": "已导入平台",
    "candidates": "待确认候选",
    "not_found": "未找到",
    "failed": "处理失败",
    "dismissed": "已忽略",
}
_ACCENTS = ("#2C6BF2", "#0F766E", "#6C4BF4", "#B45309", "#BE185D", "#0E7490", "#4D7C0F", "#7C3AED")

# 常见中文软件名 → 英文检索词（GitHub 搜索对中文关键词不敏感）
ALIASES: dict[str, list[str]] = {
    "微信开发者工具": ["wechat-devtools", "wechat devtools"],
    "企业微信": ["wecom", "wework"],
    "微信": ["wechat", "weixin"],
    "腾讯会议": ["wemeet", "tencent meeting"],
    "腾讯qq": ["qq", "linuxqq"],
    "qq": ["qq", "linuxqq"],
    "钉钉": ["dingtalk"],
    "飞书": ["feishu", "lark"],
    "网易云音乐": ["netease cloud music", "netease"],
    "网易邮箱大师": ["netease mail", "mailmaster"],
    "百度网盘": ["baidu netdisk", "baidunetdisk"],
    "百度输入法": ["baidu input"],
    "迅雷": ["xunlei", "thunder"],
    "剪映": ["jianying", "capcut"],
    "抖音": ["douyin", "tiktok"],
    "哔哩哔哩": ["bilibili"],
    "b站": ["bilibili"],
    "小红书": ["xiaohongshu", "rednote"],
    "淘宝": ["taobao"],
    "支付宝": ["alipay"],
    "搜狗输入法": ["sogou", "fcitx"],
    "有道词典": ["youdao"],
    "石墨文档": ["shimo"],
    "语雀": ["yuque"],
    "滴答清单": ["ticktick"],
    "米哈游": ["mihoyo"],
    "原神": ["genshin", "yuanshen"],
    "chrome": ["chrome", "chromium"],
    "谷歌浏览器": ["chrome", "chromium"],
    "电报": ["telegram"],
    "telegram": ["telegram"],
    "clash verge": ["clash verge", "clash-verge"],
    "clash": ["clash"],
    "wps": ["wps office", "wps"],
    "wps office": ["wps office", "wps"],
    "steam": ["steam"],
    "vscode": ["vscode", "visual studio code"],
    "cursor": ["cursor"],
    "飞秋": ["feiq"],
}

# 中文别名 → 目录里已有的 slug（用于快速命中本地目录）
ALIAS_SLUGS: dict[str, str] = {
    "微信": "wechat", "qq": "qq", "腾讯qq": "qq", "钉钉": "dingtalk", "腾讯会议": "wemeet",
    "网易云音乐": "netease-cloud-music", "百度网盘": "baidu-netdisk", "迅雷": "xunlei",
    "wps": "wps-office", "wps office": "wps-office", "clash verge": "clash-verge-rev",
    "电报": "telegram", "telegram": "telegram", "cursor": "cursor", "workbuddy": "workbuddy",
}

_SLUG_CLEAN = re.compile(r"[^a-z0-9]+")
_PKG_EXT = (".deb", ".rpm", ".appimage", ".pkg.tar.zst", ".pkg.tar.xz", ".tar.gz", ".tgz",
            ".tar.xz", ".tar.zst", ".tar.bz2")


def _norm(text: Any) -> str:
    return re.sub(r"[\s_\-./]+", " ", str(text or "").strip().lower()).strip()


def _slugify(text: str) -> str:
    slug = _SLUG_CLEAN.sub("-", str(text or "").lower()).strip("-")
    slug = re.sub(r"-{2,}", "-", slug)[:48].strip("-")
    return slug or "wish-app"


def _accent_for(text: str) -> str:
    return _ACCENTS[sum(ord(ch) for ch in text) % len(_ACCENTS)]


class WishManager:
    def __init__(self, config: Config, db: Database, sync: SyncManager):
        self.config = config
        self.db = db
        self.sync = sync
        self._executor = ThreadPoolExecutor(max_workers=3, thread_name_prefix="lumen-wish")
        self._rate_lock = threading.Lock()
        self._recent_submits: dict[str, list[float]] = {}

    # ───────────────────────────── public API ─────────────────────────────
    def allow_submit(self, key: str, limit: int = 8, window: float = 600.0) -> bool:
        now = time.time()
        with self._rate_lock:
            stamps = [t for t in self._recent_submits.get(key, []) if now - t < window]
            if len(stamps) >= limit:
                self._recent_submits[key] = stamps
                return False
            stamps.append(now)
            self._recent_submits[key] = stamps
            return True

    def submit(self, query: str, url: str = "", note: str = "", client_id: str = "") -> tuple[dict[str, Any], bool]:
        """Create a wish and start searching in the background. Returns (wish, created)."""
        query = clean_text(query, 80) or ""
        url = clean_text(url, 500) or ""
        note = clean_text(note, 300) or ""
        client_id = clean_text(client_id, 80) or ""
        existing = self.db.find_open_wish(query)
        if existing:
            return self.serialize(existing), False
        wish = self.db.create_wish(query, url=url, note=note, client_id=client_id)
        self._executor.submit(self._process, int(wish["id"]))
        return self.serialize(wish), True

    def list(self, status: str = "", limit: int = 50) -> list[dict[str, Any]]:
        return [self.serialize(row) for row in self.db.list_wishes(status=status, limit=limit)]

    def get(self, wish_id: int) -> dict[str, Any]:
        row = self.db.get_wish(wish_id)
        if row is None:
            raise KeyError(wish_id)
        return self.serialize(row)

    def retry(self, wish_id: int) -> dict[str, Any]:
        row = self.db.get_wish(wish_id)
        if row is None:
            raise KeyError(wish_id)
        self.db.update_wish(wish_id, status="pending", message="已重新加入搜索队列…", candidates=[])
        self._executor.submit(self._process, wish_id)
        return self.get(wish_id)

    def dismiss(self, wish_id: int) -> dict[str, Any]:
        row = self.db.get_wish(wish_id)
        if row is None:
            raise KeyError(wish_id)
        self.db.update_wish(wish_id, status="dismissed", message="已忽略该许愿")
        return self.get(wish_id)

    def resolve(self, wish_id: int, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        """Confirm a candidate (or manual URL/repo) and import it in the background."""
        row = self.db.get_wish(wish_id)
        if row is None:
            raise KeyError(wish_id)
        self.db.update_wish(wish_id, status="searching", message="正在导入并同步最新资源…")
        self._executor.submit(self._apply_resolution, wish_id, dict(payload or {}))
        return self.get(wish_id)

    # ───────────────────────────── serialization ─────────────────────────────
    def serialize(self, row: dict[str, Any]) -> dict[str, Any]:
        try:
            candidates = json.loads(row.get("candidates") or "[]")
            if not isinstance(candidates, list):
                candidates = []
        except Exception:  # noqa: BLE001
            candidates = []
        return {
            "id": row["id"],
            "query": row["query"],
            "url": row.get("url") or "",
            "note": row.get("note") or "",
            "client_id": row.get("client_id") or "",
            "status": row["status"],
            "status_label": STATUS_LABELS.get(row["status"], row["status"]),
            "message": row.get("message") or "",
            "candidates": candidates,
            "resolved_slug": row.get("resolved_slug"),
            "resolved_name": row.get("resolved_name"),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    # ───────────────────────────── worker: search ─────────────────────────────
    def _process(self, wish_id: int) -> None:
        row = self.db.get_wish(wish_id)
        if row is None or row["status"] == "dismissed":
            return
        self.db.update_wish(wish_id, status="searching", message="正在全网搜索匹配的软件…")
        try:
            outcome = self._search(row)
        except Exception as exc:  # noqa: BLE001 - a failed wish must never crash the process
            self.db.update_wish(wish_id, status="failed", message=f"搜索失败：{clean_text(str(exc), 240)}")
            return
        if outcome["kind"] == "exists":
            self.db.update_wish(wish_id, status="exists", resolved_slug=outcome["slug"],
                                message=f"平台已收录「{outcome['name']}」，可以直接安装：lumen install {outcome['slug']}")
        elif outcome["kind"] == "import":
            self._import_candidate(wish_id, outcome["candidate"])
        elif outcome["kind"] == "candidates":
            self.db.update_wish(wish_id, status="candidates", candidates=outcome["candidates"],
                                message=f"全网找到 {len(outcome['candidates'])} 个候选，请确认要导入哪一个")
        else:
            self.db.update_wish(wish_id, status="not_found", candidates=outcome.get("candidates") or [],
                                message="没有找到带 Linux 安装包的匹配项目，可以补充官网 / GitHub 仓库 / 安装包直链后重试")

    def _search(self, wish: dict[str, Any]) -> dict[str, Any]:
        query = str(wish["query"])
        hint_url = str(wish.get("url") or "")
        if hint_url:
            parsed = self._parse_url_hint(hint_url)
            if parsed["kind"] == "github":
                cand = self._github_candidate(parsed["ref"])
                if cand is None:
                    return {"kind": "not_found"}
                return {"kind": "import", "candidate": cand}
            if parsed["kind"] == "flathub":
                cand = {"source": "flathub", "ref": parsed["ref"], "name": query or parsed["ref"],
                        "summary": "", "publisher": "", "icon": "", "url": parsed["url"], "stars": 0}
                return {"kind": "import", "candidate": cand}
            if parsed["kind"] == "direct":
                return {"kind": "import", "candidate": {"source": "direct", "ref": parsed["ref"],
                                                        "name": query, "url": parsed["ref"]}}

        local = self._match_local(query)
        if local:
            return {"kind": "exists", "slug": local["slug"], "name": local["name"]}
        if not self.config.wish_search:
            return {"kind": "not_found", "candidates": []}

        terms = self._search_terms(query)
        flathub_future = self._executor.submit(self._search_flathub, terms)
        github_future = self._executor.submit(self._search_github, terms)
        flathub_hits: list[dict[str, Any]] = []
        github_hits: list[dict[str, Any]] = []
        extra_rates: list[dict[str, int]] = []
        try:
            flathub_hits = flathub_future.result(timeout=min(30, self.config.http_timeout * 2))
        except Exception:  # noqa: BLE001
            flathub_hits = []
        try:
            gh = github_future.result(timeout=min(30, self.config.http_timeout * 2))
            github_hits = gh.get("items") or []
            if gh.get("rate"):
                extra_rates.append(gh["rate"])
        except Exception:  # noqa: BLE001
            github_hits = []

        # 只保留最近仍有活动、未归档的仓库，并对前几个检查是否真的有 Linux 安装包
        github_hits = [c for c in github_hits if not c.get("archived")][:5]
        check_pool = ThreadPoolExecutor(max_workers=3)
        try:
            checks = {}
            for cand in github_hits[:3]:
                checks[cand["ref"]] = check_pool.submit(
                    sources.github_repo_linux_assets, cand["ref"],
                    min(self.config.http_timeout, 15), self.config.github_token,
                )
            for cand in github_hits:
                fut = checks.get(cand["ref"])
                info = {"ok": False, "kinds": [], "version": ""}
                if fut is not None:
                    try:
                        info = fut.result(timeout=min(20, self.config.http_timeout + 5))
                        if info.get("rate"):
                            extra_rates.append(info["rate"])
                    except Exception:  # noqa: BLE001
                        pass
                cand["has_linux_assets"] = bool(info.get("ok"))
                cand["asset_kinds"] = info.get("kinds") or []
                cand["version"] = info.get("version") or ""
        finally:
            check_pool.shutdown(wait=False)

        scored: list[dict[str, Any]] = []
        for cand in flathub_hits:
            cand["score"] = round(self._score(cand, terms), 4)
            cand["match"] = "strong" if cand["score"] >= 0.85 else ("medium" if cand["score"] >= 0.6 else "weak")
            scored.append(cand)
        for cand in github_hits:
            cand["score"] = round(self._score(cand, terms), 4)
            if cand.get("has_linux_assets"):
                cand["score"] = round(min(1.0, cand["score"] + 0.08), 4)
            elif cand["score"] >= 0.85:
                cand["score"] = round(cand["score"] - 0.2, 4)
            cand["match"] = "strong" if cand["score"] >= 0.85 else ("medium" if cand["score"] >= 0.6 else "weak")
            scored.append(cand)
        scored.sort(key=lambda c: (c["score"], 1 if c["source"] == "flathub" else 0, c.get("stars") or 0), reverse=True)

        # 自动导入：只挑高置信度、确有 Linux 安装包的项目
        for cand in scored:
            if cand["score"] < 0.85:
                continue
            if cand["source"] == "flathub":
                return {"kind": "import", "candidate": cand}
            if (cand.get("has_linux_assets") and not cand.get("archived")
                    and (cand.get("stars") or 0) >= 50):
                return {"kind": "import", "candidate": cand}
        candidates = scored[:6]
        if candidates:
            return {"kind": "candidates", "candidates": candidates}
        return {"kind": "not_found", "candidates": []}

    def _search_terms(self, query: str) -> dict[str, list[str]]:
        qn = _norm(query)
        terms: list[str] = [query.strip()]
        for key in sorted(ALIASES, key=len, reverse=True):
            if key == qn or key in qn:
                for value in ALIASES[key]:
                    if value not in terms:
                        terms.append(value)
                break
        # GitHub 对中文不敏感：把英文别名排在前面
        gh_terms = [t for t in terms if not re.search(r"[\u4e00-\u9fff]", t)]
        if not gh_terms:
            gh_terms = terms[:1]
        return {"all": terms[:4], "github": gh_terms[:2], "flathub": terms[:2]}

    def _search_flathub(self, terms: dict[str, list[str]]) -> list[dict[str, Any]]:
        for term in terms["flathub"]:
            try:
                hits = sources.flathub_search(term, timeout=self.config.http_timeout)
            except Exception:  # noqa: BLE001
                hits = []
            if hits:
                return hits
        return []

    def _search_github(self, terms: dict[str, list[str]]) -> dict[str, Any]:
        last: dict[str, Any] = {"items": [], "rate": None}
        for term in terms["github"]:
            for query in (f"{term} in:name", f"{term} linux in:name,description"):
                try:
                    data = sources.github_search_repos(query, timeout=self.config.http_timeout,
                                                       token=self.config.github_token)
                except Exception:  # noqa: BLE001
                    continue
                if data.get("items"):
                    return data
                last = data
        return last

    def _score(self, cand: dict[str, Any], terms: dict[str, list[str]]) -> float:
        ref = str(cand.get("ref") or "")
        ref_tail = _norm(ref.split("/")[-1])
        raw_name = _norm(cand.get("name"))
        repo_blob = _norm(f"{ref} {' '.join(cand.get('topics') or [])}")
        keyword_list = [_norm(k) for k in (cand.get("keywords") or []) if k]
        summary = (cand.get("summary") or "").lower()
        best = 0.0
        for term in terms["all"]:
            tn = _norm(term)
            if not tn:
                continue
            if tn == raw_name or tn == ref_tail or tn in keyword_list:
                best = max(best, 1.0)
                continue
            # 仓库名以关键词开头（如 "zotero-pdf-translate"）：接近但不是本体
            if any(n.startswith(tn + " ") for n in (raw_name, ref_tail)):
                best = max(best, 0.6)
                continue
            # 关键词出现在长名字中间（如 "rag-assistant-for-zotero"）：只算弱相关
            if any(tn in n for n in (raw_name, ref_tail)):
                best = max(best, 0.55)
                continue
            if ref_tail in tn and len(ref_tail) >= 4:
                best = max(best, 0.9)
                continue
            if tn in repo_blob:
                best = max(best, 0.58)
                continue
            if tn in summary:
                best = max(best, 0.5)
                continue
            sim = max((SequenceMatcher(None, tn, n).ratio() for n in (raw_name, ref_tail) if n), default=0.0)
            if sim >= 0.8:
                best = max(best, sim * 0.85)
        stars = int(cand.get("stars") or 0)
        if stars > 0:
            best = min(1.0, best + min(0.08, math.log10(stars + 1) / 45))
        if cand.get("source") == "flathub":
            best = min(1.0, best + 0.06)
            if cand.get("verified"):
                best = min(1.0, best + 0.02)
        return max(0.0, min(1.0, best))

    # ───────────────────────────── local lookup ─────────────────────────────
    def _match_local(self, query: str) -> dict[str, Any] | None:
        qn = _norm(query)
        if not qn:
            return None
        alias_slug = ALIAS_SLUGS.get(qn)
        conn = self.db.connect()
        try:
            rows = conn.execute("SELECT slug, name, summary FROM apps").fetchall()
        finally:
            conn.close()
        if alias_slug:
            for row in rows:
                if row["slug"] == alias_slug:
                    return {"slug": row["slug"], "name": row["name"]}
        best: tuple[float, Any] | None = None
        for row in rows:
            names = {_norm(row["name"]), _norm(row["slug"])}
            names.discard("")
            score = 0.0
            for name in names:
                if qn == name:
                    score = max(score, 1.0)
                elif len(qn) >= 2 and qn in name:
                    score = max(score, 0.94)
                elif len(name) >= 4 and name in qn:
                    score = max(score, 0.92)
                elif len(qn) >= 4:
                    score = max(score, SequenceMatcher(None, qn, name).ratio())
            if score >= 0.9 and (best is None or score > best[0]):
                best = (score, row)
        if best:
            return {"slug": best[1]["slug"], "name": best[1]["name"]}
        return None

    # ───────────────────────────── URL hints & import ─────────────────────────────
    def _parse_url_hint(self, url: str) -> dict[str, str]:
        raw = str(url or "").strip()
        if not raw:
            return {"kind": "none", "ref": "", "url": ""}
        if not raw.startswith(("http://", "https://")):
            if re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", raw):
                return {"kind": "github", "ref": raw, "url": f"https://github.com/{raw}"}
            if re.fullmatch(r"[A-Za-z0-9_-]+(\.[A-Za-z0-9_-]+)+", raw):
                return {"kind": "flathub", "ref": raw, "url": f"https://flathub.org/apps/{raw}"}
            return {"kind": "none", "ref": "", "url": raw}
        parsed = urllib.parse.urlparse(raw)
        host = (parsed.hostname or "").lower()
        path = parsed.path.strip("/")
        if host in ("github.com", "www.github.com"):
            parts = path.split("/")
            if len(parts) >= 2:
                return {"kind": "github", "ref": f"{parts[0]}/{parts[1].removesuffix('.git')}", "url": raw}
        if host in ("flathub.org", "www.flathub.org"):
            parts = path.split("/")
            if len(parts) >= 2 and parts[0] in ("apps", "app"):
                return {"kind": "flathub", "ref": parts[1], "url": raw}
        lower_path = parsed.path.lower()
        if lower_path.endswith(_PKG_EXT):
            return {"kind": "direct", "ref": raw, "url": raw}
        return {"kind": "none", "ref": "", "url": raw}

    def _github_candidate(self, repo: str) -> dict[str, Any] | None:
        repo = repo.strip().strip("/")
        if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo):
            return None
        owner, name = repo.split("/", 1)
        try:
            info = sources.github_repo_linux_assets(repo, timeout=self.config.http_timeout,
                                                    token=self.config.github_token)
        except Exception:  # noqa: BLE001
            info = {"ok": True, "kinds": [], "version": ""}
        return {
            "source": "github", "ref": repo, "name": name, "summary": "",
            "publisher": owner, "icon": f"https://github.com/{owner}.png?size=128",
            "url": f"https://github.com/{repo}", "homepage": "", "stars": 0,
            "has_linux_assets": bool(info.get("ok")), "asset_kinds": info.get("kinds") or [],
            "version": info.get("version") or "", "score": 1.0, "match": "strong", "manual": True,
        }

    def _apply_resolution(self, wish_id: int, payload: dict[str, Any]) -> None:
        row = self.db.get_wish(wish_id)
        if row is None:
            return
        try:
            url = str(payload.get("url") or "").strip()
            if url:
                parsed = self._parse_url_hint(url)
                if parsed["kind"] == "github":
                    cand = self._github_candidate(parsed["ref"])
                    if cand is None:
                        raise ValueError("GitHub 仓库地址格式不正确")
                elif parsed["kind"] == "flathub":
                    cand = {"source": "flathub", "ref": parsed["ref"],
                            "name": str(row["query"]) or parsed["ref"], "summary": "", "publisher": "",
                            "icon": "", "url": parsed["url"], "stars": 0}
                elif parsed["kind"] == "direct":
                    cand = {"source": "direct", "ref": parsed["ref"], "name": str(row["query"]), "url": parsed["ref"]}
                else:
                    raise ValueError("只支持 GitHub 仓库、Flathub 应用页或安装包直链")
                self._import_candidate(wish_id, cand)
                return
            source = str(payload.get("source") or "").strip()
            ref = str(payload.get("ref") or "").strip()
            candidates: list[dict[str, Any]] = []
            try:
                candidates = json.loads(row.get("candidates") or "[]")
            except Exception:  # noqa: BLE001
                candidates = []
            if source and ref:
                chosen = next((c for c in candidates if c.get("source") == source and c.get("ref") == ref), None)
                if chosen is None:
                    if source == "github":
                        chosen = self._github_candidate(ref)
                    elif source == "flathub":
                        chosen = {"source": "flathub", "ref": ref, "name": str(row["query"]),
                                  "summary": "", "publisher": "", "icon": "",
                                  "url": f"https://flathub.org/apps/{ref}", "stars": 0}
                if chosen is None:
                    raise ValueError("候选已失效，请重新搜索")
            else:
                idx = payload.get("candidate_index")
                if idx is None:
                    idx = 0
                try:
                    chosen = candidates[int(idx)]
                except (IndexError, ValueError, TypeError):
                    raise ValueError("候选序号无效") from None
            self._import_candidate(wish_id, chosen)
        except Exception as exc:  # noqa: BLE001
            self.db.update_wish(wish_id, status="failed", message=f"导入失败：{clean_text(str(exc), 240)}")

    def _unique_slug(self, base: str) -> str:
        slug = _slugify(base)
        conn = self.db.connect()
        try:
            taken = {r["slug"] for r in conn.execute("SELECT slug FROM apps").fetchall()}
        finally:
            conn.close()
        candidate = slug
        n = 2
        while candidate in taken:
            candidate = f"{slug}-{n}"[:64]
            n += 1
        return candidate

    def _import_candidate(self, wish_id: int, cand: dict[str, Any]) -> None:
        source = cand.get("source")
        ref = str(cand.get("ref") or "").strip()
        row = self.db.get_wish(wish_id)
        query = str(row["query"]) if row else ""
        # 同一个上游项目（仓库 / Flathub 应用）已经收录过：直接指向已有条目
        if source in ("github", "flathub") and ref:
            conn = self.db.connect()
            try:
                existing = conn.execute(
                    "SELECT slug, name FROM apps WHERE source = ? AND lower(source_ref) = lower(?) LIMIT 1",
                    (source, ref),
                ).fetchone()
            finally:
                conn.close()
            if existing:
                self.db.update_wish(
                    wish_id, status="exists", resolved_slug=existing["slug"], candidates=[],
                    message=f"平台已收录「{existing['name']}」（{existing['slug']}），无需重复导入",
                )
                return
        if source == "direct":
            url = ref
            name = (cand.get("name") or query or sources._url_basename(url) or "直链应用").strip()  # noqa: SLF001
            base = sources._url_basename(url)  # noqa: SLF001
            for suffix in _PKG_EXT:
                if base.lower().endswith(suffix):
                    base = base[: -len(suffix)]
                    break
            base = re.sub(r"[-_.](amd64|x86_64|arm64|aarch64|linux)$", "", base, flags=re.I)
            slug = self._unique_slug(base or name)
            item = {
                "slug": slug, "name": name[:80], "category": WISH_CATEGORY,
                "source": "direct", "source_ref": url, "publisher": sources._url_basename(url)[:80],  # noqa: SLF001
                "license": "", "accent": _accent_for(name),
                "homepage": url, "icon_url": None,
                "summary": "网友许愿提交的安装包直链",
                "description": f"该应用由网友在许愿池中提交（直接提供安装包链接）后导入 Lumen。"
                               f"直链来源不会自动跟踪版本更新，最新链接：{url}",
            }
        elif source == "flathub":
            slug = self._unique_slug(ref.split(".")[-1] or cand.get("name") or query)
            item = {
                "slug": slug, "name": str(cand.get("name") or ref)[:80], "category": WISH_CATEGORY,
                "source": "flathub", "source_ref": ref,
                "publisher": str(cand.get("publisher") or "")[:120], "license": "",
                "accent": _accent_for(str(cand.get("name") or ref)),
                "homepage": str(cand.get("url") or f"https://flathub.org/apps/{ref}"),
                "icon_url": cand.get("icon") or None,
                "summary": clean_text(cand.get("summary") or f"{cand.get('name') or ref}（Flathub）", 120),
                "description": clean_text(
                    f"{cand.get('summary') or ''}\n\n该应用由网友在许愿池许愿后，经全网搜索（Flathub）自动收录。"
                    f"版本与安装包由 Flathub 官方仓库实时提供。", 1000),
            }
        elif source == "github":
            if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", ref):
                raise ValueError("GitHub 仓库地址格式不正确")
            owner, repo_name = ref.split("/", 1)
            slug = self._unique_slug(repo_name)
            name = str(cand.get("name") or repo_name)[:80]
            item = {
                "slug": slug, "name": name, "category": WISH_CATEGORY,
                "source": "github", "source_ref": ref,
                "publisher": str(cand.get("publisher") or owner)[:120],
                "license": str(cand.get("license") or "")[:60],
                "accent": _accent_for(ref),
                "homepage": str(cand.get("homepage") or cand.get("url") or f"https://github.com/{ref}"),
                "icon_url": cand.get("icon") or f"https://github.com/{owner}.png?size=128",
                "summary": clean_text(cand.get("summary") or f"{name}（GitHub Releases）", 120),
                "description": clean_text(
                    f"{cand.get('summary') or ''}\n\n该应用由网友在许愿池许愿后，经全网搜索（GitHub）自动收录。"
                    f"版本与安装包来自仓库 {ref} 的 Releases。", 1000),
            }
        else:
            raise ValueError("暂不支持该来源")

        created = self.db.import_app(item)
        slug = item["slug"]
        if not created:
            self.db.update_wish(wish_id, status="exists", resolved_slug=slug,
                                message=f"「{item['name']}」已在平台目录中（{slug}），无需重复导入")
            return
        try:
            outcome = self.sync.sync_slug(slug)
            resources = int(outcome.get("resources") or 0)
            version = outcome.get("version") or item["name"]
            self.db.update_wish(
                wish_id, status="imported", resolved_slug=slug, candidates=[],
                message=f"已导入「{item['name']}」{version}，同步到 {resources} 个下载资源，可以直接安装：lumen install {slug}",
            )
        except Exception as exc:  # noqa: BLE001 - keep the app, report the sync issue
            self.db.update_wish(
                wish_id, status="imported", resolved_slug=slug, candidates=[],
                message=f"已导入「{item['name']}」，但首次同步失败：{clean_text(str(exc), 160)}（后台同步会继续重试）",
            )
