# OpenAlex 기반 연구 지원 MCP Server 명세

## Context

OpenAlex를 데이터 원천으로 하는 연구 지원 MCP Server. 저장소에는 참고 구현(`server.py`)이 있으며 Tool 하나(`search_papers_by_title`)로 MCP Server 선언, Tool 등록, OpenAlex 요청, `stdio` 구동 구조만 보여준다. 이 명세는 그 뼈대를 README의 요구사항 전체를 만족하는 서버로 확장하는 작업을 정의한다.

핵심 설계 원칙: **OpenAlex가 논문 데이터의 원천이고 이 서버의 데이터베이스는 원천이 아니다.** 논문 정보는 언제든 다시 가져올 수 있으므로 복사해두지 않는다. 반대로 리포트는 이 서버에만 존재하므로 잃으면 복구할 수 없다. 따라서 영속 저장의 주 대상은 리포트이며, 논문은 식별자와 메모만 기록한다.

## Goal

LLM이 하나의 대화 안에서 논문을 찾고, 비교할 근거 데이터를 얻고, 작성한 리포트를 출처와 함께 저장하고, 이후 세션에서 다시 불러오거나 삭제할 수 있게 한다.

## Non-goals

- 리포트 본문 생성. 서버는 저장만 하고 글은 LLM이 쓴다.
- 논문 메타데이터의 캐싱 또는 미러링. 제목, 저자, 초록, 인용수를 데이터베이스에 복사하지 않는다.
- 인용 스타일(APA, IEEE 등) 자동 포맷팅.
- 논문 전문(full text) 다운로드나 파싱.
- 인증, 다중 사용자, MCP의 HTTP 또는 SSE transport. MCP Server는 `stdio`로만 구동한다. 저장된 리포트를 브라우저에서 읽는 뷰어(`api.py`, `web/`)는 이 명세의 범위 밖이며, MCP Server와 무관하게 `research.db`만 읽는 별개 구성이다. 실행 방법은 README에 있다.
- 자동 테스트 작성.

## User flow

```text
연구 질문
→ search_papers 로 후보 논문 검색
→ get_paper_detail / compare_papers 로 비교 근거 확보
→ save_reference 로 인용할 논문의 식별자와 메모 기록
→ (LLM이 근거와 출처를 본문에 담아 리포트 작성)
→ save_report 로 본문과 출처 식별자를 함께 저장
→ list_reports / get_report / delete_report 로 재활용과 정리
```

## Functional requirements

1. OpenAlex 검색은 검색어에 더해 연도 범위, 오픈액세스 여부, 정렬(관련도, 인용수, 최신순, 오래된순)을 지원한다.
2. 검색 결과는 목록용 정보만 담고 초록은 제외한다. 초록은 상세 조회와 비교에서만 반환한다.
3. 논문은 OpenAlex ID(`W2626778328`), OpenAlex URL, DOI, DOI URL 중 어느 형태로도 지정할 수 있다.
4. 비교는 2편 이상 5편 이하를 받아 모든 논문을 동일한 항목으로 정렬해 반환하고, 전체가 공유하는 주제와 저자를 함께 계산한다. 해석과 서술은 하지 않는다.
5. 참고 논문 저장은 논문 데이터가 아니라 "이 논문을 참고한다는 사실과 그 이유"를 기록하는 것이다. 저장되는 값은 정규화된 식별자, 메모, 저장 시각뿐이다.
6. 참고 논문 저장 시 식별자가 실재하는지 OpenAlex에서 한 번 확인한다. 확인된 제목은 응답으로 돌려주어 LLM이 대상을 검증할 수 있게 하되 저장하지는 않는다. 메모를 생략한 재저장은 이미 기록된 메모를 지우지 않는다. 메모는 이 표에서 유일하게 사람이 쓴 내용이기 때문이다.
7. 출처 지정과 참고 논문 삭제도 검색과 같은 식별자 형태를 받는다. 기록은 정규화된 W-ID로 이루어지므로, DOI처럼 다른 형태가 들어오면 OpenAlex에 한 번 물어 정규 식별자로 바꾼 뒤 대조한다.
8. 리포트 저장은 출처 논문 1편 이상을 요구하고, 참고 논문으로 기록되지 않은 식별자가 지정되면 거부한다.
9. 리포트 조회는 본문과 출처 식별자 목록을 함께 반환한다. 목록 조회는 본문을 제외한다.
10. 리포트와 참고 논문 기록은 SQLite 파일에 저장되어 서버 재시작 후에도 유지된다.

