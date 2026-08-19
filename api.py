"""React 뷰어에 리포트를 공급하는 JSON API.

React는 SQLite를 직접 읽을 수 없으므로 이 서버가 사이에 선다. 조회는 `storage`
모듈을 그대로 사용하므로 스키마가 바뀌어도 규칙이 갈라지지 않는다.

    python api.py

React 개발 서버(3000)가 `/api` 요청을 이 서버로 넘기도록 web/vite.config.js에
프록시가 설정되어 있다.
"""

from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import storage


HOST = "127.0.0.1"
PORT = 8000


class ReportApiHandler(BaseHTTPRequestHandler):
    """리포트 목록과 상세를 JSON으로 제공한다."""

    server_version = "ReportApi/1.0"

    def do_GET(self) -> None:  # noqa: N802 — BaseHTTPRequestHandler의 규약
        path = self.path.split("?", 1)[0].rstrip("/") or "/"

        if path == "/api/reports":
            reports = storage.list_reports()
            self._respond(200, {"count": len(reports), "reports": reports})
            return

        if path.startswith("/api/reports/"):
            raw_id = path[len("/api/reports/"):]
            if raw_id.isdigit():
                report = storage.get_report(int(raw_id))
                if report is not None:
                    self._respond(200, {"report": report})
                    return
            self._respond(404, {"error": "해당 번호의 리포트가 없습니다."})
            return

        self._respond(404, {"error": "없는 주소입니다."})

    def _respond(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: Any) -> None:
        print(f"{self.address_string()} {format % args}")


def main() -> None:
    storage.initialize()
    with ThreadingHTTPServer((HOST, PORT), ReportApiHandler) as httpd:
        print(f"리포트 API: http://{HOST}:{PORT}/api/reports  (종료: Ctrl+C)")
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\n종료합니다.")


if __name__ == "__main__":
    main()
