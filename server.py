"""OpenAlex 기반 연구 지원 MCP Server.

연구 질문으로 논문을 찾고, 지표를 비교하고, 근거와 출처가 담긴 리포트를
쓰고 보존하고 다시 꺼내 쓰는 일을 돕는다.

서버는 자기 LLM을 갖지 않는다. 요약이나 비교 서술이 필요하면 MCP sampling으로
연결된 Host의 LLM에게 부탁하고, Host가 그 기능을 지원하지 않으면 재료만
돌려주어 LLM이 직접 넣을 수 있게 한다.
"""
from __future__ import annotations

import os
from typing import Any, Callable

from mcp.server import MCPServer
from mcp.server.mcpserver import Context
from mcp_types import (
    ClientCapabilities,
    SamplingCapability,
    SamplingMessage,
    TextContent,
)

import db
import openalex
import report_render

DEFAULT_RESULT_LIMIT = 5
MAX_RESULT_LIMIT = 10
SUMMARY_MAX_TOKENS = 500

# 비교는 논문을 하나씩 받아온다. 한 건에 0.5초쯤 걸리므로 25건이면 십여 초다.
# 이보다 크게 두면 Host가 기다리다 끊어 버리고 받아둔 것도 남지 않는다.
MAX_COMPARE_IDS = 25

server = MCPServer(
    name="openalex-research",
    title="OpenAlex 연구 지원",
    description="OpenAlex 논문 검색·비교와 리포트 보존을 제공합니다.",
)


def _api_key() -> str | None:
    return os.getenv("OPENALEX_API_KEY")


def _guard(action: Callable[[], Any]) -> Any:
    """Tool이 예외를 던지지 않게 감싼다.

    LLM은 예외 대신 읽을 수 있는 안내를 받아야 다음 행동을 고를 수 있다.
    """
    try:
        return action()
    except (openalex.OpenAlexError, db.NotFound, db.Conflict, ValueError) as error:
        return {"error": str(error)}


def _clamp_limit(limit: int) -> int:
    return max(1, min(limit, MAX_RESULT_LIMIT))


def _store_paper(openalex_id: str) -> int:
    """OpenAlex에서 논문을 받아 저장하고 paper_id를 돌려준다."""
    work = openalex.fetch_one(openalex_id, api_key=_api_key())
    return db.upsert_paper(openalex.to_paper_fields(work))


def _store_papers(openalex_ids: list[str]) -> list[int]:
    """여러 논문을 받아 저장하고 paper_id 목록을 돌려준다.

    먼저 전부 받아온 다음에 저장한다. 받으면서 바로 저장하면 중간에 하나가
    실패했을 때 앞의 몇 건만 저장된 채로 남아, 어떤 리포트도 참조하지 않는
    논문이 목록에 끼게 된다.
    """
    works = [
        openalex.fetch_one(openalex_id, api_key=_api_key())
        for openalex_id in openalex_ids
    ]
    return [db.upsert_paper(openalex.to_paper_fields(work)) for work in works]


# ---------------------------------------------------------------- 검색

@server.tool(structured_output=True)
def search_papers_by_title(
    title: str,
    limit: int = DEFAULT_RESULT_LIMIT,
    from_year: int | None = None,
    to_year: int | None = None,
) -> dict[str, Any]:
    """논문 제목으로 OpenAlex를 검색한다. 찾는 논문 이름을 알 때 쓴다.

    Args:
        title: 논문 제목 또는 제목에 들어갈 낱말.
        limit: 받을 논문 수. 기본 5, 최대 10.
        from_year: 이 해부터. 최근 5년을 보려면 올해에서 4를 뺀 값을 넣는다.
        to_year: 이 해까지. 생략하면 제한하지 않는다.
    """
    if not title.strip():
        return {"query": title, "error": "검색할 논문명을 입력해 주세요.", "papers": []}

    def run() -> dict[str, Any]:
        papers = openalex.search(
            title.strip(), _clamp_limit(limit), scope="title",
            from_year=from_year, to_year=to_year, api_key=_api_key(),
        )
        return {"query": title, "count": len(papers), "papers": papers}

    return _guard(run)


