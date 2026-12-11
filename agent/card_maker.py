"""卡片生成：智能体连接器的推荐环节。

智能体先了解用户偏好与性格，再把检索结果整理成有灵性的中文信息卡：
不只是标题加摘要，而是结合建议、符合用户性格的通俗化推荐。
卡片字段：id, title, summary, recommendation, tags, url, keyword, source, created_at。
按 url 去重，重复链接仅更新时间不重复入库。
"""
from __future__ import annotations

import pathlib
import re
import uuid
from datetime import datetime, timezone
from typing import Dict, List

from . import config as cfg_mod
from . import llm_client
from .store import load_json, save_json
from .translator import prepare_translations


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def load_cards() -> List[Dict]:
    return load_json(cfg_mod.data_path("cards.json"), [])


def save_cards(cards: List[Dict]) -> None:
    save_json(cfg_mod.data_path("cards.json"), cards)


# ---------- 主模型整理 ----------
_SYSTEM = (
    "你是一个了解用户的智能体连接器。你先理解用户的偏好与性格，"
    "再主动为他推荐信息：推荐要结合你的建议，用通俗、符合他性格的表达，"
    "让信息卡片有灵性，让他有看下去的兴趣。不要写成冷冰冰的新闻摘要。"
)

_USER_TMPL = """这是你了解到的用户偏好与性格：
{preferences}

请把以下关于「{keyword}」的搜索结果，整理成主动推荐给他的中文信息卡片。

要求：
1. 每条结果生成一张卡片，保持原始链接 url 不变。
2. title：中文标题，简洁有信息量。
3. summary：2~3 句通俗中文讲清核心内容，像懂他的朋友转述，不要新闻腔。
4. recommendation：一句给他的建议——这条信息为什么值得他看、和他关注的方向有什么关系、可以怎么用。结合他的偏好与性格表达。
5. tags：3~5 个核心标签（中文或英文术语）。
6. 只返回 JSON 数组，不要任何解释。格式：
[{{"title":"...","summary":"...","recommendation":"...","tags":["..."],"url":"..."}}]

搜索结果：
{results_json}
"""


def _load_preferences() -> str:
    """读取偏好文件：智能体了解用户的依据（偏好+性格+表达方式）。"""
    cfg = cfg_mod.load()
    texts = []
    for name in cfg.get("preference_files", ["user_preferences.md"]):
        try:
            texts.append(pathlib.Path(name).read_text(encoding="utf-8"))
        except OSError:
            pass
    return "\n".join(texts) or "（暂无偏好记录，按通用通俗风格推荐）"


def _make_via_model(keyword: str, results: List[Dict], model_cfg: Dict) -> List[Dict]:
    if not results:
        return []
    payload = [
        {"title": r.get("title", ""), "url": r.get("url", ""), "content": r.get("content", "")}
        for r in results
    ]
    import json

    messages = [
        {"role": "system", "content": _SYSTEM},
        {
            "role": "user",
            "content": _USER_TMPL.format(
                keyword=keyword, preferences=_load_preferences(),
                    results_json=json.dumps(payload, ensure_ascii=False)
            ),
        },
    ]
    data = llm_client.chat_json(messages, model_cfg)
    if isinstance(data, dict):
        if data.get("url"):  # 单条结果时模型可能直接返回一张卡
            data = [data]
        else:
            for val in data.values():
                if isinstance(val, list):
                    data = val
                    break
    if not isinstance(data, list):
        raise llm_client.LLMError("模型未返回卡片数组")

    cards: List[Dict] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        url = str(item.get("url") or "").strip()
        if not url:
            continue
        cards.append(
            {
                "title": str(item.get("title") or "").strip() or "无标题",
                "summary": str(item.get("summary") or "").strip(),
                "recommendation": str(item.get("recommendation") or "").strip(),
                "tags": [str(t).strip() for t in (item.get("tags") or []) if str(t).strip()],
                "url": url,
            }
        )
    return cards


# ---------- Mock ----------
def _mock_tags(keyword: str, title: str) -> List[str]:
    base = re.sub(r"\s+", "", keyword)
    tags = [keyword]
    if any(ch in title for ch in ["发布", "新品", "推出"]):
        tags.append("产品发布")
    if any(ch in title for ch in ["技术", "原理", "模型"]):
        tags.append("技术解析")
    tags.append("行业动态")
    tags.append("前沿资讯")
    # 去重保序
    seen = set()
    out = []
    for t in tags:
        k = t.lower()
        if k not in seen:
            seen.add(k)
            out.append(t)
    return out[:5]


def _make_mock(keyword: str, results: List[Dict]) -> List[Dict]:
    cards = []
    for r in results:
        title = r.get("title") or "无标题"
        content = r.get("content") or ""
        summary = content[:80] + ("..." if len(content) > 80 else "")
        if not summary:
            summary = f"关于「{keyword}」的最新信息整理。"
        cards.append(
            {
                "title": title,
                "summary": summary,
                "tags": _mock_tags(keyword, title),
                "url": r.get("url") or "",
            }
        )
    return cards


# ---------- 入库 ----------
def _mode() -> str:
    return "mock" if cfg_mod.load().get("mock") else "real"


def ingest_cards(keyword: str, raw_cards: List[Dict]) -> Dict:
    """把生成的卡片并入卡库（按 url 去重）。返回 {added, total}。"""
    cards = load_cards()
    existing_urls = {c["url"] for c in cards}
    mode = _mode()
    added = 0
    ts = _now()
    for c in raw_cards:
        url = (c.get("url") or "").strip()
        if not url or url in existing_urls:
            continue
        existing_urls.add(url)
        # 按语言库预翻译对应语言版本，刷卡时读缓存不实时译
        prepare_translations(c)
        cards.append(
            {
                "id": uuid.uuid4().hex,
                "title": c.get("title") or "无标题",
                "summary": c.get("summary") or "",
                "recommendation": c.get("recommendation") or "",
                "translations": c.get("translations") or {},
                "tags": c.get("tags") or [],
                "url": url,
                "keyword": keyword,
                "mode": mode,
                "created_at": ts,
            }
        )
        added += 1
    # 最新在前
    cards.sort(key=lambda x: x.get("created_at", ""), reverse=True)
    save_cards(cards)
    return {"added": added, "total": len(cards)}


def make_cards_for_keyword(keyword: str, results: List[Dict]) -> Dict:
    cfg = cfg_mod.load()
    if not results:
        return {"keyword": keyword, "generated": 0, "added": 0, "error": None}

    # 已有卡片覆盖的结果无需再次调用模型整理
    existing_urls = {c["url"] for c in load_cards()}
    pending = [r for r in results if r.get("url") not in existing_urls]
    if not pending:
        return {
            "keyword": keyword,
            "generated": 0,
            "added": 0,
            "skipped": len(results),
            "error": None,
        }

    try:
        if cfg.get("mock"):
            raw = _make_mock(keyword, pending)
        else:
            raw = _make_via_model(keyword, pending, cfg["card_model"])
    except Exception as e:  # noqa: BLE001
        # 模型失败时回退到直接入库原始结果
        raw = _make_mock(keyword, pending)
        error = f"模型整理失败，已回退直采: {e}"
        stats = ingest_cards(keyword, raw)
        return {"keyword": keyword, "generated": len(raw), **stats, "error": error}
    stats = ingest_cards(keyword, raw)
    return {"keyword": keyword, "generated": len(raw), **stats, "error": None}
