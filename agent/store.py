"""线程安全的 JSON 文件读写（原子写入 + 全局锁）。"""
from __future__ import annotations

import json
import os
import tempfile
import threading
from typing import Any

_lock = threading.RLock()


def load_json(path: str, default: Any) -> Any:
    with _lock:
        if not os.path.exists(path):
            return default
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except (json.JSONDecodeError, OSError):
            return default


def save_json(path: str, data: Any) -> None:
    with _lock:
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        fd, tmp = tempfile.mkstemp(
            prefix=".tmp_", suffix=".json", dir=os.path.dirname(os.path.abspath(path))
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            os.replace(tmp, path)
        except Exception:
            try:
                os.remove(tmp)
            except OSError:
                pass
            raise
