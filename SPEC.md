# SPEC: 리포트 저장소 (SQLite)

## Context

`etri-capstone`은 OpenAlex 기반 연구 지원 MCP Server다. 현재 저장소에는 `server.py` 하나에 `search_papers_by_title` Tool이 구현되어 있고, 검색 결과는 반환 후 아무 데도 남지 않는다. README가 요구하는 "참고 논문과 리포트 저장, 목록 조회, 불러오기 및 삭제"와 "SQLite를 사용한 데이터 보존"은 코드가 전혀 없다.

## Goal

AI가 생성한 리포트를 SQLite에 보존하고, 목록 조회·불러오기·수정·버전 복원·삭제를 MCP Tool로 제공한다.

저장된 리포트의 참고문헌과 새로 탐색한 논문 양쪽에 대해, `openalex_id`만으로 비교에 필요한 서지와 초록을 확보한다.

OA로 공개된 논문에 한해 전문을 절 단위로 조회할 수 있게 한다. 전문은 저장하지 않는다.

저장된 리포트를 브라우저에서 확인할 수 있게 한다. Server를 상주시켜 MCP와 웹이 같은 프로세스에서 같은 DB를 본다.

## Non-goals

- 검색 응답에 초록을 싣는 것. 연도 범위 필터와 피인용순 정렬도 범위 밖이다. 후보 선별용 경량 메타데이터(`cited_by_count`, `type`) 추가만 범위에 포함한다.
- 논문 메타데이터의 로컬 캐시. `papers` 테이블을 두지 않으며 상세 조회는 매번 OpenAlex를 호출한다.
- 인용 관계(`referenced_works`) 조회.
- 전문의 로컬 저장. 조회 시점에만 반환하며 SQLite 스키마는 바꾸지 않는다.
- OA가 아닌 논문의 전문 취득. 페이월 우회는 하지 않는다.
- 표·수식·그림의 구조 복원과 참고문헌 목록 파싱.
- 웹에서의 리포트 생성·수정·삭제. 상태를 바꾸는 경로는 MCP Tool만 갖는다.
- 개정 이력의 웹 노출과 상세 페이지에서의 OpenAlex 실시간 조회.
- 인증·권한·다중 사용자. `127.0.0.1`에만 바인딩한다.
- Soft delete 및 휴지통.
- 리포트 본문 전문 검색(FTS5).
- 다중 사용자, 인증, 동시 접근 제어.
- 자동화 테스트 작성.

## User flow

```text
연구 질문
→ search_papers_by_title 로 논문 검색
→ LLM 컨텍스트에서 논문 비교·분석
→ 근거와 출처가 포함된 리포트 작성
→ save_report 로 저장 (참고문헌 함께 기록)
→ list_reports / get_report 로 재열람
→ update_report 로 수정 (이전 판은 자동 보관)
→ restore_report_revision 으로 되돌리기
→ delete_report 로 삭제
```

## Functional requirements

1. 리포트는 제목과 본문을 필수로 저장하며, 연구 질문·형식·상태·태그·참고문헌을 함께 보관한다.
2. 참고문헌은 OpenAlex 식별자와 **인용 시점의** 제목·발행 연도만 기록한다. 초록·피인용수·게재지는 저장하지 않으며 필요 시 OpenAlex에서 조회한다.
3. 제목·본문·참고문헌 중 하나라도 바뀌면 직전 판을 `report_revisions`에 스냅샷하고 `version`을 1 증가시킨다. 이 세 가지가 `report_revisions`에 보관되는 항목과 일치한다. 스냅샷·버전 증가·`updated_at` 갱신은 하나의 트랜잭션에서 수행한다.
4. 연구 질문·태그·상태 변경은 개정으로 보지 않는다. `version`은 오르지 않고 `updated_at`만 갱신된다.
5. 버전 복원은 되감기가 아니라 새 개정이다. v7에서 v1을 복원하면 v7이 스냅샷되고 결과는 v8이 된다.
6. 리포트 삭제는 물리 삭제이며 참고문헌·태그·개정 이력이 CASCADE로 함께 사라진다.
7. 목록 조회는 상태와 태그로 필터할 수 있다.

