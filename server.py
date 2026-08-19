from __future__ import annotations

import json
import os
import time
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from mcp.server import MCPServer


OPENALEX_WORKS_URL = "https://api.openalex.org/works"
DEFAULT_RESULT_LIMIT = 5
MAX_RESULT_LIMIT = 10
# OpenAlex가 "너무 바쁘다"고 하면 1초, 3초, 6초를 쉬고 다시 물어본다.
RETRY_DELAYS_SECONDS = (1, 3, 6)

server = MCPServer(
    name="openalex-paper-search",
    title="OpenAlex 논문 검색",
    description="논문명을 검색해 OpenAlex의 논문 정보를 반환합니다.",
)


def _author_names(authorships: list[dict[str, Any]]) -> list[str]:
    names: list[str] = []
    for authorship in authorships:
        author = authorship.get("author") or {}
        name = author.get("display_name")
        if name:
            names.append(str(name))
    return names


def _fetch_works(url: str) -> dict[str, Any]:
    """OpenAlex에 물어보고 받은 답을 돌려준다.

    OpenAlex는 가끔 손님이 많아서 "지금은 안 된다"(429)고 한다.
    이때는 잠깐 기다렸다가 다시 물어보면 대개 답을 준다.
    """

    request = Request(url, headers={"User-Agent": "etri-capstone/1.0"})
    last_attempt_index = len(RETRY_DELAYS_SECONDS)

    for attempt_index in range(last_attempt_index + 1):
        try:
            with urlopen(request, timeout=20) as response:
                return json.load(response)
        except HTTPError as error:
            if error.code != 429 or attempt_index == last_attempt_index:
                raise
            time.sleep(RETRY_DELAYS_SECONDS[attempt_index])


def _search_openalex(title: str, limit: int) -> dict[str, Any]:
    # 쉼표는 OpenAlex에서 조건을 나누는 기호라, 제목에 그대로 넣으면 오류가 난다.
    # 그래서 쉼표는 빈칸으로 바꿔서 보낸다.
    title_for_filter = title.replace(",", " ")

    params = {
        # 제목만 찾도록 지정한다. 제목 대신 본문까지 뒤지는 검색보다 실패가 적다.
        "filter": f"title.search:{title_for_filter}",
        "per_page": limit,
        "select": (
            "id,display_name,publication_year,doi,authorships,primary_location"
        ),
    }
    api_key = os.getenv("OPENALEX_API_KEY")
    if api_key:
        params["api_key"] = api_key

    try:
        payload = _fetch_works(f"{OPENALEX_WORKS_URL}?{urlencode(params)}")
    except HTTPError as error:
        if error.code == 429:
            message = (
                "OpenAlex 익명 검색이 일시적으로 제한되었습니다. "
                "잠시 후 다시 시도하거나 OPENALEX_API_KEY를 설정해 주세요."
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


if __name__ == "__main__":
    server.run(transport="stdio")
