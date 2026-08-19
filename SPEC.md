# OpenAlex 연구 지원 MCP Server 명세

## Context

`etri-capstone`은 OpenAlex를 사용하는 연구 지원 MCP Server 실습이다. 현재 저장소에는
참고 구현으로 `search_papers_by_title` Tool 하나(142줄)만 있고, 분석·비교·리포트·저장
기능은 전부 미구현이며 영속화 코드는 존재하지 않는다. 서버는 `stdio`로 MCP Host와
통신하고 의존성은 `mcp==2.0.0` 하나다. `sqlite3`는 표준 라이브러리로 이미 사용 가능하다.

## Goal

연구자가 LLM과 대화하면서 **연구 질문 → 논문 검색 → 비교 → 근거·출처가 포함된 리포트
작성 → 저장 → 재활용** 흐름을 한 대화 안에서 완주할 수 있게 한다. 서버는 데이터 확보와
계산, 보존을 담당하고 해석과 문장 작성은 LLM이 담당한다.

## Non-goals

- 리포트 문장 자동 생성. 서버는 LLM API를 호출하지 않는다.
- 리포트 수정(update). 요구사항은 저장·목록·불러오기·삭제만 명시한다.
- 논문 전문(PDF, full text) 확보.
- OpenAlex 외 데이터 소스.
- 사용자 인증, 다중 사용자, 웹 UI.

## User flow

1. 연구자가 연구 질문을 던진다.
2. LLM이 `search_papers_by_topic`으로 후보 논문을 찾는다. 특정 논문을 지목했다면
   `search_papers_by_title`을 쓴다.
3. LLM이 `compare_papers`로 비교표를 받는다. **연구 목적에 따라 달라지는 부분은 이
   단계다.** 서버는 고정된 지표를 계산해 내려보내고, 그중 어떤 지표를 근거로 삼을지는
   LLM이 연구 목적에 맞춰 고른다. 예를 들어 최신 동향이 목적이면 `publication_year`와
   `topics`를, 영향력 비교가 목적이면 `fwci`와 `cited_by_count`를 근거로 쓴다.
4. LLM이 근거와 출처를 담은 Markdown 리포트를 작성한다.
5. `save_report`로 리포트를 저장한다. 참고 논문은 함께 보존된다.
6. 이후 `list_reports` / `get_report` / `delete_report`,
   `list_papers` / `get_paper` / `delete_paper`로 재활용한다.

## Functional requirements

- **FR1** 주제(연구 질문) 검색과 제목 검색을 별도 Tool로 제공한다.
- **FR2** 비교는 서버가 계산한다. 같은 입력이면 같은 표가 나온다.
- **FR3** 논문 메타데이터는 서버가 OpenAlex에서 직접 받아 저장한다. 호출자가 넘긴 값을
  신뢰하지 않는다.
- **FR4** 논문은 리포트와 독립적으로 존재한다. 한 논문을 여러 리포트가 공유한다.
- **FR5** 리포트는 참고 논문이 최소 1건 연결되어야 저장된다.
- **FR6** 모든 데이터는 SQLite 파일에 보존되어 서버 재시작 후에도 남는다.
- **FR7** 서버 이름과 description은 실제 제공 기능을 반영한다. 현재 값
  `openalex-paper-search` / "논문명을 검색해 OpenAlex의 논문 정보를 반환합니다."는
  제목 검색만 설명하므로 검색·비교·보존을 포괄하도록 갱신한다. LLM이 서버를 식별하는
  첫 정보이기 때문이다.

## Tool contracts

Tool은 모두 11개다. 검색 2개, 비교 1개, 논문 보존 4개, 리포트 보존 4개.

### 검색

| Tool | 입력 | 반환 |
|---|---|---|
| `search_papers_by_title` | `title: str`, `limit: int = 5` (최대 10) | `{query, count, papers[]}` |
| `search_papers_by_topic` | `query: str`, `limit: int = 5` (최대 10) | `{query, count, papers[]}` |

`search_papers_by_title`은 `filter=title.search:`(제목만), `search_papers_by_topic`은
`search=`(제목+초록+본문)를 쓴다. 현재 `_search_openalex(title, limit)`는 제목 전용이므로
검색 방식을 인자로 받는 공용 함수로 조정하고 응답 요약 코드는 한 곳에서 공유한다.

`papers[]` 항목: `openalex_id`, `title`, `publication_year`, `authors[]`, `doi`,
`landing_page_url`

### 비교

    compare_papers(openalex_ids: list[str]) -> {rows: [...], not_found: [...]}

