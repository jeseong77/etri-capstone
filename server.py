from __future__ import annotations

import json
import os
import sqlite3
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from mcp.server import MCPServer

import storage


OPENALEX_WORKS_URL = "https://api.openalex.org/works"
DEFAULT_RESULT_LIMIT = 5
MAX_RESULT_LIMIT = 10

server = MCPServer(
    name="openalex-paper-search",
    title="OpenAlex 논문 검색",
    description="논문명을 검색해 OpenAlex의 논문 정보를 반환합니다.",
)

storage.initialize_database()


def _author_names(authorships: list[dict[str, Any]]) -> list[str]:
    names: list[str] = []
    for authorship in authorships:
        author = authorship.get("author") or {}
        name = author.get("display_name")
        if name:
            names.append(str(name))
    return names


def _search_openalex(
    title: str,
    limit: int,
    from_year: int | None,
) -> dict[str, Any]:
    params = {
        "search": title,
        "per_page": limit,
        "select": (
            "id,display_name,publication_year,doi,authorships,primary_location,"
            "cited_by_count"
        ),
    }

    if from_year:
        params["filter"] = f"from_publication_date:{from_year}-01-01"
    api_key = os.getenv("OPENALEX_API_KEY")
    if api_key:
        params["api_key"] = api_key

    # 연락처를 함께 보내면 OpenAlex가 polite pool로 처리해 제한이 완화된다.
    mailto = os.getenv("OPENALEX_MAILTO")
    if mailto:
        params["mailto"] = mailto

    request = Request(
        f"{OPENALEX_WORKS_URL}?{urlencode(params)}",
        headers={"User-Agent": "etri-capstone/1.0"},
    )

    try:
        with urlopen(request, timeout=20) as response:
            payload = json.load(response)
    except HTTPError as error:
        if error.code == 429:
            message = (
                "OpenAlex 요청 제한에 걸렸습니다. 잠시 후 다시 시도하거나 "
                "OPENALEX_MAILTO 환경변수에 연락처를 설정해 주세요."
            )
        else:
            message = f"OpenAlex가 HTTP {error.code} 응답을 반환했습니다."
        return {
            "query": title,
            "error": message,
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
                "cited_by_count": work.get("cited_by_count"),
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
    from_year: int | None = None,
) -> dict[str, Any]:
    """논문명을 검색어로 사용해 OpenAlex에서 관련 논문을 찾는다.

    각 논문의 인용 수(cited_by_count)를 함께 반환하므로 영향력 비교에
    사용할 수 있다.

    Args:
        title: 찾고 싶은 논문의 이름 또는 제목에 포함된 검색어.
        limit: 반환할 논문 수. 기본값은 5이며 최대 10이다.
        from_year: 지정하면 해당 연도 1월 1일 이후에 발행된 논문만 반환한다.
            최신 연구를 찾을 때 사용한다. 예를 들어 2024를 넘기면 2024년
            이후 논문만 검색된다.
    """

    normalized_title = title.strip()
    if not normalized_title:
        return {
            "query": title,
            "error": "검색할 논문명을 입력해 주세요.",
            "papers": [],
        }

    safe_limit = max(1, min(limit, MAX_RESULT_LIMIT))
    return _search_openalex(normalized_title, safe_limit, from_year)


@server.tool(structured_output=True)
def save_report(
    title: str,
    content: str,
    papers: list[dict[str, Any]],
) -> dict[str, Any]:
    """작성한 리포트를 참고 논문과 함께 저장한다.

    Args:
        title: 리포트 제목.
        content: 근거와 출처가 포함된 리포트 본문.
        papers: 리포트가 근거로 삼은 논문 목록. 1건 이상이어야 하며
            각 항목에는 openalex_id와 title이 있어야 한다.
            search_papers_by_title이 반환한 논문을 그대로 전달할 수 있다.
    """

    normalized_title = title.strip()
    normalized_content = content.strip()
    if not normalized_title or not normalized_content:
        return {"error": "리포트 제목과 본문을 입력해 주세요."}

    if not papers:
        return {"error": "참고 논문을 1건 이상 포함해야 합니다."}

    for paper in papers:
        if not paper.get("openalex_id") or not paper.get("title"):
            return {"error": "참고 논문에 openalex_id와 title이 필요합니다."}

    try:
        return storage.insert_report(normalized_title, normalized_content, papers)
    except sqlite3.Error as error:
        return {"error": f"리포트 저장에 실패했습니다: {error}"}


@server.tool(structured_output=True)
def list_reports() -> dict[str, Any]:
    """저장된 리포트 목록을 최신순으로 조회한다.

    본문은 포함하지 않는다. 본문이 필요하면 get_report를 사용한다.
    """

    try:
        reports = storage.fetch_report_summaries()
    except sqlite3.Error as error:
        return {"error": f"리포트 목록 조회에 실패했습니다: {error}"}

    return {"count": len(reports), "reports": reports}


@server.tool(structured_output=True)
def get_report(report_id: int) -> dict[str, Any]:
    """저장된 리포트의 본문과 참고 논문을 불러온다.

    Args:
        report_id: 불러올 리포트의 번호. list_reports로 확인할 수 있다.
    """

    try:
        report = storage.fetch_report(report_id)
    except sqlite3.Error as error:
        return {"error": f"리포트 조회에 실패했습니다: {error}"}

    if report is None:
        return {"error": f"report_id {report_id} 리포트를 찾을 수 없습니다."}

    return report


@server.tool(structured_output=True)
def delete_report(report_id: int) -> dict[str, Any]:
    """저장된 리포트를 참고 논문과 함께 삭제한다.

    Args:
        report_id: 삭제할 리포트의 번호. list_reports로 확인할 수 있다.
    """

    try:
        deleted = storage.delete_report(report_id)
    except sqlite3.Error as error:
        return {"error": f"리포트 삭제에 실패했습니다: {error}"}

    if not deleted:
        return {"error": f"report_id {report_id} 리포트를 찾을 수 없습니다."}

    return {"report_id": report_id, "deleted": True}


if __name__ == "__main__":
    server.run(transport="stdio")
