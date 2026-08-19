from __future__ import annotations

import json
import os
import sqlite3
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from mcp.server import MCPServer
from starlette.responses import FileResponse, JSONResponse, PlainTextResponse

import db
import fulltext


OPENALEX_WORKS_URL = "https://api.openalex.org/works"
DEFAULT_RESULT_LIMIT = 5
MAX_RESULT_LIMIT = 10
DEFAULT_REPORT_LIST_LIMIT = 20
MAX_REPORT_LIST_LIMIT = 100
MAX_PAPER_DETAIL_IDS = 50

SEARCH_SELECT = (
    "id,display_name,publication_year,doi,authorships,primary_location,cited_by_count,type"
)
DETAIL_SELECT = f"{SEARCH_SELECT},abstract_inverted_index,open_access,best_oa_location"
FULLTEXT_SELECT = "id,display_name,open_access,best_oa_location"

HTTP_HOST = "127.0.0.1"
DEFAULT_HTTP_PORT = 8765
WEB_DIST = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web", "dist")
REPORT_STATUSES = ("draft", "final")

server = MCPServer(
    name="openalex-paper-search",
    title="OpenAlex 논문 검색",
    description="논문명을 검색해 OpenAlex의 논문 정보를 반환합니다.",
)


def _load_env_file() -> None:
    """저장소 루트의 .env를 읽어 아직 설정되지 않은 환경변수만 채운다.

    실행 환경이 이미 값을 넘겨준 경우에는 그쪽을 우선한다.
    """

    env_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
    if not os.path.exists(env_path):
        return

    with open(env_path, encoding="utf-8") as env_file:
        for line in env_file:
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or "=" not in stripped:
                continue
            name, value = stripped.split("=", 1)
            os.environ.setdefault(name.strip(), value.strip())


def _author_names(authorships: list[dict[str, Any]]) -> list[str]:
    names: list[str] = []
    for authorship in authorships:
        author = authorship.get("author") or {}
        name = author.get("display_name")
        if name:
            names.append(str(name))
    return names


def _request_openalex(params: dict[str, Any]) -> dict[str, Any]:
    """OpenAlex에 요청하고 JSON을 반환한다. 통신 실패는 호출부가 처리한다."""

    api_key = os.getenv("OPENALEX_API_KEY")
    if api_key:
        params["api_key"] = api_key

    request = Request(
        f"{OPENALEX_WORKS_URL}?{urlencode(params)}",
        headers={"User-Agent": "etri-capstone/1.0"},
    )

    with urlopen(request, timeout=20) as response:
        return json.load(response)


def _openalex_error_message(error: URLError) -> str:
    if isinstance(error, HTTPError):
        return f"OpenAlex가 HTTP {error.code} 응답을 반환했습니다."
    return f"OpenAlex에 연결하지 못했습니다: {error.reason}"


def _venue_name(primary_location: dict[str, Any]) -> str | None:
    """게재지 이름을 찾는다. source가 비어 있는 논문이 흔해 raw_source_name으로 폴백한다."""

    source = primary_location.get("source") or {}
    return source.get("display_name") or primary_location.get("raw_source_name") or None


def _restore_abstract(inverted_index: dict[str, list[int]] | None) -> str | None:
    """OpenAlex의 역색인을 평문으로 되돌린다.

    단어와 위치만 담겨 있어 구두점과 공백이 원문과 어긋날 수 있다.
    의미 파악에는 충분하지만 원문 그대로 인용하기에는 적합하지 않다.
    """

    if not inverted_index:
        return None

    words_at: list[tuple[int, str]] = []
    for word, positions in inverted_index.items():
        for position in positions:
            words_at.append((position, word))

    words_at.sort()
    return " ".join(word for _, word in words_at)


def _work_summary(work: dict[str, Any]) -> dict[str, Any]:
    """검색 결과로 돌려줄 경량 서지. 초록 없이 후보를 선별할 수 있을 만큼만 담는다."""

    primary_location = work.get("primary_location") or {}
    return {
        "openalex_id": db.normalize_openalex_id(str(work.get("id") or "")),
        "title": work.get("display_name"),
        "authors": _author_names(work.get("authorships") or []),
        "publication_year": work.get("publication_year"),
        "doi": work.get("doi"),
        "type": work.get("type"),
        "cited_by_count": work.get("cited_by_count"),
        "landing_page_url": primary_location.get("landing_page_url"),
    }


