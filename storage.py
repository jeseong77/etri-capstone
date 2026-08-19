from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


DATABASE_PATH = Path(__file__).resolve().parent / "reports.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS reports (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    title      TEXT NOT NULL,
    content    TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS report_papers (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    report_id         INTEGER NOT NULL REFERENCES reports(id) ON DELETE CASCADE,
    openalex_id       TEXT NOT NULL,
    title             TEXT NOT NULL,
    publication_year  INTEGER,
    authors           TEXT NOT NULL,
    doi               TEXT,
    landing_page_url  TEXT
);

CREATE INDEX IF NOT EXISTS idx_report_papers_report_id
    ON report_papers(report_id);
"""


def _connect() -> sqlite3.Connection:
    """외래 키 제약이 활성화된 커넥션을 연다.

    SQLite는 외래 키를 기본적으로 비활성화하므로, 이 PRAGMA가 없으면
    report_papers의 ON DELETE CASCADE가 조용히 무시된다.
    """

    connection = sqlite3.connect(DATABASE_PATH)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def initialize_database() -> None:
    """리포트 저장에 필요한 테이블과 인덱스를 보장한다."""

    connection = _connect()
    try:
        with connection:
            connection.executescript(SCHEMA)
    finally:
        connection.close()


def _paper_row(report_id: int, paper: dict[str, Any]) -> tuple[Any, ...]:
    return (
        report_id,
        paper["openalex_id"],
        paper["title"],
        paper.get("publication_year"),
        json.dumps(paper.get("authors") or [], ensure_ascii=False),
        paper.get("doi"),
        paper.get("landing_page_url"),
    )


def _paper_from_row(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "openalex_id": row["openalex_id"],
        "title": row["title"],
        "publication_year": row["publication_year"],
        "authors": json.loads(row["authors"]),
        "doi": row["doi"],
        "landing_page_url": row["landing_page_url"],
    }


def insert_report(
    title: str,
    content: str,
    papers: list[dict[str, Any]],
) -> dict[str, Any]:
    """리포트와 참고 논문을 하나의 트랜잭션으로 저장한다."""

    created_at = datetime.now(timezone.utc).isoformat()
    connection = _connect()
    try:
        with connection:
            cursor = connection.execute(
                "INSERT INTO reports (title, content, created_at) VALUES (?, ?, ?)",
                (title, content, created_at),
            )
            report_id = cursor.lastrowid
            connection.executemany(
                """
                INSERT INTO report_papers (
                    report_id, openalex_id, title, publication_year,
                    authors, doi, landing_page_url
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                [_paper_row(report_id, paper) for paper in papers],
            )
    finally:
        connection.close()

    return {
        "report_id": report_id,
        "title": title,
        "created_at": created_at,
        "paper_count": len(papers),
    }


def fetch_report_summaries() -> list[dict[str, Any]]:
    """본문을 제외한 리포트 목록을 최신순으로 반환한다."""

    connection = _connect()
    try:
        rows = connection.execute(
            """
            SELECT reports.id,
                   reports.title,
                   reports.created_at,
                   COUNT(report_papers.id) AS paper_count
            FROM reports
            LEFT JOIN report_papers ON report_papers.report_id = reports.id
            GROUP BY reports.id
            ORDER BY reports.created_at DESC, reports.id DESC
            """
        ).fetchall()
    finally:
        connection.close()

    return [
        {
            "report_id": row["id"],
            "title": row["title"],
            "created_at": row["created_at"],
            "paper_count": row["paper_count"],
        }
        for row in rows
    ]


def fetch_report(report_id: int) -> dict[str, Any] | None:
    """리포트 본문과 참고 논문을 복원한다. 없으면 None을 반환한다."""

    connection = _connect()
    try:
        report_row = connection.execute(
            "SELECT id, title, content, created_at FROM reports WHERE id = ?",
            (report_id,),
        ).fetchone()
        if report_row is None:
            return None

        paper_rows = connection.execute(
            """
            SELECT openalex_id, title, publication_year, authors, doi, landing_page_url
            FROM report_papers
            WHERE report_id = ?
            ORDER BY id
            """,
            (report_id,),
        ).fetchall()
    finally:
        connection.close()

    return {
        "report_id": report_row["id"],
        "title": report_row["title"],
        "content": report_row["content"],
        "created_at": report_row["created_at"],
        "papers": [_paper_from_row(row) for row in paper_rows],
    }


def delete_report(report_id: int) -> bool:
    """리포트를 삭제한다. 참고 논문은 CASCADE로 함께 삭제된다."""

    connection = _connect()
    try:
        with connection:
            cursor = connection.execute(
                "DELETE FROM reports WHERE id = ?",
                (report_id,),
            )
    finally:
        connection.close()

    return cursor.rowcount > 0
