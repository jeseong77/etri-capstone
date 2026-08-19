# OpenAlex 연구 지원 MCP Server 명세

> 이 명세는 `.claude/skills/interview` 절차로 정리했다. 설계 선택은 요청자가 하고,
> 문서화와 사실 확인(API 상한, 필드 채워짐 비율, 429 패턴 실측)은 대화 중에 수행했다.

## Context

`etri-capstone`은 OpenAlex를 사용하는 연구 지원 MCP Server 실습이다. 현재 저장소에는
참고 구현으로 `search_papers_by_title` Tool 하나(142줄)만 있고, 분석·비교·리포트·저장
기능은 전부 미구현이며 영속화 코드는 존재하지 않는다. 서버는 `stdio`로 MCP Host와
통신하고 의존성은 `mcp==2.0.0` 하나다. `sqlite3`는 표준 라이브러리로 이미 사용 가능하다.

## Intended user

논문을 직접 읽고 리포트를 쓰는 연구자 한 명이 자기 워크스테이션에서 쓴다. 여러 사람이
같은 DB를 동시에 쓰는 상황은 고려하지 않는다.

## Goal

연구자가 LLM과 대화하면서 **연구 질문 → 논문 검색 → 비교 → 근거·출처가 포함된 리포트
작성 → 저장 → 재활용** 흐름을 한 대화 안에서 완주할 수 있게 한다. 서버는 데이터 확보와
계산, 보존을 담당하고 해석과 문장 작성은 LLM이 담당한다.

## Non-goals

- 리포트 본문 전체를 서버가 대신 쓰는 것. 리포트 서술은 LLM이 맡는다.
- 서버가 자체 LLM API 키를 갖는 것. 문장 생성이 필요하면 MCP sampling으로 Host의
  LLM에 요청한다. 서버는 어떤 모델 제공자와도 직접 계약하지 않는다.
- 리포트 이력 보존. 수정하면 이전 내용은 남지 않고 덮어쓴다.
- 논문 전문(PDF, full text) 확보.
- 사용자 인증, 다중 사용자, 리포트를 고치는 웹 편집 기능.
- PDF 파일 직접 생성. 내보낸 HTML을 브라우저에서 인쇄해 PDF로 저장한다.
- Artifact 발행과 비주얼 스킬 렌더링. 둘 다 MCP Host의 기능이고 서버는 stdio로
  JSON만 주고받으므로 서버가 만들 수 없다. 서버 요구사항에 넣으면 다른 Host에
  붙였을 때 깨진다. Host가 내보낸 파일을 읽어 렌더링하는 것은 서버 밖의 일이다.
- 전체 Markdown 문법 지원. 아래 정한 부분집합만 HTML로 바꾼다.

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
7. 시간이 지나 새 논문이 나오거나 인용수가 변하면 `add_report_papers`로 논문을 더하고,
   `update_report`로 본문을 고치고, `refresh_paper` / `refresh_all_papers`로 저장된
   지표를 다시 받아온다.
8. 사람이 바로 볼 파일이 필요하면 `export_report`로 md 또는 html 파일을 만든다.
   html은 브라우저에서 열어 읽거나 인쇄해 PDF로 저장한다.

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
  첫 정보이기 때문이다. 새 값은 `openalex-research`와 "OpenAlex 논문 검색·비교와
  리포트 보존을 제공합니다"로 한다.
- **FR8** 저장된 리포트는 나중에 본문과 제목을 고칠 수 있고, 참고 논문을 더하거나
  뺄 수 있다. 새 논문이 계속 나오므로 리포트는 한 번 쓰고 끝나는 것이 아니다.
- **FR9** 저장된 논문 지표는 다시 받아올 수 있다. `cited_by_count`와 `fwci`는 시간이
  지나면 값이 변한다.
- **FR11** 논문마다 대표 주제와 contribution을 한두 문장으로 정리해 보존한다. 서버는
  초록을 재료로 삼아 Host의 LLM에 요약을 요청하고, 받은 문장을 저장한다. 지표만으로는
  "이 논문이 무엇을 했는가"를 알 수 없기 때문이다.
- **FR12** 논문 사이의 비교 서술을 보존한다. 비교는 리포트와 독립된 개체로 남아 여러
  리포트를 쓸 때 다시 불러 쓸 수 있다. 리포트와 외래키로 묶지는 않는다. 묶으면
  삭제 규칙이 한 겹 더 늘어나고, 지금 필요한 것은 재사용뿐이다.
- **FR14** 논문을 찾는 출처를 하나에 묶지 않는다. OpenAlex는 하루 사용량이 있어
  다 쓰면 검색이 막히므로, 사용량 제한이 없는 Crossref를 대체 경로로 둔다. 어느
  출처를 썼는지는 결과에 담아 숨기지 않는다.
- **FR15** 초록은 여러 곳에서 구한다. OpenAlex는 W-id로, DOI로 저장된 논문은
  Semantic Scholar로 받는다. Crossref는 논문을 잘 찾아 주지만 IEEE 같은 출판사가
  초록을 넣지 않아 대개 비어 있다. 초록이 없으면 요약을 만들 근거가 없다.
- **FR16** 검색 결과의 정렬 기준을 고를 수 있다. citations(인용수 많은 순),
  newest(최신순), oldest(오래된 순), fwci(분야 보정 인용 지수 순)를 지원한다.
  인용수 순은 인용이 쌓일 시간이 있던 오래된 논문을 앞에 놓으므로, 최근 동향을
  보려면 최신순이 따로 필요하다. fwci는 OpenAlex에만 있어 Crossref에서는 거부한다.
