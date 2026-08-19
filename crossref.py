"""Crossref API와 이야기하는 층.

OpenAlex는 하루 사용량이 있어서 다 쓰면 검색이 막힌다. Crossref는 키도
사용량 제한도 없어서 그때 논문을 찾는 다른 길이 된다. 인용수와 발행 연도,
게재처, DOI를 주므로 리포트에 필요한 근거는 갖춰진다.

FWCI 같은 분야 보정 지표는 Crossref에 없다. 그 값이 필요하면 OpenAlex를 쓴다.
"""
from __future__ import annotations

import json
import re
import time
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

WORKS_URL = "https://api.crossref.org/works"
USER_AGENT = "etri-capstone/1.0 (https://github.com/Jiho-Chang/etri-capstone)"
TIMEOUT_SECONDS = 30
RETRY_DELAYS_SECONDS = (1, 3)

# 받아올 항목만 고른다. 다 받으면 응답이 수십 배로 커진다.
SELECT_FIELDS = (
    "DOI,title,issued,is-referenced-by-count,container-title,author,"
    "abstract,type,URL,references-count,subject"
)

TAG_PATTERN = re.compile(r"<[^>]+>")

# 정렬 이름을 Crossref가 아는 (필드, 방향)으로 옮긴다.
# fwci는 Crossref에 없는 지표라 여기 없다.
SORT_OPTIONS = {
    "citations": ("is-referenced-by-count", "desc"),
    "newest": ("published", "desc"),
    "oldest": ("published", "asc"),
}


class CrossrefError(Exception):
    """Crossref 호출이 실패했을 때 사람이 읽을 안내를 담는다."""


def _request(params: dict[str, Any]) -> dict[str, Any]:
    url = WORKS_URL + "?" + urlencode(params)
    request = Request(url, headers={"User-Agent": USER_AGENT})
    last_attempt = len(RETRY_DELAYS_SECONDS)

    for attempt in range(last_attempt + 1):
        try:
            with urlopen(request, timeout=TIMEOUT_SECONDS) as response:
                return json.load(response)["message"]
        except HTTPError as error:
            if error.code in (429, 503) and attempt < last_attempt:
                time.sleep(RETRY_DELAYS_SECONDS[attempt])
                continue
            raise CrossrefError(
                "Crossref가 HTTP %d 응답을 반환했습니다." % error.code
            ) from error
        except URLError as error:
            raise CrossrefError(
                "Crossref에 연결하지 못했습니다: %s" % (error.reason,)
            ) from error

    raise CrossrefError("Crossref 호출이 예상치 못하게 끝났습니다.")


def _year_of(item: dict[str, Any]) -> int | None:
    parts = (item.get("issued") or {}).get("date-parts") or [[None]]
    first = parts[0] if parts else [None]
    return first[0] if first else None


def _authors_of(item: dict[str, Any]) -> list[str]:
    names = []
    for author in item.get("author") or []:
        given, family = author.get("given"), author.get("family")
        full = " ".join(part for part in (given, family) if part)
        if full:
            names.append(full)
    return names


def _first(values: Any) -> str | None:
    if isinstance(values, list) and values:
        return str(values[0])
    return None


def clean_abstract(raw: str | None) -> str | None:
    """Crossref 초록은 JATS 태그가 섞여 오므로 태그를 걷어낸다."""
    if not raw:
        return None
    text = " ".join(TAG_PATTERN.sub(" ", raw).split())
    return text or None


def to_paper_fields(item: dict[str, Any]) -> dict[str, Any]:
    """Crossref 응답을 papers 테이블에 넣을 형태로 바꾼다.

    fwci와 분야 백분위는 Crossref가 주지 않으므로 비운다. 값이 없다는 것과
    0이라는 것은 다르므로 0으로 채우지 않는다.
    """
    doi = item.get("DOI")
    return {
        "source": "crossref",
        "external_id": doi,
        "title": _first(item.get("title")) or "(제목 없음)",
        "publication_year": _year_of(item),
        "authors": _authors_of(item),
        "doi": ("https://doi.org/" + doi) if doi else None,
        "landing_page_url": item.get("URL"),
        "venue": _first(item.get("container-title")),
        "type": item.get("type"),
        "cited_by_count": item.get("is-referenced-by-count"),
        "fwci": None,
        "citation_normalized_percentile": None,
        "is_oa": False,
        "topics": list(item.get("subject") or [])[:3],
        "referenced_works_count": item.get("references-count"),
        "abstract": clean_abstract(item.get("abstract")),
    }


