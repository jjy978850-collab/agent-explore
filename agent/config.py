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
    "run_interval_seconds": 3600,
    "data_dir": "data",
    "web_dir": "web",
    "server_host": "0.0.0.0",
    "server_port": 8080,
}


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
        with open(path, "r", encoding="utf-8") as f:
            raw = json.load(f)
    cfg = _deep_merge(_DEFAULTS, raw)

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
