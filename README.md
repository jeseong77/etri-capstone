# OpenAlex 기반 연구 지원 MCP Server

## 실습 목표

MCP Server를 직접 구현하여 LLM이 논문을 찾고 분석·비교하며, 작성한 리포트를 저장하고 다시 활용할 수 있게 한다.

## 요구사항

- OpenAlex를 활용한 논문 검색
- LLM이 식별하고 호출할 수 있는 MCP Tool 제공
- 연구 분야에 맞는 논문 분석 및 비교
- 근거와 출처가 포함된 리포트 작성
- 참고 논문과 리포트 저장, 목록 조회, 불러오기 및 삭제
- SQLite를 사용한 데이터 보존

완성된 결과물은 다음 흐름을 지원해야 한다.

```text
연구 질문
→ OpenAlex를 활용한 논문 검색
→ 연구 목적에 따른 데이터 비교
→ 근거와 출처가 포함된 리포트 작성
→ 리포트 저장
→ 저장된 리포트 목록 조회·불러오기·삭제
```

## 구현

구현 명세는 `SPEC.md`에 있다. 핵심 설계 원칙은 **OpenAlex가 논문 데이터의 원천이고 이 서버의 데이터베이스는 원천이 아니라는 것**이다. 논문 정보는 언제든 다시 가져올 수 있으므로 복사해두지 않고, 이 서버에만 존재하는 리포트를 주 저장 대상으로 삼는다.

MCP Server 본체는 세 파일이다.

| 파일 | 역할 |
| --- | --- |
| `server.py` | MCP Server 선언, Tool 정의, `stdio` 구동 |
| `openalex.py` | OpenAlex 검색과 조회, 식별자 정규화, 초록 복원 |
| `storage.py` | SQLite 스키마와 리포트·참고 논문 영속성 |

저장된 리포트를 브라우저에서 읽기 위한 뷰어가 따로 있다. MCP Server와는 별개로 동작하며, `research.db`를 함께 바라볼 뿐 서로를 호출하지 않는다.

| 파일 | 역할 |
| --- | --- |
| `api.py` | 뷰어에 리포트를 공급하는 JSON API. 조회는 `storage.py`를 그대로 사용한다 |
| `web/` | React 화면. 목록과 상세 페이지 |
| `web/vite.config.js` | 개발 서버 포트(3000)와 `/api` 프록시 설정 |
| `web/src/ReportList.jsx` | 리포트 목록. 제목을 누르면 상세로 이동한다 |
| `web/src/ReportDetail.jsx` | 리포트 본문과 출처 논문 |
| `web/src/Markdown.jsx` | 본문의 제목·목록·굵은 글씨 렌더링 |

## 준비

Python 3.10 이상이 필요하다.

먼저 Python 버전을 확인한다. 3.10보다 낮다면 설치된 Python 3.10 이상의 실행 명령을 사용한다.

```bash
python3 --version
```

Windows PowerShell:

```powershell
python --version
```

macOS와 Linux:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

Windows PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

## MCP Server 실행

```bash
python server.py
```

Windows PowerShell:

```powershell
.\.venv\Scripts\python.exe server.py
```

MCP Host는 위 명령으로 Server를 실행하고 표준 입력과 표준 출력을 통해 통신한다.

## 제공 Tool

검색과 분석 (OpenAlex 조회, 저장하지 않음)

```text
search_papers      검색어와 연도·오픈액세스·정렬 조건으로 논문을 찾는다
get_paper_detail   논문 한 편을 초록까지 가져온다
compare_papers     2~5편을 같은 항목으로 정렬하고 공통 주제·저자를 계산한다
```

참고 논문 (식별자와 메모만 기록)

```text
save_reference     식별자 실재를 확인한 뒤 메모와 함께 기록한다
list_references    기록된 참고 논문을 반환한다
delete_reference   기록을 삭제한다
```

리포트 (주 저장 대상)