## 전송 구조

`server.py`는 stdio가 아니라 HTTP로 상주한다. 한 프로세스가 세 가지를 서빙한다.

```text
http://127.0.0.1:8765/mcp        MCP (streamable-http)
http://127.0.0.1:8765/api/...    REST
http://127.0.0.1:8765/           React 앱
```

stdio 모드는 제거한다. 남겨두면 두 경로를 동시에 띄워 같은 `reports.db`를 여는 사고가 가능해지고, 단일 프로세스 전제라 WAL을 켜지 않는다는 가정이 조용히 깨진다. 대가로 Host가 서버를 자동으로 띄우지 않으므로, 서버가 꺼져 있으면 Claude 세션에서 Tool이 보이지 않는다.

## API contracts

읽기 전용 두 개다. MCP Tool은 LLM이 읽을 `error` dict를 돌려주지만, REST는 HTTP 상태 코드를 쓴다. 소비자가 다르므로 계약도 다르다.

| 메서드 | 경로 | 질의 | 반환 |
|---|---|---|---|
| GET | `/api/reports` | `status`, `tag`, `limit`, `offset` | 요약 목록 (본문 제외) |
| GET | `/api/reports/{id}` | — | 본문 + 참고문헌 + 태그 |

- 없는 리포트는 `404`, 허용되지 않는 `status`나 정수가 아닌 `limit`/`offset`은 `400`이다.
- 참고문헌 항목에 `openalex_url`을 덧붙인다. 식별자로 조합할 뿐 외부 호출은 하지 않는다.

## 화면

| 경로 | 내용 |
|---|---|
| `/` | 리포트 목록. 제목·연구 질문·상태·버전·태그·수정 시각 |
| `/reports/:id` | 제목·메타·연구 질문·본문·참고문헌 |

본문은 Markdown으로 렌더링한다. 리포트가 제목·표·목록·인용문·코드를 실제로 쓰고 있어 원문 표시로는 읽기 어렵다. `react-markdown`과 GFM 플러그인을 쓰며, HTML 문자열이 아니라 React 엘리먼트로 변환하므로 원시 HTML은 렌더링되지 않는다. 표는 화면보다 넓어질 수 있어 표만 따로 가로 스크롤시키고 페이지 본문은 넘치지 않게 한다.

`remark-cjk-friendly`를 함께 쓴다. CommonMark는 닫는 `**` 앞이 구두점이고 뒤가 공백도 구두점도 아니면 강조를 닫지 않는데, `**"인용"**였다`처럼 한글 문장에서 흔한 형태가 여기 걸린다. 사양대로의 동작이지만 한국어 리포트에서 반복되므로 플러그인으로 보정한다.

수식은 별도로 처리하지 않는다. 저장된 리포트가 LaTeX(`$...$`, `$$...$$`)를 쓰지 않고 유니코드 기호를 코드 블록에 담고 있어, 코드로 표시되는 것이 원문에 부합한다. 수식 렌더링이 필요해지면 리포트가 LaTeX를 내보내는 것과 `remark-math`·`rehype-katex` 도입이 함께 필요하다.

## Tool contracts

`search_papers_by_title`은 입력 시그니처를 유지한 채 반환 항목에 `cited_by_count`와 `type`을 추가하고, `openalex_id`를 저장·조회와 동일한 축약형으로 정규화해 돌려준다. 초록은 반환하지 않는다. 나머지 8개를 추가한다.

| Tool | 입력 | 반환 |
|---|---|---|
| `get_papers_by_id` | `openalex_ids` | `papers`(서지+초록+OA 판별), `missing`(조회 실패 식별자) |
| `get_paper_fulltext` | `openalex_id`, `section?` | 절 목록 또는 해당 절 본문, 취득 불가 시 `available:false`+`reason` |
| `save_report` | `title`, `content`, `research_question?`, `papers?`, `tags?`, `format?`, `status?` | `report_id`, `version` |
| `list_reports` | `status?`, `tag?`, `limit?`, `offset?` | 요약 목록 (본문 제외) |
| `get_report` | `report_id` | 본문 + 참고문헌 + 태그 전체 |
| `update_report` | `report_id`, `title?`, `content?`, `research_question?`, `papers?`, `tags?`, `status?` | `version`, `updated_at` |
| `delete_report` | `report_id` | 삭제 건수 |
| `list_report_revisions` | `report_id` | 버전 목록 (본문 제외) |
| `get_report_revision` | `report_id`, `version` | 해당 판의 제목·본문·참고문헌 |
| `restore_report_revision` | `report_id`, `version` | 새 `version` |

