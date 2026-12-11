"""采集日志：失败不再静默，写入 data/collect.log。"""
from datetime import datetime, timezone
from . import config as cfg_mod

def log(msg: str) -> None:
    try:
        path = cfg_mod.data_path("collect.log")
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"{datetime.now(timezone.utc).isoformat()} {msg}\n")
    except Exception:
        pass
