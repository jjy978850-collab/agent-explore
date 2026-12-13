"""加载并解析 config.json，提供统一的绝对路径与默认值。"""
from __future__ import annotations

import json
import os
from copy import deepcopy
from typing import Any, Dict

# 项目根目录：agent/ 的上一级
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

_DEFAULTS: Dict[str, Any] = {
    "mock": True,
    "main_model": {
        "api_base": "https://api.deepseek.com/v1",
        "api_key": "",
        "model": "deepseek-chat",
        "timeout": 60,
    },
    "card_model": {},  # 默认 agent 主模型：留空则全部复用 main_model
    "tavily": {
        "api_key": "",
        "endpoint": "https://api.tavily.com/search",
        "max_results": 5,
        "search_depth": "basic",
    },
    "preference_files": ["user_preferences.md"],
    "keywords_per_file": 3,
    "keyword_search_cooldown_hours": 24,
    "fast_cooldown_hours": 6,
    "run_interval_seconds": 3600,
    "data_dir": "data",
    "web_dir": "web",
    "server_host": "0.0.0.0",
    "server_port": 8080,
    # 质量过滤阈值 0-10，0 关闭；评分失败时全部保留
    "quality_threshold": 4,
    # 事件聚合相似度阈值 0-1：越高合并越少（卡片越多），越低越容易把
    # 不同事件误合并成一张。实测 0.25 出现过 5 条不同结果并成 1 张，
    # 默认提高到 0.35；刷卡觉得重复多就调低，觉得信息被吞就调高。
    "event_cluster_threshold": 0.35,
    # 卡片过期天数，0 = 永不过期
    "card_max_age_days": 14,
    # 刷卡偏好学习：留下/滑走调整后续推荐权重（本地统计，不调模型）。
    # enabled 关掉或 strength 设 0 即回到原推荐；strength 越大影响越明显（0-3）。
    "swipe_learning": {"enabled": True, "strength": 1.0},
    "languages": {
        "default": "zh-CN",
        "library": ["zh-CN"],
        "available": ["zh-TW", "en", "ja", "ko", "es", "fr", "de"],
    },
    "sources": {"rss_feeds": []},
}


def _validate(cfg: Dict[str, Any]) -> None:
    """配置校验：类型/范围不对时给出能看懂的报错，而不是深处抛栈。

    只校验会让程序直接崩掉或行为明显异常的字段；未知字段放行，
    方便用户在 config.json 里放自己的注释键（_comment 等）。
    """
    def fail(key: str, want: str, got: Any) -> None:
        raise ValueError(
            f"config.json 配置错误：{key} 应为{want}，实际是 {got!r}。"
            "可对照 config.example.json 修改。"
        )

    if not isinstance(cfg.get("mock"), bool):
        fail("mock", "布尔值 true/false", cfg.get("mock"))
    for key in ("main_model", "card_model", "tavily", "languages", "sources", "swipe_learning"):
        if not isinstance(cfg.get(key), dict):
            fail(key, "对象 {}", cfg.get(key))
    prefs = cfg.get("preference_files")
    if not isinstance(prefs, list) or not all(isinstance(p, str) for p in prefs):
        fail("preference_files", "字符串数组", prefs)
    for key in ("data_dir", "web_dir", "server_host"):
        if not isinstance(cfg.get(key), str) or not cfg[key]:
            fail(key, "非空字符串", cfg.get(key))

    def num(key: str, lo: float, hi: float) -> None:
        v = cfg.get(key)
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            fail(key, f"{lo}~{hi} 的数字", v)
        if not lo <= float(v) <= hi:
            fail(key, f"{lo}~{hi} 的数字", v)

    num("server_port", 1, 65535)
    num("keywords_per_file", 1, 50)
    num("keyword_search_cooldown_hours", 0, 24 * 30)
    num("fast_cooldown_hours", 0, 24 * 30)
    num("run_interval_seconds", 60, 24 * 3600 * 7)
    num("quality_threshold", 0, 10)
    num("event_cluster_threshold", 0, 1)
    num("card_max_age_days", 0, 3650)
    swipe = cfg.get("swipe_learning") or {}
    if not isinstance(swipe.get("enabled", True), bool):
        fail("swipe_learning.enabled", "布尔值 true/false", swipe.get("enabled"))
    strength = swipe.get("strength", 1.0)
    if isinstance(strength, bool) or not isinstance(strength, (int, float)) or not 0 <= float(strength) <= 3:
        fail("swipe_learning.strength", "0~3 的数字", strength)


def _deep_merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    result = deepcopy(base)
    for key, value in (override or {}).items():
        if (
            key in result
            and isinstance(result[key], dict)
            and isinstance(value, dict)
        ):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = value
    return result


_config: Dict[str, Any] | None = None


def load(force: bool = False) -> Dict[str, Any]:
    global _config
    if _config is not None and not force:
        return _config
    path = os.path.join(BASE_DIR, "config.json")
    raw: Dict[str, Any] = {}
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                raw = json.load(f)
        except json.JSONDecodeError as e:
            raise ValueError(
                f"config.json 不是合法 JSON（第 {e.lineno} 行第 {e.colno} 列：{e.msg}）。"
                "常见原因是多了逗号或用了中文标点，可对照 config.example.json 检查。"
            ) from e
        if not isinstance(raw, dict):
            raise ValueError("config.json 顶层应为对象 {}，可对照 config.example.json 修改。")
    cfg = _deep_merge(_DEFAULTS, raw)
    _validate(cfg)

    # 默认 agent 主模型：card_model 缺省复用 main_model
    if not cfg.get("card_model"):
        cfg["card_model"] = deepcopy(cfg["main_model"])

    # 相对路径转绝对
    data_dir = cfg["data_dir"]
    if not os.path.isabs(data_dir):
        data_dir = os.path.join(BASE_DIR, data_dir)
    cfg["data_dir_abs"] = data_dir
    os.makedirs(data_dir, exist_ok=True)

    web_dir = cfg["web_dir"]
    if not os.path.isabs(web_dir):
        web_dir = os.path.join(BASE_DIR, web_dir)
    cfg["web_dir_abs"] = web_dir

    # 偏好文件转绝对
    cfg["preference_files_abs"] = [
        p if os.path.isabs(p) else os.path.join(BASE_DIR, p)
        for p in cfg.get("preference_files", [])
    ]

    _config = cfg
    return cfg


def data_path(name: str) -> str:
    cfg = load()
    return os.path.join(cfg["data_dir_abs"], name)