@server.tool(structured_output=True)
def search_papers_by_topic(
    query: str,
    limit: int = DEFAULT_RESULT_LIMIT,
    from_year: int | None = None,
    to_year: int | None = None,
) -> dict[str, Any]:
    """연구 주제나 질문으로 OpenAlex를 검색한다. 제목과 초록과 본문까지 훑는다.

    연구 질문에서 출발할 때 이 Tool을 쓴다. 제목만 맞춰보는 검색으로는
    핵심 논문을 놓치기 쉽다. 결과는 인용수가 많은 순서로 온다.

    Args:
        query: 찾고 싶은 주제. 예: semantic segmentation robot navigation.
        limit: 받을 논문 수. 기본 5, 최대 10.
        from_year: 이 해부터. 최근 5년을 보려면 올해에서 4를 뺀 값을 넣는다.
        to_year: 이 해까지. 생략하면 제한하지 않는다.
    """
    if not query.strip():
        return {"query": query, "error": "검색할 주제를 입력해 주세요.", "papers": []}

    def run() -> dict[str, Any]:
        papers = openalex.search(
            query.strip(), _clamp_limit(limit), scope="topic",
            from_year=from_year, to_year=to_year, api_key=_api_key(),
        )
        return {
            "query": query,
            "from_year": from_year,
            "to_year": to_year,
            "count": len(papers),
            "papers": papers,
        }

    return _guard(run)


@server.tool(structured_output=True)
def get_paper_abstract(openalex_id: str) -> dict[str, Any]:
    """논문 하나의 초록을 받아온다. 요약이나 기여를 쓰기 전 재료로 쓴다.

    초록이 없는 논문도 있다. 그럴 때 abstract는 null이다.

    Args:
        openalex_id: W로 시작하는 OpenAlex 논문 id.
    """
    return _guard(lambda: openalex.fetch_abstract(openalex_id, api_key=_api_key()))


# ---------------------------------------------------------------- 비교 계산

@server.tool(structured_output=True)
def compare_papers(openalex_ids: list[str]) -> dict[str, Any]:
    """여러 논문의 지표를 한 표로 모아 돌려준다.

    숫자만 계산해서 주고 해석은 하지 않는다. 어떤 지표를 근거로 삼을지는
    연구 목적에 따라 다르므로 부르는 쪽이 고른다. fwci는 같은 분야 평균으로
    보정한 인용 지수이고, preprint에는 값이 없어 null로 온다.

    Args:
        openalex_ids: 비교할 논문 id 목록. 25개까지.
    """
    if len(openalex_ids) > MAX_COMPARE_IDS:
        return {
            "error": "한 번에 %d개까지만 비교할 수 있습니다. 나눠서 불러 주세요."
            % MAX_COMPARE_IDS
        }
    if not openalex_ids:
        return {"error": "비교할 논문 id를 넣어 주세요.", "rows": [], "not_found": []}

    def run() -> dict[str, Any]:
        works, missing = openalex.fetch_many(openalex_ids, api_key=_api_key())
        rows = []
        for work in works:
            fields = openalex.to_paper_fields(work)
            rows.append(
                {
                    "openalex_id": fields["openalex_id"],
                    "title": fields["title"],
                    "publication_year": fields["publication_year"],
                    "type": fields["type"],
                    "venue": fields["venue"],
                    "cited_by_count": fields["cited_by_count"],
                    "fwci": fields["fwci"],
                    "citation_normalized_percentile": fields[
                        "citation_normalized_percentile"
                    ],
                    "author_count": len(fields["authors"]),
                    "is_oa": fields["is_oa"],
                    "topics": fields["topics"],
                    "referenced_works_count": fields["referenced_works_count"],
                }
            )
        return {"rows": rows, "not_found": missing}

    return _guard(run)


# ---------------------------------------------------------------- 논문 보존

@server.tool(structured_output=True)
def save_paper(openalex_id: str) -> dict[str, Any]:
    """논문을 DB에 저장한다. 이미 있으면 지표만 갱신한다.

    제목과 인용수 같은 값은 서버가 OpenAlex에서 직접 받아 넣는다.
    부르는 쪽이 넘긴 값을 믿지 않아서, 저장된 출처를 그대로 신뢰할 수 있다.

    Args:
        openalex_id: W로 시작하는 OpenAlex 논문 id.
    """
    return _guard(lambda: db.get_paper(_store_paper(openalex_id)))


@server.tool(structured_output=True)
def list_papers() -> dict[str, Any]:
    """저장된 논문 목록을 최근에 받아온 순서로 돌려준다."""
    return _guard(db.list_papers)