## Tool contracts

모든 Tool은 `structured_output=True`이며 dict를 반환한다.

### 검색과 분석 (OpenAlex 조회, 저장 없음)

| Tool | 입력 | 성공 반환 |
|---|---|---|
| `search_papers` | `query`, `limit`=5(최대 10), `from_year?`, `to_year?`, `open_access_only`=false, `sort`="relevance" \| "citations" \| "newest" \| "oldest" | `query`, `count`, `papers[]` |
| `get_paper_detail` | `paper_id` | `paper` (초록 포함) |
| `compare_papers` | `paper_ids[]` (2~5) | `papers[]`(초록 포함), `shared_topics[]`, `shared_authors[]`, `failures[]` |

**논문 필드**: `openalex_id`(정규화된 W-ID), `title`, `publication_year`, `authors[]`, `venue`, `doi`, `cited_by_count`, `is_open_access`, `topics[]`, `openalex_url`, `landing_page_url`, 그리고 상세와 비교에 한해 `abstract`. 이 값들은 응답으로만 전달되며 저장되지 않는다.

`sort`가 `relevance`가 아니면 OpenAlex는 관련도 순위를 버리고 검색어에 느슨하게 걸린 논문까지 포함해 정렬한다. `search_papers`의 Tool 설명은 이 점을 명시해 LLM이 좁은 검색어나 연도 범위와 함께 쓰도록 안내한다.

### 참고 논문 (식별자 기록)

| Tool | 입력 | 성공 반환 |
|---|---|---|
| `save_reference` | `paper_id`, `note?`(생략 시 기존 메모 유지) | `saved`(`openalex_id`, `note`, `saved_at`), `title`(확인용, 미저장) |
| `list_references` | 없음 | `count`, `references[]`(`openalex_id`, `note`, `saved_at`, `cited_by_report_count`) |
| `delete_reference` | `paper_id` | `deleted_paper_id`, `unlinked_report_count` |

### 리포트 (주 저장 대상)

| Tool | 입력 | 성공 반환 |
|---|---|---|
| `save_report` | `title`, `content`, `reference_ids[]`(1편 이상) | `saved`(리포트 + 출처 식별자 목록) |
| `list_reports` | 없음 | `count`, `reports[]`(`report_id`, `title`, `created_at`, `reference_count`) |
| `get_report` | `report_id` | `report`(`report_id`, `title`, `content`, `created_at`, `references[]`) |
| `delete_report` | `report_id` | `deleted_report_id` |

`get_report`의 `references[]`는 `openalex_id`, `note`, `saved_at`으로 구성된다. 서지정보가 필요하면 LLM이 그 식별자로 `get_paper_detail`을 호출한다.

## Persistence requirements

SQLite 파일 하나를 저장소 루트에 둔다. `.gitignore`가 `*.db`를 이미 제외한다.

- `references` — `openalex_id`(기본키, 정규화된 W-ID), `note`, `saved_at`. 논문 메타데이터는 저장하지 않는다.
- `reports` — `id`(자동 증가), `title`, `content`, `created_at`.
- `report_references` — `report_id`, `openalex_id`, 복합 기본키. 두 외래키 모두 `ON DELETE CASCADE`.
- 모든 시각은 UTC ISO-8601 문자열로 기록한다.

## Error behavior

참고 구현의 방식을 따른다. 예외를 밖으로 던지지 않고 결과 dict에 `error` 키를 담아 LLM이 읽고 대응하게 한다.

| 상황 | 동작 |
|---|---|
| 검색어 공백 | `error`, 빈 `papers` |
| OpenAlex HTTP 오류, 연결 실패, 404 | 각각을 구분한 `error` 메시지 |
| 지원하지 않는 `sort` 값 | 사용 가능한 값을 나열한 `error` |
| 비교 논문 수가 2~5 범위 밖 | `error` |
| 비교 중 일부 논문 조회 실패 | 나머지는 정상 반환하고 실패분은 `failures[]`에 담는다 |
| 비교 대상을 하나도 가져오지 못함 | `error`와 `failures[]`만 반환한다. 공통 주제·저자는 계산하지 않는다 |
| `save_reference`의 식별자가 OpenAlex에 없음 | `error`, 기록하지 않는다 |
| 참고 논문으로 기록되지 않은 식별자를 출처로 지정 | `error` + `missing_reference_ids[]` |
| 인용 중인 참고 논문 삭제 | 허용한다. 링크가 함께 정리되며 `unlinked_report_count`로 영향 범위를 알린다 |
| 없는 `report_id` 또는 `paper_id` 조회, 삭제 | `error` |

