"""SQLite에 논문과 리포트, 비교를 보존하는 층.

논문은 리포트와 따로 산다. 한 논문을 여러 리포트가 함께 쓰고, 리포트를
지워도 논문은 남는다. 그래서 연결을 담는 표를 따로 둔다.
"""
from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any

# 목록을 돌려줄 때 한 번에 주는 최대 건수. 실습 규모에서 페이징까지는 필요 없다.
LIST_LIMIT = 200

DEFAULT_DB_NAME = "research.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS papers (
  id                     INTEGER PRIMARY KEY,
  source                 TEXT NOT NULL,
  external_id            TEXT NOT NULL UNIQUE,
  title                  TEXT NOT NULL,
  publication_year       INTEGER,
  authors                TEXT,
  doi                    TEXT,
  landing_page_url       TEXT,
  venue                  TEXT,
  type                   TEXT,
  cited_by_count         INTEGER,
  fwci                   REAL,
  citation_normalized_percentile REAL,
  is_oa                  INTEGER,
  topics                 TEXT,
  referenced_works_count INTEGER,
  abstract               TEXT,
  main_topic             TEXT,
  contribution           TEXT,
  annotated_at           TEXT,
  fetched_at             TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS reports (
  id            INTEGER PRIMARY KEY,
  title         TEXT NOT NULL,
  body_markdown TEXT NOT NULL,
  keywords      TEXT,
  created_at    TEXT NOT NULL,
  updated_at    TEXT
);

CREATE TABLE IF NOT EXISTS report_papers (
  report_id INTEGER NOT NULL REFERENCES reports(id) ON DELETE CASCADE,
  paper_id  INTEGER NOT NULL REFERENCES papers(id),
  PRIMARY KEY (report_id, paper_id)
);

