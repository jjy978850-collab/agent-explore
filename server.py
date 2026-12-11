"""轻量 HTTP 服务：前端卡库 + 采集 API + 周期调度启动。

依赖仅标准库 + requests。运行：python3 server.py
"""
from __future__ import annotations

import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

from agent import card_maker, config as cfg_mod, extractor, runner

CONFIG = cfg_mod.load()
WEB_DIR = CONFIG["web_dir_abs"]

_MIME = {
    ".html": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
}


class Handler(BaseHTTPRequestHandler):
    server_version = "InfoCardAgent/1.0"

    def log_message(self, fmt, *args):  #  quieter logs
        pass

    # ---------- helpers ----------
    def _send_json(self, obj, status: int = 200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, abs_path: str):
        if not os.path.isfile(abs_path):
            self._send_json({"error": "not found"}, 404)
            return
        ext = os.path.splitext(abs_path)[1].lower()
        ctype = _MIME.get(ext, "application/octet-stream")
        with open(abs_path, "rb") as f:
            data = f.read()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    # ---------- GET ----------
    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        if path == "/" or path == "/index.html":
            self._send_file(os.path.join(WEB_DIR, "index.html"))
            return
        if path == "/api/cards":
            self._send_json({"cards": card_maker.load_cards()})
            return
        if path == "/api/keywords":
            self._send_json({"keywords": extractor.load_keywords()})
            return
        if path == "/api/status":
            self._send_json(runner.get_state())
            return
        if path == "/api/last-report":
            st = runner.get_state()
            self._send_json(st.get("last_run_report") or {"info": "尚未运行"})
            return
        if path.startswith("/api/"):
            self._send_json({"error": "unknown api"}, 404)
            return
        # 静态资源
        safe = os.path.normpath(path).lstrip("/")
        self._send_file(os.path.join(WEB_DIR, safe))

    # ---------- POST ----------
    def do_POST(self):
        parsed = urlparse(self.path)
        if parsed.path == "/api/run":
            # 后台触发，避免阻塞请求
            threading.Thread(target=runner.run_pipeline, daemon=True).start()
            self._send_json({"ok": True, "message": "已触发采集任务"})
            return
        self._send_json({"error": "method not allowed"}, 405)


def main():
    host = CONFIG.get("server_host", "0.0.0.0")
    port = int(CONFIG.get("server_port", 8080))
    server = ThreadingHTTPServer((host, port), Handler)
    # 启动周期调度（首次立即跑一次）
    scheduler = runner.Scheduler()
    scheduler.start(run_immediately=True)
    print(f"[server] 卡库前端: http://localhost:{port}/")
    print(f"[server] 采集间隔: {scheduler.interval} 秒 | mock={CONFIG.get('mock')}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        scheduler.stop()
        server.shutdown()


if __name__ == "__main__":
    main()