- **FR13** 검색은 발행 연도로 범위를 좁힐 수 있다. "최근 5년" 같은 요청을 연도
  제한 없이 처리하면 오래된 논문이 인용수 상위를 차지해 최근 동향을 놓친다.
- **FR10** 리포트를 사람이 바로 볼 수 있는 파일로 내보낸다. md와 html을 지원한다.
  html은 외부 리소스를 참조하지 않는 자체 완결 파일이어야 한다. 인터넷 없이 열리고,
  Host가 그 파일을 읽어 렌더링하거나 Artifact로 발행할 수 있어야 하기 때문이다.

## Tool contracts

Tool은 모두 25개다. 검색 2개, 초록 1개, 비교 계산 1개, 논문 보존 8개, 비교 보존 5개,
리포트 보존 7개, 내보내기 1개.

> Tool이 24개까지 늘었다. 요구사항을 다 담으면 이 규모가 되지만, 한 번에 다 만들 필요는
> 없다. 구현은 `SQLite 계층 → 논문 보존 → 리포트 보존 → 비교 계산 → 주제 검색 →
> 요약과 비교 보존 → 내보내기` 순으로 나누고, 앞의 다섯 단계까지가 README 흐름을
> 완주하는 최소 집합이다.

### 검색

| Tool | 입력 | 반환 |
|---|---|---|
| `search_papers_by_title` | `title`, `limit = 5` (최대 10), `from_year = None`, `to_year = None` | `{query, count, papers[]}` |
| `search_papers_by_topic` | `query`, `limit = 5` (최대 10), `from_year = None`, `to_year = None` | `{query, from_year, to_year, count, papers[]}` |

`search_papers_by_title`은 `filter=title.search:`(제목만), `search_papers_by_topic`은
`search=`(제목+초록+본문)를 쓴다. 두 Tool은 검색 방식을 인자로 받는 한 함수를 공유하고
결과는 `sort=cited_by_count:desc`로 받는다.

`from_year`와 `to_year`는 `filter=publication_year:시작-끝`으로 나간다. 앞 연도가 뒤
연도보다 크면 결과가 0건으로 와서 그 주제에 논문이 없는 것처럼 보이므로, 검색하지
않고 잘못된 범위라고 알린다.

`papers[]` 항목: `openalex_id`, `title`, `publication_year`, `authors[]`, `doi`,
`landing_page_url`

### 초록

| Tool | 입력 | 반환 |
|---|---|---|
| `get_paper_abstract` | `openalex_id: str` | `{openalex_id, title, abstract}` |

OpenAlex는 초록을 `abstract_inverted_index`라는 `{단어: [위치, ...]}` 형태로 준다.
위치 순서로 단어를 늘어놓으면 원문이 복원된다. 초록이 없는 논문도 있어 실측에서
3건 중 2건만 채워졌다. 없으면 `abstract`를 `null`로 준다.

초록을 검색 결과에 always 넣지 않는 이유는 길이다. 한 건이 1,000자를 넘어서 10건을
받으면 만 자가 넘고, 검색만 하려는 경우에도 LLM 문맥을 소모한다. 필요할 때만 한 건씩
받는다. 단건 조회 경로(`/works/W...`)를 쓰므로 검색용 429 제한에 걸리지 않는다.

### 비교 계산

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
| `delete_paper` | `paper_id: int` | 연결된 리포트나 비교가 없을 때만 삭제 |
| `refresh_paper` | `paper_id: int` | OpenAlex를 다시 조회해 지표와 `fetched_at`을 갱신 |
| `refresh_all_papers` | 없음 | 저장된 논문 전체를 갱신. 100건씩 나눠 batch 조회 |
| `summarize_paper` | `paper_id: int` | 초록을 재료로 Host LLM에 요약을 요청해 대표 주제와 contribution을 저장 |
| `annotate_paper` | `paper_id: int`, `main_topic: str`, `contribution: str` | 주제와 contribution을 직접 받아 저장. 수정과 폴백 경로 |

### 요약이 만들어지는 방식

`summarize_paper`는 세 단계로 동작한다.

1. 저장된 초록을 꺼낸다. 없으면 `get_paper_abstract`와 같은 방법으로 받아 저장한다.
2. `check_client_capability`로 Host가 sampling을 지원하는지 확인한다. 지원하면
   `ServerSession.create_message`로 요약을 요청하고 받은 문장을 저장한다.
3. 지원하지 않으면 저장하지 않고 초록과 안내를 돌려준다. 그 안내를 읽은 LLM이
   `annotate_paper`로 넣으면 결과는 같아진다.

요청하는 것은 두 가지다. **대표 주제** 한 문장과 **contribution** 한두 문장. 길이를
제한해야 표와 리포트에 넣을 수 있다.

초록이 아예 없는 논문은 요약하지 않고 그 사실을 알린다. 없는 내용을 추측해 채우면
"근거와 출처"라는 목표와 어긋난다.

### 비교 보존

| Tool | 입력 | 동작 |
|---|---|---|
| `summarize_comparison` | `paper_ids: list[int]` | 지표 표와 각 논문의 주제·contribution을 재료로 Host LLM에 비교 서술을 요청해 저장 |
| `save_comparison` | `title: str`, `narrative: str`, `paper_ids: list[int]` | 비교 서술을 직접 받아 저장. 수정과 폴백 경로 |
| `list_comparisons` | 없음 | `comparison_id`, 제목, 생성 시각, 논문 수 |
| `get_comparison` | `comparison_id: int` | 서술 + 비교에 쓰인 논문 목록 |
| `delete_comparison` | `comparison_id: int` | 비교와 연결만 삭제. 논문은 남는다 |

