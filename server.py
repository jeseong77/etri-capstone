from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from mcp.server import MCPServer

import openalex
import storage
from openalex import OpenAlexError


ENV_PATH = Path(__file__).resolve().parent / ".env"
DEFAULT_RESULT_LIMIT = 5
MAX_RESULT_LIMIT = 10
MIN_COMPARE_PAPERS = 2
MAX_COMPARE_PAPERS = 5


def _load_env_file() -> None:
    """`.env`의 값을 환경변수로 읽어들인다.

    MCP 호스트는 서버를 별도 프로세스로 띄우면서 환경변수를 걸러 전달하는 경우가
    있어, 셸에서 설정한 값이 서버까지 닿지 않을 수 있다. 이미 설정된 환경변수는
    덮어쓰지 않는다.
    """

    if not ENV_PATH.exists():
        return

    for line in ENV_PATH.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        name, value = stripped.split("=", 1)
        os.environ.setdefault(name.strip(), value.strip().strip("\"'"))


# MCP 호스트는 이 파일을 `python server.py`로 실행하기도 하고 모듈로 import 하기도
# 한다. 두 경로 모두에서 준비가 끝나 있어야 하므로 import 시점에 실행한다.
_load_env_file()
storage.initialize()

server = MCPServer(
    name="openalex-research-assistant",
    title="OpenAlex 연구 지원",
    description=(
        "OpenAlex에서 논문을 검색하고 비교하며, 작성한 리포트를 참고 논문과 함께 "
        "저장하고 다시 활용합니다."
    ),
    version="1.0.0",
)


@server.tool(structured_output=True)
def search_papers(
    query: str,
    limit: int = DEFAULT_RESULT_LIMIT,
    from_year: int | None = None,
    to_year: int | None = None,
    open_access_only: bool = False,
    sort: str = "relevance",
) -> dict[str, Any]:
    """검색어로 OpenAlex에서 논문을 찾는다. 초록은 포함하지 않는다.

    Args:
        query: 논문 제목, 주제어, 연구 질문 등 검색에 사용할 문장.
        limit: 반환할 논문 수. 기본값은 5이며 최대 10이다.
        from_year: 이 연도 이후에 발행된 논문만 검색한다.
        to_year: 이 연도 이전에 발행된 논문만 검색한다.
        open_access_only: 참이면 무료로 볼 수 있는 논문만 검색한다.
        sort: 정렬 방식. relevance, citations, newest, oldest 중 하나이다.
            relevance가 아닌 값을 쓰면 OpenAlex가 관련도 순위를 버리고 검색어에
            느슨하게 걸린 논문까지 포함해 정렬한다. 예를 들어 citations는 주제와
            무관하지만 인용이 많은 논문을 먼저 반환할 수 있다. 검색어가 충분히
            구체적이거나 연도 범위로 좁혔을 때만 사용한다.
    """

    normalized_query = query.strip()
    if not normalized_query:
        return {"query": query, "error": "검색어를 입력해 주세요.", "papers": []}

    safe_limit = max(1, min(limit, MAX_RESULT_LIMIT))

    try:
        papers = openalex.search_works(
            normalized_query,
            safe_limit,
            from_year=from_year,
            to_year=to_year,
            open_access_only=open_access_only,
            sort=sort,
        )
    except OpenAlexError as error:
        return {"query": normalized_query, "error": str(error), "papers": []}

    return {"query": normalized_query, "count": len(papers), "papers": papers}


@server.tool(structured_output=True)
def get_paper_detail(paper_id: str) -> dict[str, Any]:
    """논문 한 편의 상세 정보를 초록까지 포함해 가져온다.

    Args:
        paper_id: OpenAlex ID(예: W2626778328) 또는 DOI.
    """

    try:
        return {"paper": openalex.fetch_work(paper_id)}
    except OpenAlexError as error:
        return {"paper_id": paper_id, "error": str(error)}


