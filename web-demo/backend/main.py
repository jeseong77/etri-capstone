"""web-demo용 FastAPI 백엔드.

etri-capstone의 MCP 서버(server.py)와 같은 기능(OpenAlex 검색, 논문/리포트
저장·조회·삭제)을 React 프론트엔드가 호출할 수 있도록 REST API로 다시 노출한다.
capstone 산출물(server.py, capstone.db)과는 완전히 분리된 별도 데모이며,
저장 데이터도 이 폴더의 demo.db에 별도로 쌓인다.
"""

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

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

OPENALEX_WORKS_URL = "https://api.openalex.org/works"
DEFAULT_RESULT_LIMIT = 5
MAX_RESULT_LIMIT = 10
DEFAULT_LIST_LIMIT = 20
EXCERPT_LENGTH = 200
DB_PATH = Path(__file__).resolve().parent / "demo.db"

app = FastAPI(title="web-demo API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---- OpenAlex 검색 -----------------------------------------------------


def _author_names(authorships: list[dict[str, Any]]) -> list[str]:
    names: list[str] = []
    for authorship in authorships:
        author = authorship.get("author") or {}
        name = author.get("display_name")
        if name:
            names.append(str(name))
    return names


def _reconstruct_abstract(inverted_index: dict[str, list[int]] | None) -> str | None:
    if not inverted_index:
        return None

    max_position = max(pos for positions in inverted_index.values() for pos in positions)
    words: list[str] = [""] * (max_position + 1)
    for word, positions in inverted_index.items():
        for position in positions:
            words[position] = word
    return " ".join(word for word in words if word)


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
        headers={"User-Agent": "etri-capstone-web-demo/1.0"},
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

    return {"query": title, "count": len(papers), "papers": papers}


# ---- SQLite --------------------------------------------------------------


def _get_connection() -> sqlite3.Connection:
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


# ---- 요청 바디 모델 --------------------------------------------------------


class SavePaperRequest(BaseModel):
    openalex_id: str
    title: str
    publication_year: int | None = None
    authors: list[str] | None = None
    doi: str | None = None
    landing_page_url: str | None = None
    cited_by_count: int | None = None
    abstract: str | None = None


class SaveReportRequest(BaseModel):
    title: str
    content: str


# ---- 논문 검색 -------------------------------------------------------------


@app.get("/api/search")
def search_papers(title: str, limit: int = DEFAULT_RESULT_LIMIT) -> dict[str, Any]:
    normalized_title = title.strip()
    if not normalized_title:
        return {"query": title, "error": "검색할 논문명을 입력해 주세요.", "papers": []}

    safe_limit = max(1, min(limit, MAX_RESULT_LIMIT))
    return _search_openalex(normalized_title, safe_limit)


# ---- 논문 저장/조회/삭제 -----------------------------------------------------


@app.post("/api/papers")
def save_paper(paper: SavePaperRequest) -> dict[str, Any]:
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
                paper.openalex_id,
                paper.title,
                paper.publication_year,
                json.dumps(paper.authors or []),
                paper.doi,
                paper.landing_page_url,
                paper.cited_by_count,
                paper.abstract,
                saved_at,
            ),
        )
        connection.commit()
    finally:
        connection.close()

    return {"openalex_id": paper.openalex_id, "title": paper.title, "saved_at": saved_at}


@app.get("/api/papers")
def list_papers(limit: int = DEFAULT_LIST_LIMIT) -> dict[str, Any]:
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


@app.get("/api/papers/{openalex_id:path}")
def get_paper(openalex_id: str) -> dict[str, Any]:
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
        raise HTTPException(status_code=404, detail=f"저장된 논문을 찾지 못했습니다: {openalex_id}")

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


@app.delete("/api/papers/{openalex_id:path}")
def delete_paper(openalex_id: str) -> dict[str, Any]:
    connection = _get_connection()
    try:
        cursor = connection.execute("DELETE FROM papers WHERE openalex_id = ?", (openalex_id,))
        connection.commit()
    finally:
        connection.close()

    return {"deleted": cursor.rowcount > 0, "openalex_id": openalex_id}


# ---- 리포트 저장/조회/삭제 ----------------------------------------------------


@app.post("/api/reports")
def save_report(report: SaveReportRequest) -> dict[str, Any]:
    created_at = datetime.now().isoformat(timespec="seconds")
    connection = _get_connection()
    try:
        cursor = connection.execute(
            "INSERT INTO reports (title, content, created_at) VALUES (?, ?, ?)",
            (report.title, report.content, created_at),
        )
        connection.commit()
        report_id = cursor.lastrowid
    finally:
        connection.close()

    return {"id": report_id, "title": report.title, "created_at": created_at}


@app.get("/api/reports")
def list_reports(limit: int = DEFAULT_LIST_LIMIT) -> dict[str, Any]:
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
            {"id": row[0], "title": row[1], "created_at": row[3], "excerpt": _excerpt(row[2])}
            for row in rows
        ],
    }


@app.get("/api/reports/{report_id}")
def get_report(report_id: int) -> dict[str, Any]:
    connection = _get_connection()
    try:
        row = connection.execute(
            "SELECT id, title, content, created_at FROM reports WHERE id = ?",
            (report_id,),
        ).fetchone()
    finally:
        connection.close()

    if row is None:
        raise HTTPException(status_code=404, detail=f"리포트를 찾지 못했습니다: {report_id}")

    return {"id": row[0], "title": row[1], "content": row[2], "created_at": row[3]}


@app.delete("/api/reports/{report_id}")
def delete_report(report_id: int) -> dict[str, Any]:
    connection = _get_connection()
    try:
        cursor = connection.execute("DELETE FROM reports WHERE id = ?", (report_id,))
        connection.commit()
    finally:
        connection.close()

    return {"deleted": cursor.rowcount > 0, "report_id": report_id}
