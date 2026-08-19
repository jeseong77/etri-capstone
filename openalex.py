"""OpenAlex API와 이야기하는 층.

OpenAlex는 요청마다 크레딧을 쓴다. 익명 사용자는 하루 1000 크레딧이고
검색은 10, id 묶음 조회는 1, id 하나 조회는 0을 쓴다. 그래서 가능하면
단건 조회를 쓰고, 예산이 떨어졌을 때는 재시도하지 않고 바로 알린다.
"""
from __future__ import annotations

import json
import time
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

WORKS_URL = "https://api.openalex.org/works"
USER_AGENT = "etri-capstone/1.0"
TIMEOUT_SECONDS = 25

# 혼잡으로 인한 429는 잠시 기다리면 풀린다. 이 간격으로 다시 시도한다.
RETRY_DELAYS_SECONDS = (1, 3, 6)

# 비교표와 저장에 필요한 필드만 고른다. 다 받으면 응답이 커진다.
WORK_FIELDS = (
    "id,display_name,publication_year,doi,type,authorships,primary_location,"
    "cited_by_count,fwci,citation_normalized_percentile,open_access,topics,"
    "referenced_works_count"
)
ABSTRACT_FIELDS = "id,display_name,abstract_inverted_index"

# 정렬 이름을 OpenAlex가 아는 값으로 옮긴다. 부르는 쪽은 API 문법을 몰라도 된다.
SORT_OPTIONS = {
    "citations": "cited_by_count:desc",
    "newest": "publication_date:desc",
    "oldest": "publication_date:asc",
    "fwci": "fwci:desc",
}


