# SPEC.md

## Context
etri-capstone 저장소는 OpenAlex 기반 연구 지원 MCP Server 캡스톤 과제다. 참고
구현(`server.py`)은 `search_papers_by_title` Tool 하나(urllib 기반 동기 호출,
title/publication_year/authors/doi/landing_page_url 반환)만 제공한다.

## Goal
README에 명시된 캡스톤 요구사항(검색·비교·리포트 작성·SQLite 저장)을 정확히
충족하는 것을 목표로 한다. 제출/평가 통과가 완료 기준이며, 범위를 넓히지 않는다.

## Non-goals
- 별도 논문 비교/분석 Tool을 만들지 않는다. 비교는 `search_papers_by_title`이
  반환한 데이터를 Claude가 대화 중 직접 수행한다.
- 저장된 리포트의 수정(update) 기능은 만들지 않는다. 내용을 바꾸려면 새 리포트로
  다시 저장한다.
- 저자·기관·토픽·인용 관계(citing/cited-by) 등 OpenAlex의 다른 엔티티는 다루지
  않는다.
- `list_papers`/`list_reports`에 검색·필터 기능을 넣지 않는다(전체 목록만).
- 자동화된 테스트 코드(pytest/unittest)를 작성하지 않는다.
- 동시 접근·다중 사용자·권한 분리를 다루지 않는다(단일 사용자, 로컬 단일 파일
  전제).

## User flow
```
연구 질문
→ search_papers_by_title로 논문 검색 (저장 안 됨)
→ Claude가 결과를 비교/분석
→ 참고할 논문을 save_paper로 저장
→ 근거·출처 포함 리포트 작성 후 save_report로 저장
→ list_papers / list_reports로 저장 목록 확인
→ get_paper / get_report로 필요한 항목 불러오기
→ delete_paper / delete_report로 더 이상 필요 없는 항목 삭제
```

## Functional requirements
1. 논문명으로 OpenAlex를 검색하고, 비교에 필요한 필드(인용 수·초록 포함)를
   반환한다. 검색 자체는 아무것도 저장하지 않는다.
2. 사용자가 명시적으로 선택한 논문만 SQLite에 저장한다.
3. 저장된 논문 목록을 최신순으로 조회하고, 특정 논문을 불러오고, 삭제할 수
   있다.
4. Claude가 작성한 리포트(제목 + Markdown 본문)를 SQLite에 저장한다.
5. 저장된 리포트 목록을 최신순으로 조회하고, 특정 리포트를 불러오고, 삭제할 수
   있다.
6. 논문 저장과 리포트 저장은 서로 독립적이다(외래키 연결 없음). 리포트 본문에
   포함하는 출처(제목·저자·연도·DOI)는 텍스트로만 존재한다.

## Tool contracts

### `search_papers_by_title(title: str, limit: int = 5) -> dict`
- 참고 구현 유지, 출력 필드에 `cited_by_count: int | None`, `abstract: str | None`
  추가.
- 반환: `{query, count, papers: [{openalex_id, title, publication_year, authors,
  doi, landing_page_url, cited_by_count, abstract}]}`
- 저장하지 않음(읽기 전용).

### `save_paper(openalex_id, title, publication_year=None, authors=None, doi=None, landing_page_url=None, cited_by_count=None, abstract=None) -> dict`
- `search_papers_by_title`이 반환한 필드를 그대로 전달받아 저장(다시 API를
  호출하지 않음).
- `openalex_id`를 기본 키로 사용. 같은 `openalex_id`로 다시 저장하면 덮어쓴다
  (upsert).
- 반환: `{openalex_id, title, saved_at}`

### `list_papers(limit: int = 20) -> dict`
- 반환: `{total_count, papers: [{openalex_id, title, publication_year,
  cited_by_count, saved_at}]}` (저장 시각 최신순)

### `get_paper(openalex_id: str) -> dict`
- 저장된 논문 전체 필드(초록 포함) 반환. 없으면
  `{"error": "저장된 논문을 찾지 못했습니다: {openalex_id}"}`

### `delete_paper(openalex_id: str) -> dict`
- 반환: `{deleted: bool, openalex_id}`

### `save_report(title: str, content: str) -> dict`
- `id`는 SQLite `AUTOINCREMENT` 정수.
- 반환: `{id, title, created_at}`

