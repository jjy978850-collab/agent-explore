"""文件 MD5 哈希计算。"""
from __future__ import annotations

import hashlib
import os


def md5_file(path: str, chunk_size: int = 1 << 20) -> str:
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(chunk_size), b""):
            h.update(chunk)
    return h.hexdigest()


def file_changed(path: str, recorded_md5: str | None) -> bool:
    """文件不存在或 md5 不一致即视为变化。"""
    if not os.path.exists(path):
        return False
    if recorded_md5 is None:
        return True
    return md5_file(path) != recorded_md5