CREATE TABLE IF NOT EXISTS comparisons (
  id         INTEGER PRIMARY KEY,
  title      TEXT NOT NULL,
  narrative  TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS comparison_papers (
  comparison_id INTEGER NOT NULL REFERENCES comparisons(id) ON DELETE CASCADE,
  paper_id      INTEGER NOT NULL REFERENCES papers(id),
  PRIMARY KEY (comparison_id, paper_id)
);
"""

# 출처에서 받아오는 값들. 갱신할 때 이 칸만 덮어쓴다.
# main_topic과 contribution은 여기 없다. 그 둘은 LLM이 쓴 해석이라
# 지표를 다시 받아올 때 함께 지워지면 안 된다.
SOURCE_COLUMNS = (
    "source",
    "title",
    "publication_year",
    "authors",
    "doi",
    "landing_page_url",
    "venue",
    "type",
    "cited_by_count",
    "fwci",
    "citation_normalized_percentile",
    "is_oa",
    "topics",
    "referenced_works_count",
)


class NotFound(Exception):
    """찾는 행이 없을 때 올린다."""


class Conflict(Exception):
    """다른 곳에서 쓰고 있어서 지울 수 없을 때 올린다."""


def now_iso() -> str:
    """지금 시각을 시간대까지 붙인 문자열로 만든다.

    시간대를 빼면 나중에 이 시각이 어느 지역 기준인지 알 수 없다.
    """
    return datetime.now().astimezone().isoformat(timespec="seconds")


def db_path() -> Path:
    """DB 파일 위치. 환경변수로 바꿀 수 있다."""
    raw = os.getenv("OPENALEX_DB_PATH")
    if raw:
        return Path(raw)
    return Path(__file__).resolve().parent / DEFAULT_DB_NAME


def connect() -> sqlite3.Connection:
    """DB에 연결한다.

    SQLite는 외래키 검사를 기본으로 껐다. 연결마다 켜 줘야 연결 표가
    없는 논문을 가리키는 일을 막을 수 있다.
    """
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


# 나중에 새로 생긴 칸들. 이미 만들어진 DB 파일에도 붙여 준다.
ADDED_COLUMNS = (
    ("reports", "keywords", "TEXT"),
)


def init_schema() -> None:
    with connect() as connection:
        connection.executescript(SCHEMA)
        _add_missing_columns(connection)


def _add_missing_columns(connection: sqlite3.Connection) -> None:
    """예전에 만든 DB 파일에 새로 생긴 칸을 붙인다.

    CREATE TABLE IF NOT EXISTS 는 표가 이미 있으면 아무 일도 하지 않으므로,
    칸을 새로 넣어도 옛 파일에는 생기지 않는다. 그렇다고 파일을 지우면
    저장해 둔 리포트가 함께 사라지니 빠진 칸만 붙인다.
    """
    for table, column, kind in ADDED_COLUMNS:
        existing = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(%s)" % table)
        }
        if column not in existing:
            connection.execute(
                "ALTER TABLE %s ADD COLUMN %s %s" % (table, column, kind)
            )


def _dump_list(values: Any) -> str | None:
    """목록은 JSON 문자열로 넣는다. 저자나 주제 단위로 검색할 일이 아직 없다."""
    if values is None:
        return None
    return json.dumps(values, ensure_ascii=False)


def _load_list(raw: str | None) -> list[Any]:
    if not raw:
        return []
    return json.loads(raw)


def _row_to_paper(row: sqlite3.Row) -> dict[str, Any]:
    paper = dict(row)
    paper["authors"] = _load_list(paper.get("authors"))
    paper["topics"] = _load_list(paper.get("topics"))
    paper["is_oa"] = bool(paper.get("is_oa"))
    return paper


def upsert_paper(fields: dict[str, Any]) -> int:
    """논문을 저장하거나, 이미 있으면 OpenAlex 값만 갱신한다.

    main_topic과 contribution은 사람이나 LLM이 쓴 해석이므로 건드리지 않는다.
    지표를 다시 받아올 때 해석이 함께 지워지면 안 된다.
    """
    values = dict(fields)
    values["authors"] = _dump_list(values.get("authors"))
    values["topics"] = _dump_list(values.get("topics"))
    values["is_oa"] = 1 if values.get("is_oa") else 0
    values["fetched_at"] = now_iso()
    values.setdefault("source", "openalex")

    columns = ["external_id", *SOURCE_COLUMNS, "fetched_at"]
    placeholders = ", ".join(":" + name for name in columns)
    updates = ", ".join(
        "%s = excluded.%s" % (name, name) for name in (*SOURCE_COLUMNS, "fetched_at")
    )
    sql = (
        "INSERT INTO papers (%s) VALUES (%s) "
        "ON CONFLICT(external_id) DO UPDATE SET %s"
    ) % (", ".join(columns), placeholders, updates)

    with connect() as connection:
        connection.execute(sql, {name: values.get(name) for name in columns})
        row = connection.execute(
            "SELECT id FROM papers WHERE external_id = ?", (values["external_id"],)
        ).fetchone()
    return int(row["id"])


def set_abstract(paper_id: int, abstract: str | None) -> None:
    """초록이 비어 있을 때만 채운다. 이미 있으면 그대로 둔다."""
    if not abstract:
        return
    with connect() as connection:
        connection.execute(
            "UPDATE papers SET abstract = ? "
            "WHERE id = ? AND (abstract IS NULL OR abstract = '')",
            (abstract, paper_id),
        )


def annotate_paper(paper_id: int, main_topic: str, contribution: str) -> dict[str, Any]:
    """LLM이 쓴 대표 주제와 contribution을 저장한다."""
    with connect() as connection:
        cursor = connection.execute(
            "UPDATE papers SET main_topic = ?, contribution = ?, annotated_at = ? WHERE id = ?",
            (main_topic, contribution, now_iso(), paper_id),
        )
        if cursor.rowcount == 0:
            raise NotFound("paper_id %s 를 찾을 수 없습니다." % paper_id)
    return get_paper(paper_id)


def get_paper(paper_id: int) -> dict[str, Any]:
    with connect() as connection:
        row = connection.execute("SELECT * FROM papers WHERE id = ?", (paper_id,)).fetchone()
        if row is None:
            raise NotFound("paper_id %s 를 찾을 수 없습니다." % paper_id)
        paper = _row_to_paper(row)
        paper["reports"] = [
            dict(r)
            for r in connection.execute(
                "SELECT r.id AS report_id, r.title FROM reports r "
                "JOIN report_papers rp ON rp.report_id = r.id "
                "WHERE rp.paper_id = ? ORDER BY r.created_at DESC",
                (paper_id,),
            )
        ]
        paper["comparisons"] = [
            dict(c)
            for c in connection.execute(
                "SELECT c.id AS comparison_id, c.title FROM comparisons c "
                "JOIN comparison_papers cp ON cp.comparison_id = c.id "
                "WHERE cp.paper_id = ? ORDER BY c.created_at DESC",
                (paper_id,),
            )
        ]
    return paper


def list_papers() -> dict[str, Any]:
    with connect() as connection:
        total = connection.execute("SELECT COUNT(*) AS n FROM papers").fetchone()["n"]
        rows = connection.execute(
            "SELECT p.id AS paper_id, p.source, p.title, p.publication_year, "
            "p.cited_by_count, p.main_topic, p.fetched_at, "
            "(SELECT COUNT(*) FROM report_papers rp WHERE rp.paper_id = p.id) AS report_count "
            "FROM papers p ORDER BY p.fetched_at DESC LIMIT ?",
            (LIST_LIMIT,),
        ).fetchall()
    return {"total": total, "returned": len(rows), "papers": [dict(r) for r in rows]}


def delete_paper(paper_id: int) -> None:
    """연결된 리포트나 비교가 없을 때만 지운다.

    연결이 있는데 지우면 리포트가 근거로 삼은 출처가 사라진다.
    """
    paper = get_paper(paper_id)
    if paper["reports"] or paper["comparisons"]:
        raise Conflict(
            "이 논문을 참조하는 리포트 %d건, 비교 %d건이 있어 지울 수 없습니다."
            % (len(paper["reports"]), len(paper["comparisons"]))
        )
    with connect() as connection:
        connection.execute("DELETE FROM papers WHERE id = ?", (paper_id,))


def save_report(title: str, body_markdown: str, paper_ids: list[int]) -> int:
    with connect() as connection:
        cursor = connection.execute(
            "INSERT INTO reports (title, body_markdown, created_at) VALUES (?, ?, ?)",
            (title, body_markdown, now_iso()),
        )
        report_id = int(cursor.lastrowid)
        connection.executemany(
            "INSERT OR IGNORE INTO report_papers (report_id, paper_id) VALUES (?, ?)",
            [(report_id, pid) for pid in paper_ids],
        )
    return report_id


def update_report(
    report_id: int, title: str | None = None, body_markdown: str | None = None
) -> dict[str, Any]:
    if title is None and body_markdown is None:
        raise ValueError("바꿀 내용이 없습니다. title 또는 body_markdown 중 하나는 필요합니다.")
    sets, params = [], []
    if title is not None:
        sets.append("title = ?")
        params.append(title)
    if body_markdown is not None:
        sets.append("body_markdown = ?")
        params.append(body_markdown)
    sets.append("updated_at = ?")
    params.extend([now_iso(), report_id])

    with connect() as connection:
        cursor = connection.execute(
            "UPDATE reports SET %s WHERE id = ?" % ", ".join(sets), params
        )
        if cursor.rowcount == 0:
            raise NotFound("report_id %s 를 찾을 수 없습니다." % report_id)
    return get_report(report_id)


def set_report_keywords(report_id: int, words: list[str]) -> dict[str, Any]:
    """리포트를 대표하는 낱말을 저장한다."""
    with connect() as connection:
        cursor = connection.execute(
            "UPDATE reports SET keywords = ?, updated_at = ? WHERE id = ?",
            (_dump_list(words), now_iso(), report_id),
        )
        if cursor.rowcount == 0:
            raise NotFound("report_id %s 를 찾을 수 없습니다." % report_id)
    return get_report(report_id)


def get_report(report_id: int) -> dict[str, Any]:
    with connect() as connection:
        row = connection.execute("SELECT * FROM reports WHERE id = ?", (report_id,)).fetchone()
        if row is None:
            raise NotFound("report_id %s 를 찾을 수 없습니다." % report_id)
        report = dict(row)
        report["keywords"] = _load_list(report.get("keywords"))
        papers = connection.execute(
            "SELECT p.* FROM papers p JOIN report_papers rp ON rp.paper_id = p.id "
            "WHERE rp.report_id = ? ORDER BY p.cited_by_count DESC",
            (report_id,),
        ).fetchall()
    report["papers"] = [_row_to_paper(p) for p in papers]
    return report


def list_reports() -> dict[str, Any]:
    with connect() as connection:
        total = connection.execute("SELECT COUNT(*) AS n FROM reports").fetchone()["n"]
        rows = connection.execute(
            "SELECT r.id AS report_id, r.title, r.keywords, r.created_at, r.updated_at, "
            "(SELECT COUNT(*) FROM report_papers rp WHERE rp.report_id = r.id) AS paper_count "
            "FROM reports r ORDER BY r.created_at DESC LIMIT ?",
            (LIST_LIMIT,),
        ).fetchall()
    reports = []
    for row in rows:
        report = dict(row)
        report["keywords"] = _load_list(report.get("keywords"))
        reports.append(report)
    return {"total": total, "returned": len(rows), "reports": reports}


def delete_report(report_id: int) -> None:
    with connect() as connection:
        cursor = connection.execute("DELETE FROM reports WHERE id = ?", (report_id,))
        if cursor.rowcount == 0:
            raise NotFound("report_id %s 를 찾을 수 없습니다." % report_id)


def add_report_papers(report_id: int, paper_ids: list[int]) -> int:
    """리포트에 논문을 더한다. 이미 연결된 것은 건너뛰고 실제로 더한 수를 돌려준다."""
    get_report(report_id)
    with connect() as connection:
        before = connection.execute(
            "SELECT COUNT(*) AS n FROM report_papers WHERE report_id = ?", (report_id,)
        ).fetchone()["n"]
        connection.executemany(
            "INSERT OR IGNORE INTO report_papers (report_id, paper_id) VALUES (?, ?)",
            [(report_id, pid) for pid in paper_ids],
        )
        after = connection.execute(
            "SELECT COUNT(*) AS n FROM report_papers WHERE report_id = ?", (report_id,)
        ).fetchone()["n"]
        connection.execute(
            "UPDATE reports SET updated_at = ? WHERE id = ?", (now_iso(), report_id)
        )
    return after - before


def remove_report_papers(report_id: int, paper_ids: list[int]) -> int:
    """리포트에서 논문 연결을 끊는다. 마지막 한 건은 뺄 수 없다.

    리포트는 참고 논문이 최소 한 건 있어야 한다는 규칙을 지키기 위해서다.
    """
    with connect() as connection:
        current = [
            int(r["paper_id"])
            for r in connection.execute(
                "SELECT paper_id FROM report_papers WHERE report_id = ?", (report_id,)
            )
        ]
        if not current:
            raise NotFound("report_id %s 를 찾을 수 없습니다." % report_id)
        remaining = [pid for pid in current if pid not in set(paper_ids)]
        if not remaining:
            raise Conflict(
                "리포트에는 참고 논문이 최소 한 건 남아야 합니다. 모두 뺄 수 없습니다."
            )
        cursor = connection.executemany(
            "DELETE FROM report_papers WHERE report_id = ? AND paper_id = ?",
            [(report_id, pid) for pid in paper_ids],
        )
        connection.execute(
            "UPDATE reports SET updated_at = ? WHERE id = ?", (now_iso(), report_id)
        )
    return len(current) - len(remaining)


def save_comparison(title: str, narrative: str, paper_ids: list[int]) -> int:
    with connect() as connection:
        cursor = connection.execute(
            "INSERT INTO comparisons (title, narrative, created_at) VALUES (?, ?, ?)",
            (title, narrative, now_iso()),
        )
        comparison_id = int(cursor.lastrowid)
        connection.executemany(
            "INSERT OR IGNORE INTO comparison_papers (comparison_id, paper_id) VALUES (?, ?)",
            [(comparison_id, pid) for pid in paper_ids],
        )
    return comparison_id


def get_comparison(comparison_id: int) -> dict[str, Any]:
    with connect() as connection:
        row = connection.execute(
            "SELECT * FROM comparisons WHERE id = ?", (comparison_id,)
        ).fetchone()
        if row is None:
            raise NotFound("comparison_id %s 를 찾을 수 없습니다." % comparison_id)
        comparison = dict(row)
        papers = connection.execute(
            "SELECT p.* FROM papers p JOIN comparison_papers cp ON cp.paper_id = p.id "
            "WHERE cp.comparison_id = ? ORDER BY p.cited_by_count DESC",
            (comparison_id,),
        ).fetchall()
    comparison["papers"] = [_row_to_paper(p) for p in papers]
    return comparison


def list_comparisons() -> dict[str, Any]:
    with connect() as connection:
        total = connection.execute("SELECT COUNT(*) AS n FROM comparisons").fetchone()["n"]
        rows = connection.execute(
            "SELECT c.id AS comparison_id, c.title, c.created_at, "
            "(SELECT COUNT(*) FROM comparison_papers cp WHERE cp.comparison_id = c.id) "
            "AS paper_count FROM comparisons c ORDER BY c.created_at DESC LIMIT ?",
            (LIST_LIMIT,),
        ).fetchall()
    return {"total": total, "returned": len(rows), "comparisons": [dict(r) for r in rows]}


def delete_comparison(comparison_id: int) -> None:
    with connect() as connection:
        cursor = connection.execute("DELETE FROM comparisons WHERE id = ?", (comparison_id,))
        if cursor.rowcount == 0:
            raise NotFound("comparison_id %s 를 찾을 수 없습니다." % comparison_id)


def all_paper_refs() -> list[tuple[int, str, str]]:
    """저장된 모든 논문의 (번호, 출처, 출처에서의 id)를 돌려준다."""
    with connect() as connection:
        rows = connection.execute(
            "SELECT id, source, external_id FROM papers ORDER BY fetched_at ASC"
        ).fetchall()
    return [(int(r["id"]), r["source"], r["external_id"]) for r in rows]
