"""논문을 어느 출처에서 받아 저장할지 정하는 층.

식별자만 보고 알맞은 곳을 고른다. W로 시작하면 OpenAlex의 id이고 10. 으로
시작하면 DOI다. 이 판단과 저장 절차를 한 곳에 모아 둔 이유는, MCP 서버와
웹 서버가 같은 일을 해야 하기 때문이다. 두 곳에 따로 쓰면 한쪽만 고쳐져
서로 다르게 저장하는 일이 생긴다.
"""
from __future__ import annotations

import os
from typing import Any

import crossref
import db
import openalex
import semantic_scholar


def api_key() -> str | None:
    """OpenAlex 무료 키. 없으면 익명으로 부른다."""
    return os.getenv("OPENALEX_API_KEY")


def fetch_fields(paper_ref: str) -> dict[str, Any]:
    """논문 정보를 받아 papers 표에 넣을 형태로 돌려준다.

    DOI는 Crossref로 받는다. OpenAlex로도 받을 수 있지만 그쪽은 DOI 조회에
    사용량을 쓰고 Crossref는 쓰지 않는다.
    """
    if openalex.looks_like_doi(paper_ref):
        return crossref.fetch_one(paper_ref)

    work = openalex.fetch_one(paper_ref, api_key=api_key())
    fields = openalex.to_paper_fields(work)
    # OpenAlex는 초록을 따로 요청해야 준다. 초록 없이 저장하면 요약과 키워드를
    # 만들 재료가 없어지므로 여기서 함께 받아 둔다. id 하나 조회는 사용량을
    # 쓰지 않아 요청이 한 번 늘어도 하루 한도에 영향이 없다.
    try:
        fields["abstract"] = openalex.fetch_abstract(
            paper_ref, api_key=api_key()
        ).get("abstract")
    except openalex.OpenAlexError:
        # 초록을 못 받아도 저장은 진행한다. 나머지 값은 이미 받아 두었다.
        fields["abstract"] = None
    return fields


def fetch_abstract(paper_ref: str) -> dict[str, Any]:
    """초록만 받아온다.

    W로 시작하면 OpenAlex에서, DOI면 Semantic Scholar에서 받는다. Crossref도
    DOI로 논문을 주지만 초록은 대개 비어 있어서, 출판사가 초록을 넣지 않은
    논문도 Semantic Scholar에는 있는 경우가 많다.
    """
    if openalex.looks_like_doi(paper_ref):
        return semantic_scholar.fetch_abstract(paper_ref)
    return openalex.fetch_abstract(paper_ref, api_key=api_key())


def store(paper_ref: str) -> int:
    """논문을 받아 저장하고 paper_id를 돌려준다."""
    fields = fetch_fields(paper_ref)
    paper_id = db.upsert_paper(fields)
    db.set_abstract(paper_id, fields.get("abstract"))
    return paper_id


def store_many(paper_refs: list[str]) -> list[int]:
    """여러 논문을 받아 저장하고 paper_id 목록을 돌려준다.

    먼저 전부 받아온 다음에 저장한다. 받으면서 바로 저장하면 중간에 하나가
    실패했을 때 앞의 몇 건만 저장된 채로 남아, 어떤 리포트도 참조하지 않는
    논문이 목록에 끼게 된다.
    """
    fetched = [fetch_fields(paper_ref) for paper_ref in paper_refs]
    paper_ids = []
    for fields in fetched:
        paper_id = db.upsert_paper(fields)
        db.set_abstract(paper_id, fields.get("abstract"))
        paper_ids.append(paper_id)
    return paper_ids


def refresh_report(report_id: int) -> dict[str, Any]:
    """리포트가 참고한 논문들의 지표를 다시 받아온다.

    인용수처럼 시간이 지나면 변하는 값만 새로 받는다. 대표 주제와 기여처럼
    사람이나 LLM이 쓴 해석은 db.upsert_paper 가 건드리지 않는다.

    한 건이 실패해도 나머지는 계속 갱신한다. 출처마다 사용량 사정이 달라
    일부만 되는 경우가 흔하고, 그때 전부 실패로 만들면 쓸 수 있는 갱신까지
    버리게 된다.
    """
    report = db.get_report(report_id)
    updated, failed = [], []
    for paper in report["papers"]:
        try:
            store(paper["external_id"])
            updated.append(paper["title"])
        except (
            openalex.OpenAlexError,
            crossref.CrossrefError,
            semantic_scholar.SemanticScholarError,
        ) as error:
            failed.append({"title": paper["title"], "reason": str(error)})
    return {"updated": len(updated), "failed": failed}
