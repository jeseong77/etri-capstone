# 논문 리포트 저장 및 관리 기능 명세

## Context

이 저장소는 OpenAlex 기반 연구 지원 MCP Server 실습 과제다. 현재 `server.py`에 참고 구현으로 `search_papers_by_title` Tool 하나만 존재하며, 논문 검색과 `stdio` 구동 구조가 검증된 상태다. 리포트 관련 기능과 SQLite 영속화는 전혀 구현되어 있지 않다.

## Goal

LLM이 OpenAlex 검색 결과를 근거로 작성한 리포트를, 참고 논문과 함께 SQLite에 보존하고 이후 세션에서 다시 조회·활용·삭제할 수 있게 한다.

## Non-goals

- 리포트 수정(`update_report`) — 삭제 후 재저장으로 대체한다
- 리포트 제목·본문 검색(`search_reports`) — `list_reports`로 충분하다
- 논문을 리포트와 독립적으로 관리하는 서재 기능
- 리포트 버전 관리, 사용자 구분, 인증
- 서버가 리포트 본문을 생성하거나 템플릿으로 조립하는 기능
- 기존 `search_papers_by_title`의 시그니처·반환 필드 변경 (이 명세 작성 시점 기준. 아래 "명세 이후 변경" 참고)

## User flow

```text
연구 질문
→ search_papers_by_title 로 논문 검색
→ LLM이 논문을 분석·비교하고 근거·출처를 포함한 본문 작성
→ save_report(title, content, papers) 로 리포트와 참고 논문 저장
→ list_reports 로 저장된 리포트 목록 확인
→ get_report(report_id) 로 본문과 참고 논문 복원
→ delete_report(report_id) 로 삭제
```

## Functional requirements

1. 서버는 리포트 본문을 생성하지 않는다. LLM이 작성한 텍스트를 그대로 보존한다.
2. 리포트 저장 시 참고 논문을 **행 단위로** 함께 저장한다.
3. 참고 논문이 없는 리포트는 저장할 수 없다.
4. 리포트 삭제 시 연결된 참고 논문도 함께 삭제된다.
5. 서버 재시작 후에도 저장된 리포트가 유지된다.
6. `papers` 항목은 `search_papers_by_title`의 반환 형식을 그대로 받는다. LLM이 검색 결과를 변환 없이 전달할 수 있어야 한다.

## Tool contracts

네 개 Tool 모두 `@server.tool(structured_output=True)`로 등록하고, 기존 참고 구현과 동일하게 **예외를 던지지 않고 `{"error": ...}`를 반환**한다.

### `save_report(title, content, papers) -> dict`

| 입력 | 타입 | 설명 |
|---|---|---|
| `title` | `str` | 리포트 제목. 공백만 있으면 거부 |
| `content` | `str` | 근거와 출처가 포함된 본문. 공백만 있으면 거부 |
| `papers` | `list[dict]` | 참고 논문. **1건 이상 필수**, 각 항목에 `openalex_id`와 `title` 필수 |

성공: `{"report_id": int, "title": str, "created_at": str, "paper_count": int}`

### `list_reports() -> dict`

파라미터 없음. `created_at` 내림차순.

성공: `{"count": int, "reports": [{"report_id", "title", "created_at", "paper_count"}]}`

본문은 포함하지 않는다. 목록 조회에서 전체 본문이 반환되면 컨텍스트가 불필요하게 소모되기 때문이다.

### `get_report(report_id) -> dict`

성공: `{"report_id", "title", "content", "created_at", "papers": [...]}`

`papers`의 각 항목은 저장 시 받은 필드를 그대로 복원한다.

### `delete_report(report_id) -> dict`

성공: `{"report_id": int, "deleted": true}`

## Persistence requirements

DB 파일은 프로젝트 루트의 `reports.db`. `.gitignore`가 이미 `*.db`를 제외하고 있어 별도 조치가 필요 없다.

```sql
CREATE TABLE IF NOT EXISTS reports (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    title      TEXT NOT NULL,
    content    TEXT NOT NULL,
    created_at TEXT NOT NULL          -- ISO 8601 UTC
);

CREATE TABLE IF NOT EXISTS report_papers (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    report_id         INTEGER NOT NULL REFERENCES reports(id) ON DELETE CASCADE,
    openalex_id       TEXT NOT NULL,
    title             TEXT NOT NULL,
    publication_year  INTEGER,
    authors           TEXT NOT NULL,  -- JSON 배열 문자열
    doi               TEXT,
    landing_page_url  TEXT
);

CREATE INDEX IF NOT EXISTS idx_report_papers_report_id
    ON report_papers(report_id);
```

- 스키마는 서버 기동 시 `CREATE TABLE IF NOT EXISTS`로 보장한다.
- **`PRAGMA foreign_keys = ON`을 매 연결마다 실행해야 한다.** SQLite는 외래 키를 기본 비활성화하므로, 이걸 빠뜨리면 `ON DELETE CASCADE`가 조용히 동작하지 않아 고아 행이 남는다.
- 저장은 단일 트랜잭션으로 처리해 리포트만 저장되고 논문이 누락되는 상태를 방지한다.
- `authors`는 별도 테이블 없이 JSON 배열 문자열로 저장한다.

