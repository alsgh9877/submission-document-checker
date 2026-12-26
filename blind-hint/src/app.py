"""Tiny local demo server: input screen -> result screen. No storage."""
from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from blind_hint import AIAdapter, check_text, redact

HTML = Path(__file__).with_name("index.html").read_text(encoding="utf-8")


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        if self.path == "/api/ai-status":
            return self._json(AIAdapter().status())
        body = HTML.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("Content-Length", 0))
        payload = json.loads(self.rfile.read(length) or b"{}")
        text = str(payload.get("text", ""))[:20000]
        result = {"findings": check_text(text), "redacted_preview": redact(text)}
        if payload.get("use_ai"):
            result["ai"] = AIAdapter().review(text, consent=bool(payload.get("consent")))
        else:
            result["ai"] = {"ran": False, "reason": "AI 기능이 꺼져 있음"}
        self._json(result)

    def _json(self, obj):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):  # keep demo quiet; never log input text
        pass


if __name__ == "__main__":
    print("http://127.0.0.1:8765")
    HTTPServer(("127.0.0.1", 8765), Handler).serve_forever()