`rows[]` 고정 지표 — `openalex_id`, `title`, `publication_year`, `type`,
`cited_by_count`, `fwci`, `citation_normalized_percentile`, `venue`, `author_count`,
`is_oa`, `topics[]`, `referenced_works_count`

- OpenAlex `filter=openalex_id:A|B|C` 한 번으로 조회한다.
- **요청 순서대로 재정렬**해서 반환한다. API 반환 순서는 요청 순서와 다르다.
- 조회되지 않은 id는 `not_found`에 담는다. batch 조회는 없는 id를 조용히 누락시킨다.
- `fwci`와 `citation_normalized_percentile`은 preprint에서 `null`이다. `null`을 그대로
  내려보내고 LLM이 서술한다.
- `topics`와 `fwci`가 "연구 분야에 맞는 비교" 요구를 충족한다. `topics`는 논문의 연구
  분야이고, `fwci`는 분야별 평균으로 보정된 인용 지수다.

### 논문 보존

| Tool | 입력 | 동작 |
|---|---|---|
| `save_paper` | `openalex_id: str` | OpenAlex 재조회 후 저장. 이미 있으면 갱신하고 같은 `paper_id` 반환 |
| `list_papers` | 없음 | 저장된 논문 목록. `paper_id`, 제목, 연도, 인용수, 연결된 리포트 수 |
| `get_paper` | `paper_id: int` | 저장된 전체 필드 + 이 논문을 참조하는 리포트 목록 |
| `delete_paper` | `paper_id: int` | 연결된 리포트가 없을 때만 삭제 |

### 리포트 보존

| Tool | 입력 | 동작 |
|---|---|---|
| `save_report` | `title: str`, `body_markdown: str`, `openalex_ids: list[str]` | 각 id를 저장 또는 갱신하고 리포트에 연결. `openalex_ids`가 비면 거부 |
| `list_reports` | 없음 | `report_id`, 제목, 생성 시각, 참고 논문 수 |
| `get_report` | `report_id: int` | 본문 + 참고 논문 전체 목록 |
| `delete_report` | `report_id: int` | 리포트와 연결만 삭제. 논문은 남는다 |

`save_report`는 `paper_id`가 아니라 `openalex_ids`를 받아 미저장 논문을 자동 저장한다.
LLM이 `save_paper`를 먼저 부르지 않아도 흐름이 끊기지 않게 하려는 선택이다.

## Persistence requirements

    papers (
      id                     INTEGER PRIMARY KEY,
      openalex_id            TEXT NOT NULL UNIQUE,
      title                  TEXT NOT NULL,
      publication_year       INTEGER,
      authors                TEXT,      -- JSON 배열
      doi                    TEXT,
      landing_page_url       TEXT,
      venue                  TEXT,
      type                   TEXT,
      cited_by_count         INTEGER,
      fwci                   REAL,
      is_oa                  INTEGER,
      topics                 TEXT,      -- JSON 배열
      referenced_works_count INTEGER,
      fetched_at             TEXT NOT NULL
    )

    reports (
      id            INTEGER PRIMARY KEY,
      title         TEXT NOT NULL,
      body_markdown TEXT NOT NULL,
      created_at    TEXT NOT NULL
    )

    report_papers (
      report_id INTEGER NOT NULL REFERENCES reports(id) ON DELETE CASCADE,
      paper_id  INTEGER NOT NULL REFERENCES papers(id),
      PRIMARY KEY (report_id, paper_id)
    )

- `fetched_at`을 기록한다. `cited_by_count`와 `fwci`는 시간이 지나면 변하므로 리포트의
  근거 수치가 언제 기준인지 남아야 한다.
- `PRAGMA foreign_keys = ON`을 연결마다 켠다. SQLite 기본값은 꺼져 있다.
- DB 파일 경로는 `OPENALEX_DB_PATH`로 덮어쓸 수 있고 기본값은 저장소 루트의
  `research.db`다. `.gitignore`가 이미 `*.db`를 제외한다.
- 스키마는 서버 시작 시 `CREATE TABLE IF NOT EXISTS`로 만든다.

## Error behavior

모든 Tool은 예외를 던지지 않고 `{"error": "<사람이 읽을 안내>"}` 형태로 반환한다.
기존 Tool 방식을 그대로 따른다.

