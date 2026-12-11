"""关键词提取：从用户偏好文件提取 N 个关键词并存入检索文件。

- 通过主模型（OpenAI 兼容接口）提取
- 已处理文件的 md5 记录在 data/file_hashes.json，未变化则跳过
- 提取结果写入 data/keywords.json（检索文件），按关键词去重
"""
from __future__ import annotations

import os
import re
from datetime import datetime, timezone
from typing import Dict, List

from . import config as cfg_mod
from . import hasher, llm_client
from .store import load_json, save_json


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


# ---------- 检索文件读写 ----------
def load_keywords() -> List[Dict]:
    return load_json(cfg_mod.data_path("keywords.json"), [])


def save_keywords(keywords: List[Dict]) -> None:
    save_json(cfg_mod.data_path("keywords.json"), keywords)


def add_keywords(new_keywords: List[str], source_file: str) -> List[Dict]:
    """把新关键词并入检索文件（去重，保留最新时间）。返回当前全部关键词。"""
    existing = load_keywords()
    by_lower = {k["keyword"].strip().lower(): k for k in existing}
    ts = _now()
    for kw in new_keywords:
        kw = (kw or "").strip()
        if not kw:
            continue
        key = kw.lower()
        if key in by_lower:
            by_lower[key]["extracted_at"] = ts
            by_lower[key]["source_file"] = source_file
        else:
            by_lower[key] = {
                "keyword": kw,
                "extracted_at": ts,
                "source_file": source_file,
            }
    result = list(by_lower.values())
    result.sort(key=lambda x: x.get("extracted_at", ""), reverse=True)
    save_keywords(result)
    return result


# ---------- 主模型提取 ----------
_SYSTEM_PROMPT = (
    "你是一个信息检索关键词提取专家。用户会给你一段描述其信息偏好的文本，"
    "请从中提炼出最适合用于联网检索的关键词或短语。"
)

_USER_PROMPT_TMPL = """请阅读下面的用户偏好文本，提炼出恰好 {n} 个最具检索价值的关键词/短语。

要求：
1. 关键词要具体、有信息量，适合直接用于搜索引擎（避免过于宽泛的词如"技术""新闻"）。
2. 优先使用中文；若原文为英文专业术语可保留英文。
3. 只返回 JSON 数组，不要任何解释，格式：["关键词1", "关键词2", "关键词3"]。

用户偏好文本：
\"\"\"
{text}
\"\"\"
"""


def _extract_via_model(text: str, n: int, model_cfg: Dict) -> List[str]:
    messages = [
        {"role": "system", "content": _SYSTEM_PROMPT},
        {"role": "user", "content": _USER_PROMPT_TMPL.format(n=n, text=text[:4000])},
    ]
    data = llm_client.chat_json(messages, model_cfg)
    if isinstance(data, dict):
        # 兼容 {"keywords": [...]} 形式
        for val in data.values():
            if isinstance(val, list):
                data = val
                break
    if not isinstance(data, list):
        raise llm_client.LLMError("模型未返回关键词数组")
    return [str(x) for x in data if str(x).strip()][:n]


# ---------- Mock 提取（无 Key 时演示用） ----------
_MOCK_VOCAB = [
    "AI Agent 多智能体",
    "大模型推理优化",
    "端侧 AI 设备",
    "RAG 检索增强",
    "AI 编程助手",
    "开源大模型",
    "长上下文模型",
    "AI 手机评测",
    "具身智能机器人",
    "AI 芯片",
]


def _extract_mock(text: str, n: int) -> List[str]:
    found: List[str] = []
    lower = text.lower()
    for term in _MOCK_VOCAB:
        key = term.lower().replace(" ", "")
        # 简单匹配：去除空格后看是否子串出现
        compact = re.sub(r"\s+", "", lower)
        if key in compact or any(chunk in compact for chunk in key.split() if len(chunk) > 1):
            found.append(term)
    if len(found) < n:
        # 补足默认
        for term in _MOCK_VOCAB:
            if term not in found:
                found.append(term)
            if len(found) >= n:
                break
    return found[:n]