## Error behavior

| 조건 | 반환 |
|---|---|
| `title` 또는 `content`가 공백 | `{"error": "리포트 제목과 본문을 입력해 주세요."}` |
| `papers`가 비어 있음 | `{"error": "참고 논문을 1건 이상 포함해야 합니다."}` |
| 논문에 `openalex_id` 또는 `title` 누락 | `{"error": "참고 논문에 openalex_id와 title이 필요합니다."}` |
| `report_id` 없음 (`get`/`delete`) | `{"error": "report_id {n} 리포트를 찾을 수 없습니다."}` |
| SQLite 오류 | `{"error": "리포트 저장에 실패했습니다: {사유}"}` |

## Completion criteria

관측 가능한 기준으로만 판정한다.

1. MCP Host에서 `tools/list`가 5개 Tool을 반환한다 (기존 1 + 신규 4).
2. 검색 → 리포트 작성 → `save_report` 호출이 `report_id`를 반환한다.
3. `list_reports`가 저장한 리포트를 `paper_count`와 함께 반환하고, 본문은 포함하지 않는다.
4. `get_report`가 본문과 참고 논문을 저장 시점 그대로 복원한다.
5. **서버 프로세스를 종료했다가 다시 띄운 뒤에도** 1~4가 동일하게 동작한다.
6. `delete_report` 후 `get_report`가 not-found 에러를 반환하고, `report_papers`에 해당 `report_id` 행이 0건이다.
7. `papers=[]`로 `save_report`를 호출하면 저장되지 않고 에러가 반환된다.

## Constraints

- Python 3.10 이상, `mcp==2.0.0`
- 표준 라이브러리 `sqlite3`만 사용. ORM이나 추가 의존성을 도입하지 않는다
- 기존 참고 구현의 코드 패턴(에러를 dict로 반환, 타입 힌트, 한국어 docstring)을 따른다
- Tool docstring은 LLM에게 전달되는 유일한 설명이므로, 인자 의미와 제약을 `Args:`에 명시한다

## Assumptions

- DB 접근 코드는 `storage.py`로 분리하고 `server.py`는 Tool 정의와 검증만 담당한다. (단일 파일 유지를 원하면 이 항목을 변경해야 한다.)
- `stdio` 단일 프로세스 사용이므로 동시성 제어는 불필요하며, 호출마다 커넥션을 열고 닫는다.
- 동일한 제목의 리포트 중복 저장을 허용한다.
- `created_at`은 서버가 UTC로 생성한다. LLM이 전달하지 않는다.

## Open risks

- ~~**비교 근거의 빈약함**: `search_papers_by_title`이 `cited_by_count`를 반환하지 않아 정량 지표가 부족하다.~~ 해소됨. 아래 "명세 이후 변경" 참고.
- **OpenAlex 데이터 품질**: 실호출에서 "Attention Is All You Need"의 `publication_year`가 2025로 반환되는 것을 확인했다(실제 2017년). 저장된 리포트의 출처 메타데이터가 사실과 다를 수 있다.
- **저자 단위 조회 불가**: `authors`를 JSON 문자열로 저장하므로 "특정 저자가 인용된 리포트" 같은 질의는 불가능하다. 현재 요구사항에는 없다.

## 명세 이후 변경

이 명세를 구현한 뒤, 리포트 기능과 별개로 검색 Tool을 확장했다. 위 Non-goals의 "검색 Tool 변경 금지"는 명세 작성 시점의 판단이며 아래 항목으로 대체된다.

### `search_papers_by_title` 확장

- **`cited_by_count` 반환** — OpenAlex `select`에 필드를 추가해 논문별 인용 수를 함께 돌려준다. 위 Open risks의 "비교 근거의 빈약함"을 해소한다.
- **`from_year` 파라미터** — 지정하면 해당 연도 1월 1일 이후 논문만 반환한다. "최신 논문을 찾아 달라"는 요청이 관련도순 정렬 때문에 2005·2010년 논문을 돌려주던 문제를 해결한다.

정렬 파라미터(`sort`)도 함께 시도했으나 **제거했다.** OpenAlex는 `sort`를 지정하면 관련도 랭킹을 완전히 대체하기 때문에, `search`와 함께 쓰면 검색어와 무관한 논문이 반환된다. 실제로 "long horizon task planning" 검색에서 `sort=newest`는 5건 모두 무관한 논문(조직 혁신, 물 재이용, 교육 관리)을, `sort=most_cited`는 SciPy와 천문 관측 논문을 반환했다. 같은 조건에서 `from_year`만 쓰면 5건 모두 관련 논문이었다. 최신성은 정렬이 아니라 필터로 다루어야 한다.

### 실행 환경

- **`OPENALEX_API_KEY` 필요** — OpenAlex가 일일 사용량 예산제로 전환해, 키 없는 익명 요청은 예산 소진 시 HTTP 429로 차단된다. README의 "API 키 없이도 기본 검색 가능"은 더 이상 정확하지 않다. 키는 환경변수로만 전달하며 저장소에 포함하지 않는다.
- **`OPENALEX_MAILTO`** — 설정하면 요청에 연락처가 포함되어 polite pool로 처리된다. 선택 사항이다.