| 상황 | 동작 |
|---|---|
| OpenAlex 429 | 1·3·6초 재시도 후에도 실패하면 일시적 제한임을 안내 (구현됨) |
| 없는 `openalex_id` 단건 조회 | 404 응답 본문이 HTML이므로 JSON 파싱하지 않고 "찾을 수 없습니다" 반환 |
| batch 조회 일부 누락 | `not_found`에 해당 id 명시 |
| 제목에 쉼표 | `filter` 구분자와 충돌하므로 빈칸으로 치환 (구현됨) |
| 빈 검색어 | 안내 메시지 반환 (구현됨) |
| `save_report`에 논문 0건 | 거부하고 이유 반환 |
| 연결된 리포트가 있는 논문 삭제 | 거부하고 참조 중인 리포트 목록 반환 |
| 없는 `paper_id` / `report_id` | 찾을 수 없음 안내 |
| 네트워크 장애 | 연결 실패 안내 (구현됨) |

## Completion criteria

1. MCP Host에서 Tool 11개가 모두 목록에 보이고 호출된다.
2. 서버 description이 검색·비교·보존을 모두 설명한다.
3. 연구 질문 하나로 주제 검색 → 비교 → 리포트 저장까지 한 대화에서 완주된다.
4. 서버를 종료하고 다시 켠 뒤 `list_reports`가 이전 리포트를 반환한다.
5. `get_report`가 본문과 참고 논문 전체를 함께 반환한다.
6. `delete_report` 후 해당 논문이 `list_papers`에 남아 있다.
7. 연결된 리포트가 있는 논문에 `delete_paper`를 호출하면 거부되고 참조 리포트를 알려준다.
8. 없는 `openalex_id`로 `save_paper`를 호출하면 크래시 없이 안내 메시지가 나온다.
9. preprint를 `compare_papers`에 넣으면 `fwci`가 `null`로 반환되고 표가 정상 출력된다.

## Constraints

- Python 3.10 이상. 현재 환경은 3.12.10.
- 의존성은 `mcp==2.0.0` 외에 추가하지 않는다. `urllib`, `sqlite3`, `json` 등 표준
  라이브러리만 쓴다.
- 서버는 LLM API를 호출하지 않고 API 키를 요구하지 않는다.
- `OPENALEX_API_KEY`가 환경에 있으면 요청에 붙인다. 기존 동작을 유지한다.
- transport는 `stdio`.
- 주석은 프로그래밍 초보자가 읽을 수 있게 쓰고, 구현은 요구를 만족하는 최소 크기로
  유지한다. `.claude/CLAUDE.md` 참조.
- 자동 테스트는 만들지 않는다. `.claude/CLAUDE.md` 참조.

## Assumptions

- 단일 사용자, 단일 프로세스로 쓴다. 동시 쓰기 경쟁은 고려하지 않는다.
- 리포트 본문 안의 인용 표기 방식은 LLM이 정한다. 서버는 검사하지 않는다.
- "분석"은 LLM이 한다. 서버는 분석의 재료가 되는 수치를 계산해 내려보낸다.
- 비교 지표는 고정이다. 호출자가 지표를 고르는 기능은 필요해질 때 추가한다.
- `authors`와 `topics`는 JSON 문자열로 저장한다. 저자나 주제 단위 검색이 필요해지면
  그때 테이블로 분리한다.

## Open risks

1. **익명 429** — `search=`는 측정에서 10회 중 5회 실패했다. 재시도로 가려지지만
   OpenAlex 부하가 커지면 부족해질 수 있다. 완화책은 무료 `OPENALEX_API_KEY`이고
   코드는 이미 지원한다.
2. **OpenAlex 중복 레코드** — 검증 중 `Deep Residual Learning for Image Recognition`이
   서로 다른 id로 2건 반환됐다. 검색 결과에 같은 논문이 중복 노출될 수 있다.
3. **제목 데이터 오염** — 일부 제목에 리터럴 `\n`이 들어 있다. 리포트에 인용할 때
   눈에 띈다.
4. **수치 변동** — `cited_by_count`와 `fwci`는 계속 변한다. `fetched_at`으로 시점을
   남기지만 오래된 리포트의 수치는 현재와 다르다.
5. **`fwci` 결측** — preprint는 `fwci`가 없다. 표본 15건 중 3건이었다. 인용수만으로
   비교하면 오래된 논문이 유리해지는 편향도 남는다.
6. **`limit` 상한이 스키마에 없다** — `MAX_RESULT_LIMIT = 10`은 docstring 문장에만
   있고 JSON 스키마에는 없다. LLM이 `limit=50`을 보내도 코드가 10으로 줄이므로
   동작은 안전하지만, LLM은 상한을 모른 채 호출한다.
