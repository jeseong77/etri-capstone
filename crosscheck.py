"""받아온 논문 정보가 믿을 만한지 살펴보는 층.

논문 정보를 주는 곳들도 틀린다. 같은 논문이 여러 레코드로 쪼개지거나, 한
레코드에 다른 논문의 인용수가 붙기도 한다. 그래서 받은 값을 그대로 리포트에
쓰기 전에 두 가지를 본다.

첫째, 값끼리 앞뒤가 맞는지 본다. 게재처가 없는 미출판 원고인데 인용이 수천
회라면 둘 중 하나는 틀렸다.

둘째, 같은 논문을 다른 곳에도 물어보고 답을 나란히 놓는다. 한쪽이 인용
6,591회라 하고 다른 쪽이 10회라 하면 그 값은 근거로 쓸 수 없다.

여기서는 판정만 하고 값을 고치지 않는다. 무엇이 맞는지는 사람이 정해야 한다.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

import crossref

# 아직 학술지에 실리지 않은 원고를 뜻하는 이름들. 출처마다 다르게 부른다.
UNPUBLISHED_TYPES = ("preprint", "posted-content", "submitted-manuscript")

# 미출판 원고인데 인용이 이만큼 넘으면 앞뒤가 맞지 않는다고 본다.
UNPUBLISHED_CITATION_LIMIT = 1000

# 두 곳이 말하는 발행 연도가 이만큼 벌어지면 짚는다. 1년 차이는 학술지
# 게재와 온라인 공개 시점이 갈리는 흔한 일이라 넘긴다.
YEAR_GAP_LIMIT = 2

# 인용수가 이 배수만큼 벌어지면 짚는다. 출처마다 수집 범위가 달라 2~3배는
# 흔하지만, 그 이상은 다른 논문의 값이 섞인 것으로 보아야 한다.
CITATION_RATIO_LIMIT = 10

# 인용수가 적을 때는 배수가 쉽게 커진다. 큰 쪽이 이만큼은 되어야 짚는다.
CITATION_FLOOR = 100

TITLE_MATCH_ROWS = 5


def _norm_title(title: str | None) -> str:
    """제목을 견주기 좋게 다듬는다. 대소문자와 빈칸, 문장부호를 무시한다."""
    if not title:
        return ""
    kept = [c.lower() for c in title if c.isalnum() or c.isspace()]
    return " ".join("".join(kept).split())


def local_flags(paper: dict[str, Any]) -> list[dict[str, str]]:
    """네트워크 없이 값끼리 앞뒤가 맞는지 본다."""
    flags: list[dict[str, str]] = []
    year = paper.get("publication_year")
    cites = paper.get("cited_by_count") or 0
    kind = (paper.get("type") or "").lower()
    venue = paper.get("venue")
    this_year = datetime.now().year

    if year is None:
        flags.append({
            "code": "no_year",
            "message": "발행 연도가 없습니다. 최근 몇 년으로 범위를 정하는 리포트에서는 "
                       "이 논문을 넣을지 판단할 수 없습니다.",
        })
    elif year > this_year:
        flags.append({
            "code": "future_year",
            "message": "발행 연도가 %d년으로 올해(%d)보다 뒤입니다." % (year, this_year),
        })

    if kind in UNPUBLISHED_TYPES and not venue and cites >= UNPUBLISHED_CITATION_LIMIT:
        flags.append({
            "code": "unpublished_but_highly_cited",
            "message": "게재처가 없는 %s 인데 인용이 %s회입니다. 같은 논문의 다른 "
                       "레코드에 붙어야 할 인용수가 이 레코드에 섞였을 수 있습니다."
                       % (kind, format(cites, ",")),
        })

    if kind in ("journal-article", "article") and not venue:
        flags.append({
            "code": "missing_venue",
            "message": "학술지 논문으로 되어 있는데 게재처가 비어 있습니다.",
        })

    return flags


def _compare_fields(mine: dict[str, Any], other: dict[str, Any]) -> list[dict[str, str]]:
    """내가 가진 값과 다른 곳의 값을 견준다."""
    found: list[dict[str, str]] = []

    my_year, other_year = mine.get("publication_year"), other.get("publication_year")
    if my_year and other_year and abs(my_year - other_year) >= YEAR_GAP_LIMIT:
        found.append({
            "code": "year_mismatch",
            "message": "발행 연도가 다릅니다. 저장된 값 %d년, 다른 곳 %d년."
                       % (my_year, other_year),
        })

    my_cites = mine.get("cited_by_count") or 0
    other_cites = other.get("cited_by_count") or 0
    bigger, smaller = max(my_cites, other_cites), min(my_cites, other_cites)
    if bigger >= CITATION_FLOOR and bigger >= CITATION_RATIO_LIMIT * max(1, smaller):
        found.append({
            "code": "citation_mismatch",
            "message": "인용수가 %d배 벌어집니다. 저장된 값 %s회, 다른 곳 %s회. "
                       "이 값을 리포트의 근거로 쓰기 전에 어느 쪽이 맞는지 확인해야 합니다."
                       % (bigger // max(1, smaller), format(my_cites, ","),
                          format(other_cites, ",")),
        })

    return found


def compare_with_crossref(paper: dict[str, Any]) -> dict[str, Any]:
    """저장된 논문의 DOI를 Crossref에도 물어 값을 나란히 놓는다."""
    doi = paper.get("doi")
    if not doi:
        return {"source": "crossref", "checked": False,
                "reason": "DOI가 없어 같은 논문인지 짝지을 수 없습니다."}
    try:
        other = crossref.fetch_one(doi)
    except crossref.CrossrefError as error:
        return {"source": "crossref", "checked": False, "reason": str(error)}

    return {
        "source": "crossref",
        "checked": True,
        "their_values": {
            "publication_year": other.get("publication_year"),
            "cited_by_count": other.get("cited_by_count"),
            "type": other.get("type"),
            "venue": other.get("venue"),
        },
        "mismatches": _compare_fields(paper, other),
    }


def same_title_records(title: str | None) -> dict[str, Any]:
    """같은 제목의 레코드가 여럿인지 Crossref에서 살펴본다.

    한 논문이 여러 레코드로 쪼개지면 인용수와 연도가 그 사이에 흩어진다.
    제목이 같은 레코드가 여럿 보이면 어느 것을 근거로 삼을지 골라야 한다.
    """
    if not title:
        return {"checked": False, "reason": "제목이 없습니다."}
    try:
        found = crossref.search_by_title(title, TITLE_MATCH_ROWS)
    except crossref.CrossrefError as error:
        return {"checked": False, "reason": str(error)}

    wanted = _norm_title(title)
    same = [item for item in found if _norm_title(item.get("title")) == wanted]
    return {
        "checked": True,
        "count": len(same),
        "records": [
            {
                "doi": item.get("doi"),
                "publication_year": item.get("publication_year"),
                "cited_by_count": item.get("cited_by_count"),
                "type": item.get("type"),
                "venue": item.get("venue"),
            }
            for item in same
        ],
    }


def verify(paper: dict[str, Any], *, check_titles: bool = True) -> dict[str, Any]:
    """논문 하나를 살펴보고 무엇이 의심스러운지 모아 돌려준다."""
    flags = local_flags(paper)
    crossref_result = compare_with_crossref(paper)
    flags.extend(crossref_result.get("mismatches") or [])

    titles = same_title_records(paper.get("title")) if check_titles else {"checked": False}
    if titles.get("checked") and titles.get("count", 0) > 1:
        flags.append({
            "code": "duplicate_titles",
            "message": "제목이 같은 레코드가 %d건 있습니다. 인용수와 연도가 그 사이에 "
                       "흩어져 있을 수 있으니 어느 레코드를 근거로 삼을지 골라야 합니다."
                       % titles["count"],
        })

    return {
        "paper_id": paper.get("id"),
        "title": paper.get("title"),
        "source": paper.get("source"),
        "stored_values": {
            "publication_year": paper.get("publication_year"),
            "cited_by_count": paper.get("cited_by_count"),
            "type": paper.get("type"),
            "venue": paper.get("venue"),
        },
        "trustworthy": not flags,
        "flags": flags,
        "crossref": crossref_result,
        "same_title": titles,
    }
