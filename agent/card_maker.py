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

import json

from . import config as cfg_mod
from .log import log
from . import llm_client, swipe_learning
from .store import load_json, save_json
from .translator import prepare_translations


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def load_cards(include_stale: bool = False, ranked: bool = True) -> List[Dict]:
    cards = _load_cards_raw()
    if include_stale:
        # 入库等内部路径用 ranked=False，避免 preference_score 写回 cards.json
        return swipe_learning.rank_cards(cards) if ranked else cards
    # 卡片过期：超过 card_max_age_days（默认14天）的卡移出刷卡池，文件里保留
    from datetime import datetime, timedelta, timezone
    days = float(cfg_mod.load().get("card_max_age_days", 14))
    if days <= 0:
        return swipe_learning.rank_cards(cards) if ranked else cards
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    fresh = []
    for c in cards:
        try:
            ts = datetime.fromisoformat(c.get("created_at", ""))
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=timezone.utc)
            if ts >= cutoff:
                fresh.append(c)
        except Exception:
            fresh.append(c)
    fresh = fresh or cards
    return swipe_learning.rank_cards(fresh) if ranked else fresh


def _load_cards_raw() -> List[Dict]:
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
1. 结果已按事件分组（group 字段相同为同一事件）：同一事件只生成一张卡片，综合各家报道说清全貌，url 用信息最全的一条，其余链接放进 sources 数组。不同事件各一张。
2. title：中文标题，简洁有信息量。
3. summary：2~3 句通俗中文讲清核心内容，像懂他的朋友转述，不要新闻腔。
4. recommendation：一句给他的建议——这条信息为什么值得他看、和他关注的方向有什么关系、可以怎么用。结合他的偏好与性格表达。
5. tags：3~5 个核心标签（中文或英文术语）。
6. 只返回 JSON 数组，不要任何解释。格式：
[{{"title":"...","summary":"...","recommendation":"...","tags":["..."],"url":"...","sources":["..."]}}]

搜索结果：
{results_json}
"""


def _load_preferences() -> str:
    """读取偏好文件：智能体了解用户的依据（偏好+性格+表达方式）。"""
    cfg = cfg_mod.load()
    texts = []
    # 用绝对路径：从任意目录启动 server.py 都能读到偏好文件
    for name in cfg.get("preference_files_abs") or cfg.get("preference_files", []):
        try:
            texts.append(pathlib.Path(name).read_text(encoding="utf-8"))
        except OSError:
            pass
    base = "\n".join(texts) or "（暂无偏好记录，按通用通俗风格推荐）"
    # 刷卡学到的主题/风格偏好附在后面；无历史或学习失败时不影响制卡
    try:
        learned = swipe_learning.preference_prompt()
    except Exception as e:  # noqa: BLE001
        log(f"[swipe-learning] prompt summary failed: {e}")
        learned = ""
    return f"{base}\n\n{learned}" if learned else base



def _cluster_events(results: List[Dict]) -> List[List[Dict]]:
    """事件聚合：标题词集相似的结果归为同一事件，制卡时合并成一张。

    阈值可配置（event_cluster_threshold，默认 0.35）：调高合并更少、
    卡片更多；调低合并更多。只和每组第一条（代表）比相似度，
    避免链式合并把不同事件滚雪球并成一组。
    """
    threshold = float(cfg_mod.load().get("event_cluster_threshold", 0.35))

    def tokens(title: str):
        text = (title or "").lower()
        toks = set(re.findall(r"[a-z0-9]+", text))
        for run in re.findall(r"[\u4e00-\u9fff]+", text):
            toks.update(run[i:i+2] for i in range(len(run) - 1))
        return toks

    def result_tokens(r: Dict):
        return tokens(r.get("title", "") + " " + (r.get("content") or "")[:120])

    clusters: List[List[Dict]] = []
    representatives = []  # 与 clusters 一一对应的代表词集，避免重复分词
    for r in results:
        rt = result_tokens(r)
        placed = False
        for cluster, ct in zip(clusters, representatives):
            if rt and ct and len(rt & ct) / max(1, len(rt | ct)) >= threshold:
                cluster.append(r)
                placed = True
                break
        if not placed:
            clusters.append([r])
            representatives.append(rt)
    return clusters



def _score_results(results: List[Dict], preferences: str) -> List[Dict]:
    """质量评分：主模型按相关性/新鲜度/信息量打 0-10 分。

    给别人用的考虑：阈值可配置（quality_threshold，默认 4 偏宽松），
    评分失败时全部保留（宁可多刷一张，不误杀）；分数存进卡片，
    前端/用户可自行判断，不做黑箱过滤。
    """
    cfg = cfg_mod.load()
    threshold = float(cfg.get("quality_threshold", 4))
    if cfg.get("mock") or threshold <= 0 or not results:
        return results
    try:
        payload = [{"i": i, "title": r.get("title", ""), "content": (r.get("content") or "")[:300]}
                   for i, r in enumerate(results)]
        messages = [
            {"role": "system", "content": "你是信息质量评审。按与用户偏好的相关性、新鲜度、信息量给每条打 0-10 分。广告稿、标题党、过时重复内容低分。必须为每一条都打分，输出 JSON 对象 {\"scores\":[{\"i\":0,\"score\":8},{\"i\":1,\"score\":3}]}，条数与输入一致，不要只输出一条。"},
            {"role": "user", "content": f"用户偏好：\n{preferences[:1000]}\n\n待评结果：\n{json.dumps(payload, ensure_ascii=False)}"},
        ]
        data = llm_client.chat_json(messages, cfg.get("main_model") or cfg.get("card_model") or {})
        if isinstance(data, dict):
            data = [data] if "i" in data else (data.get("scores") or data.get("results") or [])
        scores = {int(d["i"]): float(d["score"]) for d in data if isinstance(d, dict) and "i" in d}
    except Exception as e:
        log(f"[quality] scoring failed, keeping all: {e}")
        return results
    kept = []
    for i, r in enumerate(results):
        score = scores.get(i)
        if score is None or score >= threshold:
            kept.append({**r, "quality_score": score})
    return kept or results


def _make_via_model(keyword: str, results: List[Dict], model_cfg: Dict) -> List[Dict]:
    if not results:
        return []
    results = _score_results(results, _load_preferences())
    clusters = _cluster_events(results)
    payload = [
        {"group": gi, "title": r.get("title", ""), "url": r.get("url", ""),
         "content": r.get("content", ""), "source": r.get("source", "")}
        for gi, cluster in enumerate(clusters) for r in cluster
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

    # 质量分按 url 回填到卡片（README 承诺分数存卡、不做黑箱过滤）
    score_by_url = {r.get("url"): r.get("quality_score") for r in results}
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
                "sources": [str(u).strip() for u in (item.get("sources") or []) if str(u).strip()],
                "tags": [str(t).strip() for t in (item.get("tags") or []) if str(t).strip()],
                "url": url,
                "quality_score": score_by_url.get(url),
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
    cards = load_cards(include_stale=True, ranked=False)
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
                "sources": c.get("sources") or [],
                "tags": c.get("tags") or [],
                "quality_score": c.get("quality_score"),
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
    existing_urls = {c["url"] for c in load_cards(include_stale=True, ranked=False)}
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