def _work_detail(work: dict[str, Any]) -> dict[str, Any]:
    """비교에 쓸 수 있는 자족적인 서지. 경량 서지에 게재지와 초록을 더한다."""

    primary_location = work.get("primary_location") or {}
    access = work.get("open_access") or {}
    return {
        **_work_summary(work),
        "venue": _venue_name(primary_location),
        "abstract": _restore_abstract(work.get("abstract_inverted_index")),
        "is_oa": access.get("is_oa"),
        "oa_status": access.get("oa_status"),
        "has_fulltext": bool((work.get("best_oa_location") or {}).get("pdf_url")),
    }


def _search_openalex(title: str, limit: int) -> dict[str, Any]:
    try:
        payload = _request_openalex(
            {"search": title, "per_page": limit, "select": SEARCH_SELECT}
        )
    except URLError as error:
        return {
            "query": title,
            "error": _openalex_error_message(error),
            "papers": [],
        }

    papers = [_work_summary(work) for work in payload.get("results", [])]
    return {
        "query": title,
        "count": len(papers),
        "papers": papers,
    }


@server.tool(structured_output=True)
def search_papers_by_title(
    title: str,
    limit: int = DEFAULT_RESULT_LIMIT,
) -> dict[str, Any]:
    """논문명을 검색어로 사용해 OpenAlex에서 관련 논문을 찾는다.

    Args:
        title: 찾고 싶은 논문의 이름 또는 제목에 포함된 검색어.
        limit: 반환할 논문 수. 기본값은 5이며 최대 10이다.
    """

    normalized_title = title.strip()
    if not normalized_title:
        return {
            "query": title,
            "error": "검색할 논문명을 입력해 주세요.",
            "papers": [],
        }

    safe_limit = max(1, min(limit, MAX_RESULT_LIMIT))
    return _search_openalex(normalized_title, safe_limit)


@server.tool(structured_output=True)
def get_papers_by_id(openalex_ids: list[str]) -> dict[str, Any]:
    """OpenAlex 식별자로 논문의 서지와 초록을 조회한다.

    저장된 리포트의 참고문헌을 다시 비교하거나, 검색으로 찾은 논문을 깊이 볼 때 쓴다.
    조회되지 않은 식별자는 에러가 아니라 missing에 담아 돌려주므로,
    돌아온 목록이 요청한 전부인지 반드시 missing으로 확인한다.

    Args:
        openalex_ids: 조회할 논문의 OpenAlex 식별자 목록.
            'W2741809807' 형태와 전체 URL을 모두 받는다. 한 번에 50편까지 조회한다.
    """

    normalized = list(
        dict.fromkeys(db.normalize_openalex_id(value) for value in openalex_ids if value.strip())
    )
    if not normalized:
        return _error("조회할 openalex_id를 입력해 주세요.")
    if len(normalized) > MAX_PAPER_DETAIL_IDS:
        return _error(
            f"한 번에 조회할 수 있는 논문은 {MAX_PAPER_DETAIL_IDS}편까지입니다."
            f" {len(normalized)}편이 요청되었습니다."
        )

    try:
        payload = _request_openalex(
            {
                "filter": "openalex_id:" + "|".join(normalized),
                "per_page": len(normalized),
                "select": DETAIL_SELECT,
            }
        )
    except URLError as error:
        return _error(_openalex_error_message(error))

    papers = [_work_detail(work) for work in payload.get("results", [])]
    found = {paper["openalex_id"] for paper in papers}

    return {
        "count": len(papers),
        "papers": papers,
        "missing": [openalex_id for openalex_id in normalized if openalex_id not in found],
    }


def _error(message: str) -> dict[str, Any]:
    return {"error": message}


def _report_summary(report: dict[str, Any]) -> dict[str, Any]:
    return {
        "report_id": report["id"],
        "title": report["title"],
        "status": report["status"],
        "version": report["version"],
        "updated_at": report["updated_at"],
    }


