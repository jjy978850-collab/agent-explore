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


def search_keyword(keyword: str, force: bool = False) -> Dict:
    """检索单个关键词。返回 {keyword, cached, results, error}。"""
    cfg = cfg_mod.load()
    hours = float(cfg.get("keyword_search_cooldown_hours", 24))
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
            results = _tavily_search(keyword, cfg["tavily"])
    except Exception as e:  # noqa: BLE001
        return {"keyword": keyword, "cached": False, "results": [], "error": str(e)}

    cache[keyword] = {"last_search_at": _iso(_now()), "mode": mode, "results": results}
    save_cache(cache)
    return {"keyword": keyword, "cached": False, "results": results, "error": None}