@server.tool(structured_output=True)
def get_paper(paper_id: int) -> dict[str, Any]:
    """저장된 논문 하나를 전부 돌려준다. 이 논문을 쓰는 리포트와 비교도 함께 알려준다.

    Args:
        paper_id: 저장할 때 받은 논문 번호.
    """
    return _guard(lambda: db.get_paper(paper_id))


@server.tool(structured_output=True)
def delete_paper(paper_id: int) -> dict[str, Any]:
    """저장된 논문을 지운다. 이 논문을 쓰는 리포트나 비교가 있으면 지우지 않는다.

    Args:
        paper_id: 지울 논문 번호.
    """

    def run() -> dict[str, Any]:
        db.delete_paper(paper_id)
        return {"deleted": True, "paper_id": paper_id}

    return _guard(run)


@server.tool(structured_output=True)
def refresh_paper(paper_id: int) -> dict[str, Any]:
    """논문 지표를 OpenAlex에서 다시 받아 갱신한다.

    인용수와 fwci는 시간이 지나면 값이 변한다. 이 Tool은 그런 값만 새로
    받아 넣고, 대표 주제와 기여처럼 사람이 쓴 해석은 그대로 남긴다.

    Args:
        paper_id: 갱신할 논문 번호.
    """

    def run() -> dict[str, Any]:
        paper = db.get_paper(paper_id)
        _store_paper(paper["openalex_id"])
        return db.get_paper(paper_id)

    return _guard(run)


@server.tool(structured_output=True)
def refresh_all_papers() -> dict[str, Any]:
    """저장된 논문 전체의 지표를 다시 받아온다.

    논문을 하나씩 받아온다. OpenAlex는 id 하나를 받아오는 요청에 사용량을
    매기지 않아서, 여러 개를 묶어 받는 방법보다 하루 한도에 안전하다.
    중간에 실패하면 몇 건까지 갱신했는지 알리고 멈춘다.
    """

    def run() -> dict[str, Any]:
        openalex_ids = db.all_openalex_ids()
        updated = 0
        for openalex_id in openalex_ids:
            try:
                _store_paper(openalex_id)
                updated += 1
            except openalex.OpenAlexError as error:
                return {
                    "total": len(openalex_ids),
                    "updated": updated,
                    "stopped_at": openalex_id,
                    "error": str(error),
                }
        return {"total": len(openalex_ids), "updated": updated}

    return _guard(run)


@server.tool(structured_output=True)
def annotate_paper(paper_id: int, main_topic: str, contribution: str) -> dict[str, Any]:
    """논문의 대표 주제와 기여를 직접 넣는다.

    summarize_paper가 자동으로 채우지만, 내용을 고치고 싶을 때나 Host가
    자동 요약을 지원하지 않을 때 이 Tool로 직접 넣는다.

    Args:
        paper_id: 저장된 논문 번호.
        main_topic: 이 논문이 무엇을 다루는지 한 문장.
        contribution: 이 논문이 새로 해낸 것 한두 문장.
    """
    if not main_topic.strip() or not contribution.strip():
        return {"error": "main_topic과 contribution 모두 필요합니다."}
    return _guard(
        lambda: db.annotate_paper(paper_id, main_topic.strip(), contribution.strip())
    )


# ---------------------------------------------------------------- 요약 (sampling)

SUMMARY_SYSTEM_PROMPT = (
    "너는 연구 논문을 정리하는 조수다. 주어진 초록만 근거로 삼고 "
    "초록에 없는 내용은 절대 넣지 않는다. 한국어로 간결하게 답한다."
)


def _sampling_supported(context: Context) -> bool:
    """Host가 sampling을 지원하는지 확인한다.

    지원하지 않는 Host에 요청하면 오류가 나므로 미리 물어본다.
    """
    try:
        return bool(
            context.session.check_client_capability(
                ClientCapabilities(sampling=SamplingCapability())
            )
        )
    except Exception:
        return False


async def _ask_llm(context: Context, prompt: str) -> str:
    """Host의 LLM에게 글을 부탁하고 받은 글을 돌려준다."""
    result = await context.session.create_message(
        messages=[
            SamplingMessage(role="user", content=TextContent(type="text", text=prompt))
        ],
        max_tokens=SUMMARY_MAX_TOKENS,
        system_prompt=SUMMARY_SYSTEM_PROMPT,
    )
    content = getattr(result, "content", None)
    text = getattr(content, "text", None)
    return (text or "").strip()