비교는 논문 2건 이상이어야 만들 수 있다. 1건은 비교가 아니다.
`summarize_comparison`도 Host가 sampling을 지원하지 않으면 재료만 돌려주고,
LLM이 `save_comparison`으로 넣는다.

### 리포트 보존

| Tool | 입력 | 동작 |
|---|---|---|
| `save_report` | `title: str`, `body_markdown: str`, `openalex_ids: list[str]` | 각 id를 저장 또는 갱신하고 리포트에 연결. `openalex_ids`가 비면 거부 |
| `list_reports` | 없음 | `report_id`, 제목, 생성 시각, 참고 논문 수 |
| `get_report` | `report_id: int` | 본문 + 참고 논문 전체 목록 |
| `delete_report` | `report_id: int` | 리포트와 연결만 삭제. 논문은 남는다 |
| `update_report` | `report_id: int`, `title: str = None`, `body_markdown: str = None` | 넘긴 필드만 변경하고 `updated_at`을 갱신 |
| `add_report_papers` | `report_id: int`, `openalex_ids: list[str]` | 논문을 저장 또는 갱신하고 리포트에 연결. 이미 연결된 id는 건너뜀 |
| `remove_report_papers` | `report_id: int`, `paper_ids: list[int]` | 연결만 끊는다. 논문 자체는 남는다. 마지막 1건은 뺄 수 없다 |

`save_report`는 `paper_id`가 아니라 `openalex_ids`를 받아 미저장 논문을 자동 저장한다.
LLM이 `save_paper`를 먼저 부르지 않아도 흐름이 끊기지 않게 하려는 선택이다.

### 내보내기

| Tool | 입력 | 동작 |
|---|---|---|
| `export_report` | `report_id: int`, `format: str = "html"` | 파일을 만들고 경로와 크기를 반환. `format`은 `html`(기본) 또는 `md` |

파일 내용은 반환값에 담지 않고 경로만 돌려준다. 리포트 본문이 길면 LLM 문맥을
낭비하기 때문이다. Host가 렌더링하거나 Artifact로 발행할 때는 그 경로를 읽는다.

`html`이 주력 형식이다. md는 서식이 없어 표와 그래프가 글자로만 남으므로, 편집기나
다른 도구에 붙여 쓰기 위한 대체본으로만 제공한다. `md` 내보내기는 `body_markdown`에
참고 논문 목록을 출처 절로 덧붙인 것이다.

html 골격은 `templates/report.html` 파일로 저장소에 둔다. 서버는 이 파일을 읽어
치환 토큰만 값으로 바꾼다. 서식을 코드 문자열 안에 섞어 넣으면 디자인을 고칠 때마다
파이썬 코드를 건드려야 하기 때문이다. 치환 토큰은 다음 11개다.

`{{TITLE}}` `{{CREATED_AT}}` `{{UPDATED_AT_BLOCK}}` `{{PAPER_COUNT}}` `{{BODY_HTML}}`
`{{CHART_SVG}}` `{{CHART_CAPTION}}` `{{TABLE_CAPTION}}` `{{PAPER_ROWS}}`
`{{PAPER_NOTES}}` `{{GENERATED_AT}}`

값을 채운 뒤 `{{`가 남아 있으면 채우지 못한 토큰이 있다는 뜻이므로 오류로 처리한다.

`html` 내보내기가 담아야 하는 것:

- `@page { size: A4 }`와 인쇄용 여백. 브라우저 인쇄로 PDF를 만들 수 있어야 한다.
- 한글이 깨지지 않는 폰트 스택. 시스템 폰트만 쓰고 웹폰트를 불러오지 않는다.
- 참고 논문 표. 저장된 지표와 `fetched_at`을 함께 보여 근거의 시점을 밝힌다.
- 인용수 막대 그래프를 **인라인 SVG**로 그린다. SVG는 텍스트라 표준 라이브러리만으로
  만들 수 있고 외부 차트 라이브러리가 필요하지 않다.
- 외부 리소스 참조 금지. `<link>`, `<script src>`, 원격 이미지를 쓰지 않는다.
- 참고 논문 표에 `min-width`를 준다. 주지 않으면 좁은 화면에서 열이 짜부라져 글자가
  한 자씩 세로로 쌓인다. 최소 폭이 있으면 대신 가로 스크롤이 생긴다. 인쇄할 때는
  A4 폭을 넘기지 않도록 최소 폭을 푼다.
- 차트는 단일 계열이므로 범례를 넣지 않는다. 막대 끝에 값을 직접 적고, 막대 두께는
  24px 이하, 데이터 끝만 4px 둥글게 하고 기준선 쪽은 각지게 둔다. 격자선은 실선
  hairline으로 배경보다 한 단계만 진하게 한다. 글자에는 계열 색을 쓰지 않는다.
- 논문별 대표 주제와 contribution을 표 아래 별도 절로 넣는다. 표에 열을 더하면 8열이
  넘어가 좁은 화면에서 읽기 어렵다. 아직 요약하지 않은 논문은 비어 있음을 밝힌다.
- 각 막대에 `<title>`을 넣어 브라우저 기본 도움말로 전체 제목과 인용수를 보여준다.
  스크립트가 필요 없고 인쇄에도 영향이 없다.

Markdown에서 HTML로 바꿀 때 지원하는 문법은 다음으로 한정한다. `markdown` 패키지를
쓰지 않고 직접 변환하므로 범위를 좁혀야 구현이 작게 유지된다.

