from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from mcp.server import MCPServer


OPENALEX_WORKS_URL = "https://api.openalex.org/works"
DEFAULT_RESULT_LIMIT = 5
MAX_RESULT_LIMIT = 10
DEFAULT_LIST_LIMIT = 20
EXCERPT_LENGTH = 200
DB_PATH = Path(__file__).resolve().parent / "capstone.db"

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


def _reconstruct_abstract(inverted_index: dict[str, list[int]] | None) -> str | None:
    """OpenAlex의 abstract_inverted_index(단어 -> 등장 위치 목록)를 평문으로 복원한다."""

    if not inverted_index:
        return None

    max_position = max(pos for positions in inverted_index.values() for pos in positions)
    words: list[str] = [""] * (max_position + 1)
    for word, positions in inverted_index.items():
        for position in positions:
            words[position] = word
    return " ".join(word for word in words if word)


def _get_connection() -> sqlite3.Connection:
    """capstone.db 연결을 열고, 없으면 테이블을 만든다."""

    connection = sqlite3.connect(DB_PATH)
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS papers (
            openalex_id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            publication_year INTEGER,
            authors TEXT,
            doi TEXT,
            landing_page_url TEXT,
            cited_by_count INTEGER,
            abstract TEXT,
            saved_at TEXT NOT NULL
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS reports (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            content TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    return connection


def _excerpt(content: str, max_length: int = EXCERPT_LENGTH) -> str:
    collapsed = " ".join(content.split())
    if len(collapsed) <= max_length:
        return collapsed
    return collapsed[:max_length].rstrip() + "…"


def _search_openalex(title: str, limit: int) -> dict[str, Any]:
    params = {
        "search": title,
        "per_page": limit,
        "select": (
            "id,display_name,publication_year,doi,authorships,primary_location,"
            "cited_by_count,abstract_inverted_index"
        ),
    }
    mailto = os.getenv("OPENALEX_MAILTO")
    if mailto:
        params["mailto"] = mailto

    api_key = os.getenv("OPENALEX_API_KEY")
    if api_key:
        params["api_key"] = api_key

    request = Request(
        f"{OPENALEX_WORKS_URL}?{urlencode(params)}",
        headers={"User-Agent": "etri-capstone/1.0"},
    )

    try:
        with urlopen(request, timeout=20) as response:
            payload = json.load(response)
    except HTTPError as error:
        return {
            "query": title,
            "error": f"OpenAlex가 HTTP {error.code} 응답을 반환했습니다.",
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
                "cited_by_count": work.get("cited_by_count"),
                "abstract": _reconstruct_abstract(work.get("abstract_inverted_index")),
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


@server.tool(structured_output=True)
def save_paper(
    openalex_id: str,
    title: str,
    publication_year: int | None = None,
    authors: list[str] | None = None,
    doi: str | None = None,
    landing_page_url: str | None = None,
    cited_by_count: int | None = None,
    abstract: str | None = None,
) -> dict[str, Any]:
    """search_papers_by_title이 찾은 논문 하나를 SQLite에 저장한다.

    Args:
        openalex_id: 저장할 논문의 OpenAlex ID. 기본 키로 쓰이며, 같은 값으로
            다시 저장하면 기존 내용을 덮어쓴다.
        title: 논문 제목.
        publication_year: 발행 연도.
        authors: 저자 이름 목록.
        doi: 논문의 DOI.
        landing_page_url: 논문 원문 페이지 주소.
        cited_by_count: 피인용 수.
        abstract: 초록.
    """

    saved_at = datetime.now().isoformat(timespec="seconds")
    connection = _get_connection()
    try:
        connection.execute(
            """
            INSERT INTO papers (
                openalex_id, title, publication_year, authors, doi,
                landing_page_url, cited_by_count, abstract, saved_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(openalex_id) DO UPDATE SET
                title = excluded.title,
                publication_year = excluded.publication_year,
                authors = excluded.authors,
                doi = excluded.doi,
                landing_page_url = excluded.landing_page_url,
                cited_by_count = excluded.cited_by_count,
                abstract = excluded.abstract,
                saved_at = excluded.saved_at
            """,
            (
                openalex_id,
                title,
                publication_year,
                json.dumps(authors or []),
                doi,
                landing_page_url,
                cited_by_count,
                abstract,
                saved_at,
            ),
        )
        connection.commit()
    finally:
        connection.close()

    return {"openalex_id": openalex_id, "title": title, "saved_at": saved_at}


@server.tool(structured_output=True)
def list_papers(limit: int = DEFAULT_LIST_LIMIT) -> dict[str, Any]:
    """저장된 논문 목록을 최신 저장 순서로 가져온다.

    Args:
        limit: 반환할 논문 수. 기본값 20.
    """

    connection = _get_connection()
    try:
        rows = connection.execute(
            """
            SELECT openalex_id, title, publication_year, cited_by_count, saved_at
            FROM papers
            ORDER BY saved_at DESC
            LIMIT ?
            """,
            (max(1, limit),),
        ).fetchall()
        total_count = connection.execute("SELECT COUNT(*) FROM papers").fetchone()[0]
    finally:
        connection.close()

    return {
        "total_count": total_count,
        "papers": [
            {
                "openalex_id": row[0],
                "title": row[1],
                "publication_year": row[2],
                "cited_by_count": row[3],
                "saved_at": row[4],
            }
            for row in rows
        ],
    }


@server.tool(structured_output=True)
def get_paper(openalex_id: str) -> dict[str, Any]:
    """저장된 논문 하나의 전체 정보(초록 포함)를 가져온다.

    Args:
        openalex_id: 조회할 논문의 OpenAlex ID.
    """

    connection = _get_connection()
    try:
        row = connection.execute(
            """
            SELECT openalex_id, title, publication_year, authors, doi,
                   landing_page_url, cited_by_count, abstract, saved_at
            FROM papers
            WHERE openalex_id = ?
            """,
            (openalex_id,),
        ).fetchone()
    finally:
        connection.close()

    if row is None:
        return {"error": f"저장된 논문을 찾지 못했습니다: {openalex_id}"}

    return {
        "openalex_id": row[0],
        "title": row[1],
        "publication_year": row[2],
        "authors": json.loads(row[3]) if row[3] else [],
        "doi": row[4],
        "landing_page_url": row[5],
        "cited_by_count": row[6],
        "abstract": row[7],
        "saved_at": row[8],
    }


@server.tool(structured_output=True)
def delete_paper(openalex_id: str) -> dict[str, Any]:
    """저장된 논문 하나를 삭제한다.

    Args:
        openalex_id: 삭제할 논문의 OpenAlex ID.
    """

    connection = _get_connection()
    try:
        cursor = connection.execute(
            "DELETE FROM papers WHERE openalex_id = ?", (openalex_id,)
        )
        connection.commit()
    finally:
        connection.close()

    return {"deleted": cursor.rowcount > 0, "openalex_id": openalex_id}


@server.tool(structured_output=True)
def save_report(title: str, content: str) -> dict[str, Any]:
    """근거와 출처가 포함된 리포트를 SQLite에 저장한다.

    Args:
        title: 리포트 제목.
        content: 리포트 본문(Markdown). 참고한 논문의 제목·저자·연도·DOI를
            출처로 포함한다.
    """

    created_at = datetime.now().isoformat(timespec="seconds")
    connection = _get_connection()
    try:
        cursor = connection.execute(
            "INSERT INTO reports (title, content, created_at) VALUES (?, ?, ?)",
            (title, content, created_at),
        )
        connection.commit()
        report_id = cursor.lastrowid
    finally:
        connection.close()

    return {"id": report_id, "title": title, "created_at": created_at}


@server.tool(structured_output=True)
def list_reports(limit: int = DEFAULT_LIST_LIMIT) -> dict[str, Any]:
    """저장된 리포트 목록을 최신순으로 가져온다.

    Args:
        limit: 반환할 리포트 수. 기본값 20.
    """

    connection = _get_connection()
    try:
        rows = connection.execute(
            """
            SELECT id, title, content, created_at
            FROM reports
            ORDER BY created_at DESC, id DESC
            LIMIT ?
            """,
            (max(1, limit),),
        ).fetchall()
        total_count = connection.execute("SELECT COUNT(*) FROM reports").fetchone()[0]
    finally:
        connection.close()

    return {
        "total_count": total_count,
        "reports": [
            {
                "id": row[0],
                "title": row[1],
                "created_at": row[3],
                "excerpt": _excerpt(row[2]),
            }
            for row in rows
        ],
    }


@server.tool(structured_output=True)
def get_report(report_id: int) -> dict[str, Any]:
    """저장된 리포트 하나의 전체 내용을 가져온다.

    Args:
        report_id: 조회할 리포트 ID.
    """

    connection = _get_connection()
    try:
        row = connection.execute(
            "SELECT id, title, content, created_at FROM reports WHERE id = ?",
            (report_id,),
        ).fetchone()
    finally:
        connection.close()

    if row is None:
        return {"error": f"리포트를 찾지 못했습니다: {report_id}"}

    return {"id": row[0], "title": row[1], "content": row[2], "created_at": row[3]}


@server.tool(structured_output=True)
def delete_report(report_id: int) -> dict[str, Any]:
    """저장된 리포트 하나를 삭제한다.

    Args:
        report_id: 삭제할 리포트 ID.
    """

    connection = _get_connection()
    try:
        cursor = connection.execute("DELETE FROM reports WHERE id = ?", (report_id,))
        connection.commit()
    finally:
        connection.close()

    return {"deleted": cursor.rowcount > 0, "report_id": report_id}


if __name__ == "__main__":
    server.run(transport="stdio")
