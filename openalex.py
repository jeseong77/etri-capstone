from __future__ import annotations

import json
import os
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen


OPENALEX_WORKS_URL = "https://api.openalex.org/works"
OPENALEX_URL_PREFIX = "https://openalex.org/"
SEARCH_FIELDS = (
    "id,display_name,publication_year,doi,authorships,primary_location,"
    "cited_by_count,open_access,topics"
)
REQUEST_TIMEOUT = 20
USER_AGENT = "etri-capstone/1.0"

SORT_OPTIONS = {
    "relevance": None,
    "citations": "cited_by_count:desc",
    "newest": "publication_date:desc",
    "oldest": "publication_date:asc",
}


class OpenAlexError(RuntimeError):
    """OpenAlex 요청이 실패했을 때 발생한다."""


def search_works(
    query: str,
    limit: int,
    from_year: int | None = None,
    to_year: int | None = None,
    open_access_only: bool = False,
    sort: str = "relevance",
) -> list[dict[str, Any]]:
    """검색어와 조건에 맞는 논문 목록을 가져온다. 초록은 포함하지 않는다."""

    if sort not in SORT_OPTIONS:
        raise OpenAlexError(
            f"지원하지 않는 정렬 방식입니다: {sort}. "
            f"사용 가능한 값: {', '.join(SORT_OPTIONS)}"
        )

    params: dict[str, Any] = {
        "search": query,
        "per_page": limit,
        "select": SEARCH_FIELDS,
    }

    filters: list[str] = []
    if from_year is not None:
        filters.append(f"from_publication_date:{from_year}-01-01")
    if to_year is not None:
        filters.append(f"to_publication_date:{to_year}-12-31")
    if open_access_only:
        filters.append("is_oa:true")
    if filters:
        params["filter"] = ",".join(filters)

    sort_value = SORT_OPTIONS[sort]
    if sort_value:
        params["sort"] = sort_value

    payload = _request(OPENALEX_WORKS_URL, params)
    return [_to_paper(work) for work in payload.get("results", [])]


def fetch_work(identifier: str) -> dict[str, Any]:
    """OpenAlex ID 또는 DOI로 논문 한 편을 초록까지 가져온다."""

    url = f"{OPENALEX_WORKS_URL}/{_to_query_path(identifier)}"
    return _to_paper(_request(url, {}), include_abstract=True)


def to_short_id(identifier: str) -> str:
    """OpenAlex URL에서 W-ID만 남긴다. 다른 형태는 공백만 제거해 돌려준다."""

    value = identifier.strip()
    if value.startswith(OPENALEX_URL_PREFIX):
        return value[len(OPENALEX_URL_PREFIX) :]
    return value


def _to_query_path(identifier: str) -> str:
    """조회 경로에 넣을 수 있도록 식별자를 변환한다."""

    value = identifier.strip()
    if not value:
        raise OpenAlexError("논문 식별자가 비어 있습니다.")

    if value.startswith(OPENALEX_URL_PREFIX):
        value = value[len(OPENALEX_URL_PREFIX) :]
    elif "doi.org/" in value:
        value = "doi:" + value.split("doi.org/", 1)[1]
    elif value.startswith("10."):
        value = "doi:" + value

    return quote(value, safe=":/.")


def _request(url: str, params: dict[str, Any]) -> dict[str, Any]:
    query = dict(params)
    api_key = os.getenv("OPENALEX_API_KEY")
    if api_key:
        query["api_key"] = api_key

    full_url = f"{url}?{urlencode(query)}" if query else url
    request = Request(full_url, headers={"User-Agent": USER_AGENT})

    try:
        with urlopen(request, timeout=REQUEST_TIMEOUT) as response:
            return json.load(response)
    except HTTPError as error:
        if error.code == 404:
            raise OpenAlexError("OpenAlex에서 해당 논문을 찾지 못했습니다.") from error
        raise OpenAlexError(
            f"OpenAlex가 HTTP {error.code} 응답을 반환했습니다."
        ) from error
    except URLError as error:
        raise OpenAlexError(f"OpenAlex에 연결하지 못했습니다: {error.reason}") from error


def _to_paper(work: dict[str, Any], include_abstract: bool = False) -> dict[str, Any]:
    primary_location = work.get("primary_location") or {}
    source = primary_location.get("source") or {}
    open_access = work.get("open_access") or {}

    paper: dict[str, Any] = {
        "openalex_id": to_short_id(work.get("id") or ""),
        "title": work.get("display_name"),
        "publication_year": work.get("publication_year"),
        "authors": _author_names(work.get("authorships") or []),
        "venue": source.get("display_name"),
        "doi": work.get("doi"),
        "cited_by_count": work.get("cited_by_count"),
        "is_open_access": open_access.get("is_oa"),
        "topics": _topic_names(work.get("topics") or []),
        "openalex_url": work.get("id"),
        "landing_page_url": primary_location.get("landing_page_url"),
    }

    if include_abstract:
        paper["abstract"] = _restore_abstract(work.get("abstract_inverted_index"))

    return paper


def _author_names(authorships: list[dict[str, Any]]) -> list[str]:
    names: list[str] = []
    for authorship in authorships:
        author = authorship.get("author") or {}
        name = author.get("display_name")
        if name:
            names.append(str(name))
    return names


def _topic_names(topics: list[dict[str, Any]]) -> list[str]:
    return [str(topic["display_name"]) for topic in topics if topic.get("display_name")]


def _restore_abstract(inverted_index: dict[str, list[int]] | None) -> str | None:
    """OpenAlex의 역색인 형식 초록을 원래 문장으로 복원한다."""

    if not inverted_index:
        return None

    positions: list[tuple[int, str]] = []
    for word, indexes in inverted_index.items():
        for index in indexes:
            positions.append((index, word))

    positions.sort()
    return " ".join(word for _, word in positions)