```text
save_report        본문과 출처 참고 논문을 함께 저장한다
list_reports       본문을 제외한 목록을 반환한다
get_report         본문과 출처를 불러온다
delete_report      리포트를 삭제한다
```

리포트와 참고 논문 기록은 저장소 루트의 `research.db`에 보존된다.

## 리포트 뷰어

저장된 리포트를 브라우저에서 목록으로 보고, 제목을 눌러 상세 페이지에서 본문을 읽는 화면이다. **읽기 전용이다.** 리포트를 만드는 것은 MCP Server의 `save_report`이며 뷰어에는 작성 기능이 없다.

### 구조

React는 SQLite를 직접 읽을 수 없으므로 파이썬 API가 사이에 선다. 서버가 두 개 필요한 이유다.

```text
브라우저                Vite 개발 서버            파이썬 API            SQLite
localhost:3000  ──▶  web/ (React)  ──프록시──▶  api.py (8000)  ──▶  research.db
                                   /api 요청만                        ▲
                                                                      │
                     MCP Server (server.py, stdio) ───저장───────────┘
```

- Vite 개발 서버(3000)가 화면을 제공하고, `/api`로 시작하는 요청만 파이썬 API(8000)로 넘긴다. 프록시 설정은 `web/vite.config.js`에 있다.
- 브라우저는 항상 3000만 바라보므로 CORS 설정이 필요 없다.
- 두 서버 모두 `127.0.0.1`에만 바인딩되어 외부에서 접근할 수 없다.
- MCP Server와 뷰어는 서로를 호출하지 않는다. `research.db`를 함께 바라보는 관계다. 그래서 MCP Server로 리포트를 저장한 뒤 브라우저를 새로고침하면 목록에 바로 나타난다.

API가 제공하는 경로는 두 개다.

```text
GET /api/reports        목록 (본문 제외)
GET /api/reports/<id>   본문과 출처 논문
```

### 준비

Node.js가 필요하다. 처음 한 번만 의존성을 설치한다.

```bash
cd web
npm install
```

### 실행

터미널 두 개에서 각각 실행한다.

```bash
python api.py
```

```bash
cd web
npm run dev
```

Windows PowerShell에서는 API를 이렇게 실행한다.

```powershell
.\.venv\Scripts\python.exe api.py
```

그 다음 브라우저에서 http://localhost:3000 을 연다.

API를 띄우지 않고 화면만 열면 목록 자리에 "목록을 불러오지 못했습니다"가 표시된다. `python api.py`가 실행 중인지 확인한다.

## OpenAlex API 키

OpenAlex는 2026년 2월부터 사용량 과금제로 바뀌었다. 무료 키에 하루 $1의 사용량이 주어지며, 소진되면 UTC 자정까지 HTTP 429를 반환한다. 키 없이는 하루 몇 건도 검색하기 어렵다.

작업별 단가가 다르다. 검색(`search_papers`)은 1,000건당 $1이고, ID나 DOI로 한 건을 가져오는 요청(`get_paper_detail`, `compare_papers`, `save_reference`)은 사실상 무료다.

저장소 루트에 `.env` 파일을 만들고 키를 적으면 서버가 시작할 때 읽는다. 이 파일은 `.gitignore`에 의해 커밋되지 않는다.

```text
OPENALEX_API_KEY=발급받은_키
```

이미 설정된 환경변수가 있으면 그 값이 우선한다. MCP 호스트가 서버를 별도 프로세스로 띄우면서 환경변수를 걸러 전달하는 경우가 있어, 셸에서 설정한 값이 서버까지 닿지 않을 수 있다. `.env`를 쓰면 그 문제를 겪지 않는다.

## 프로젝트 스킬

저장소를 내려받아 프로젝트 루트에서 LLM 애플리케이션을 실행하면 `.claude/skills`의 스킬을 사용할 수 있다.

```text
/interview 구현할 기능의 요구사항을 명세로 정리
/code-review 현재 변경에서 수정이 필요한 문제만 검토
```
