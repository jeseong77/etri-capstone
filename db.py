from __future__ import annotations

import json
import os
import sqlite3
from contextlib import closing
from typing import Any


SCHEMA = """
CREATE TABLE IF NOT EXISTS reports (
    id                 INTEGER PRIMARY KEY,
    title              TEXT NOT NULL,
    research_question  TEXT,
    content            TEXT NOT NULL,
    format             TEXT NOT NULL DEFAULT 'markdown'
                       CHECK (format IN ('markdown', 'html', 'plaintext')),
    status             TEXT NOT NULL DEFAULT 'draft'
                       CHECK (status IN ('draft', 'final')),
    version            INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1),
    created_at         TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at         TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS report_papers (
    report_id    INTEGER NOT NULL REFERENCES reports(id) ON DELETE CASCADE,
    openalex_id  TEXT    NOT NULL,
    cited_title  TEXT    NOT NULL,
    cited_year   INTEGER,
    position     INTEGER NOT NULL,
    PRIMARY KEY (report_id, openalex_id)
);

CREATE TABLE IF NOT EXISTS report_tags (
    report_id  INTEGER NOT NULL REFERENCES reports(id) ON DELETE CASCADE,
    tag        TEXT    NOT NULL,
    PRIMARY KEY (report_id, tag)
);

CREATE TABLE IF NOT EXISTS report_revisions (
    report_id  INTEGER NOT NULL REFERENCES reports(id) ON DELETE CASCADE,
    version    INTEGER NOT NULL,
    title      TEXT NOT NULL,
    content    TEXT NOT NULL,
    papers     TEXT NOT NULL DEFAULT '[]',
    saved_at   TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (report_id, version)
);

CREATE INDEX IF NOT EXISTS idx_report_papers_paper ON report_papers(openalex_id);
CREATE INDEX IF NOT EXISTS idx_report_tags_tag ON report_tags(tag);
"""


def _database_path() -> str:
    override = os.getenv("RESEARCH_DB_PATH")
    if override:
        return override
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "reports.db")


def connect() -> sqlite3.Connection:
    """외래 키 강제를 켠 커넥션을 연다. SQLite는 커넥션마다 기본 OFF다."""

    connection = sqlite3.connect(_database_path())
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def initialize() -> None:
    with closing(connect()) as connection, connection:
        connection.executescript(SCHEMA)


def normalize_openalex_id(value: str) -> str:
    """OpenAlex가 반환하는 전체 URL에서 'W2741809807' 형태만 남긴다."""

    return value.strip().rsplit("/", 1)[-1]


def _to_paper_rows(papers: list[dict[str, Any]]) -> list[tuple[str, str, int | None, int]]:
    """Tool 입력 형태의 참고문헌을 저장 가능한 행으로 바꾸고 인용 순서를 부여한다."""

    rows: list[tuple[str, str, int | None, int]] = []
    seen: set[str] = set()

    for position, paper in enumerate(papers):
        openalex_id = normalize_openalex_id(str(paper.get("openalex_id") or ""))
        title = str(paper.get("title") or "").strip()
        if not openalex_id or not title:
            raise ValueError(f"참고문헌 {position + 1}번에 openalex_id와 title이 모두 필요합니다.")
        if openalex_id in seen:
            raise ValueError(f"참고문헌에 {openalex_id}가 중복으로 들어 있습니다.")
        seen.add(openalex_id)

        year = paper.get("publication_year")
        rows.append((openalex_id, title, None if year is None else int(year), position))

    return rows


def _rows_to_papers(paper_rows: list[tuple[str, str, int | None, int]]) -> list[dict[str, Any]]:
    return [
        {
            "openalex_id": openalex_id,
            "cited_title": cited_title,
            "cited_year": cited_year,
            "position": position,
        }
        for openalex_id, cited_title, cited_year, position in paper_rows
    ]