@server.tool(structured_output=True)
def compare_papers(paper_ids: list[str]) -> dict[str, Any]:
    """여러 논문을 같은 항목으로 정렬해 비교할 근거 데이터를 만든다.

    발행 연도, 인용 수, 게재처, 주제, 초록을 나란히 반환하고 모든 논문이
    공유하는 주제와 저자를 함께 계산한다. 해석과 판단은 하지 않는다.

    Args:
        paper_ids: 비교할 논문의 OpenAlex ID 또는 DOI 목록. 2편 이상 5편 이하이다.
    """

    if len(paper_ids) < MIN_COMPARE_PAPERS:
        return {
            "error": f"비교하려면 논문을 {MIN_COMPARE_PAPERS}편 이상 지정해 주세요.",
            "papers": [],
        }
    if len(paper_ids) > MAX_COMPARE_PAPERS:
        return {
            "error": f"한 번에 비교할 수 있는 논문은 최대 {MAX_COMPARE_PAPERS}편입니다.",
            "papers": [],
        }

    papers: list[dict[str, Any]] = []
    failures: list[dict[str, str]] = []
    for paper_id in paper_ids:
        try:
            papers.append(openalex.fetch_work(paper_id))
        except OpenAlexError as error:
            failures.append({"paper_id": paper_id, "error": str(error)})

    if not papers:
        # 빈 shared_topics는 성공 응답에서 "공통 주제가 없다"는 뜻이므로,
        # 아무것도 가져오지 못한 경우에 같은 값을 내보내면 오해를 부른다.
        return {
            "error": "비교할 논문을 하나도 가져오지 못했습니다.",
            "papers": [],
            "failures": failures,
        }

    return {
        "papers": papers,
        "shared_topics": _shared_values(papers, "topics"),
        "shared_authors": _shared_values(papers, "authors"),
        "failures": failures,
    }


@server.tool(structured_output=True)
def save_reference(paper_id: str, note: str | None = None) -> dict[str, Any]:
    """참고 논문의 식별자와 메모를 기록한다.

    논문 정보 자체는 저장하지 않는다. OpenAlex에서 언제든 다시 가져올 수 있기
    때문이다. 식별자가 실재하는지만 확인하고 확인된 제목을 함께 돌려준다.

    Args:
        paper_id: 기록할 논문의 OpenAlex ID 또는 DOI.
        note: 이 논문을 왜 참고하는지 적어두는 메모. 생략하면 이미 기록된
            메모를 그대로 둔다. 메모를 지우려면 빈 문자열을 넘긴다.
    """

    try:
        paper = openalex.fetch_work(paper_id)
    except OpenAlexError as error:
        return {"paper_id": paper_id, "error": str(error)}

    saved = storage.save_reference(paper["openalex_id"], note)
    return {"saved": saved, "title": paper["title"]}


@server.tool(structured_output=True)
def list_references() -> dict[str, Any]:
    """기록된 참고 논문의 식별자와 메모를 최근 저장 순으로 반환한다.

    제목이나 저자가 필요하면 반환된 식별자로 get_paper_detail을 호출한다.
    """

    references = storage.list_references()
    return {"count": len(references), "references": references}


@server.tool(structured_output=True)
def delete_reference(paper_id: str) -> dict[str, Any]:
    """참고 논문 기록을 삭제한다.

    논문 자체는 OpenAlex에 그대로 있으므로 인용 중이어도 삭제할 수 있다.
    삭제하면 그 논문을 출처로 지정한 리포트의 연결이 함께 정리된다.

    Args:
        paper_id: 삭제할 참고 논문의 OpenAlex ID.
    """

    openalex_id = _resolve_reference_id(paper_id)
    deleted, unlinked_report_count = storage.delete_reference(openalex_id)
    if not deleted:
        return {"paper_id": paper_id, "error": "기록된 참고 논문이 아닙니다."}

    return {
        "deleted_paper_id": openalex_id,
        "unlinked_report_count": unlinked_report_count,
    }