- `papers`는 `[{openalex_id, title, publication_year}]` 배열이며 `position`은 배열 순서로 서버가 부여한다.
- `update_report`는 부분 수정이다. 전달되지 않은 필드는 변경하지 않는다.
- `papers`와 `tags`를 전달하면 해당 목록 **전체를 교체**한다. 부분 추가·삭제는 지원하지 않는다.
- 본문은 컨텍스트를 크게 차지하므로 `list_reports`와 `list_report_revisions`는 본문을 반환하지 않는다. 목록과 본문 조회는 짝을 이룬다. `list_reports`에는 `get_report`가, `list_report_revisions`에는 `get_report_revision`이 대응한다.
- `get_report_revision`은 조회 전용이며 리포트를 바꾸지 않는다. 되돌리기 전에 내용을 확인할 수 있어야 복원이 상태를 소모하지 않는다. 현재 판은 이력에 없으므로 `get_report`로 조회한다.
- `get_papers_by_id`는 `openalex_id`, `title`, `authors`, `publication_year`, `doi`, `venue`, `type`, `cited_by_count`, `abstract`, `landing_page_url`을 돌려준다. 검색을 거치지 않아도 논문 하나를 완전히 파악할 수 있도록 자족적으로 구성한다.
- 두 논문 Tool은 같은 빌더를 공유한다. 검색 응답은 경량 서지이고, 상세 조회는 거기에 `venue`와 `abstract`만 더한 것이다. 같은 논문이 Tool에 따라 다른 형식으로 보이지 않아야 LLM이 식별자를 그대로 주고받을 수 있다.

## Persistence requirements

```sql
PRAGMA foreign_keys = ON;

CREATE TABLE reports (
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

CREATE TABLE report_papers (
    report_id    INTEGER NOT NULL REFERENCES reports(id) ON DELETE CASCADE,
    openalex_id  TEXT    NOT NULL,
    cited_title  TEXT    NOT NULL,
    cited_year   INTEGER,
    position     INTEGER NOT NULL,
    PRIMARY KEY (report_id, openalex_id)
);

CREATE TABLE report_tags (
    report_id  INTEGER NOT NULL REFERENCES reports(id) ON DELETE CASCADE,
    tag        TEXT    NOT NULL,
    PRIMARY KEY (report_id, tag)
);

CREATE TABLE report_revisions (
    report_id  INTEGER NOT NULL REFERENCES reports(id) ON DELETE CASCADE,
    version    INTEGER NOT NULL,
    title      TEXT NOT NULL,
    content    TEXT NOT NULL,
    papers     TEXT NOT NULL DEFAULT '[]',   -- JSON 스냅샷
    saved_at   TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (report_id, version)
);

CREATE INDEX idx_report_papers_paper ON report_papers(openalex_id);
CREATE INDEX idx_report_tags_tag     ON report_tags(tag);
```

- `report_revisions`는 **대체된 판만** 보관한다. 현재 판은 `reports`에만 존재하므로 본문이 두 곳에서 갈라질 수 없다. 리포트 생성 직후 이력은 비어 있다.
- `PRAGMA foreign_keys = ON`은 커넥션마다 기본 OFF이므로 커넥션 생성 직후 매번 실행한다.
- 트리거는 사용하지 않는다. `version` 증가 조건이 `report_papers` 변경에도 걸려 `reports` 단일 테이블 트리거로는 감지할 수 없기 때문이다.

## Error behavior

`server.py`의 기존 패턴을 따른다. 예외를 던지지 않고 `error` 키가 담긴 dict를 반환한다.

