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

## 참고 구현

이 저장소에는 Python으로 실행하는 가장 기본적인 MCP Server가 포함되어 있다.

참고 Tool은 입력받은 논문명을 OpenAlex에서 검색하고, 검색된 논문의 제목·발행 연도·저자·DOI·OpenAlex 주소를 반환한다. 이 코드는 MCP Server의 선언, Tool 등록, OpenAlex 요청과 `stdio` 구동 구조를 확인하기 위한 참고 구현이다.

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

```text
search_papers_by_title
```

입력한 논문명을 OpenAlex에서 검색하고 관련 논문 목록을 반환한다.

OpenAlex API 키가 있다면 실행 환경의 `OPENALEX_API_KEY` 값으로 전달할 수 있다. 기본적인 검색은 API 키 없이도 실행할 수 있다.

## 저장된 리포트 확인 (웹 뷰어)

MCP Server는 `stdio`로만 통신하므로 브라우저가 직접 호출할 수 없다. `web_server.py`가 `storage.py`를 재사용해 조회 API와 React 화면을 함께 제공한다.

```powershell
.\.venv\Scripts\python.exe web_server.py
```

`http://localhost:3000` 에서 저장된 리포트가 최신순 목록으로 보이고, 항목을 누르면 상세 화면(`#/reports/{id}`)으로 이동한다.

상세 화면은 본문을 그대로 쏟아내지 않고 다음 순서로 보여 준다.

```text
개요     문제의 원인 · 해결 방법 (본문 섹션에서 추출)
본문 요약 섹션별 요약 한 줄 — 누르면 해당 섹션으로 이동
본문     마크다운을 섹션 단위 카드로 렌더링
참고 논문 저자·연도·원문 링크
```

개요는 본문 마크다운의 `##` 섹션 제목을 키워드로 매칭해 뽑는다.

```text
문제의 원인  원인 · 문제 · 배경 · 동기 · 과제 · 출발
해결 방법    해결 · 방법 · 해석 · 결론 · 제안 · 대안
본문 요약    요약 · 개요 · 정리
```

`문제의 원인`과 `해결 방법`은 매칭되는 섹션이 없으면 "찾지 못했습니다"라고 표시된다. `본문 요약`은 매칭되는 섹션이 없으면 섹션마다 요약 한 줄을 모아 다이제스트를 만들고, `##` 섹션이 아예 없으면 도입부 문단으로 대신한다.

섹션 요약 한 줄은 첫 문장을 쓰되, 첫 문장이 25자보다 짧으면(번호나 약어에서 끊긴 경우) 문단을 그대로 쓰고, 표만 있는 섹션은 표 머리글을 쓴다.

```text
web/index.html  화면 뼈대와 스타일, React·marked CDN 로딩
web/app.jsx     목록·상세 컴포넌트, 해시 라우팅, 본문 섹션 분석
web_server.py   GET /api/reports, GET /api/reports/{id}
```

빌드 도구 없이 React UMD 빌드와 브라우저 Babel을 사용하므로 Node.js 설치가 필요 없다. 대신 최초 로딩 시 CDN 접속이 필요하다.

## 프로젝트 스킬

저장소를 내려받아 프로젝트 루트에서 LLM 애플리케이션을 실행하면 `.claude/skills`의 스킬을 사용할 수 있다.

```text
/interview 구현할 기능의 요구사항을 명세로 정리
/code-review 현재 변경에서 수정이 필요한 문제만 검토
```
