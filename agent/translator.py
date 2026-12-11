"""语言库预翻译：采集时按语言库准备对应语言的卡片，刷卡时直接读缓存。

默认语言跟随连接端 agent（config.languages.default），语言库
（config.languages.library）默认只加载默认语言；用户添加其他语言后，
新采集的卡片会预先译好存入 card["translations"][lang]，
不再实时翻译，避免部分卡片转换不成功。
"""
from __future__ import annotations

import json
from typing import Dict, List

from . import config as cfg_mod
from . import llm_client

LANG_NAMES = {
    "zh-CN": "简体中文", "zh-TW": "繁體中文", "en": "English",
    "ja": "日本語", "ko": "한국어", "es": "Español",
    "fr": "Français", "de": "Deutsch",
}


def language_library() -> List[str]:
    langs = cfg_mod.load().get("languages") or {}
    default = langs.get("default") or "zh-CN"
    library = langs.get("library") or [default]
    if default not in library:
        library = [default] + library
    return library


def translate_card(card: Dict, lang: str, model_cfg: Dict) -> Dict:
    """把一张卡译成目标语言，返回 {title, summary, recommendation, tags}。"""
    payload = {
        "title": card.get("title", ""),
        "summary": card.get("summary", ""),
        "recommendation": card.get("recommendation", ""),
        "tags": card.get("tags", []),
    }
    messages = [
        {"role": "system", "content": "你是翻译，把信息卡译成目标语言，保持通俗、有灵性的推荐语气。只返回 JSON。"},
        {"role": "user", "content": (
            f"把以下信息卡译成{LANG_NAMES.get(lang, lang)}，"
            "返回 JSON：{\"title\":\"...\",\"summary\":\"...\",\"recommendation\":\"...\",\"tags\":[\"...\"]}\n"
            + json.dumps(payload, ensure_ascii=False)
        )},
    ]
    data = llm_client.chat_json(messages, model_cfg)
    if not isinstance(data, dict) or not data.get("title"):
        raise llm_client.LLMError("翻译未返回有效卡片")
    return {
        "title": str(data.get("title") or ""),
        "summary": str(data.get("summary") or ""),
        "recommendation": str(data.get("recommendation") or ""),
        "tags": [str(t) for t in (data.get("tags") or [])],
    }


def prepare_translations(card: Dict) -> Dict:
    """为语言库中非默认语言预翻译并写入 card['translations']；失败跳过该语言。"""
    cfg = cfg_mod.load()
    default = (cfg.get("languages") or {}).get("default") or "zh-CN"
    targets = [l for l in language_library() if l != default]
    if not targets or cfg.get("mock"):
        return card
    translations = card.setdefault("translations", {})
    for lang in targets:
        if lang in translations:
            continue
        try:
            translations[lang] = translate_card(card, lang, cfg["card_model"])
        except Exception:  # noqa: BLE001 - 单语言失败不阻断入库，前端兜底显示原文
            continue
    return card