- 존재하지 않는 `report_id` 또는 `version` 조회·수정·삭제: `error` 반환, 데이터 변경 없음.
- `title`이나 `content`가 빈 문자열: `error` 반환.
- `status`·`format`이 허용 값 밖: `CHECK` 위반을 잡아 `error` 반환.
- 트랜잭션 중 실패: 전량 롤백. 부분 저장 상태를 남기지 않는다.
- `get_papers_by_id`에서 조회되지 않은 식별자는 에러가 아니라 `missing` 배열에 담는다. 전부 조회되지 않아도 `papers: []`, `missing: [...]`로 정상 반환한다.
- `venue`, `abstract`, `doi`가 없는 경우 `null`로 채운다. **값이 없는 것과 논문이 없는 것을 구분한다.**
- `openalex_ids`가 비었거나 상한을 넘으면 `error`를 반환한다. 초과분을 조용히 잘라내지 않는다.

## Completion criteria

1. Server 최초 실행 시 DB 파일과 4개 테이블이 생성되고, 재실행해도 기존 데이터가 유지된다.
2. 리포트를 저장한 뒤 프로세스를 종료하고 다시 띄워도 `list_reports`와 `get_report`로 동일 내용이 조회된다.
3. 본문을 수정하면 `version`이 2가 되고 `list_report_revisions`에 v1이 나타난다.
4. 태그만 바꾸면 `version`이 오르지 않고 `updated_at`만 갱신된다.
5. 참고문헌을 바꾼 뒤 v1을 복원하면 본문과 참고문헌이 함께 v1 상태가 되고 `version`은 3이 된다.
6. 리포트를 삭제하면 해당 `report_papers`·`report_tags`·`report_revisions` 행이 남지 않는다.
7. `get_report_revision`으로 이전 판의 본문과 참고문헌을 읽어도 `version`·본문·이력 건수가 변하지 않는다.
8. 저장된 리포트의 `openalex_id` 목록을 그대로 `get_papers_by_id`에 넘기면 초록을 포함한 상세가 돌아온다.
9. 존재하지 않는 식별자를 섞어 호출하면 정상 논문은 `papers`에, 없는 식별자는 `missing`에 들어간다.
10. `source.display_name`이 없고 `raw_source_name`만 있는 논문에서 `venue`가 채워진다.
11. 초록이 없는 논문에서 `abstract`가 `null`이고 나머지 필드는 정상이다.
12. `search_papers_by_title` 응답에 `cited_by_count`와 `type`이 포함되고 초록은 포함되지 않는다.
13. 검색으로 얻은 `openalex_id`를 그대로 `get_papers_by_id`에 넣었을 때 반환된 `openalex_id`가 입력과 문자열까지 일치한다.
14. arXiv 논문에서 절 목록이 원문 제목으로 반환되고 `outline_source`가 `structured`다.
15. 비arXiv PDF에서 절 목록이 반환되고 `outline_source`가 `heuristic`이다.
16. 같은 논문의 절을 연이어 조회할 때 재다운로드가 발생하지 않는다.
17. `oa_status`가 `closed`인 논문에서 `available:false`, `reason:not_open_access`가 반환된다.
18. `get_papers_by_id`의 `has_fulltext`가 실제 전문 취득 가능 여부와 일치한다.
19. 전문 기능 추가 후에도 SQLite 테이블과 컬럼이 달라지지 않는다.
20. `python server.py` 하나로 MCP·REST·정적 파일이 모두 서빙된다.
21. Claude 세션이 `http` 전송으로 붙어 Tool 11종을 그대로 쓴다.
22. `GET /api/reports`가 본문 없이 목록을 돌려주고 `status`·`tag` 필터가 동작한다.
23. 없는 리포트는 `404`, 잘못된 질의 인자는 `400`을 돌려준다.
24. 브라우저에서 목록을 열고 항목을 클릭하면 상세로 이동해 본문과 참고문헌이 보인다.
25. `/reports/1`을 주소창에 직접 입력해도 페이지가 뜬다.
26. 참고문헌의 OpenAlex 링크가 올바른 주소로 열린다.
27. 서버가 외부 네트워크 없이도 목록·상세를 서빙한다.