@server.tool(structured_output=True)
def get_paper_fulltext(openalex_id: str, section: str | None = None) -> dict[str, Any]:
    """OA로 공개된 논문의 전문을 절 단위로 조회한다.

    section을 생략하면 절 목록만 돌려주고, 지정하면 그 절의 본문을 돌려준다.
    전문은 초록의 수십 배 분량이므로 목록을 먼저 보고 필요한 절만 읽는다.

    취득할 수 없으면 에러가 아니라 available=false와 reason을 돌려준다.
    이 경우 근거는 초록 수준에 머무르므로 리포트에 그 사실을 밝힌다.

    outline_source가 heuristic이면 PDF 평문에서 절 제목을 추정한 것이라
    경계가 어긋날 수 있다. 절 하나의 분량이 유난히 짧거나 제목이 문장처럼
    보이면 인접한 절도 함께 읽어 확인한다. structured면 원문 구조 그대로다.

    Args:
        openalex_id: 논문의 OpenAlex 식별자. get_papers_by_id의 has_fulltext로
            전문 취득 가능성을 미리 확인할 수 있다.
        section: 읽을 절의 id. 생략하면 절 목록을 돌려준다.
    """

    normalized = db.normalize_openalex_id(openalex_id)
    if not normalized:
        return _error("조회할 openalex_id를 입력해 주세요.")

    try:
        payload = _request_openalex(
            {"filter": f"openalex_id:{normalized}", "per_page": 1, "select": FULLTEXT_SELECT}
        )
    except URLError as error:
        return _error(_openalex_error_message(error))

    results = payload.get("results", [])
    if not results:
        return _error(f"{normalized} 논문을 OpenAlex에서 찾을 수 없습니다.")

    work = results[0]
    access = work.get("open_access") or {}
    location = work.get("best_oa_location") or {}
    unavailable = {
        "openalex_id": normalized,
        "title": work.get("display_name"),
        "available": False,
        "oa_status": access.get("oa_status"),
        "landing_page_url": location.get("landing_page_url"),
    }

    if not access.get("is_oa"):
        return {**unavailable, "reason": "not_open_access"}
    if not location.get("pdf_url"):
        return {**unavailable, "reason": "no_pdf_url"}

    try:
        document = fulltext.load(normalized, location["pdf_url"])
    except OSError:
        return {**unavailable, "reason": "fetch_failed"}
    except ValueError:
        return {**unavailable, "reason": "parse_failed"}

    sections = document["sections"]
    found = {
        "openalex_id": normalized,
        "title": work.get("display_name"),
        "available": True,
        "source": document["source"],
        "outline_source": document["outline_source"],
        "license": location.get("license"),
        "oa_status": access.get("oa_status"),
    }

    if section is None:
        return {
            **found,
            "sections": [
                {"id": item["id"], "title": item["title"], "chars": len(item["text"])}
                for item in sections
            ],
        }

    for item in sections:
        if item["id"] == section:
            return {**found, "section": item["id"], "section_title": item["title"], "text": item["text"]}

    return _error(
        f"{section}번 절을 찾을 수 없습니다."
        f" 사용 가능한 절: {', '.join(item['id'] for item in sections)}"
    )


@server.tool(structured_output=True)
def save_report(
    title: str,
    content: str,
    research_question: str | None = None,
    papers: list[dict[str, Any]] | None = None,
    tags: list[str] | None = None,
    format: str = "markdown",
    status: str = "draft",
) -> dict[str, Any]:
    """작성한 리포트를 참고문헌·태그와 함께 저장한다.

    Args:
        title: 리포트 제목.
        content: 리포트 본문. 근거와 출처를 포함해 작성한다.
        research_question: 이 리포트를 쓰게 된 연구 질문.
        papers: 참고한 논문 목록. 각 항목은 openalex_id와 title이 필수이며
            publication_year는 선택이다. 배열 순서가 인용 번호가 된다.
        tags: 분류용 태그 목록.
        format: 본문 형식. markdown, html, plaintext 중 하나이며 기본값은 markdown.
        status: 문서 상태. 작성 중이면 draft, 완료면 final.
    """

    if not title.strip():
        return _error("리포트 제목을 입력해 주세요.")
    if not content.strip():
        return _error("리포트 본문을 입력해 주세요.")

    try:
        report = db.save_report(
            title=title.strip(),
            content=content,
            research_question=research_question,
            papers=papers,
            tags=tags,
            format=format,
            status=status,
        )
    except ValueError as error:
        return _error(str(error))
    except sqlite3.IntegrityError:
        return _error(f"format 또는 status 값이 허용 범위를 벗어났습니다: {format}, {status}")

    return {**_report_summary(report), "created_at": report["created_at"]}