## Completion criteria

1. MCP 호스트에서 서버 등록 후 `tools/list`에 10개 Tool이 모두 노출된다.
2. 검색, 비교, 참고 논문 기록, 리포트 저장, 목록 조회, 불러오기, 삭제를 한 대화에서 완주할 수 있다.
3. 서버를 재시작한 뒤에도 `list_reports`와 `get_report`가 이전 데이터를 반환한다.
4. 기록되지 않은 식별자를 출처로 지정한 `save_report`가 거부된다.
5. 존재하지 않는 식별자로 `save_reference`를 호출하면 거부된다.
6. 데이터베이스 어느 테이블에도 논문 제목, 저자, 초록이 저장되어 있지 않다.

## Constraints

- Python 3.10 이상, `mcp==2.0.0`. 추가 의존성 없이 표준 라이브러리(`urllib`, `sqlite3`, `json`)만 사용한다.
- `stdio` transport로 구동한다(`python server.py`).
- OpenAlex는 2026년 2월부터 사용량 과금제이며 무료 키에 하루 $1이 주어진다. 검색은 1,000건당 $1, ID나 DOI로 한 건을 가져오는 요청은 사실상 무료다. 키 없이는 실사용이 어렵다.
- `OPENALEX_API_KEY`는 환경변수로 읽는다. 저장소 루트의 `.env` 파일이 있으면 서버 시작 시 읽어 들이며, 이미 설정된 환경변수를 덮어쓰지 않는다. `.env`는 커밋하지 않는다.
- `.claude/CLAUDE.md`의 규칙을 따른다. 요구사항을 만족하는 최소 변경, 불필요한 추상화 금지, 기존 패턴 재사용, 자동 테스트 생성 금지.
- 검색은 OpenAlex 한 페이지(최대 10건) 안에서 처리하며 페이지네이션은 하지 않는다.

## Assumptions

- 사람이 읽을 서지정보는 LLM이 리포트 본문 안에 근거와 함께 서술한다. 데이터베이스의 식별자는 기계가 다시 찾아가기 위한 것이다.
- `openalex_id`는 기록과 비교 시 `W...` 형태로 정규화한다. DOI 입력은 OpenAlex의 `doi:` 조회 경로로 변환한다.
- 초록은 OpenAlex의 `abstract_inverted_index`를 문장으로 복원해 제공한다. 역색인이 없으면 `null`이다.
- 리포트 본문은 마크다운 문자열로 그대로 보관하며 서버는 형식을 검사하지 않는다.
- 원문 링크는 식별자로 다시 조회할 수 있으므로 별도로 저장하지 않는다.

## Open risks

- **OpenAlex 메타데이터 정확도**: 실제 확인된 사례로, "Attention Is All You Need" 검색 시 1순위 레코드의 `publication_year`가 2025로 반환된다(원 논문은 2017년). 연도 필터와 인용수 정렬만으로는 걸러지지 않을 수 있다.
- **레코드 변경**: 서지정보를 저장하지 않으므로, OpenAlex 레코드가 수정되면 리포트 본문에 적힌 서지정보와 나중에 조회한 값이 어긋날 수 있다. 데이터 중복을 피하는 대가로 수용한 위험이다.
- **일일 예산 소진**: 무료 키의 하루 $1이 소진되면 검색이 HTTP 429로 막히고 UTC 자정까지 복구되지 않는다. 예전의 `mailto` 파라미터(polite pool) 방식으로는 우회되지 않는 것을 확인했다. 검색을 반복 호출하는 사용 패턴에서 먼저 드러난다.
- 초록이 없는 레코드가 적지 않아 비교 근거가 비는 경우가 있다.
- SQLite 단일 파일이므로 여러 MCP 호스트가 동시에 서버를 띄우면 쓰기 경합이 발생할 수 있다.