### `list_reports(limit: int = 20) -> dict`
- 반환: `{total_count, reports: [{id, title, created_at, excerpt}]}` (최신순,
  excerpt는 본문 앞부분 요약)

### `get_report(report_id: int) -> dict`
- 반환: `{id, title, content, created_at}`. 없으면
  `{"error": "리포트를 찾지 못했습니다: {report_id}"}`

### `delete_report(report_id: int) -> dict`
- 반환: `{deleted: bool, report_id}`

## Persistence requirements
- 저장소: SQLite 파일 하나, 저장소 루트의 `capstone.db` (`.gitignore`에 추가).
- 파일이 없으면 첫 쓰기 시 자동 생성(테이블 포함).
- 스키마:
  ```sql
  CREATE TABLE papers (
      openalex_id TEXT PRIMARY KEY,
      title TEXT NOT NULL,
      publication_year INTEGER,
      authors TEXT,        -- JSON 인코딩된 문자열 배열
      doi TEXT,
      landing_page_url TEXT,
      cited_by_count INTEGER,
      abstract TEXT,
      saved_at TEXT NOT NULL
  );

  CREATE TABLE reports (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      title TEXT NOT NULL,
      content TEXT NOT NULL,
      created_at TEXT NOT NULL
  );
  ```

## Error behavior
- OpenAlex 호출 실패(HTTPError/URLError)는 참고 구현과 동일하게
  `{query, error, papers: []}` 형태로 반환한다(예외를 올리지 않음).
- 존재하지 않는 `openalex_id`/`report_id`에 대한 조회·삭제는
  `{"error": "..."}`를 반환한다(예외를 올리지 않음). 이 Tool들의 나머지 정상
  응답과 필드 형태를 구분할 수 있게 한다.
- SQLite 연결/쓰기 오류도 예외를 올리지 않고 `{"error": "..."}`로 반환한다.

## Completion criteria
1. `python server.py`가 오류 없이 stdio로 구동된다.
2. 임시 스크립트(커밋하지 않음)로 다음 순서를 각각 한 번씩 직접 호출해 확인한다.
   - `search_papers_by_title` → 결과에 `cited_by_count`/`abstract` 포함
   - `save_paper` → `list_papers`에 나타남 → `get_paper`로 전체 필드 확인 →
     `delete_paper` → `list_papers`에서 사라짐
   - `save_report` → `list_reports`에 나타남 → `get_report`로 전체 내용 확인 →
     `delete_report` → `list_reports`에서 사라짐
3. `capstone.db`가 없던 상태에서 첫 저장 시 자동 생성됨을 확인한다.
4. `requirements.txt`는 `mcp==2.0.0`만 유지한다(새 의존성 추가 없음).
5. 저장소에 자동화된 테스트 파일을 추가하지 않는다.

## Constraints
- Python 3.10 이상, 표준 라이브러리(`sqlite3`, `urllib`, `json`) + `mcp`
  패키지만 사용.
- 참고 구현의 urllib 기반 동기 함수 구조를 유지하고 확장한다(비동기/httpx2로
  재작성하지 않음).
- 코드 읽기·구현에 Subagent를 쓰지 않는다.
- 커밋에 `Co-Authored-By`를 넣지 않는다.
- 검증된 요구사항을 만족하는 가장 작은 변경을 우선한다.

## Assumptions
- 단일 사용자, 단일 프로세스, 로컬 SQLite 파일 하나를 전제한다(동시 접근 처리
  없음).
- "출처가 포함된 리포트"는 리포트 본문(텍스트)에 논문 제목·저자·연도·DOI를
  적는 것으로 충분하며, 별도 구조화된 인용 스키마는 요구하지 않는다.
- OpenAlex 호출에는 참고 구현과 동일하게 `OPENALEX_API_KEY`(선택)만 쓰고,
  `mailto`(Polite Pool)는 이번 확장 범위에 포함하지 않는다.

## Open risks
- OpenAlex API 요청 한도(429)를 이전 프로젝트 작업 중 이 샌드박스 네트워크에서
  실제로 겪었다. 최종 수동 검증이 이 환경에서 막히면, 정상 네트워크(사용자
  본인 컴퓨터)에서 다시 확인이 필요할 수 있다.
- 자동화된 테스트가 없으므로, 이후 변경이 저장된 데이터 형식과의 호환성을
  깨뜨려도 자동으로 감지되지 않는다.