def _date_filters(from_year: int | None, to_year: int | None) -> list[str]:
    filters = ["type:journal-article"]
    if from_year is not None:
        filters.append("from-pub-date:%d-01-01" % from_year)
    if to_year is not None:
        filters.append("until-pub-date:%d-12-31" % to_year)
    return filters


def search(
    query: str,
    limit: int,
    *,
    title_query: str | None = None,
    from_year: int | None = None,
    to_year: int | None = None,
    sort: str = "citations",
) -> list[dict[str, Any]]:
    """Crossref에서 논문을 찾는다. 인용수가 많은 순서로 준다.

    title_query를 함께 주면 그 낱말이 제목에 있는 논문만 남으므로 결과가
    훨씬 정확해진다. 예를 들어 title_query에 semantic segmentation을,
    query에 robot navigation을 넣으면 로봇 주행을 다루면서 제목에 분할이
    들어간 논문만 걸러진다. query만 쓰면 의료 영상 분할처럼 낱말만 겹치는
    다른 분야가 잔뜩 섞인다.
    """
    if from_year is not None and to_year is not None and from_year > to_year:
        raise ValueError(
            "from_year(%d)가 to_year(%d)보다 큽니다. 앞 연도가 더 작아야 합니다."
            % (from_year, to_year)
        )

    if sort == "fwci":
        raise ValueError(
            "Crossref에는 fwci(분야 보정 인용 지수)가 없어 그 기준으로 정렬할 수 "
            "없습니다. citations로 정렬하거나 OpenAlex를 쓰세요."
        )
    if sort not in SORT_OPTIONS:
        raise ValueError(
            "sort는 %s 중 하나여야 합니다. 받은 값: %r"
            % (", ".join(sorted(SORT_OPTIONS)), sort)
        )
    sort_field, sort_order = SORT_OPTIONS[sort]

    params: dict[str, Any] = {
        "query.bibliographic": query,
        "rows": limit,
        "filter": ",".join(_date_filters(from_year, to_year)),
        "sort": sort_field,
        "order": sort_order,
        "select": SELECT_FIELDS,
    }
    if title_query:
        params["query.title"] = title_query

    message = _request(params)
    return [to_paper_fields(item) for item in message.get("items", [])]


def search_by_title(title: str, rows: int = 5) -> list[dict[str, Any]]:
    """제목으로만 찾는다. 같은 제목의 레코드가 여럿인지 볼 때 쓴다.

    여기서는 정렬을 걸지 않는다. Crossref에서 인용수 정렬을 걸면 제목이
    얼마나 맞는지를 무시하고 인용 많은 논문을 먼저 주기 때문이다. 실제로
    "Attention Is All You Need"를 인용수 정렬로 찾으면 전혀 다른 논문인
    YOLO가 첫 줄에 온다. 종류도 제한하지 않는다. 찾으려는 것이 학술지
    논문이 아니라 중복된 원고 레코드이기 때문이다.
    """
    message = _request({
        "query.title": title,
        "rows": rows,
        "select": SELECT_FIELDS,
    })
    return [to_paper_fields(item) for item in message.get("items", [])]


def fetch_one(doi: str) -> dict[str, Any]:
    """DOI 하나로 논문을 받아온다."""
    clean = doi.strip()
    for prefix in ("https://doi.org/", "http://doi.org/", "doi:"):
        if clean.lower().startswith(prefix):
            clean = clean[len(prefix):]
    params = {
        "filter": "doi:" + clean,
        "rows": 1,
        "select": SELECT_FIELDS,
    }
    message = _request(params)
    items = message.get("items") or []
    if not items:
        raise CrossrefError("Crossref에서 DOI %s 를 찾을 수 없습니다." % clean)
    return to_paper_fields(items[0])