@server.tool(structured_output=True)
def save_report(title: str, content: str, reference_ids: list[str]) -> dict[str, Any]:
    """작성한 리포트를 출처가 된 참고 논문과 함께 저장한다.

    Args:
        title: 리포트 제목.
        content: 리포트 본문. 근거와 출처를 본문 안에 함께 서술한다.
        reference_ids: 출처가 되는 논문의 OpenAlex ID 목록. save_reference로
            먼저 기록한 논문만 지정할 수 있으며 1편 이상이어야 한다.
    """

    normalized_title = title.strip()
    if not normalized_title:
        return {"error": "리포트 제목을 입력해 주세요."}
    if not content.strip():
        return {"error": "리포트 본문을 입력해 주세요."}

    if not reference_ids:
        return {"error": "리포트의 출처가 될 참고 논문을 1편 이상 지정해 주세요."}

    openalex_ids = list(
        dict.fromkeys(_resolve_reference_id(value) for value in reference_ids)
    )
    missing = [
        openalex_id
        for openalex_id in openalex_ids
        if not storage.reference_exists(openalex_id)
    ]
    if missing:
        return {
            "error": (
                "기록되지 않은 참고 논문이 있습니다. save_reference로 먼저 기록하거나, "
                "list_references로 기록된 식별자를 확인해 주세요."
            ),
            "missing_reference_ids": missing,
        }

    return {"saved": storage.save_report(normalized_title, content, openalex_ids)}


@server.tool(structured_output=True)
def list_reports() -> dict[str, Any]:
    """저장된 리포트 목록을 본문 없이 최근 작성 순으로 반환한다."""

    reports = storage.list_reports()
    return {"count": len(reports), "reports": reports}


@server.tool(structured_output=True)
def get_report(report_id: int) -> dict[str, Any]:
    """저장된 리포트를 본문과 출처 식별자까지 함께 불러온다.

    Args:
        report_id: 불러올 리포트의 번호.
    """

    report = storage.get_report(report_id)
    if report is None:
        return {"report_id": report_id, "error": "해당 번호의 리포트가 없습니다."}

    return {"report": report}


@server.tool(structured_output=True)
def delete_report(report_id: int) -> dict[str, Any]:
    """저장된 리포트를 삭제한다.

    Args:
        report_id: 삭제할 리포트의 번호.
    """

    if not storage.delete_report(report_id):
        return {"report_id": report_id, "error": "해당 번호의 리포트가 없습니다."}

    return {"deleted_report_id": report_id}


def _resolve_reference_id(paper_id: str) -> str:
    """기록된 참고 논문의 식별자로 바꾼다.

    `save_reference`는 OpenAlex가 돌려준 W-ID로 기록하므로, DOI처럼 다른 형태로
    지정하면 기록되어 있는데도 못 찾는다. 이미 기록된 식별자면 그대로 쓰고,
    아닐 때만 OpenAlex에 물어 정규 식별자를 얻는다. 조회에 실패하면 입력값을
    그대로 돌려주어 오류 메시지가 사용자가 넘긴 값을 가리키게 한다.
    """

    openalex_id = openalex.to_short_id(paper_id)
    if storage.reference_exists(openalex_id):
        return openalex_id

    try:
        return openalex.fetch_work(paper_id)["openalex_id"]
    except OpenAlexError:
        return openalex_id


def _shared_values(papers: list[dict[str, Any]], field: str) -> list[str]:
    """비교 대상 논문이 모두 공유하는 값을 찾는다."""

    if len(papers) < MIN_COMPARE_PAPERS:
        return []

    shared = set(papers[0].get(field) or [])
    for paper in papers[1:]:
        shared &= set(paper.get(field) or [])
    return sorted(shared)


if __name__ == "__main__":
    server.run(transport="stdio")
