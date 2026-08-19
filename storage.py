from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


DB_PATH = Path(__file__).resolve().parent / "research.db"

# 논문 메타데이터는 저장하지 않는다. OpenAlex가 원천이고, 이 데이터베이스는
# 리포트와 "어떤 논문을 왜 참고했는지"만 보관한다.
SCHEMA = """
CREATE TABLE IF NOT EXISTS "references" (
    openalex_id TEXT PRIMARY KEY,
    note        TEXT NOT NULL DEFAULT '',
    saved_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS reports (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    title      TEXT NOT NULL,
    content    TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS report_references (
    report_id   INTEGER NOT NULL,
    openalex_id TEXT NOT NULL,
    PRIMARY KEY (report_id, openalex_id),
    FOREIGN KEY (report_id) REFERENCES reports(id) ON DELETE CASCADE,
    FOREIGN KEY (openalex_id) REFERENCES "references"(openalex_id) ON DELETE CASCADE
);
"""


@contextmanager
def _connect() -> Iterator[sqlite3.Connection]:
    """트랜잭션을 커밋하고 연결을 닫는 데이터베이스 연결을 만든다."""

    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def initialize() -> None:
    """데이터베이스 파일과 테이블을 준비한다."""

    with _connect() as connection:
        connection.executescript(SCHEMA)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def save_reference(openalex_id: str, note: str | None) -> dict[str, Any]:
    """참고 논문의 식별자와 메모를 기록한다.

    `note`가 None이면 이미 기록된 메모를 그대로 둔다. 메모는 이 표에서 유일하게
    사람이 쓴 내용이므로 재저장이 조용히 지우지 않도록 한다.
    """

    saved_at = _now()
    with _connect() as connection:
        connection.execute(
            """
            INSERT INTO "references" (openalex_id, note, saved_at)
            VALUES (?, COALESCE(?, ''), ?)
            ON CONFLICT(openalex_id) DO UPDATE SET
                note     = COALESCE(?, "references".note),
                saved_at = excluded.saved_at
            """,
            (openalex_id, note, saved_at, note),
        )
        row = connection.execute(
            'SELECT openalex_id, note, saved_at FROM "references" WHERE openalex_id = ?',
            (openalex_id,),
        ).fetchone()

    return dict(row)


def list_references() -> list[dict[str, Any]]:
    """기록된 참고 논문을 최근 저장 순으로 반환한다."""

    with _connect() as connection:
        rows = connection.execute(
            """
            SELECT
                openalex_id,
                note,
                saved_at,
                (
                    SELECT COUNT(*)
                    FROM report_references
                    WHERE report_references.openalex_id = "references".openalex_id
                ) AS cited_by_report_count
            FROM "references"
            ORDER BY saved_at DESC
            """
        ).fetchall()

    return [dict(row) for row in rows]


def reference_exists(openalex_id: str) -> bool:
    with _connect() as connection:
        row = connection.execute(
            'SELECT 1 FROM "references" WHERE openalex_id = ?', (openalex_id,)
        ).fetchone()
    return row is not None


def delete_reference(openalex_id: str) -> tuple[bool, int]:
    """참고 논문 기록을 삭제한다. 반환값은 (삭제 여부, 연결이 끊긴 리포트 수)이다."""

    with _connect() as connection:
        linked = connection.execute(
            "SELECT COUNT(*) AS total FROM report_references WHERE openalex_id = ?",
            (openalex_id,),
        ).fetchone()["total"]
        cursor = connection.execute(
            'DELETE FROM "references" WHERE openalex_id = ?', (openalex_id,)
        )
        deleted = cursor.rowcount > 0

    return deleted, int(linked) if deleted else 0


def save_report(title: str, content: str, openalex_ids: list[str]) -> dict[str, Any]:
    """리포트를 저장하고 근거가 된 참고 논문을 연결한다."""

    created_at = _now()
    with _connect() as connection:
        cursor = connection.execute(
            "INSERT INTO reports (title, content, created_at) VALUES (?, ?, ?)",
            (title, content, created_at),
        )
        report_id = int(cursor.lastrowid)
        connection.executemany(
            "INSERT INTO report_references (report_id, openalex_id) VALUES (?, ?)",
            [(report_id, openalex_id) for openalex_id in openalex_ids],
        )

    return get_report(report_id)


def list_reports() -> list[dict[str, Any]]:
    """리포트 목록을 본문 없이 최근 작성 순으로 반환한다."""

    with _connect() as connection:
        rows = connection.execute(
            """
            SELECT
                id AS report_id,
                title,
                created_at,
                (
                    SELECT COUNT(*)
                    FROM report_references
                    WHERE report_references.report_id = reports.id
                ) AS reference_count
            FROM reports
            ORDER BY created_at DESC, id DESC
            """
        ).fetchall()

    return [dict(row) for row in rows]


def get_report(report_id: int) -> dict[str, Any] | None:
    """리포트 본문과 연결된 참고 논문 식별자를 함께 반환한다."""

    with _connect() as connection:
        row = connection.execute(
            "SELECT * FROM reports WHERE id = ?", (report_id,)
        ).fetchone()
        if row is None:
            return None

        reference_rows = connection.execute(
            """
            SELECT "references".openalex_id, "references".note, "references".saved_at
            FROM report_references
            JOIN "references"
              ON "references".openalex_id = report_references.openalex_id
            WHERE report_references.report_id = ?
            ORDER BY "references".saved_at
            """,
            (report_id,),
        ).fetchall()

    return {
        "report_id": row["id"],
        "title": row["title"],
        "content": row["content"],
        "created_at": row["created_at"],
        "references": [dict(reference) for reference in reference_rows],
    }


def delete_report(report_id: int) -> bool:
    with _connect() as connection:
        cursor = connection.execute("DELETE FROM reports WHERE id = ?", (report_id,))
        return cursor.rowcount > 0