def _split_summary(text: str) -> tuple[str, str]:
    """LLM이 준 글에서 주제 줄과 기여 줄을 나눈다."""
    topic, contribution = "", ""
    for line in text.split("\n"):
        stripped = line.strip().lstrip("-* ").strip()
        if stripped.startswith("주제:"):
            topic = stripped[len("주제:"):].strip()
        elif stripped.startswith("기여:"):
            contribution = stripped[len("기여:"):].strip()
    return topic, contribution


@server.tool(structured_output=True)
async def summarize_paper(paper_id: int, context: Context) -> dict[str, Any]:
    """저장된 논문의 초록을 읽고 대표 주제와 기여를 정리해 저장한다.

    서버가 Host의 LLM에게 요약을 부탁한다. Host가 그 기능을 지원하지 않으면
    저장하지 않고 초록을 돌려주므로, 그 초록을 읽고 annotate_paper로 넣으면
    결과는 같다. 초록이 없는 논문은 요약하지 않는다. 없는 내용을 지어내면
    근거와 출처를 남기는 목적에 어긋난다.

    Args:
        paper_id: 저장된 논문 번호.
    """
    try:
        paper = db.get_paper(paper_id)
    except db.NotFound as error:
        return {"error": str(error)}

    abstract = paper.get("abstract")
    if not abstract:
        try:
            fetched = openalex.fetch_abstract(paper["openalex_id"], api_key=_api_key())
        except openalex.OpenAlexError as error:
            return {"error": str(error)}
        abstract = fetched.get("abstract")
        db.set_abstract(paper_id, abstract)

    if not abstract:
        return {
            "paper_id": paper_id,
            "error": "이 논문은 OpenAlex에 초록이 없어 요약할 수 없습니다. "
            "직접 정리한 내용을 annotate_paper로 넣어 주세요.",
        }

    prompt = (
        "다음 논문 초록을 읽고 정확히 두 줄로 답해라.\n"
        "첫 줄은 '주제: '로 시작해 이 논문이 다루는 주제를 한 문장으로 쓴다.\n"
        "둘째 줄은 '기여: '로 시작해 이 논문이 새로 해낸 것을 한두 문장으로 쓴다.\n\n"
        "제목: %s\n\n초록: %s" % (paper.get("title"), abstract)
    )

    if not _sampling_supported(context):
        return {
            "paper_id": paper_id,
            "title": paper.get("title"),
            "abstract": abstract,
            "sampling_supported": False,
            "note": "이 Host는 서버가 요약을 부탁하는 기능을 지원하지 않습니다. "
            "위 초록을 읽고 annotate_paper(paper_id, main_topic, contribution)로 넣어 주세요.",
        }

    try:
        answer = await _ask_llm(context, prompt)
    except Exception as error:
        return {
            "paper_id": paper_id,
            "abstract": abstract,
            "error": "요약 요청이 실패했습니다: %s. annotate_paper로 직접 넣어 주세요."
            % error,
        }

    topic, contribution = _split_summary(answer)
    if not topic or not contribution:
        return {
            "paper_id": paper_id,
            "abstract": abstract,
            "raw_answer": answer,
            "error": "요약을 주제와 기여로 나누지 못했습니다. annotate_paper로 직접 넣어 주세요.",
        }

    saved = db.annotate_paper(paper_id, topic, contribution)
    return {
        "paper_id": paper_id,
        "main_topic": saved["main_topic"],
        "contribution": saved["contribution"],
        "sampling_supported": True,
    }


# ---------------------------------------------------------------- 비교 보존

def _comparison_material(papers: list[dict[str, Any]]) -> str:
    """비교 서술을 쓸 때 근거로 쓸 값들을 글로 늘어놓는다."""
    lines = []
    for paper in papers:
        lines.append(
            "- %s (%s년, %s, 인용 %s회, fwci %s)"
            % (
                paper.get("title"),
                paper.get("publication_year"),
                paper.get("venue") or paper.get("type") or "게재처 미상",
                paper.get("cited_by_count"),
                "없음" if paper.get("fwci") is None else round(paper["fwci"], 1),
            )
        )
        if paper.get("main_topic"):
            lines.append("  주제: %s" % paper["main_topic"])
        if paper.get("contribution"):
            lines.append("  기여: %s" % paper["contribution"])
    return "\n".join(lines)


