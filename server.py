from __future__ import annotations

import json
import os
import sqlite3
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from mcp.server import MCPServer

import db


OPENALEX_WORKS_URL = "https://api.openalex.org/works"
DEFAULT_RESULT_LIMIT = 5
MAX_RESULT_LIMIT = 10
DEFAULT_REPORT_LIST_LIMIT = 20
MAX_REPORT_LIST_LIMIT = 100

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


def _search_openalex(title: str, limit: int) -> dict[str, Any]:
    params = {
        "search": title,
        "per_page": limit,
        "select": (
            "id,display_name,publication_year,doi,authorships,primary_location"
        ),
    }
    api_key = os.getenv("OPENALEX_API_KEY")
    if api_key:
        params["api_key"] = api_key

    request = Request(
        f"{OPENALEX_WORKS_URL}?{urlencode(params)}",
        headers={"User-Agent": "etri-capstone/1.0"},
    )

    try:
        with urlopen(request, timeout=20) as response:
            payload = json.load(response)
    except HTTPError as error:
        return {
            "query": title,
            "error": f"OpenAlex가 HTTP {error.code} 응답을 반환했습니다.",
            "papers": [],
        }
    except URLError as error:
        return {
            "query": title,
            "error": f"OpenAlex에 연결하지 못했습니다: {error.reason}",
            "papers": [],
        }

    papers: list[dict[str, Any]] = []
    for work in payload.get("results", []):
        primary_location = work.get("primary_location") or {}
        papers.append(
            {
                "openalex_id": work.get("id"),
                "title": work.get("display_name"),
                "publication_year": work.get("publication_year"),
                "authors": _author_names(work.get("authorships") or []),
                "doi": work.get("doi"),
                "landing_page_url": primary_location.get("landing_page_url"),
            }
        )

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
    """리포트의 개정 이력을 조회한다. 현재 판은 포함되지 않으며 본문도 반환하지 않는다.

    Args:
        report_id: 이력을 볼 리포트의 식별자.
    """

    revisions = db.list_report_revisions(report_id)
    if revisions is None:
        return _error(f"{report_id}번 리포트를 찾을 수 없습니다.")
    return {"report_id": report_id, "count": len(revisions), "revisions": revisions}


@server.tool(structured_output=True)
def restore_report_revision(report_id: int, version: int) -> dict[str, Any]:
    """리포트를 이전 버전의 제목·본문·참고문헌으로 되돌린다.

    되감기가 아니라 새 개정이다. 되돌리기 직전 판도 이력에 보관되므로
    다시 앞으로 되돌릴 수 있다. 태그와 상태는 현재 값을 유지한다.

    Args:
        report_id: 되돌릴 리포트의 식별자.
        version: 되돌아갈 버전 번호. list_report_revisions로 확인한다.
    """

    report = db.restore_report_revision(report_id, version)
    if report is None:
        return _error(f"{report_id}번 리포트의 {version}번 버전을 찾을 수 없습니다.")
    return {**_report_summary(report), "restored_from": version}


if __name__ == "__main__":
    _load_env_file()
    db.initialize()
    server.run(transport="stdio")
