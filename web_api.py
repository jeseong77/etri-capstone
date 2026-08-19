"""저장된 리포트를 웹 화면에 보여주기 위한 HTTP 서버.

MCP 서버는 표준 입출력으로만 이야기하므로 브라우저가 직접 붙을 수 없다.
그래서 같은 SQLite 파일을 읽는 작은 HTTP 서버를 따로 둔다. 이 서버는 읽기만
하고 아무것도 바꾸지 않는다.

한 서버가 화면 파일과 자료를 함께 내주므로 주소가 하나뿐이고, 브라우저가
다른 주소로 요청할 때 생기는 CORS 문제도 없다.

실행: python web_api.py   ->   http://localhost:3000
"""
from __future__ import annotations

import json
import mimetypes
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import db
import report_render

PORT = 3000
WEB_DIR = Path(__file__).resolve().parent / "web"

# /api/reports/12 처럼 번호가 붙은 주소를 알아보기 위한 틀
DETAIL_PATTERN = re.compile(r"^/api/(reports|papers|comparisons)/(\d+)$")


def _report_detail(report_id: int) -> dict[str, Any]:
    """상세 화면이 필요한 것을 한 번에 담아 돌려준다.

    본문 Markdown을 HTML로 바꾼 것과 인용수 그래프를 서버에서 만들어 보낸다.
    내보낸 파일과 화면이 같은 코드를 쓰므로 두 결과가 어긋나지 않는다.
    """
    report = db.get_report(report_id)
    papers = report["papers"]
    return {
        **report,
        "body_html": report_render.md_to_html(report["body_markdown"]),
        "chart_svg": report_render.chart_svg(papers),
    }


class Handler(BaseHTTPRequestHandler):
    server_version = "etri-capstone-web"

    def log_message(self, fmt: str, *args: Any) -> None:
        # 기본 로그는 요청마다 한 줄씩 찍어 시끄럽다. 오류만 남긴다.
        if not str(args[1] if len(args) > 1 else "").startswith("2"):
            super().log_message(fmt, *args)

    def _send_json(self, payload: Any, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, path: Path) -> None:
        data = path.read_bytes()
        kind, _ = mimetypes.guess_type(path.name)
        if path.suffix == ".jsx":
            # 브라우저가 아니라 Babel이 읽는 파일이라 글자로 내려보낸다.
            kind = "text/plain; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", kind or "application/octet-stream")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _api(self, path: str) -> None:
        if path == "/api/reports":
            self._send_json(db.list_reports())
            return
        if path == "/api/papers":
            self._send_json(db.list_papers())
            return
        if path == "/api/comparisons":
            self._send_json(db.list_comparisons())
            return

        match = DETAIL_PATTERN.match(path)
        if match:
            kind, raw_id = match.group(1), int(match.group(2))
            try:
                if kind == "reports":
                    self._send_json(_report_detail(raw_id))
                elif kind == "papers":
                    self._send_json(db.get_paper(raw_id))
                else:
                    self._send_json(db.get_comparison(raw_id))
            except db.NotFound as error:
                self._send_json({"error": str(error)}, status=404)
            return

        self._send_json({"error": "그런 주소는 없습니다: %s" % path}, status=404)

    def _static(self, path: str) -> None:
        relative = "index.html" if path == "/" else path.lstrip("/")
        target = (WEB_DIR / relative).resolve()

        # 웹 폴더 밖의 파일을 요청해도 내주지 않는다.
        if not str(target).startswith(str(WEB_DIR)) or not target.is_file():
            # 주소창에 직접 /reports/3 을 넣어도 화면이 뜨도록 첫 화면을 준다.
            index = WEB_DIR / "index.html"
            if index.is_file():
                self._send_file(index)
            else:
                self._send_json({"error": "웹 파일을 찾을 수 없습니다."}, status=404)
            return
        self._send_file(target)

    def do_GET(self) -> None:  # noqa: N802  (표준 라이브러리가 정한 이름)
        path = self.path.split("?", 1)[0]
        try:
            if path.startswith("/api/"):
                self._api(path)
            else:
                self._static(path)
        except Exception as error:  # 화면이 하얗게 죽지 않도록 이유를 알려준다
            self._send_json({"error": "서버에서 오류가 났습니다: %s" % error}, status=500)


def main() -> None:
    db.init_schema()
    reports = db.list_reports()["total"]
    print("리포트 %d건을 http://localhost:%d 에서 볼 수 있습니다." % (reports, PORT))
    print("멈추려면 Ctrl+C 를 누르세요.")
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