@server.tool(structured_output=True)
def list_reports(
    status: str | None = None,
    tag: str | None = None,
    limit: int = DEFAULT_REPORT_LIST_LIMIT,
    offset: int = 0,
) -> dict[str, Any]:
    """저장된 리포트 목록을 최근 수정순으로 조회한다. 본문은 포함하지 않는다.

    Args:
        status: draft 또는 final로 필터한다. 생략하면 전체를 조회한다.
        tag: 특정 태그가 붙은 리포트만 조회한다.
        limit: 반환할 리포트 수. 기본값은 20이며 최대 100이다.
        offset: 건너뛸 리포트 수.
    """

    safe_limit = max(1, min(limit, MAX_REPORT_LIST_LIMIT))
    reports = db.list_reports(status=status, tag=tag, limit=safe_limit, offset=max(0, offset))
    return {"count": len(reports), "reports": reports}


@server.tool(structured_output=True)
def get_report(report_id: int) -> dict[str, Any]:
    """저장된 리포트를 본문·참고문헌·태그까지 전부 불러온다.

    Args:
        report_id: 불러올 리포트의 식별자.
    """

    report = db.get_report(report_id)
    if report is None:
        return _error(f"{report_id}번 리포트를 찾을 수 없습니다.")
    return report


@server.tool(structured_output=True)
def update_report(
    report_id: int,
    title: str | None = None,
    content: str | None = None,
    research_question: str | None = None,
    papers: list[dict[str, Any]] | None = None,
    tags: list[str] | None = None,
    status: str | None = None,
) -> dict[str, Any]:
    """저장된 리포트를 수정한다. 전달하지 않은 항목은 그대로 유지된다.

    제목·본문·참고문헌 중 하나라도 바뀌면 직전 판이 개정 이력에 보관되고
    version이 1 오른다. 연구 질문·태그·상태만 바꾸면 version은 오르지 않는다.

    Args:
        report_id: 수정할 리포트의 식별자.
        title: 새 제목.
        content: 새 본문.
        research_question: 새 연구 질문.
        papers: 새 참고문헌 목록. 전달하면 기존 목록을 통째로 교체한다.
        tags: 새 태그 목록. 전달하면 기존 목록을 통째로 교체한다.
        status: 새 상태. draft 또는 final.
    """

    if title is not None and not title.strip():
        return _error("리포트 제목은 빈 값일 수 없습니다.")
    if content is not None and not content.strip():
        return _error("리포트 본문은 빈 값일 수 없습니다.")

    try:
        report = db.update_report(
            report_id,
            title=None if title is None else title.strip(),
            content=content,
            research_question=research_question,
            papers=papers,
            tags=tags,
            status=status,
        )
    except ValueError as error:
        return _error(str(error))
    except sqlite3.IntegrityError:
        return _error(f"status 값이 허용 범위를 벗어났습니다: {status}")

    if report is None:
        return _error(f"{report_id}번 리포트를 찾을 수 없습니다.")
    return _report_summary(report)


@server.tool(structured_output=True)
def delete_report(report_id: int) -> dict[str, Any]:
    """저장된 리포트를 삭제한다. 참고문헌·태그·개정 이력이 함께 사라지며 복구할 수 없다.

    Args:
        report_id: 삭제할 리포트의 식별자.
    """

    deleted = db.delete_report(report_id)
    if deleted == 0:
        return _error(f"{report_id}번 리포트를 찾을 수 없습니다.")
    return {"report_id": report_id, "deleted": deleted}


@server.tool(structured_output=True)
def list_report_revisions(report_id: int) -> dict[str, Any]:
    """리포트의 개정 이력 목록을 조회한다. 현재 판은 포함되지 않으며 본문도 반환하지 않는다.

    각 판의 본문은 get_report_revision으로 읽는다.

    Args:
        report_id: 이력을 볼 리포트의 식별자.
    """

    revisions = db.list_report_revisions(report_id)
    if revisions is None:
        return _error(f"{report_id}번 리포트를 찾을 수 없습니다.")
    return {"report_id": report_id, "count": len(revisions), "revisions": revisions}


