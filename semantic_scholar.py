"""Semantic Scholar API와 이야기하는 층.

Crossref는 논문을 찾아 주지만 초록은 대개 주지 않는다. IEEE 같은 출판사가
초록을 Crossref에 넣지 않기 때문이다. 초록이 없으면 요약을 만들 근거가
없으므로, DOI로 초록을 받아올 수 있는 이곳을 함께 쓴다.

키 없이 쓸 수 있지만 대신 자주 부르면 429가 온다. 그래서 호출 사이에
간격을 둔다.
"""
from __future__ import annotations

import json
import time
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

PAPER_URL = "https://api.semanticscholar.org/graph/v1/paper"
USER_AGENT = "etri-capstone/1.0 (research prototype)"
TIMEOUT_SECONDS = 30
FIELDS = "title,year,abstract,citationCount,venue,externalIds"

# 키 없이 쓰면 호출이 몰릴 때 429가 온다. 이만큼 기다렸다가 다시 부른다.
RETRY_DELAYS_SECONDS = (4, 8, 16)


class SemanticScholarError(Exception):
    """Semantic Scholar 호출이 실패했을 때 사람이 읽을 안내를 담는다."""


def _clean_doi(doi: str) -> str:
    clean = (doi or "").strip()
    for prefix in ("https://doi.org/", "http://doi.org/", "doi:"):
        if clean.lower().startswith(prefix):
            clean = clean[len(prefix):]
    return clean


def fetch(doi: str) -> dict[str, Any]:
    """DOI로 논문 정보를 받아온다. 초록이 없는 논문도 있다."""
    url = "%s/DOI:%s?%s" % (PAPER_URL, _clean_doi(doi), urlencode({"fields": FIELDS}))
    request = Request(url, headers={"User-Agent": USER_AGENT})
    last_attempt = len(RETRY_DELAYS_SECONDS)

    for attempt in range(last_attempt + 1):
        try:
            with urlopen(request, timeout=TIMEOUT_SECONDS) as response:
                return json.load(response)
        except HTTPError as error:
            if error.code == 429 and attempt < last_attempt:
                time.sleep(RETRY_DELAYS_SECONDS[attempt])
                continue
            if error.code == 429:
                raise SemanticScholarError(
                    "Semantic Scholar가 요청을 너무 자주 받았다며 거절했습니다. "
                    "잠시 뒤에 다시 시도해 주세요."
                ) from error
            if error.code == 404:
                raise SemanticScholarError(
                    "Semantic Scholar에서 DOI %s 를 찾을 수 없습니다." % _clean_doi(doi)
                ) from error
            raise SemanticScholarError(
                "Semantic Scholar가 HTTP %d 응답을 반환했습니다." % error.code
            ) from error
        except URLError as error:
            raise SemanticScholarError(
                "Semantic Scholar에 연결하지 못했습니다: %s" % (error.reason,)
            ) from error

    raise SemanticScholarError("Semantic Scholar 호출이 예상치 못하게 끝났습니다.")


def fetch_abstract(doi: str) -> dict[str, Any]:
    """DOI로 초록만 받아온다."""
    paper = fetch(doi)
    return {
        "paper_ref": _clean_doi(doi),
        "title": paper.get("title"),
        "abstract": paper.get("abstract"),
    }
