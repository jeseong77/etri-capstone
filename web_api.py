"""저장된 리포트를 웹 화면에 보여주는 HTTP 서버.

MCP 서버는 표준 입출력으로만 이야기하므로 브라우저가 직접 붙을 수 없다.
그래서 같은 SQLite 파일을 읽는 작은 HTTP 서버를 따로 둔다.

한 서버가 화면 파일과 자료를 함께 내주므로 주소가 하나뿐이고, 브라우저가
다른 주소로 요청할 때 생기는 CORS 문제도 없다.

읽기만 하지 않는다. 화면에서 제목을 고치고 지표를 다시 받아올 수 있어야
하므로 바꾸는 주소도 있다. 그래서 다른 웹페이지가 몰래 부르지 못하도록
요청이 이 화면에서 온 것인지 확인한다.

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
import papers as paper_store
import report_render

PORT = 3000
HOST = "127.0.0.1"
WEB_DIR = Path(__file__).resolve().parent / "web"

# 제목처럼 사람이 넣는 값의 길이 상한. 없으면 한 요청으로 DB를 부풀릴 수 있다.
MAX_TITLE_CHARS = 300
MAX_BODY_BYTES = 64 * 1024

# 이 화면에서 온 요청만 자료를 바꿀 수 있게 한다.
ALLOWED_ORIGINS = ("http://localhost:%d" % PORT, "http://127.0.0.1:%d" % PORT)

DETAIL_PATTERN = re.compile(r"^/api/(reports|papers|comparisons)/(\d+)$")
ACTION_PATTERN = re.compile(r"^/api/reports/(\d+)/(title|refresh)$")


def _report_detail(report_id: int) -> dict[str, Any]:
    """상세 화면이 필요한 것을 한 번에 담아 돌려준다.

    본문 Markdown을 HTML로 바꾼 것과 인용수 그래프를 서버에서 만들어 보낸다.
    내보낸 파일과 화면이 같은 코드를 쓰므로 두 결과가 어긋나지 않는다.
    """
    report = db.get_report(report_id)
    return {
        **report,
        "body_html": report_render.md_to_html(report["body_markdown"]),
        "chart_svg": report_render.chart_svg(report["papers"]),
    }


class Handler(BaseHTTPRequestHandler):
    server_version = "etri-capstone-web"

    def log_message(self, fmt: str, *args: Any) -> None:
        # 요청마다 한 줄씩 찍으면 시끄러우니 실패한 것만 남긴다.
        code = str(args[1]) if len(args) > 1 else ""
        if not code.startswith("2"):
            super().log_message(fmt, *args)

    # ---------- 보내기 ----------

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

    # ---------- 읽기 ----------

    def _api_get(self, path: str) -> None:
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
            kind, row_id = match.group(1), int(match.group(2))
            try:
                if kind == "reports":
                    self._send_json(_report_detail(row_id))
                elif kind == "papers":
                    self._send_json(db.get_paper(row_id))
                else:
                    self._send_json(db.get_comparison(row_id))
            except db.NotFound as error:
                self._send_json({"error": str(error)}, status=404)
            return

        self._send_json({"error": "그런 주소는 없습니다: %s" % path}, status=404)

    def _static(self, path: str) -> None:
        relative = "index.html" if path == "/" else path.lstrip("/")
        index = WEB_DIR / "index.html"

        try:
            target = (WEB_DIR / relative).resolve()
        except OSError:
            target = index

        # 웹 폴더 안인지 경로 조각으로 확인한다. 문자열 앞부분만 견주면
        # web 으로 시작하는 옆 파일(web_api.py 같은 것)까지 통과해 버린다.
        inside = target.is_relative_to(WEB_DIR)
        if not inside or not target.is_file():
            # 주소창에 #없이 /reports/3 을 넣어도 화면이 뜨도록 첫 화면을 준다.
            if index.is_file():
                self._send_file(index)
            else:
                self._send_json({"error": "웹 파일을 찾을 수 없습니다."}, status=404)
            return
        self._send_file(target)

    # ---------- 바꾸기 ----------

    def _from_this_page(self) -> bool:
        """이 화면에서 온 요청인지 본다.

        다른 웹페이지가 몰래 이 주소로 요청을 보내는 것을 막는다. 그런 요청은
        Origin에 그 사이트 주소가 실려 오므로 걸러낼 수 있고, 브라우저는
        허락 없이 application/json 으로 남의 주소에 보내지 못한다.
        """
        origin = self.headers.get("Origin")
        if origin is not None and origin not in ALLOWED_ORIGINS:
            return False
        kind = (self.headers.get("Content-Type") or "").split(";")[0].strip()
        return kind == "application/json"

    def _read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        if length > MAX_BODY_BYTES:
            raise ValueError("보낸 내용이 너무 큽니다.")
        raw = self.rfile.read(length)
        try:
            value = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as error:
            raise ValueError("보낸 내용을 읽을 수 없습니다: %s" % error) from error
        if not isinstance(value, dict):
            raise ValueError("보낸 내용이 올바른 모양이 아닙니다.")
        return value

    def _rename_report(self, report_id: int) -> None:
        title = str(self._read_json().get("title") or "").strip()
        if not title:
            self._send_json({"error": "제목이 비어 있습니다."}, status=400)
            return
        if len(title) > MAX_TITLE_CHARS:
            self._send_json(
                {"error": "제목은 %d자까지입니다." % MAX_TITLE_CHARS}, status=400
            )
            return
        try:
            db.update_report(report_id, title=title)
        except db.NotFound as error:
            self._send_json({"error": str(error)}, status=404)
            return
        self._send_json(_report_detail(report_id))

    def _refresh_report(self, report_id: int) -> None:
        try:
            result = paper_store.refresh_report(report_id)
        except db.NotFound as error:
            self._send_json({"error": str(error)}, status=404)
            return
        self._send_json({**_report_detail(report_id), "refresh": result})

    # ---------- 들어오는 요청 ----------

    def do_GET(self) -> None:  # noqa: N802  (표준 라이브러리가 정한 이름)
        path = self.path.split("?", 1)[0]
        try:
            if path.startswith("/api/"):
                self._api_get(path)
            else:
                self._static(path)
        except Exception as error:  # 화면이 하얗게 죽지 않도록 이유를 알려준다
            self._send_json({"error": "서버에서 오류가 났습니다: %s" % error}, status=500)

    def do_POST(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        match = ACTION_PATTERN.match(path)
        if not match:
            self._send_json({"error": "그런 주소는 없습니다: %s" % path}, status=404)
            return
        if not self._from_this_page():
            self._send_json(
                {"error": "이 화면에서 보낸 요청이 아니라 처리하지 않았습니다."},
                status=403,
            )
            return

        report_id, action = int(match.group(1)), match.group(2)
        try:
            if action == "title":
                self._rename_report(report_id)
            else:
                self._refresh_report(report_id)
        except ValueError as error:
            self._send_json({"error": str(error)}, status=400)
        except Exception as error:
            self._send_json({"error": "서버에서 오류가 났습니다: %s" % error}, status=500)


def main() -> None:
    db.init_schema()
    total = db.list_reports()["total"]
    print("리포트 %d건을 http://localhost:%d 에서 볼 수 있습니다." % (total, PORT))
    print("멈추려면 Ctrl+C 를 누르세요.")
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