@server.tool(structured_output=True)
def get_report_revision(report_id: int, version: int) -> dict[str, Any]:
    """개정 이력에 보관된 특정 버전의 제목·본문·참고문헌을 읽는다.

    조회만 하며 리포트를 바꾸지 않는다. 되돌리기 전에 그 버전의 내용을 먼저
    확인할 때 쓴다. 현재 판은 이력이 아니므로 get_report로 조회한다.

    Args:
        report_id: 리포트의 식별자.
        version: 읽을 버전 번호. list_report_revisions로 확인한다.
    """

    revision = db.get_report_revision(report_id, version)
    if revision is None:
        return _error(
            f"{report_id}번 리포트의 {version}번 버전을 이력에서 찾을 수 없습니다."
            " 현재 판은 get_report로 조회합니다."
        )
    return revision


@server.tool(structured_output=True)
def restore_report_revision(report_id: int, version: int) -> dict[str, Any]:
    """리포트를 이전 버전의 제목·본문·참고문헌으로 되돌린다.

    되감기가 아니라 새 개정이다. 되돌리기 직전 판도 이력에 보관되므로
    다시 앞으로 되돌릴 수 있다. 태그와 상태는 현재 값을 유지한다.
    되돌릴 내용을 미리 보려면 get_report_revision을 먼저 호출한다.

    Args:
        report_id: 되돌릴 리포트의 식별자.
        version: 되돌아갈 버전 번호. list_report_revisions로 확인한다.
    """

    report = db.restore_report_revision(report_id, version)
    if report is None:
        return _error(f"{report_id}번 리포트의 {version}번 버전을 찾을 수 없습니다.")
    return {**_report_summary(report), "restored_from": version}


def _with_openalex_urls(report: dict[str, Any]) -> dict[str, Any]:
    """참고문헌에 OpenAlex 링크를 붙인다. 식별자로 조합할 뿐 외부 호출은 하지 않는다."""

    return {
        **report,
        "papers": [
            {**paper, "openalex_url": f"https://openalex.org/{paper['openalex_id']}"}
            for paper in report["papers"]
        ],
    }


@server.custom_route("/api/reports", methods=["GET"])
async def api_list_reports(request):
    params = request.query_params
    status = params.get("status") or None
    if status is not None and status not in REPORT_STATUSES:
        return JSONResponse(
            {"error": f"status는 {' 또는 '.join(REPORT_STATUSES)}여야 합니다."}, status_code=400
        )

    try:
        limit = int(params.get("limit", DEFAULT_REPORT_LIST_LIMIT))
        offset = int(params.get("offset", 0))
    except ValueError:
        return JSONResponse({"error": "limit과 offset은 정수여야 합니다."}, status_code=400)

    reports = db.list_reports(
        status=status,
        tag=params.get("tag") or None,
        limit=max(1, min(limit, MAX_REPORT_LIST_LIMIT)),
        offset=max(0, offset),
    )
    return JSONResponse({"count": len(reports), "reports": reports})


@server.custom_route("/api/reports/{report_id:int}", methods=["GET"])
async def api_get_report(request):
    report = db.get_report(request.path_params["report_id"])
    if report is None:
        return JSONResponse({"error": "리포트를 찾을 수 없습니다."}, status_code=404)
    return JSONResponse(_with_openalex_urls(report))


def _index_response():
    index = os.path.join(WEB_DIST, "index.html")
    if not os.path.exists(index):
        return PlainTextResponse(
            "웹 앱이 아직 빌드되지 않았습니다. web 폴더에서 npm install 과 npm run build 를 실행하세요.",
            status_code=404,
        )
    return FileResponse(index)


@server.custom_route("/", methods=["GET"])
async def web_index(request):
    return _index_response()


@server.custom_route("/reports/{report_id:int}", methods=["GET"])
async def web_report(request):
    """새로고침이나 주소 직접 입력도 앱으로 넘긴다. 경로 해석은 브라우저가 한다."""

    return _index_response()


@server.custom_route("/assets/{asset:path}", methods=["GET"])
async def web_asset(request):
    root = os.path.join(WEB_DIST, "assets")
    path = os.path.normpath(os.path.join(root, request.path_params["asset"]))
    if not path.startswith(root + os.sep) or not os.path.isfile(path):
        return PlainTextResponse("찾을 수 없습니다.", status_code=404)
    return FileResponse(path)


if __name__ == "__main__":
    _load_env_file()
    db.initialize()
    server.run(
        transport="streamable-http",
        host=HTTP_HOST,
        port=int(os.getenv("RESEARCH_HTTP_PORT", DEFAULT_HTTP_PORT)),
    )