- 제목 `#` ~ `######`
- 문단과 빈 줄
- 순서 없는 목록 `-`, 순서 있는 목록 `1.`
- 강조 `**굵게**`, `*기울임*`
- 인라인 코드와 코드 블록
- 링크 `[글자](주소)`
- 표 `| a | b |`

변환할 때 반드시 지켜야 하는 두 규칙이다. 시제품에서 이 두 가지를 빠뜨려 문장이
쪼개지는 것을 실제로 확인했다.

- **문단 안의 줄바꿈은 이어붙인다.** Markdown에서 한 번의 줄바꿈은 화면 폭을 넘기지
  않으려고 넣은 것이므로 한 문단으로 합친다. 줄마다 `<p>`를 만들면 한 문장이 여러
  문단으로 쪼개진다. 문단은 빈 줄에서만 끊는다.
- **목록 항목의 이어지는 줄은 그 항목에 붙인다.** 붙이지 않으면 목록 밖으로 튀어나와
  별도 문단이 된다.

그 밖의 문법(인용, 각주, 이미지, 중첩 목록, HTML 삽입)은 변환하지 않고 글자 그대로
내보낸다. 변환하지 않는 문법은 Tool docstring에 적어 LLM이 알 수 있게 한다.
HTML로 바꿀 때 `<`, `>`, `&`는 반드시 escape한다.