@server.tool(structured_output=True)
async def summarize_comparison(
    paper_ids: list[int], title: str, context: Context
) -> dict[str, Any]:
    """저장된 논문들을 서로 비교하는 서술을 만들어 저장한다.

    지표와 각 논문의 주제·기여를 재료로 Host의 LLM에게 비교를 부탁한다.
    Host가 지원하지 않으면 재료만 돌려주므로 그것을 읽고 save_comparison으로
    넣으면 된다.

    Args:
        paper_ids: 비교할 논문 번호. 두 건 이상이어야 한다.
        title: 이 비교를 나중에 찾을 때 쓸 이름.
    """
    if len(paper_ids) < 2:
        return {"error": "비교는 논문 두 건 이상이 필요합니다."}

    try:
        papers = [db.get_paper(pid) for pid in paper_ids]
    except db.NotFound as error:
        return {"error": str(error)}

    material = _comparison_material(papers)
    prompt = (
        "다음 논문들을 서로 비교하는 글을 한국어 Markdown으로 써라.\n"
        "각 논문이 무엇을 다르게 했는지, 어떤 지표에서 차이가 나는지 짚어라.\n"
        "숫자를 인용할 때는 아래 재료에 있는 값만 쓴다.\n"
        "인용수만으로 우열을 말하지 말고 발행 연도 차이를 고려해라.\n\n"
        "재료:\n%s" % material
    )

    if not _sampling_supported(context):
        return {
            "sampling_supported": False,
            "material": material,
            "note": "이 Host는 서버가 서술을 부탁하는 기능을 지원하지 않습니다. 위 재료로 "
            "비교 글을 쓰고 save_comparison(title, narrative, paper_ids)으로 넣어 주세요.",
        }

    try:
        narrative = await _ask_llm(context, prompt)
    except Exception as error:
        return {
            "sampling_supported": True,
            "material": material,
            "error": "비교 서술 요청이 실패했습니다: %s. save_comparison으로 직접 넣어 주세요."
            % error,
        }

    if not narrative:
        return {
            "material": material,
            "error": "빈 서술이 돌아왔습니다. save_comparison으로 직접 넣어 주세요.",
        }

    comparison_id = db.save_comparison(title, narrative, paper_ids)
    return _guard(lambda: db.get_comparison(comparison_id))


@server.tool(structured_output=True)
def save_comparison(title: str, narrative: str, paper_ids: list[int]) -> dict[str, Any]:
    """비교 서술을 직접 넣어 저장한다.

    Args:
        title: 비교를 찾을 때 쓸 이름.
        narrative: 비교 내용. Markdown으로 쓴다.
        paper_ids: 비교에 쓴 논문 번호. 두 건 이상.
    """
    if len(paper_ids) < 2:
        return {"error": "비교는 논문 두 건 이상이 필요합니다."}
    if not narrative.strip():
        return {"error": "비교 내용이 비어 있습니다."}

    def run() -> dict[str, Any]:
        for paper_id in paper_ids:
            db.get_paper(paper_id)
        return db.get_comparison(db.save_comparison(title, narrative.strip(), paper_ids))

    return _guard(run)


@server.tool(structured_output=True)
def list_comparisons() -> dict[str, Any]:
    """저장된 비교 목록을 최신순으로 돌려준다."""
    return _guard(db.list_comparisons)


@server.tool(structured_output=True)
def get_comparison(comparison_id: int) -> dict[str, Any]:
    """저장된 비교 하나를 서술과 논문 목록까지 돌려준다.

    Args:
        comparison_id: 비교 번호.
    """
    return _guard(lambda: db.get_comparison(comparison_id))


@server.tool(structured_output=True)
def delete_comparison(comparison_id: int) -> dict[str, Any]:
    """저장된 비교를 지운다. 비교에 쓰인 논문은 남는다.

    Args:
        comparison_id: 지울 비교 번호.
    """

    def run() -> dict[str, Any]:
        db.delete_comparison(comparison_id)
        return {"deleted": True, "comparison_id": comparison_id}

    return _guard(run)


# ---------------------------------------------------------------- 리포트 보존