class OpenAlexError(Exception):
    """OpenAlex 호출이 실패했을 때 사람이 읽을 안내를 담는다."""

    def __init__(self, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.message = message
        self.retryable = retryable


class PaperNotFound(OpenAlexError):
    """요청한 논문이 OpenAlex에 없을 때 올린다.

    없는 논문과 하루 사용량 초과는 다르게 다뤄야 한다. 둘을 한 종류로 묶으면
    사용량이 떨어졌을 때도 논문이 없다고 보고하게 된다.
    """


def _is_budget_exhausted(error: HTTPError, body: bytes) -> bool:
    """이 429가 하루 예산을 다 썼다는 뜻인지 판별한다.

    같은 429가 두 가지 뜻으로 온다. 하나는 서버가 잠시 붐빈다는 뜻이고
    다른 하나는 하루 예산이 0이 됐다는 뜻이다. 뒤쪽은 기다려도 안 풀리므로
    재시도하면 시간만 버린다. 응답 본문과 헤더로 구분한다.
    """
    if b"Insufficient budget" in body:
        return True
    return error.headers.get("X-RateLimit-Remaining") == "0"


def _reset_hint(error: HTTPError) -> str:
    """예산이 언제 다시 차는지 알려주는 문장을 만든다."""
    raw = error.headers.get("X-RateLimit-Reset")
    if not raw or not raw.isdigit():
        return "예산은 UTC 자정에 다시 채워집니다."
    hours = int(raw) / 3600
    return "예산은 약 %.1f시간 뒤(UTC 자정)에 다시 채워집니다." % hours


def _request(url: str) -> dict[str, Any]:
    """URL을 한 번 호출해 JSON을 돌려준다. 429는 종류를 나눠 처리한다."""
    request = Request(url, headers={"User-Agent": USER_AGENT})
    last_attempt = len(RETRY_DELAYS_SECONDS)

    for attempt in range(last_attempt + 1):
        try:
            with urlopen(request, timeout=TIMEOUT_SECONDS) as response:
                return json.load(response)
        except HTTPError as error:
            body = error.read()
            if error.code == 429 and _is_budget_exhausted(error, body):
                raise OpenAlexError(
                    "OpenAlex 하루 사용량을 모두 썼습니다. "
                    + _reset_hint(error)
                    + " 무료 API 키를 OPENALEX_API_KEY에 넣으면 바로 쓸 수 있습니다."
                ) from error
            if error.code == 429 and attempt < last_attempt:
                time.sleep(RETRY_DELAYS_SECONDS[attempt])
                continue
            if error.code == 429:
                raise OpenAlexError(
                    "OpenAlex가 지금 붐벼서 요청을 받지 못했습니다. "
                    "잠시 후 다시 시도해 주세요.",
                    retryable=True,
                ) from error
            if error.code == 404:
                # 404 본문은 JSON이 아니라 HTML이므로 파싱하지 않는다.
                raise PaperNotFound("OpenAlex에서 해당 논문을 찾을 수 없습니다.") from error
            raise OpenAlexError(
                "OpenAlex가 HTTP %d 응답을 반환했습니다." % error.code
            ) from error
        except URLError as error:
            raise OpenAlexError(
                "OpenAlex에 연결하지 못했습니다: %s" % (error.reason,)
            ) from error

    raise OpenAlexError("OpenAlex 호출이 예상치 못하게 끝났습니다.")


def _with_api_key(params: dict[str, Any], api_key: str | None) -> dict[str, Any]:
    if not api_key:
        return params
    params = dict(params)
    params["api_key"] = api_key
    return params


def short_id(openalex_id: str) -> str:
    """전체 주소에서 W로 시작하는 짧은 id만 떼어낸다.

    DOI는 슬래시가 들어 있어서 그냥 자르면 앞부분만 남아 못 쓰게 된다.
    그래서 DOI로 보이면 손대지 않고 그대로 돌려준다.
    """
    raw = (openalex_id or "").strip()
    if _looks_like_doi(raw):
        return raw
    return raw.rstrip("/").rsplit("/", 1)[-1]


def _looks_like_doi(identifier: str) -> bool:
    """DOI는 10. 으로 시작하거나 doi.org 주소 형태로 온다."""
    return identifier.startswith("10.") or "doi.org/" in identifier


def _entity_path(identifier: str) -> str:
    """/works/ 뒤에 붙일 조각을 만든다.

    OpenAlex는 W로 시작하는 짧은 id, 전체 주소, DOI를 모두 받아준다.
    DOI는 doi.org 주소 형태로 넘겨야 알아본다.
    """
    raw = (identifier or "").strip()
    if _looks_like_doi(raw):
        return raw if raw.startswith("http") else "https://doi.org/" + raw
    return raw.rstrip("/").rsplit("/", 1)[-1]


def _year_filter(from_year: int | None, to_year: int | None) -> str | None:
    """발행 연도 조건을 OpenAlex filter 문법으로 만든다.

    앞뒤가 뒤집힌 범위를 그대로 보내면 결과가 0건으로 와서, 그 주제에 논문이
    없는 것처럼 보인다. 그래서 뒤집혔으면 바로 알려준다.
    """
    if from_year is None and to_year is None:
        return None
    start = from_year if from_year is not None else 1000
    end = to_year if to_year is not None else 3000
    if start > end:
        raise ValueError(
            "from_year(%d)가 to_year(%d)보다 큽니다. 앞 연도가 더 작아야 합니다."
            % (start, end)
        )
    return "publication_year:%d-%d" % (start, end)


def author_names(authorships: list[dict[str, Any]]) -> list[str]:
    names: list[str] = []
    for authorship in authorships:
        author = authorship.get("author") or {}
        name = author.get("display_name")
        if name:
            names.append(str(name))
    return names


def _summarize(work: dict[str, Any]) -> dict[str, Any]:
    """검색 결과 목록에 쓸 짧은 형태로 줄인다."""
    location = work.get("primary_location") or {}
    source = location.get("source") or {}
    return {
        "source": "openalex",
        "paper_ref": short_id(work.get("id") or ""),
        "title": work.get("display_name"),
        "publication_year": work.get("publication_year"),
        "authors": author_names(work.get("authorships") or []),
        "doi": work.get("doi"),
        "landing_page_url": location.get("landing_page_url"),
        "venue": source.get("display_name"),
        "cited_by_count": work.get("cited_by_count"),
    }


def search(
    query: str,
    limit: int,
    *,
    scope: str,
    from_year: int | None = None,
    to_year: int | None = None,
    title_must_include: str | None = None,
    sort: str = "citations",
    api_key: str | None = None,
) -> list[dict[str, Any]]:
    """OpenAlex에서 논문을 찾는다.

    scope가 title이면 제목만, topic이면 제목과 초록과 본문까지 훑는다.
    제목 검색은 filter 문법을 쓰는데 그 안에서 쉼표는 조건 구분자다.
    그래서 제목에 쉼표가 있으면 400이 나므로 빈칸으로 바꿔서 보낸다.
    """
    if sort not in SORT_OPTIONS:
        raise ValueError(
            "sort는 %s 중 하나여야 합니다. 받은 값: %r"
            % (", ".join(sorted(SORT_OPTIONS)), sort)
        )

    filters: list[str] = []
    params: dict[str, Any] = {
        "per_page": limit,
        "select": WORK_FIELDS,
        "sort": SORT_OPTIONS[sort],
    }

    if scope == "title":
        filters.append("title.search:" + query.replace(",", " "))
    else:
        params["search"] = query
        # 제목에 반드시 들어가야 할 낱말을 함께 걸면 결과가 훨씬 정확해진다.
        # 낱말만 겹치는 다른 분야가 섞이는 것을 막는다.
        if title_must_include:
            filters.append("title.search:" + title_must_include.replace(",", " "))

    year = _year_filter(from_year, to_year)
    if year:
        filters.append(year)
    if filters:
        params["filter"] = ",".join(filters)

    url = WORKS_URL + "?" + urlencode(_with_api_key(params, api_key))
    payload = _request(url)
    return [_summarize(work) for work in payload.get("results", [])]


def fetch_one(openalex_id: str, *, api_key: str | None = None) -> dict[str, Any]:
    """id 하나로 논문을 받아온다. 이 경로는 크레딧을 쓰지 않는다."""
    params = _with_api_key({"select": WORK_FIELDS}, api_key)
    url = WORKS_URL + "/" + _entity_path(openalex_id) + "?" + urlencode(params)
    return _request(url)


def fetch_many(
    openalex_ids: list[str], *, api_key: str | None = None
) -> tuple[list[dict[str, Any]], list[str]]:
    """여러 논문을 받아온다.

    id 하나씩 받는 경로가 무료라서 그쪽을 쓴다. 묶어서 받는 filter 경로는
    요청 수는 적지만 크레딧을 쓰고 예산이 없으면 아무것도 못 받는다.
    받은 논문과 못 받은 id를 함께 돌려준다. 순서는 넘긴 순서를 지킨다.

    없는 논문만 건너뛴다. 사용량 초과나 연결 실패는 그대로 올려보낸다.
    그것까지 삼키면 사용량이 떨어졌을 때 논문이 없다고 잘못 보고하게 된다.
    """
    works: list[dict[str, Any]] = []
    missing: list[str] = []
    for openalex_id in openalex_ids:
        try:
            works.append(fetch_one(openalex_id, api_key=api_key))
        except PaperNotFound:
            missing.append(short_id(openalex_id))
    return works, missing


def rebuild_abstract(inverted_index: dict[str, list[int]] | None) -> str | None:
    """OpenAlex의 초록 형식을 원래 문장으로 되돌린다.

    OpenAlex는 초록을 단어와 그 단어가 나온 위치 목록으로 준다.
    위치를 열쇠로 삼아 단어를 순서대로 늘어놓으면 원문이 된다.
    """
    if not inverted_index:
        return None
    words_by_position: dict[int, str] = {}
    for word, positions in inverted_index.items():
        for position in positions:
            words_by_position[position] = word
    if not words_by_position:
        return None
    return " ".join(words_by_position[i] for i in sorted(words_by_position))


def fetch_abstract(openalex_id: str, *, api_key: str | None = None) -> dict[str, Any]:
    """논문의 초록을 받아온다. 초록이 없는 논문도 있다."""
    params = _with_api_key({"select": ABSTRACT_FIELDS}, api_key)
    url = WORKS_URL + "/" + _entity_path(openalex_id) + "?" + urlencode(params)
    work = _request(url)
    return {
        "openalex_id": short_id(work.get("id") or openalex_id),
        "title": work.get("display_name"),
        "abstract": rebuild_abstract(work.get("abstract_inverted_index")),
    }


def _percentile_value(raw: Any) -> Any:
    """citation_normalized_percentile은 객체로 올 때도 있고 숫자로 올 때도 있다."""
    if isinstance(raw, dict):
        return raw.get("value")
    return raw


def to_paper_fields(work: dict[str, Any]) -> dict[str, Any]:
    """OpenAlex 응답을 papers 테이블에 넣을 형태로 바꾼다."""
    location = work.get("primary_location") or {}
    source = location.get("source") or {}
    open_access = work.get("open_access") or {}
    topics = [t.get("display_name") for t in (work.get("topics") or [])[:3]]
    return {
        "source": "openalex",
        "external_id": short_id(work.get("id") or ""),
        "title": work.get("display_name"),
        "publication_year": work.get("publication_year"),
        "authors": author_names(work.get("authorships") or []),
        "doi": work.get("doi"),
        "landing_page_url": location.get("landing_page_url"),
        "venue": source.get("display_name"),
        "type": work.get("type"),
        "cited_by_count": work.get("cited_by_count"),
        "fwci": work.get("fwci"),
        "citation_normalized_percentile": _percentile_value(
            work.get("citation_normalized_percentile")
        ),
        "is_oa": bool(open_access.get("is_oa")),
        "topics": [t for t in topics if t],
        "referenced_works_count": work.get("referenced_works_count"),
    }