def _papers_to_rows(papers: list[dict[str, Any]]) -> list[tuple[str, str, int | None, int]]:
    return [
        (paper["openalex_id"], paper["cited_title"], paper["cited_year"], paper["position"])
        for paper in papers
    ]


def _read_papers(connection: sqlite3.Connection, report_id: int) -> list[dict[str, Any]]:
    rows = connection.execute(
        "SELECT openalex_id, cited_title, cited_year, position"
        " FROM report_papers WHERE report_id = ? ORDER BY position",
        (report_id,),
    ).fetchall()
    return [dict(row) for row in rows]


def _read_tags(connection: sqlite3.Connection, report_id: int) -> list[str]:
    rows = connection.execute(
        "SELECT tag FROM report_tags WHERE report_id = ? ORDER BY tag",
        (report_id,),
    ).fetchall()
    return [row["tag"] for row in rows]


def _read_report(connection: sqlite3.Connection, report_id: int) -> dict[str, Any] | None:
    row = connection.execute("SELECT * FROM reports WHERE id = ?", (report_id,)).fetchone()
    if row is None:
        return None

    report = dict(row)
    report["papers"] = _read_papers(connection, report_id)
    report["tags"] = _read_tags(connection, report_id)
    return report


def _replace_papers(
    connection: sqlite3.Connection,
    report_id: int,
    paper_rows: list[tuple[str, str, int | None, int]],
) -> None:
    connection.execute("DELETE FROM report_papers WHERE report_id = ?", (report_id,))
    connection.executemany(
        "INSERT INTO report_papers (report_id, openalex_id, cited_title, cited_year, position)"
        " VALUES (?, ?, ?, ?, ?)",
        [(report_id, *row) for row in paper_rows],
    )


def _replace_tags(connection: sqlite3.Connection, report_id: int, tags: list[str]) -> None:
    connection.execute("DELETE FROM report_tags WHERE report_id = ?", (report_id,))
    connection.executemany(
        "INSERT INTO report_tags (report_id, tag) VALUES (?, ?)",
        [(report_id, tag) for tag in sorted({tag.strip() for tag in tags if tag.strip()})],
    )


def _snapshot_revision(connection: sqlite3.Connection, report: dict[str, Any]) -> None:
    """대체되기 직전의 판을 개정 이력에 보관한다."""

    connection.execute(
        "INSERT INTO report_revisions (report_id, version, title, content, papers)"
        " VALUES (?, ?, ?, ?, ?)",
        (
            report["id"],
            report["version"],
            report["title"],
            report["content"],
            json.dumps(report["papers"], ensure_ascii=False),
        ),
    )


def save_report(
    title: str,
    content: str,
    research_question: str | None = None,
    papers: list[dict[str, Any]] | None = None,
    tags: list[str] | None = None,
    format: str = "markdown",
    status: str = "draft",
) -> dict[str, Any]:
    paper_rows = _to_paper_rows(papers or [])

    with closing(connect()) as connection, connection:
        cursor = connection.execute(
            "INSERT INTO reports (title, research_question, content, format, status)"
            " VALUES (?, ?, ?, ?, ?)",
            (title, research_question, content, format, status),
        )
        report_id = int(cursor.lastrowid)
        _replace_papers(connection, report_id, paper_rows)
        _replace_tags(connection, report_id, tags or [])

    return get_report(report_id)


def get_report(report_id: int) -> dict[str, Any] | None:
    with closing(connect()) as connection:
        return _read_report(connection, report_id)


