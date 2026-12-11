"""联网检索：调用 Tavily Search API，并对同一关键词做 24 小时去重。

缓存文件 data/search_cache.json 结构：
{
  "关键词": {
    "last_search_at": "ISO 时间",
    "results": [ {title, url, content}, ... ]
  }
}
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Dict, List

import requests

from . import config as cfg_mod
from .store import load_json, save_json
from .log import log


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.isoformat()


def _parse_iso(s: str) -> datetime:
    try:
        return datetime.fromisoformat(s)
    except ValueError:
        return _now()


def load_cache() -> Dict[str, Dict]:
    return load_json(cfg_mod.data_path("search_cache.json"), {})


def save_cache(cache: Dict[str, Dict]) -> None:
    save_json(cfg_mod.data_path("search_cache.json"), cache)


def current_mode() -> str:
    """当前运行模式：mock / real。用于隔离两种来源的缓存与卡片。"""
    return "mock" if cfg_mod.load().get("mock") else "real"


def in_cooldown(keyword: str, hours: float, mode: str) -> bool:
    cache = load_cache()
    rec = cache.get(keyword)
    if not rec or not rec.get("last_search_at"):
        return False
    # 缓存来源与当前模式不一致时视为无效，强制重新检索
    if rec.get("mode", "mock") != mode:
        return False
    last = _parse_iso(rec["last_search_at"])
    if last.tzinfo is None:
        last = last.replace(tzinfo=timezone.utc)
    return _now() - last < timedelta(hours=hours)


def _normalize_results(raw: List[Dict]) -> List[Dict]:
    out = []
    for item in raw or []:
        if not isinstance(item, dict):
            continue
        out.append(
            {
                "title": str(item.get("title") or "").strip(),
                "url": str(item.get("url") or "").strip(),
                "content": str(item.get("content") or item.get("snippet") or "").strip(),
            }
        )
    return [r for r in out if r["url"]]


def _tavily_search(keyword: str, tavily_cfg: Dict) -> List[Dict]:
    api_key = tavily_cfg.get("api_key") or ""
    if not api_key or api_key.startswith("YOUR_"):
        raise RuntimeError("未配置有效的 Tavily api_key")
    payload = {
        "api_key": api_key,
        "query": keyword,
        "max_results": int(tavily_cfg.get("max_results", 5)),
        "search_depth": tavily_cfg.get("search_depth", "basic"),
        "include_answer": False,
    }
    # 语言偏好：默认只加权不严格过滤（英文源对技术资讯仍有价值），
    # 配置 tavily.filter_by_language=true 才严格只留该语言
    lang = tavily_cfg.get("language") or (cfg_mod.load().get("languages") or {}).get("default")
    if lang:
        payload["language"] = lang
        if tavily_cfg.get("filter_by_language"):
            payload["filter_by_language"] = True
    # 缓存新鲜度上限：默认 72 小时，0=每次实时抓，-1=永不实时抓
    if tavily_cfg.get("max_age_hours") is not None:
        payload["max_age_hours"] = int(tavily_cfg["max_age_hours"])
    resp = requests.post(
        tavily_cfg.get("endpoint", "https://api.tavily.com/search"),
        json=payload,
        timeout=int(tavily_cfg.get("timeout", 30)),
    )
    resp.raise_for_status()
    data = resp.json()
    return _normalize_results(data.get("results", []))


# ---------- Mock ----------
_MOCK_SOURCES = [
    ("机器之心", "https://example.com/jiqizhixin"),
    ("量子位", "https://example.com/qbitai"),
    ("新智元", "https://example.com/xinzhiyuan"),
    ("Hugging Face Blog", "https://example.com/hf-blog"),
    ("The Verge", "https://example.com/theverge"),
]


def _mock_search(keyword: str, tavily_cfg: Dict) -> List[Dict]:
    n = int(tavily_cfg.get("max_results", 5))
    results = []
    for i in range(n):
        src, base = _MOCK_SOURCES[i % len(_MOCK_SOURCES)]
        results.append(
            {
                "title": f"「{keyword}」最新动态速递 #{i + 1}",
                "url": f"{base}/{abs(hash(keyword + str(i))) % 100000}",
                "content": (
                    f"围绕「{keyword}」，{src}近期报道了行业的新进展，"
                    f"涵盖技术原理、代表性产品与市场反响，内容详实且具有参考价值。"
                ),
            }
        )
    return results



# ---------- 多源检索：RSS ----------
def _rss_search(keyword: str, feeds: List[str]) -> List[Dict]:
    """从 RSS 订阅源里按关键词过滤条目（标准库解析，无新依赖）。"""
    import re
    import xml.etree.ElementTree as ET

    terms = [t for t in re.split(r"\s+", keyword) if t]
    out = []
    for feed in feeds or []:
        try:
            resp = requests.get(feed, timeout=15, headers={"User-Agent": "agent-explore/1.0"})
            resp.raise_for_status()
            root = ET.fromstring(resp.content)
        except Exception as e:
            log(f"[rss] {feed}: {e}")
            continue
        for item in root.iter("item"):
            title = (item.findtext("title") or "").strip()
            link = (item.findtext("link") or "").strip()
            desc = re.sub(r"<[^>]+>", "", item.findtext("description") or "").strip()
            if not link:
                continue
            hay = (title + " " + desc).lower()
            if terms and not any(t.lower() in hay for t in terms):
                continue
            out.append({"title": title, "url": link, "content": desc[:500], "source": "rss"})
    return out


def _title_key(title: str) -> str:
    import re
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", (title or "").lower())


def _merge_sources(*groups: List[Dict]) -> List[Dict]:
    """多源合并：按 URL 与标题归一化去重，保留先到的一条。"""
    seen_url, seen_title, out = set(), set(), []
    for group in groups:
        for r in group:
            url = (r.get("url") or "").strip()
            tk = _title_key(r.get("title", ""))
            if not url or url in seen_url or (tk and tk in seen_title):
                continue
            seen_url.add(url)
            if tk:
                seen_title.add(tk)
            out.append(r)
    return out


def search_keyword(keyword: str, force: bool = False) -> Dict:
    """检索单个关键词。返回 {keyword, cached, results, error}。"""
    cfg = cfg_mod.load()
    # 分层采集：快讯类关键词冷却短，深度类长
    fast = any(w in keyword for w in ("新闻", "动态", "发布", "快讯", "news"))
    hours = float(cfg.get("fast_cooldown_hours", 6)) if fast else float(cfg.get("keyword_search_cooldown_hours", 24))
    mode = current_mode()
    cache = load_cache()

    if not force and in_cooldown(keyword, hours, mode):
        rec = cache[keyword]
        return {
            "keyword": keyword,
            "cached": True,
            "results": rec.get("results", []),
            "error": None,
        }

    try:
        if cfg.get("mock"):
            results = _mock_search(keyword, cfg["tavily"])
        else:
            # 多源：Tavily + RSS 订阅源，合并去重；单源失败不阻断
            groups = []
            try:
                groups.append(_tavily_search(keyword, cfg["tavily"]))
            except Exception as e:
                log(f"[tavily] {keyword}: {e}")
            feeds = (cfg.get("sources") or {}).get("rss_feeds") or []
            if feeds:
                groups.append(_rss_search(keyword, feeds))
            if not groups:
                raise RuntimeError("所有检索源均失败")
            results = _merge_sources(*groups)
    except Exception as e:  # noqa: BLE001
        return {"keyword": keyword, "cached": False, "results": [], "error": str(e)}

    cache[keyword] = {"last_search_at": _iso(_now()), "mode": mode, "results": results}
    save_cache(cache)
    return {"keyword": keyword, "cached": False, "results": results, "error": None}
