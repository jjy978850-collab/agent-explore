"""刷卡偏好学习：只用留下/滑走信号，本地统计，不调用模型。

信号分两类：
- 主题：卡片 tags + keyword（卡片自己声明的主题，不做额外推断）
- 表达风格：从标题/摘要/推荐语里用确定性规则提取的长度、语气等特征

权重存在 data/swipe_preferences.json，可直接打开核查。没有刷卡记录、
功能关闭或文件损坏时，一律退回原来的推荐顺序，绝不报错中断。
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Dict, List, Tuple

from . import config as cfg_mod
from .log import log
from .store import load_json, save_json

PROFILE_FILE = "swipe_preferences.json"
_MAX_SIGNALS = 1000  # 主题/风格条目上限，防文件无限长大
_KEEP_ALIASES = {"keep", "like", "save", "right"}
_SKIP_ALIASES = {"skip", "dismiss", "pass", "left"}

_STYLE_LABELS = {
    "length:short": "短卡片",
    "length:medium": "中等长度卡片",
    "length:long": "长卡片",
    "voice:personal": "带个人建议的表达",
    "voice:neutral": "中性陈述的表达",
    "data:numbers": "带具体数字的表达",
    "tone:question": "提问式表达",
    "tone:exclaim": "感叹式表达",
    "structure:steps": "分步骤/清单式表达",
}

_PERSONAL_MARKERS = ("你", "建议", "值得", "试试", "适合", "可以先", "不妨")
_STEP_MARKERS = ("第一步", "首先", "然后", "步骤", "清单", "1.", "1、", "①")


def settings(cfg: Dict | None = None) -> Tuple[bool, float]:
    """读取开关与强度；配置异常时退回默认值（开、强度 1）。"""
    try:
        raw = (cfg or cfg_mod.load()).get("swipe_learning") or {}
        if not isinstance(raw, dict):
            return True, 1.0
        enabled = raw.get("enabled", True)
        strength = float(raw.get("strength", 1.0))
        if isinstance(raw.get("strength"), bool):
            strength = 1.0
        return bool(enabled), max(0.0, min(3.0, strength))
    except Exception:
        return True, 1.0


def normalize_action(action: object) -> str | None:
    if not isinstance(action, str):
        return None
    a = action.strip().lower()
    if a in _KEEP_ALIASES:
        return "keep"
    if a in _SKIP_ALIASES:
        return "skip"
    return None


def extract_topics(card: Dict) -> List[str]:
    """主题信号：tags + keyword，去重、限量，不推断卡片没声明的主题。"""
    seen: List[str] = []
    raw = list(card.get("tags") or [])
    if card.get("keyword"):
        raw.append(card["keyword"])
    for item in raw:
        topic = str(item).strip().lower()
        if topic and topic not in seen:
            seen.append(topic)
        if len(seen) >= 8:
            break
    return seen


def extract_styles(card: Dict) -> List[str]:
    """表达风格信号：纯本地规则，同一张卡永远得到同一组特征。"""
    title = str(card.get("title") or "")
    summary = str(card.get("summary") or "")
    recommendation = str(card.get("recommendation") or "")
    body = summary + recommendation
    text = title + body

    styles: List[str] = []
    if len(body) <= 90:
        styles.append("length:short")
    elif len(body) <= 200:
        styles.append("length:medium")
    else:
        styles.append("length:long")

    if recommendation.strip() or any(m in text for m in _PERSONAL_MARKERS):
        styles.append("voice:personal")
    else:
        styles.append("voice:neutral")

    if re.search(r"\d", text) or "%" in text:
        styles.append("data:numbers")
    if "?" in text or "？" in text:
        styles.append("tone:question")
    if "!" in text or "！" in text:
        styles.append("tone:exclaim")
    if any(m in text for m in _STEP_MARKERS):
        styles.append("structure:steps")
    return styles


def _empty_profile() -> Dict:
    return {
        "version": 1,
        "counts": {"keep": 0, "skip": 0},
        "topics": {},
        "styles": {},
        "updated_at": None,
    }


def _weight(keep: int, skip: int) -> float:
    """平滑权重 -1~1：刷得越多越接近极值，单次信号只轻推。"""
    return round((keep - skip) / (keep + skip + 2), 4)


def _sanitize(raw: object) -> Dict:
    profile = _empty_profile()
    if not isinstance(raw, dict):
        return profile
    counts = raw.get("counts") if isinstance(raw.get("counts"), dict) else {}
    for action in ("keep", "skip"):
        value = counts.get(action, 0)
        profile["counts"][action] = value if isinstance(value, int) and value > 0 else 0
    for section in ("topics", "styles"):
        entries = raw.get(section) if isinstance(raw.get(section), dict) else {}
        clean = {}
        for name, entry in entries.items():
            if not isinstance(name, str) or not isinstance(entry, dict):
                continue
            keep = entry.get("keep", 0)
            skip = entry.get("skip", 0)
            keep = keep if isinstance(keep, int) and keep > 0 else 0
            skip = skip if isinstance(skip, int) and skip > 0 else 0
            if keep or skip:
                clean[name] = {"keep": keep, "skip": skip, "weight": _weight(keep, skip)}
        profile[section] = clean
    if isinstance(raw.get("updated_at"), str):
        profile["updated_at"] = raw["updated_at"]
    return profile


def profile_path() -> str:
    return cfg_mod.data_path(PROFILE_FILE)


def load_profile(path: str | None = None) -> Dict:
    """读权重文件；缺失/损坏都返回空画像（等于没有刷卡历史）。"""
    try:
        return _sanitize(load_json(path or profile_path(), {}))
    except Exception as e:  # noqa: BLE001 - 学习失败不能拖垮推荐
        log(f"[swipe-learning] profile load failed, using empty: {e}")
        return _empty_profile()


def has_history(profile: Dict) -> bool:
    counts = profile.get("counts") or {}
    return bool(counts.get("keep") or counts.get("skip"))


def record_swipe(card: Dict, action: object, path: str | None = None) -> Dict:
    """记录一次留下/滑走并更新权重。返回更新后的画像。

    action 非法抛 ValueError（调用方转 400）；写文件失败抛 OSError，
    调用方应捕获并照常让用户刷卡。
    """
    normalized = normalize_action(action)
    if normalized is None:
        raise ValueError(f"unknown swipe action: {action!r}")
    profile = load_profile(path)
    profile["counts"][normalized] += 1
    for section, signals in (
        ("topics", extract_topics(card)),
        ("styles", extract_styles(card)),
    ):
        entries = profile[section]
        for signal in signals:
            entry = entries.setdefault(signal, {"keep": 0, "skip": 0, "weight": 0.0})
            entry[normalized] += 1
            entry["weight"] = _weight(entry["keep"], entry["skip"])
        if len(entries) > _MAX_SIGNALS:
            weakest = sorted(
                entries, key=lambda k: entries[k]["keep"] + entries[k]["skip"]
            )[: len(entries) - _MAX_SIGNALS]
            for key in weakest:
                del entries[key]
    profile["updated_at"] = datetime.now(timezone.utc).isoformat()
    save_json(path or profile_path(), profile)
    return profile


def score_card(card: Dict, profile: Dict, strength: float = 1.0) -> float:
    """一张卡的偏好分：主题占 70%，表达风格占 30%。无历史时为 0。"""
    if not has_history(profile):
        return 0.0

    def average(section: str, signals: List[str]) -> float:
        if not signals:
            return 0.0
        entries = profile.get(section) or {}
        total = sum((entries.get(s) or {}).get("weight", 0.0) for s in signals)
        return total / len(signals)

    score = 0.7 * average("topics", extract_topics(card)) + 0.3 * average(
        "styles", extract_styles(card)
    )
    return round(strength * score, 4)


def rank_cards(
    cards: List[Dict],
    profile: Dict | None = None,
    cfg: Dict | None = None,
) -> List[Dict]:
    """按偏好分降序排卡（同分保持原顺序），并给每张卡标注 preference_score。

    关闭功能、强度为 0 或没有刷卡历史时原样返回（分数全 0），
    与加这个功能之前的推荐完全一致。返回的是副本，不改入库数据。
    """
    enabled, strength = settings(cfg)
    profile = profile if profile is not None else load_profile()
    annotated = []
    for card in cards:
        copy = dict(card)
        copy["preference_score"] = (
            score_card(card, profile, strength) if enabled and strength > 0 else 0.0
        )
        annotated.append(copy)
    if not enabled or strength <= 0 or not has_history(profile):
        return annotated
    # Python sort 稳定：同分保持原有（最新在前）顺序
    return sorted(annotated, key=lambda c: c["preference_score"], reverse=True)


def preference_prompt(profile: Dict | None = None, cfg: Dict | None = None) -> str:
    """把刷卡信号翻成给制卡模型的一小段说明；无历史时返回空串。

    只陈述留下/滑走实际反映的主题与风格，不推断未表现的偏好。
    """
    enabled, _ = settings(cfg)
    if not enabled:
        return ""
    profile = profile if profile is not None else load_profile()
    if not has_history(profile):
        return ""

    def top(section: str, positive: bool, labels: Dict | None = None) -> List[str]:
        items = [
            (name, entry["weight"])
            for name, entry in (profile.get(section) or {}).items()
            if (entry["weight"] > 0) == positive and entry["weight"] != 0
        ]
        items.sort(key=lambda kv: kv[1], reverse=positive)
        names = [(labels or {}).get(name, name) for name, _ in items[:5]]
        return names

    lines = ["刷卡记录反映的偏好（只依据他留下/滑走过的卡片，不要推断其他偏好）："]
    liked_topics, skipped_topics = top("topics", True), top("topics", False)
    liked_styles = top("styles", True, _STYLE_LABELS)
    skipped_styles = top("styles", False, _STYLE_LABELS)
    if liked_topics:
        lines.append(f"- 他留下的卡片多是这些主题：{'、'.join(liked_topics)}")
    if skipped_topics:
        lines.append(f"- 他滑走的卡片多是这些主题：{'、'.join(skipped_topics)}")
    if liked_styles:
        lines.append(f"- 他留下的卡片表达风格：{'、'.join(liked_styles)}")
    if skipped_styles:
        lines.append(f"- 他滑走的卡片表达风格：{'、'.join(skipped_styles)}")
    return "\n".join(lines) if len(lines) > 1 else ""