## Constraints

- Python 3.10 이상, `mcp==2.0.0`, `stdio` 전송.
- 영속성은 표준 라이브러리 `sqlite3`만 사용한다.
- PDF 텍스트 추출은 표준 라이브러리로 불가능해 `pypdf`를 추가한다. 이것이 유일한 외부 의존성이며, ar5iv 경로는 HTML이라 표준 라이브러리로 처리한다.
- `db.py`가 스키마·커넥션·CRUD·트랜잭션을, `fulltext.py`가 전문 취득과 파싱을 전담하고, `server.py`는 Tool 정의와 OpenAlex 호출, REST 라우트, 정적 서빙을 맡는다.
- 웹 서버에 Python 의존성을 추가하지 않는다. `starlette`와 `uvicorn`이 `mcp`의 의존성으로 이미 설치되어 있다.
- 프런트엔드는 `web/` 아래 Vite + React로 두고 빌드 산출물을 `server.py`가 정적 서빙한다. `web/node_modules/`와 `web/dist/`는 추적하지 않는다.
- `.claude/CLAUDE.md`의 규칙을 따른다. 특히 요청되지 않은 추상화와 자동화 테스트를 추가하지 않는다.

## Assumptions

- DB 파일은 저장소 루트의 `reports.db`이며 환경변수 `RESEARCH_DB_PATH`로 덮어쓸 수 있다. `.gitignore`가 이미 `*.db`를 무시하므로 추가 설정은 없다.
- `openalex_id`는 `W2741809807` 형태로 정규화해 저장한다. OpenAlex는 `https://openalex.org/W...` 전체 URL을 반환하므로 저장 직전에 접두어를 제거한다.
- OpenAlex API 키는 `OPENALEX_API_KEY` 환경변수로 읽는다. 저장소 루트에 `.env`가 있으면 Server 기동 시 표준 라이브러리 로더가 읽어 채우며, 실행 환경이 이미 넘긴 값이 우선한다. dotenv 의존성은 추가하지 않는다. `.env`는 `.gitignore`에 포함되어 커밋되지 않는다.
- 타임스탬프는 SQLite `CURRENT_TIMESTAMP`가 만드는 UTC 문자열을 그대로 쓴다.
- MCP와 웹이 한 프로세스이므로 단일 프로세스 전제가 유지되고, WAL 모드를 켜지 않는다.
- REST 핸들러는 Tool 함수가 아니라 `db.py`를 직접 쓴다. Tool의 반환은 LLM용 요약과 에러 dict라 REST 계약과 맞지 않는다.
- HTTP 포트는 8765이며 `RESEARCH_HTTP_PORT`로 덮어쓸 수 있다.
- SPA 경로는 `/`와 `/reports/{id}`만 `index.html`로 넘긴다. 전역 catch-all을 두면 `/mcp`와 `/api`를 가릴 위험이 있다.
- 개발 중에는 Vite 개발 서버가 `/api`를 8765로 프록시한다. 브라우저 기준 동일 출처라 CORS 설정이 없다.
- React는 JavaScript(JSX)로 작성한다.
- 한 번에 조회할 식별자 상한은 50개다. 초과하면 잘라내지 않고 `error`를 반환한다.
- `venue`는 `primary_location.source.display_name` → `primary_location.raw_source_name` → `null` 순으로 폴백한다. 측정 결과 이 폴백이 회수율을 5건 중 3건에서 4건으로 올린다.
- 초록 복원은 OpenAlex 응답을 다루므로 `server.py`에 둔다. 저장 스키마는 바뀌지 않는다.
- `openalex_id` 정규화 규칙은 `db.normalize_openalex_id` 하나를 검색·상세 조회·저장이 모두 공유한다.
- 전문 취득 대상은 `best_oa_location`으로 한정한다. `locations` 전체를 순회하지 않는다.
- arXiv 논문은 구조가 보존된 ar5iv HTML을 우선하고, 실패하면 PDF로 폴백한다. ar5iv는 arXiv 공식 서비스가 아니다.
- 전문 캐시는 프로세스 메모리에 최근 8편만 둔다. 디스크에 쓰지 않으므로 스키마와 무관하며 서버 종료와 함께 사라진다.
- 다운로드 상한은 20MB이며 초과 시 `fetch_failed`를 반환한다.
- 라이선스 판단은 사용자 몫이다. 서버는 `license` 값을 그대로 전달할 뿐 해석하지 않는다.