## Persistence requirements

    papers (
      id                     INTEGER PRIMARY KEY,
      source                 TEXT NOT NULL,   -- openalex 또는 crossref
      external_id            TEXT NOT NULL UNIQUE,  -- W-id 또는 DOI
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
      abstract               TEXT,      -- abstract_inverted_index를 복원한 원문
      main_topic             TEXT,      -- LLM이 쓴 대표 주제 한 문장
      contribution           TEXT,      -- LLM이 쓴 contribution 한두 문장
      annotated_at           TEXT,      -- 주제와 contribution을 채운 시각
      fetched_at             TEXT NOT NULL
    )

    reports (
      id            INTEGER PRIMARY KEY,
      title         TEXT NOT NULL,
      body_markdown TEXT NOT NULL,
      created_at    TEXT NOT NULL,
      updated_at    TEXT
    )

    comparisons (
      id         INTEGER PRIMARY KEY,
      title      TEXT NOT NULL,
      narrative  TEXT NOT NULL,
      created_at TEXT NOT NULL
    )

    comparison_papers (
      comparison_id INTEGER NOT NULL REFERENCES comparisons(id) ON DELETE CASCADE,
      paper_id      INTEGER NOT NULL REFERENCES papers(id),
      PRIMARY KEY (comparison_id, paper_id)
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
- `updated_at`은 저장 시점에는 비어 있고 `update_report`로 고칠 때 채운다. 리포트를
  마지막으로 손본 시점을 알아야 갱신 여부를 판단할 수 있다.
- `refresh_paper`는 OpenAlex에서 온 값만 덮어쓰고 `fetched_at`을 새로 쓴다. 이전
  수치는 남기지 않는다.
- **갱신은 `main_topic`, `contribution`, `annotated_at`을 건드리지 않는다.** 이 세 값은
  OpenAlex가 아니라 LLM이 쓴 것이므로, 지표를 다시 받아올 때 함께 지워지면 사람이 쓴
  해석이 사라진다. `abstract`는 비어 있을 때만 채운다.
- OpenAlex는 요청 종류마다 사용량을 다르게 매긴다. 실측한 값은 검색이 $0.001,
  id 묶음 조회가 $0.0001, DOI 조회가 $0.0001, **id 하나 조회가 $0**이다. 익명
  사용자의 하루 한도는 $0.10(크레딧 1000)이고 UTC 자정에 초기화된다.
- 그래서 여러 논문을 받아올 때 id 묶음 필터를 쓰지 않고 id 하나씩 받는다.
  요청 수는 늘지만 사용량을 쓰지 않아 하루 한도에 걸리지 않는다. 대신 한 건에
  0.5초쯤 걸리므로 `compare_papers`는 한 번에 25건까지만 받는다.
- 사용량이 떨어졌을 때의 429는 기다려도 풀리지 않으므로 재시도하지 않는다.
  응답 본문의 "Insufficient budget"과 `X-RateLimit-Remaining: 0` 헤더로
  혼잡 429와 구분하고, `X-RateLimit-Reset`으로 초기화까지 남은 시간을 알린다.
- 내보낸 파일은 `OPENALEX_EXPORT_DIR`이 지정한 디렉토리에 쓰고 기본값은 저장소
  루트의 `exports/`다. 파일명은 `report-<id>-<제목 slug>.<확장자>` 형태로 만든다.
  같은 리포트를 다시 내보내면 덮어쓴다.
- `exports/`는 생성물이므로 `.gitignore`에 추가한다.
- 스키마는 서버 시작 시 `CREATE TABLE IF NOT EXISTS`로 만든다. 마이그레이션은 하지
  않는다. 스키마를 바꾸면 DB 파일을 지우고 다시 만든다.
- 목록 Tool은 최신순으로 돌려준다. 리포트와 비교는 `created_at` 내림차순, 논문은
  `fetched_at` 내림차순이다.
- 목록 Tool은 전체를 돌려주되 200건을 넘으면 앞의 200건만 주고 전체 건수를 함께
  알린다. 실습 규모에서 페이징까지 만들 이유는 없다.
- 리포트 제목이 겹쳐도 막지 않는다. 같은 주제를 여러 번 쓰는 일이 자연스럽고 구분은
  `report_id`로 한다.
- `topics`는 OpenAlex가 주는 순서대로 상위 3개만 저장한다.
- `save_paper`는 `paper_id`와 저장된 전체 필드를 함께 돌려준다. 호출한 쪽이 무엇이
  저장됐는지 다시 조회하지 않아도 되게 한다.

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
| `update_report`에 `title`과 `body_markdown` 둘 다 생략 | 변경할 내용이 없다고 안내 |
| `remove_report_papers`로 마지막 논문 제거 시도 | 거부. FR5의 최소 1건 규칙을 지킨다 |
| `add_report_papers`에 이미 연결된 id | 오류가 아니라 건너뛰고, 실제 추가된 건수를 반환 |
| `compare_papers`에 id 25개 초과 | 거부하고 25개 이하로 나눠 달라고 안내 |
| `export_report`에 `md`/`html` 아닌 `format` | 지원하는 형식을 알려주고 거부 |
| 내보내기 디렉토리를 만들 수 없음 | 경로와 함께 실패 이유를 안내 |
| Host가 sampling 미지원 | 저장하지 않고 재료와 안내를 반환. `annotate_paper` 또는 `save_comparison`을 쓰라고 알림 |
| 초록이 없는 논문에 `summarize_paper` | 요약하지 않고 초록이 없다고 안내. 추측으로 채우지 않는다 |
| `annotate_paper`에 빈 문자열 | 거부하고 두 값 모두 필요하다고 안내 |
| `summarize_comparison`·`save_comparison`에 논문 2건 미만 | 거부. 1건은 비교가 아니다 |
| 연결된 비교가 있는 논문 삭제 | 거부하고 참조 중인 비교 목록 반환 |
| 네트워크 장애 | 연결 실패 안내 (구현됨) |

## Completion criteria

1. MCP Host에서 Tool 25개가 모두 목록에 보이고 호출된다.
2. 서버 description이 검색·비교·보존을 모두 설명한다.
3. 연구 질문 하나로 주제 검색 → 비교 → 리포트 저장까지 한 대화에서 완주된다.
4. 서버를 종료하고 다시 켠 뒤 `list_reports`가 이전 리포트를 반환한다.
5. `get_report`가 본문과 참고 논문 전체를 함께 반환한다.
6. `delete_report` 후 해당 논문이 `list_papers`에 남아 있다.
7. 연결된 리포트가 있는 논문에 `delete_paper`를 호출하면 거부되고 참조 리포트를 알려준다.
8. 없는 `openalex_id`로 `save_paper`를 호출하면 크래시 없이 안내 메시지가 나온다.
9. preprint를 `compare_papers`에 넣으면 `fwci`가 `null`로 반환되고 표가 정상 출력된다.
10. `update_report`로 본문을 고친 뒤 `get_report`가 고친 본문과 채워진 `updated_at`을
    반환한다.
11. `add_report_papers`로 논문을 더한 뒤 `get_report`의 참고 논문 수가 늘어난다.
12. 참고 논문이 1건인 리포트에 `remove_report_papers`를 호출하면 거부된다.
13. `refresh_paper` 호출 뒤 `get_paper`의 `fetched_at`이 이전보다 나중 시각이다.
14. 논문을 100건 넘게 저장한 상태에서 `refresh_all_papers`가 400 없이 완주한다.
15. `export_report`로 만든 html을 브라우저에서 열면 인터넷 연결 없이 한글과 표,
    막대 그래프가 정상 표시된다.
16. 그 html을 브라우저에서 인쇄해 A4 PDF로 저장할 수 있다.
17. `export_report`로 만든 md를 그대로 열면 참고 논문 출처 절이 붙어 있다.
18. `get_paper_abstract`가 초록이 있는 논문에서 사람이 읽을 수 있는 문장을 반환한다.
19. `summarize_paper` 뒤 `get_paper`가 `main_topic`과 `contribution`을 반환한다.
20. 그 논문에 `refresh_paper`를 호출한 뒤에도 `main_topic`과 `contribution`이 그대로
    남아 있고 `cited_by_count`만 갱신된다.
21. sampling을 지원하지 않는 Host에서 `summarize_paper`가 오류 없이 초록과 안내를
    반환하고, `annotate_paper`로 같은 결과에 도달한다.
22. `summarize_comparison` 뒤 `list_comparisons`에 항목이 보이고 `get_comparison`이
    서술과 논문 목록을 함께 반환한다.
23. 논문 1건으로 `summarize_comparison`을 호출하면 거부된다.
24. 내보낸 html에 각 논문의 대표 주제와 contribution이 표시된다.

## Constraints

- Python 3.10 이상. 현재 환경은 3.12.10.
- 의존성은 `mcp==2.0.0` 외에 추가하지 않는다. `urllib`, `sqlite3`, `json` 등 표준
  라이브러리만 쓴다.
- 서버는 자체 LLM API 키를 요구하지 않는다. 문장 생성은 MCP sampling으로 Host의
  LLM에 요청한다. `mcp==2.0.0`의 `ServerSession.create_message`가 이를 제공하고,
  `check_client_capability`로 Host 지원 여부를 미리 확인할 수 있다.
- `OPENALEX_API_KEY`가 환경에 있으면 요청에 붙인다. 기존 동작을 유지한다.
- transport는 `stdio`.
- 파일을 읽고 쓸 때 인코딩을 항상 `utf-8`로 명시한다. Windows의 파이썬 기본 인코딩은
  `cp949`여서 생략하면 한글이 깨지거나 예외가 난다. DB 연결도 텍스트를 UTF-8로 다룬다.
- 시각은 ISO 8601에 오프셋을 붙여 문자열로 저장한다. 예: `2026-08-19T10:35:00+09:00`.
  오프셋이 없으면 나중에 어느 시간대 기준인지 알 수 없다.
- 내보낸 html은 자체 완결이어야 한다. 외부 CSS, 스크립트, 웹폰트, 원격 이미지를
  참조하지 않는다.
- 차트는 인라인 SVG로 직접 만든다. 차트 라이브러리를 추가하지 않는다.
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

## 받아온 값의 교차 확인

논문 정보를 주는 곳들도 틀린다. 실제로 겪은 예가 있다. `Attention Is All You Need`를
OpenAlex에서 받았더니 발행 연도 2025년, 유형 preprint, 인용수 6,591회로 왔다. 실제
논문은 2017년 NeurIPS 발표다. 같은 DOI를 Crossref에 물으니 인용수를 10회라고 답했다.
제목이 같은 레코드가 4건 더 있었고 모두 2025년 `posted-content`, `10.65215/` 접두어였다.
원 논문이 여러 stub 레코드로 쪼개지면서 인용수가 잘못 배분된 것으로 보인다.

서버는 받은 값을 그대로 저장했고 아무도 확인하지 않았다. 그 값이 리포트의 근거로
들어갔다. 그래서 확인 단계를 넣는다.

- **FR18** 저장된 논문 정보가 믿을 만한지 확인할 수 있어야 한다. 값끼리 앞뒤가 맞는지
  보고, 같은 논문을 다른 출처에도 물어 답을 나란히 놓는다. 값을 고치지는 않는다.
  무엇이 맞는지는 사람이 정한다.

확인은 두 가지를 본다.

**값끼리 앞뒤가 맞는지** — 네트워크를 쓰지 않는다. 발행 연도가 올해보다 뒤인지,
게재처 없는 미출판 원고인데 인용이 1,000회를 넘는지, 학술지 논문인데 게재처가 비었는지
본다. `save_paper`가 저장할 때마다 이 검사를 돌려 `warnings`에 담아 돌려준다.

**다른 출처와 견주는지** — 논문을 받아온 곳이 아닌 다른 곳에 같은 DOI를 물어 발행
연도와 인용수를 견준다. 받아온 곳에 다시 물으면 같은 답이 돌아와 늘 일치하므로,
확인한 것이 없는데 확인했다고 착각하게 된다. OpenAlex로 받은 논문은 Crossref에,
Crossref로 받은 논문은 Semantic Scholar에 묻는다. Semantic Scholar는 검색은 키 없이
쓰기 어렵지만 DOI 단건 조회는 잘 된다.
연도가 2년 이상 벌어지거나, 인용수가 10배 이상 벌어지면서 큰 쪽이 100회를 넘으면 짚는다.
출처마다 수집 범위가 달라 2~3배는 흔하므로 그보다 크게 잡았다. 제목이 같은 레코드가
여럿인지도 함께 살펴본다.

Tool은 둘이다.

| Tool | 입력 | 동작 |
|---|---|---|
| `verify_paper` | `paper_id: int` | 논문 하나를 확인해 의심 신호와 다른 출처의 값을 함께 돌려준다 |
| `verify_report` | `report_id: int` | 리포트의 참고 논문 전체를 확인해 판정별로 나눠 돌려준다 |

판정은 셋이다. **suspect** 는 의심 신호가 있다는 뜻, **verified** 는 다른 곳과 대조해
어긋남이 없었다는 뜻, **unverified** 는 대조를 못 했다는 뜻이다. 셋을 구분하지 않고
"이상 없음"으로 묶으면, DOI가 없어 확인조차 못 한 논문이 확인된 것으로 읽힌다.

`verify_report`는 논문 25건까지만 확인하고 제목 중복 검사는 건너뛴다. 논문마다 요청이
하나씩 늘어 그보다 많으면 Host가 기다리다 끊는다. 한 편을 자세히 보려면 `verify_paper`
를 쓴다.

미출판 원고 신호는 나온 지 3년 안쪽일 때만 붙인다. arXiv에만 올라온 채로 수천 번
인용되는 논문이 실제로 있어서, 나이를 보지 않으면 정상 논문에 경고가 계속 붙는다.

제목으로 다른 출처를 찾을 때 인용수 정렬을 걸지 않는다. Crossref에서 인용수로 정렬하면
제목이 얼마나 맞는지를 무시하기 때문이다. 실측에서 "Attention Is All You Need"를 인용수
정렬로 찾으니 전혀 다른 논문인 YOLO가 첫 줄에 왔다.

## 대표 키워드

| Tool | 입력 | 동작 |
|---|---|---|
| `suggest_report_keywords` | `report_id: int` | 참고 논문의 제목과 초록을 재료로 Host LLM에 키워드를 요청해 저장 |
| `set_report_keywords` | `report_id: int`, `keywords: list[str]` | 키워드를 직접 넣는다. 수정과 폴백 경로 |

요약과 같은 구조다. Host가 sampling을 지원하지 않으면 재료만 돌려주고, 그것을 읽은
LLM이 `set_report_keywords`로 넣으면 결과는 같다. 제목과 초록에 실제로 나온 개념만
쓰도록 지시한다.

OpenAlex는 초록을 따로 요청해야 주므로, 논문을 저장할 때 초록도 함께 받아 둔다. 그러지
않으면 OpenAlex로 받은 논문은 요약과 키워드를 만들 재료가 없다. id 하나 조회는 사용량을
쓰지 않아 요청이 한 번 늘어도 하루 한도에 영향이 없다.

## 웹 화면

저장된 리포트를 브라우저에서 보는 화면을 함께 둔다. 파일로 내보내지 않고도 목록에서
고르고 상세를 읽을 수 있어야 하기 때문이다.

- **FR17** 저장된 리포트를 목록으로 보여주고, 고르면 상세 화면에서 본문과 참고 논문,
  인용수 그래프, 논문별 주제와 기여를 볼 수 있다.
- **FR19** 리포트를 대표하는 키워드를 목록과 상세, 내보낸 파일에 함께 보여준다. 목록만
  보고 무엇을 다룬 리포트인지 알 수 있어야 한다. 키워드는 참고 논문의 제목과 초록을
  근거로 Host의 LLM이 뽑는다. 낱말 빈도를 세는 방식은 쓰지 않는다. 그 방식은 Dense나
  Efficient 처럼 어느 제목에나 나오는 말을 대표 낱말로 올린다.
- **FR20** 화면에서 리포트 제목을 고칠 수 있고, 참고 논문의 지표를 다시 받아올 수 있다.
  인용수는 계속 변하므로 파일로 내보내지 않고도 최신 값을 볼 수 있어야 한다.

화면이 자료를 바꿀 수 있게 되었으므로, 다른 웹페이지가 몰래 이 주소로 요청을 보내는
것을 막는다. `Origin`이 이 화면이 아니거나 `Content-Type`이 `application/json`이 아니면
받지 않는다. 브라우저는 허락 없이 남의 주소에 그 형식으로 보내지 못한다.

정적 파일을 내줄 때는 경로를 조각으로 비교해 웹 폴더 안인지 확인한다. 문자열 앞부분만
견주면 `web` 으로 시작하는 옆 파일(`web_api.py`)까지 통과해 소스가 새어 나간다.

MCP 서버는 표준 입출력으로만 이야기하므로 브라우저가 직접 붙을 수 없다. 그래서 같은
SQLite 파일을 읽는 작은 HTTP 서버(`web_api.py`)를 따로 두고, 그 서버가 화면 파일과
자료를 함께 내준다. 주소가 하나뿐이라 브라우저가 다른 주소로 요청할 때 생기는 CORS
문제도 없다.

| 주소 | 돌려주는 것 |
|---|---|
| `/` | React 화면 |
| `/api/reports` | 리포트 목록 |
| `/api/reports/<id>` | 리포트 상세. 본문 HTML과 인용수 그래프 SVG를 함께 담는다 |
| `/api/papers`, `/api/papers/<id>` | 논문 목록과 상세 |
| `/api/comparisons`, `/api/comparisons/<id>` | 비교 목록과 상세 |
| `POST /api/reports/<id>/title` | 제목을 고친다 |
| `POST /api/reports/<id>/refresh` | 참고 논문 지표를 출처에서 다시 받는다 |

본문 HTML과 그래프 SVG는 서버가 `report_render`로 만들어 보낸다. 내보낸 파일과 화면이
같은 코드를 쓰므로 두 결과가 어긋나지 않는다.

화면은 React로 만들되 번들러를 쓰지 않는다. 이 환경에 Node가 없고, 실습 규모에서
빌드 도구를 얹을 이유가 없다. React와 Babel의 공식 배포 파일을 `web/vendor/`에 한 번
내려받아 저장소에서 직접 제공하고, JSX는 브라우저에서 Babel이 바꾼다. 내려받은 파일은
`.gitignore` 대상이고 `web/fetch_vendor.py`로 다시 받을 수 있다.

색과 글꼴은 `templates/report.html`과 같은 값을 쓴다. 화면과 내보낸 리포트가 한 물건처럼
보여야 하기 때문이다.

실행:

    python web_api.py     ->  http://localhost:3000

## 출처별 성질

| | OpenAlex | Crossref | Semantic Scholar |
|---|---|---|---|
| 키 | 불필요(선택) | 불필요 | 불필요 |
| 사용량 | 하루 $0.10, 검색 $0.001 | 제한 없음 | 잦은 호출 시 429 |
| 식별자 | W-id | DOI | DOI |
| 인용수 | 있음 | 있음 | 있음 |
| FWCI·분야 백분위 | **있음** | 없음 | 없음 |
| 초록 | 있음 | 대개 없음 | **있음** |
| 이 서버의 쓰임 | 기본 검색·지표 | 대체 검색 | 초록 확보 |

Google Scholar는 넣지 않았다. 공식 API가 없고 화면을 긁는 방식은 이용약관을 어기며
자동 접근이 막혀 있어, 서버가 의존할 수 있는 경로가 아니다.

## Open risks

1. **익명 429** — `search=`는 측정에서 10회 중 5회 실패했다. 재시도로 가려지지만
   OpenAlex 부하가 커지면 부족해질 수 있다. 완화책은 무료 `OPENALEX_API_KEY`이고
   코드는 이미 지원한다.
2. **OpenAlex 중복 레코드** — 검증 중 `Deep Residual Learning for Image Recognition`이
   서로 다른 id로 2건 반환됐다. 검색 결과에 같은 논문이 중복 노출될 수 있다.
3. **제목 데이터 오염** — 일부 제목에 리터럴 `\n`이 들어 있다. 리포트에 인용할 때
   눈에 띈다.
4. **수치 변동** — `cited_by_count`와 `fwci`는 계속 변한다. `fetched_at`으로 시점을
   남기고 `refresh_paper` / `refresh_all_papers`로 다시 받아올 수 있다. 다만 갱신은
   호출해야 일어나므로, 아무도 부르지 않으면 저장된 값은 계속 과거 시점이다.
5. **`fwci` 결측** — preprint는 `fwci`가 없다. 표본 15건 중 3건이었다. 인용수만으로
   비교하면 오래된 논문이 유리해지는 편향도 남는다.
6. **본문 수치와 DB 수치가 어긋난다** — `refresh_paper`는 `papers` 테이블만 갱신한다.
   리포트 본문은 LLM이 쓴 Markdown 문장이므로 "인용 226,875회"라고 적힌 부분은
   자동으로 바뀌지 않는다. 갱신 후 본문을 맞추려면 LLM이 `update_report`로 다시
   써야 한다. 서버는 이 불일치를 감지하지 않는다.
7. **갱신 이력이 없다** — 이전 수치를 남기지 않기로 했으므로 인용수 추이를 볼 수 없고,
   리포트에 적힌 과거 수치의 근거를 사후에 재구성할 수 없다. `fetched_at`으로 시점만
   알 수 있다.
8. **직접 만든 Markdown 변환기의 한계** — 지원 문법을 부분집합으로 좁혔으므로 LLM이
   인용문이나 각주, 중첩 목록을 쓰면 html에서 글자 그대로 나온다. docstring으로
   알리지만 LLM이 지킬지는 보장할 수 없다.
9. **PDF는 사람 손을 거친다** — 서버가 PDF를 만들지 않으므로 브라우저에서 인쇄를
   눌러야 한다. 자동화된 흐름에서는 PDF가 자동으로 생기지 않는다. 필요해지면
   Edge나 Chrome을 headless로 호출하는 방법이 있고 이 환경에서 동작을 확인했다.
10. **sampling은 Host에 달려 있다** — Host가 지원하지 않으면 `summarize_paper`와
    `summarize_comparison`이 자동으로 동작하지 않고 폴백 경로로 떨어진다. 결과는
    같지만 호출 횟수가 늘고, LLM이 안내를 무시하면 주제와 contribution이 비어 남는다.
11. **요약 품질을 서버가 검증하지 못한다** — 받은 문장이 초록과 맞는지 확인할 방법이
    없다. 초록이 없을 때 요약을 거부하는 것이 유일한 방어선이다.
12. **배치 조회는 검색 경로다** — `filter=openalex_id:`는 검색으로 취급되어 429에
    걸린다. 실측에서 배치가 전부 막힌 동안 단건 조회(`/works/W...`)는 3/3 성공했다.
    `refresh_all_papers`가 429로 실패하면 몇 건까지 갱신했는지 알리고 멈춘다. 단건
    조회를 반복하는 방법도 있지만 논문 수만큼 요청이 늘어난다.
13. **출처마다 지표가 다르다** — Crossref로 찾은 논문에는 FWCI와 분야 백분위가 없다.
    같은 리포트 안에서 출처가 섞이면 어떤 논문은 보정 지표가 있고 어떤 논문은 없다.
    비교표에서 이 칸이 비는 것을 값이 0인 것으로 읽으면 안 된다.
14. **인용수 정렬이 연도를 왜곡한다** — 최근 몇 년으로 범위를 좁혀도 인용수로
    정렬하면 인용이 쌓일 시간이 있던 초반 연도가 상위를 차지한다. 가장 최근 동향을
    보려면 발행일 정렬이 따로 필요하다.
15. **웹 화면은 본문 HTML을 그대로 넣는다** — 상세 화면이 서버가 만든 본문 HTML을
    `dangerouslySetInnerHTML`로 넣는다. 본문은 이 서버의 `report_render`가 Markdown
    부분집합에서 만든 것이고 링크 주소도 http/https/mailto로 제한하지만, 다른 곳에서
    만든 HTML을 이 자리에 넣으면 안 된다.
16. **웹 서버는 인증이 없다** — `127.0.0.1`에만 열지만 같은 컴퓨터의 다른 프로그램은
    자료를 읽을 수 있다. 여러 사람이 쓰는 기계에 올릴 것이 아니다.
17. **웹 화면이 자료를 바꿀 수 있다** — 제목 수정과 지표 갱신은 인증 없이 동작한다.
    `127.0.0.1`에만 열고 다른 사이트에서 온 요청을 막지만, 같은 컴퓨터의 다른 프로그램은
    막지 못한다. 여러 사람이 쓰는 기계에 올릴 것이 아니다.
18. **지표 갱신은 논문 수만큼 시간이 걸린다** — 논문을 하나씩 받아오므로 일곱 편인
    리포트에서 18초가 걸렸다. 스무 편이 넘으면 화면이 오래 멈춘 것처럼 보인다.
19. **인용수가 적은 논문은 교차 확인이 약하다** — 인용수 비교는 큰 쪽이 100회를 넘을
    때만 짚는다. 인용이 적으면 배수가 쉽게 커져 오탐이 늘기 때문이다. 그래서 갓 나온
    논문의 잘못된 인용수는 이 검사로 걸러지지 않는다.
18. **정본을 찾아주지는 않는다** — 저장된 레코드가 의심스럽다고 알려줄 뿐, 어느
    레코드가 원 논문인지 찾아주지 않는다. `Attention Is All You Need`의 경우 Crossref에
    2017년 NeurIPS 레코드가 없고(당시 학회 논문이 Crossref에 등록되지 않았다),
    Semantic Scholar는 키 없이 검색하면 429를 반복해서, 정본 확인은 사람이 해야 했다.
19. **`limit` 상한이 스키마에 없다** — `MAX_RESULT_LIMIT = 10`은 docstring 문장에만
   있고 JSON 스키마에는 없다. LLM이 `limit=50`을 보내도 코드가 10으로 줄이므로
   동작은 안전하지만, LLM은 상한을 모른 채 호출한다.
