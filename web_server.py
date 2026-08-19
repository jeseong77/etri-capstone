from __future__ import annotations

import json
import re
from functools import partial
from http.server import HTTPServer, SimpleHTTPRequestHandler
from pathlib import Path
from typing import Any

import storage


WEB_ROOT = Path(__file__).resolve().parent / "web"
PORT = 3000
REPORT_DETAIL_PATH = re.compile(r"^/api/reports/(\d+)$")


class ReportWebHandler(SimpleHTTPRequestHandler):
    """web/ 의 정적 파일과 리포트 조회 API를 함께 제공한다.

    MCP Server는 stdio로만 통신하므로 브라우저가 직접 호출할 수 없다.
    화면에 필요한 조회 두 가지만 storage 모듈을 재사용해 노출한다.
    """

    def do_GET(self) -> None:
        if self.path == "/api/reports":
            self._send_json(200, {"reports": storage.fetch_report_summaries()})
            return

        detail = REPORT_DETAIL_PATH.match(self.path)
        if detail is not None:
            self._send_report(int(detail.group(1)))
            return

        super().do_GET()

    def _send_report(self, report_id: int) -> None:
        report = storage.fetch_report(report_id)
        if report is None:
            self._send_json(
                404,
                {"error": f"report_id {report_id} 리포트를 찾을 수 없습니다."},
            )
            return

        self._send_json(200, report)

    def _send_json(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def main() -> None:
    storage.initialize_database()
    handler = partial(ReportWebHandler, directory=str(WEB_ROOT))
    print(f"리포트 뷰어: http://localhost:{PORT}")
    HTTPServer(("127.0.0.1", PORT), handler).serve_forever()


if __name__ == "__main__":
    main()