## Open risks

- `mcp==2.0.0` 설치와 `MCPServer` API 동작은 확인했다. 다만 실제 MCP Host를 붙여 LLM이 Tool을 선택·호출하는 종단 흐름은 아직 검증되지 않았다. Tool 설명의 변별력과 `papers` 인자 스키마의 실사용 적합성이 여기서 처음 드러난다.
- **PDF의 절 경계는 신뢰할 수 없다.** ar5iv는 원문 구조를 그대로 쓰지만 PDF는 평문에서 번호 붙은 제목을 추정한다. 검증 표본에서 ACL Anthology 논문은 19개 절을 올바로 잡았으나, 다른 ACL 논문은 본문의 번호 목록을 절 제목으로 오인해 경계가 어긋났고, AAAI 논문은 제목을 찾지 못해 쪽 묶음으로 폴백했다. `outline_source`로 이를 드러내지만 소비자가 무시하면 잘못된 인용으로 이어진다.
- OA 커버리지는 절반이다. 표본 125건에서 `pdf_url` 보유 49.6%, `landing_page_url`만 20.0%, OA 경로 없음 30.4%였다. `oa_status`는 `closed 38 / gold 34 / green 23 / bronze 13 / hybrid 11 / diamond 6`.
- 라이선스가 절반 이상 비어 있다. 표본에서 `license=null` 74건, `cc-by` 계열 48건이었다. 저장하지 않는 결정이 이 위험을 대부분 덮지만, 반환된 전문을 사용자가 어떻게 다루는지는 통제할 수 없다.
- 전문은 편당 1만 토큰을 넘는다. 절 단위 조회로 완화하지만 LLM이 모든 절을 순회하면 이점이 사라진다.
- **서버가 꺼져 있으면 Claude 세션에서 Tool이 사라진다.** stdio 시절 Host가 보장하던 가용성이 사람 손으로 넘어왔다.
- 빌드 산출물이 없으면 `/`가 안내 문구와 함께 404를 낸다. `npm run build`를 잊는 경우가 생긴다.
- 인증이 없으므로 같은 머신의 다른 프로세스는 리포트를 읽을 수 있다. `127.0.0.1` 바인딩으로 외부 접근만 막는다.
- npm 생태계 도입으로 실습자가 Python과 Node 두 환경을 준비해야 한다.
- `pypdf`가 첫 외부 의존성이다. 설치 실패 시 PDF 경로 전체가 막히며 ar5iv 경로만 남는다.
- `abstract_inverted_index`는 단어와 위치만 담고 있어 복원 결과가 원문과 구두점·공백에서 어긋날 수 있다. 의미 파악에는 지장이 없지만 원문 그대로 인용하기에는 부적합하다.
- OpenAlex가 초록을 제공하지 않는 논문이 있다. 측정 표본에서는 25건 중 3건이었다. 이 경우 비교 근거는 서지 수준에 머문다.
- 리포트를 열 때마다 상세 조회는 네트워크를 탄다. 오프라인이거나 OpenAlex 장애 시 `cited_title`·`cited_year` 수준으로만 참고문헌을 볼 수 있다.
- 상세 조회 Tool이 있어도 LLM이 호출하지 않고 검색 결과만으로 리포트를 쓸 수 있다. 실제 호출 여부는 Host 연결 검증에서 확인해야 한다.
- OpenAlex가 중복 work를 병합하면 저장된 `openalex_id`가 무효해질 수 있다. 다만 `cited_title`과 `cited_year`가 남아 있어 참고문헌 표시 자체는 깨지지 않는다.
- `format`과 `status`의 `CHECK` 값 집합을 나중에 바꾸려면 SQLite 특성상 테이블 재생성이 필요하다.