@server.tool(structured_output=True)
def save_report(
    title: str, body_markdown: str, openalex_ids: list[str]
) -> dict[str, Any]:
    """리포트를 저장한다. 참고 논문이 최소 한 건 있어야 저장된다.

    넘긴 논문이 아직 DB에 없으면 서버가 OpenAlex에서 받아 함께 저장한다.
    참고 논문이 없는 리포트는 출처를 확인할 수 없어 받지 않는다.

    Args:
        title: 리포트 제목.
        body_markdown: 리포트 본문. Markdown으로 쓴다.
        openalex_ids: 근거로 삼은 논문 id 목록. 최소 한 건.
    """
    if not openalex_ids:
        return {"error": "참고 논문을 최소 한 건 넣어야 리포트를 저장할 수 있습니다."}
    if not title.strip() or not body_markdown.strip():
        return {"error": "제목과 본문이 모두 필요합니다."}

    def run() -> dict[str, Any]:
        paper_ids = _store_papers(openalex_ids)
        return db.get_report(db.save_report(title.strip(), body_markdown, paper_ids))

    return _guard(run)


@server.tool(structured_output=True)
def list_reports() -> dict[str, Any]:
    """저장된 리포트 목록을 최신순으로 돌려준다."""
    return _guard(db.list_reports)


@server.tool(structured_output=True)
def get_report(report_id: int) -> dict[str, Any]:
    """리포트 본문과 참고 논문 전체를 돌려준다.

    Args:
        report_id: 리포트 번호.
    """
    return _guard(lambda: db.get_report(report_id))


@server.tool(structured_output=True)
def delete_report(report_id: int) -> dict[str, Any]:
    """리포트를 지운다. 참고했던 논문은 남아서 다시 쓸 수 있다.

    Args:
        report_id: 지울 리포트 번호.
    """

    def run() -> dict[str, Any]:
        db.delete_report(report_id)
        return {"deleted": True, "report_id": report_id}

    return _guard(run)


@server.tool(structured_output=True)
def update_report(
    report_id: int, title: str | None = None, body_markdown: str | None = None
) -> dict[str, Any]:
    """리포트의 제목이나 본문을 고친다. 넘긴 것만 바뀐다.

    Args:
        report_id: 고칠 리포트 번호.
        title: 새 제목. 그대로 두려면 넣지 않는다.
        body_markdown: 새 본문. 그대로 두려면 넣지 않는다.
    """
    return _guard(lambda: db.update_report(report_id, title, body_markdown))


@server.tool(structured_output=True)
def add_report_papers(report_id: int, openalex_ids: list[str]) -> dict[str, Any]:
    """리포트에 참고 논문을 더한다. 새 논문이 나왔을 때 쓴다.

    이미 연결된 논문은 건너뛴다.

    Args:
        report_id: 리포트 번호.
        openalex_ids: 더할 논문 id 목록.
    """
    if not openalex_ids:
        return {"error": "더할 논문 id를 넣어 주세요."}

    def run() -> dict[str, Any]:
        paper_ids = _store_papers(openalex_ids)
        added = db.add_report_papers(report_id, paper_ids)
        return {"report_id": report_id, "added": added, "report": db.get_report(report_id)}

    return _guard(run)


@server.tool(structured_output=True)
def remove_report_papers(report_id: int, paper_ids: list[int]) -> dict[str, Any]:
    """리포트에서 참고 논문 연결을 끊는다. 논문 자체는 남는다.

    참고 논문이 한 건도 남지 않게 되는 요청은 받지 않는다.

    Args:
        report_id: 리포트 번호.
        paper_ids: 뺄 논문 번호 목록.
    """
    if not paper_ids:
        return {"error": "뺄 논문 번호를 넣어 주세요."}

    def run() -> dict[str, Any]:
        removed = db.remove_report_papers(report_id, paper_ids)
        return {
            "report_id": report_id,
            "removed": removed,
            "report": db.get_report(report_id),
        }

    return _guard(run)


# ---------------------------------------------------------------- 내보내기

@server.tool(structured_output=True)
def export_report(report_id: int, format: str = "html") -> dict[str, Any]:
    """리포트를 파일로 내보낸다. 만든 파일 경로를 돌려준다.

    html은 표와 인용수 그래프까지 담은 자체 완결 파일이라 브라우저에서 바로
    열리고 인쇄해 PDF로 저장할 수 있다. md는 서식이 없는 대체본이다.
    파일 내용은 돌려주지 않는다. 본문이 길면 대화 문맥만 소모한다.

    Args:
        report_id: 내보낼 리포트 번호.
        format: html 또는 md. 기본값은 html.
    """

    def run() -> dict[str, Any]:
        report = db.get_report(report_id)
        return report_render.export(report, format, db.now_iso())

    return _guard(run)


db.init_schema()


if __name__ == "__main__":
    server.run(transport="stdio")
