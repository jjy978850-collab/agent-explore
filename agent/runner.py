"""编排整个采集流水线，并提供周期调度。

流水线：提取关键词 -> 对每个关键词联网检索（24h 去重）-> 生成中文卡片入库。
"""
from __future__ import annotations

import threading
import time
import traceback
from datetime import datetime, timezone
from typing import Dict, List

from . import card_maker, config as cfg_mod, extractor, searcher


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


# 运行状态（单进程内共享）
_state_lock = threading.RLock()
_state: Dict = {
    "last_run_at": None,
    "last_run_status": "idle",  # idle | running | ok | error
    "last_run_report": None,
    "running": False,
    "runs": 0,
}


def get_state() -> Dict:
    with _state_lock:
        return {
            **_state,
            "keywords_total": len(extractor.load_keywords()),
            "cards_total": len(card_maker.load_cards()),
        }


def run_pipeline() -> Dict:
    """执行一次完整采集，返回报告。"""
    with _state_lock:
        if _state["running"]:
            return {"error": "已有任务在运行中"}
        _state["running"] = True
        _state["last_run_status"] = "running"

    report: Dict = {
        "started_at": _now(),
        "extraction": [],
        "searches": [],
        "cards": {"added": 0, "total": 0},
        "errors": [],
        "warnings": [],
    }
    try:
        # 1. 关键词提取（基于偏好文件 md5 变化）
        report["extraction"] = extractor.run_extraction()
        for ex in report["extraction"]:
            if ex.get("error"):
                report["errors"].append(f"[提取] {ex['file']}: {ex['error']}")
            if ex.get("warning"):
                report["warnings"].append(f"[提取] {ex['file']}: {ex['warning']}")

        # 2. 对检索文件中的每个关键词检索并生成卡片
        keywords = extractor.load_keywords()
        # 关键词进化：从近期卡片标签衍生探索关键词，打破同质化
        known = {k["keyword"] for k in keywords}
        tag_count: Dict[str, int] = {}
        for c in card_maker.load_cards():
            for t in c.get("tags") or []:
                if t and t not in known:
                    tag_count[t] = tag_count.get(t, 0) + 1
        for tag, _ in sorted(tag_count.items(), key=lambda x: -x[1])[:3]:
            keywords.append({"keyword": tag, "exploration": True})
        for kw_entry in keywords:
            kw = kw_entry["keyword"]
            sres = searcher.search_keyword(kw)
            report["searches"].append(
                {
                    "keyword": kw,
                    "cached": sres["cached"],
                    "result_count": len(sres["results"]),
                    "error": sres["error"],
                }
            )
            if sres["error"]:
                report["errors"].append(f"[检索] {kw}: {sres['error']}")
                continue
            cres = card_maker.make_cards_for_keyword(kw, sres["results"])
            report["cards"]["added"] += cres.get("added", 0)
            if cres.get("error"):
                # 卡片模型失败时已回退直采，记为告警而非失败
                report["warnings"].append(f"[卡片] {kw}: {cres['error']}")

        report["cards"]["total"] = len(card_maker.load_cards())
        report["finished_at"] = _now()
        report["ok"] = True

        with _state_lock:
            _state["last_run_status"] = "ok"
            _state["last_run_report"] = report
            _state["last_run_at"] = report["finished_at"]
            _state["runs"] += 1
    except Exception as e:  # noqa: BLE001
        report["ok"] = False
        report["error"] = str(e)
        report["traceback"] = traceback.format_exc()
        with _state_lock:
            _state["last_run_status"] = "error"
            _state["last_run_report"] = report
            _state["last_run_at"] = _now()
    finally:
        with _state_lock:
            _state["running"] = False
    return report


class Scheduler:
    """后台线程周期性执行流水线。"""

    def __init__(self, interval_seconds: int | None = None):
        cfg = cfg_mod.load()
        self.interval = interval_seconds or int(cfg.get("run_interval_seconds", 3600))
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()

    def start(self, run_immediately: bool = True) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._loop, args=(run_immediately,), daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self, run_immediately: bool = False) -> None:
        # 首次运行放在后台线程，避免阻塞 HTTP 服务启动
        if run_immediately:
            try:
                run_pipeline()
            except Exception:  # noqa: BLE001
                pass
        while not self._stop.is_set():
            # 分段 sleep，便于及时停止
            slept = 0
            while slept < self.interval and not self._stop.is_set():
                time.sleep(min(5, self.interval - slept))
                slept += 5
            if self._stop.is_set():
                break
            try:
                run_pipeline()
            except Exception:  # noqa: BLE001
                pass