def _extract_local(text: str, n: int) -> List[str]:
    """无模型可用时的本地降级提取：按偏好要点拆出短语关键词。

    规则：优先取 Markdown 列表项，按顿号/逗号/连词切分，去掉"最新进展"等泛化后缀，
    每条要点轮流取一个关键词，保证覆盖面。
    """
    # 1) 收集列表项；没有列表则退化为正文行
    bullets: List[str] = []
    for line in text.splitlines():
        m = re.match(r"^\s*(?:[-*+]|\d+[.、)])\s+(.+)$", line)
        if m:
            bullets.append(m.group(1).strip())
    sources = bullets or [l.strip() for l in text.splitlines() if l.strip()]

    _SUFFIX = re.compile(
        r"的?(?:最新进展|最新动态|最新资讯|技术突破|落地案例|新产品发布|产品发布|评测|动态|进展)$"
    )
    _PREFIX = re.compile(r"^(?:我是一名|我希望|我不|内容希望|链接|我)")

    per_bullet: List[List[str]] = []
    for s in sources:
        s = re.sub(r"^#+\s*", "", s).strip()  # 去掉标题符号
        if not s or _PREFIX.search(s):
            continue
        cands: List[str] = []
        # 按顿号/逗号/分号/句号及常见连词切分
        for part in re.split(r"[、，,；;。]|以及|与|和|及|/", s):
            p = _SUFFIX.sub("", part.strip()).strip()
            p = re.sub(r"\s+", " ", p)
            if 2 <= len(p) <= 18 and not _PREFIX.search(p):
                cands.append(p)
        if cands:
            per_bullet.append(cands)

    # 2) 每条要点轮流取一个，保证不同偏好方向都有覆盖
    result: List[str] = []
    seen = set()
    depth = 0
    while len(result) < n and any(depth < len(b) for b in per_bullet):
        for cands in per_bullet:
            if depth < len(cands):
                kw = cands[depth]
                if kw.lower() not in seen:
                    seen.add(kw.lower())
                    result.append(kw)
                    if len(result) >= n:
                        break
        depth += 1

    # 3) 不足则用默认词补齐
    if len(result) < n:
        for term in _MOCK_VOCAB:
            if term.lower() not in seen:
                seen.add(term.lower())
                result.append(term)
            if len(result) >= n:
                break
    return result[:n]


# ---------- 主流程 ----------
def extract_from_file(path: str) -> Dict:
    """处理单个偏好文件，返回 {file, changed, keywords, error, warning}。"""
    cfg = cfg_mod.load()
    result = {
        "file": os.path.basename(path),
        "changed": False,
        "keywords": [],
        "error": None,
        "warning": None,
    }

    if not os.path.exists(path):
        result["error"] = f"文件不存在: {path}"
        return result

    current_md5 = hasher.md5_file(path)
    hashes = load_json(cfg_mod.data_path("file_hashes.json"), {})
    recorded = hashes.get(os.path.basename(path), {})
    if recorded.get("md5") == current_md5:
        result["changed"] = False
        return result  # 未变化，跳过

    with open(path, "r", encoding="utf-8") as f:
        text = f.read()
    n = int(cfg.get("keywords_per_file", 3))

    try:
        if cfg.get("mock"):
            kws = _extract_mock(text, n)
        else:
            kws = _extract_via_model(text, n, cfg["main_model"])
    except Exception as e:  # noqa: BLE001
        # 模型不可用时降级为本地提取，保证采集链路继续
        kws = _extract_local(text, n)
        result["warning"] = f"主模型不可用，已本地降级提取: {e}"

    result["keywords"] = kws
    result["changed"] = True
    add_keywords(kws, os.path.basename(path))

    # 更新 md5 记录
    hashes[os.path.basename(path)] = {"md5": current_md5, "processed_at": _now()}
    save_json(cfg_mod.data_path("file_hashes.json"), hashes)
    return result


def run_extraction() -> List[Dict]:
    cfg = cfg_mod.load()
    return [extract_from_file(p) for p in cfg["preference_files_abs"]]