def list_reports(
    status: str | None = None,
    tag: str | None = None,
    limit: int = 20,
    offset: int = 0,
) -> list[dict[str, Any]]:
    query = [
        "SELECT r.id, r.title, r.research_question, r.format, r.status,",
        "       r.version, r.created_at, r.updated_at",
        "FROM reports r",
    ]
    params: list[Any] = []

    if tag:
        query.append("JOIN report_tags t ON t.report_id = r.id AND t.tag = ?")
        params.append(tag)
    if status:
        query.append("WHERE r.status = ?")
        params.append(status)

    query.append("ORDER BY r.updated_at DESC, r.id DESC LIMIT ? OFFSET ?")
    params.extend([limit, offset])

    with closing(connect()) as connection:
        rows = connection.execute("\n".join(query), params).fetchall()
        reports = [dict(row) for row in rows]
        for report in reports:
            report["tags"] = _read_tags(connection, report["id"])
        return reports


def update_report(
    report_id: int,
    title: str | None = None,
    content: str | None = None,
    research_question: str | None = None,
    papers: list[dict[str, Any]] | None = None,
    tags: list[str] | None = None,
    status: str | None = None,
) -> dict[str, Any] | None:
    paper_rows = None if papers is None else _to_paper_rows(papers)

    with closing(connect()) as connection, connection:
        current = _read_report(connection, report_id)
        if current is None:
            return None

        next_title = current["title"] if title is None else title
        next_content = current["content"] if content is None else content
        next_papers = current["papers"] if paper_rows is None else _rows_to_papers(paper_rows)

        is_revision = (
            next_title != current["title"]
            or next_content != current["content"]
            or next_papers != current["papers"]
        )
        if is_revision:
            _snapshot_revision(connection, current)

        connection.execute(
            "UPDATE reports SET title = ?, content = ?, research_question = ?, status = ?,"
            " version = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (
                next_title,
                next_content,
                current["research_question"] if research_question is None else research_question,
                current["status"] if status is None else status,
                current["version"] + 1 if is_revision else current["version"],
                report_id,
            ),
        )
        if paper_rows is not None:
            _replace_papers(connection, report_id, paper_rows)
        if tags is not None:
            _replace_tags(connection, report_id, tags)

    return get_report(report_id)


def delete_report(report_id: int) -> int:
    with closing(connect()) as connection, connection:
        cursor = connection.execute("DELETE FROM reports WHERE id = ?", (report_id,))
        return cursor.rowcount


def list_report_revisions(report_id: int) -> list[dict[str, Any]] | None:
    with closing(connect()) as connection:
        if connection.execute("SELECT 1 FROM reports WHERE id = ?", (report_id,)).fetchone() is None:
            return None

        rows = connection.execute(
            "SELECT version, title, saved_at FROM report_revisions"
            " WHERE report_id = ? ORDER BY version",
            (report_id,),
        ).fetchall()
        return [dict(row) for row in rows]


def get_report_revision(report_id: int, version: int) -> dict[str, Any] | None:
    """이력에 보관된 판 하나를 읽는다. 현재 판은 이력에 없으므로 여기서 찾을 수 없다."""

    with closing(connect()) as connection:
        row = connection.execute(
            "SELECT report_id, version, title, content, papers, saved_at"
            " FROM report_revisions WHERE report_id = ? AND version = ?",
            (report_id, version),
        ).fetchone()
        if row is None:
            return None

        revision = dict(row)
        revision["papers"] = json.loads(revision["papers"])
        return revision


def restore_report_revision(report_id: int, version: int) -> dict[str, Any] | None:
    """복원은 되감기가 아니라 새 개정이다. 현재 판을 보관하고 다음 버전으로 올린다."""

    with closing(connect()) as connection, connection:
        current = _read_report(connection, report_id)
        if current is None:
            return None

        revision = connection.execute(
            "SELECT title, content, papers FROM report_revisions"
            " WHERE report_id = ? AND version = ?",
            (report_id, version),
        ).fetchone()
        if revision is None:
            return None

        _snapshot_revision(connection, current)
        connection.execute(
            "UPDATE reports SET title = ?, content = ?, version = ?,"
            " updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (revision["title"], revision["content"], current["version"] + 1, report_id),
        )
        _replace_papers(connection, report_id, _papers_to_rows(json.loads(revision["papers"])))

    return get_report(report_id)
