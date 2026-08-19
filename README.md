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

## 웹 앱 빌드

Server가 리포트 뷰어를 함께 서빙한다. 처음 한 번은 빌드가 필요하다.

```bash
cd web
npm install
npm run build
```

Node 18 이상이 필요하다. 빌드 산출물이 없으면 Server는 안내 문구와 함께 404를 반환한다.

## Server 실행

```bash
python server.py
```

Windows PowerShell:

```powershell
.\.venv\Scripts\python.exe server.py
```

Server는 한 프로세스에서 세 가지를 서빙하며 종료할 때까지 상주한다.

```text
http://127.0.0.1:8765/        리포트 뷰어
http://127.0.0.1:8765/api/    REST API
http://127.0.0.1:8765/mcp     MCP
```

포트를 바꾸려면 실행 환경의 `RESEARCH_HTTP_PORT` 값을 지정한다. `127.0.0.1`에만 바인딩하므로 다른 기기에서는 접근할 수 없다.

## 리포트 뷰어

브라우저에서 `http://127.0.0.1:8765`를 열면 저장된 리포트 목록이 보이고, 항목을 누르면 상세 페이지로 이동해 본문과 참고문헌을 확인할 수 있다. 본문은 Markdown으로 렌더링되며 표·목록·인용문·코드를 그대로 보여준다. 참고문헌은 저장된 인용 시점 정보를 보여주며 OpenAlex 링크로 연결된다.

조회 전용이다. 리포트 생성·수정·삭제는 MCP Tool로만 할 수 있다.

프런트엔드를 고칠 때는 개발 서버를 쓴다. `/api` 요청은 상주 서버로 프록시된다.

```bash
cd web
npm run dev
```

## MCP Host 등록

저장소 루트의 `.mcp.json`에 Server가 등록되어 있다. Claude Code는 실행한 디렉터리를 기준으로 설정을 찾으므로 **저장소 루트에서 세션을 열어야** 인식된다.

Server가 상주 방식이라 **먼저 `python server.py`로 띄워두어야 한다.** 꺼져 있으면 Claude 세션에서 Tool이 보이지 않는다.

```bash
cd etri-capstone
claude
```

처음 실행하면 `.mcp.json`의 Server를 신뢰할지 묻는다. 저장소에서 온 설정을 임의로 실행하지 않기 위한 확인 절차이며, 승인하면 이후 세션에서는 묻지 않는다.

등록 상태는 다음 명령으로 확인한다.

```bash
claude mcp list
```

`.mcp.json`은 상주 중인 Server의 주소를 가리킨다. API 키는 `.env`에서 읽으므로 `.mcp.json`에 넣지 않는다.

## 제공 Tool

### 논문 검색

```text
search_papers_by_title    논문명으로 검색, 후보 목록 반환
get_papers_by_id          식별자로 서지와 초록 조회
get_paper_fulltext        OA 논문의 전문을 절 단위로 조회
```

`search_papers_by_title`은 제목·저자·연도에 더해 피인용수와 유형(`article`, `preprint`, `conference-paper`)을 반환한다. 초록은 담지 않아 응답이 가볍다.

두 Tool은 논문 식별자를 `W2741809807` 형태로 통일해 반환한다. 검색으로 얻은 식별자를 그대로 상세 조회나 리포트 저장에 넘길 수 있다.

`get_paper_fulltext`는 OA로 공개된 논문의 전문을 읽는다. `section`을 생략하면 절 목록만, 지정하면 그 절의 본문만 돌려준다. 전문은 초록의 수십 배 분량이라 필요한 절만 골라 읽는 구조다. arXiv 논문은 ar5iv의 구조를 그대로 쓰고(`outline_source: structured`), 그 외 PDF는 절 제목을 추정하므로(`heuristic`) 경계가 어긋날 수 있다. 취득할 수 없으면 에러가 아니라 `available: false`와 사유를 돌려준다. 전문은 저장하지 않는다.

`get_papers_by_id`는 초록까지 포함한 서지를 돌려준다. 저장된 리포트의 참고문헌을 다시 비교할 때도 같은 Tool을 쓴다. 조회되지 않은 식별자는 에러가 아니라 `missing`에 담기므로, 돌아온 목록이 요청한 전부인지 확인할 수 있다. 한 번에 50편까지 조회한다.

OpenAlex API 키가 있다면 `OPENALEX_API_KEY` 값으로 전달한다. 기본적인 검색은 API 키 없이도 실행할 수 있다.

키는 저장소 루트의 `.env`에 적어두면 Server 기동 시 자동으로 읽는다. `.env`는 `.gitignore`에 포함되어 있어 커밋되지 않는다.

```text
OPENALEX_API_KEY=발급받은_키
```

실행 환경이 같은 이름의 환경변수를 이미 넘겨준 경우에는 그쪽이 우선한다. MCP Host 설정에서 직접 넘기고 싶다면 `.env` 없이 그렇게 해도 된다.

### 리포트 저장소

```text
save_report              리포트를 참고문헌·태그와 함께 저장
list_reports             목록 조회, 상태와 태그로 필터
get_report               본문·참고문헌·태그까지 전부 불러오기
update_report            부분 수정, 직전 판은 자동 보관
delete_report            삭제, 참고문헌·태그·이력이 함께 사라짐
list_report_revisions    개정 이력 목록 조회
get_report_revision      특정 버전의 본문 확인
restore_report_revision  이전 버전으로 되돌리기
```

되돌리기 전에 `get_report_revision`으로 그 버전의 본문을 먼저 확인할 수 있다. 조회는 리포트를 바꾸지 않는다.

제목·본문·참고문헌 중 하나라도 바뀌면 직전 판이 개정 이력에 보관되고 `version`이 1 오른다. 연구 질문·태그·상태만 바꾸면 `version`은 오르지 않는다. 되돌리기도 하나의 개정으로 기록되므로 되돌린 뒤 다시 앞으로 돌아갈 수 있다.

참고문헌은 OpenAlex 식별자와 인용 시점의 제목·발행 연도만 보관한다. 초록이나 피인용수처럼 변하는 값은 저장하지 않고 필요할 때 OpenAlex에서 조회한다.

## 데이터 보존

리포트는 저장소 루트의 `reports.db`에 SQLite로 저장된다. Server를 처음 실행할 때 파일과 테이블이 만들어지고 이후 실행에서는 기존 데이터를 그대로 사용한다. 경로를 바꾸려면 실행 환경의 `RESEARCH_DB_PATH` 값을 지정한다.

스키마와 Tool 계약은 `SPEC.md`에 정리되어 있다.

## 프로젝트 스킬

저장소를 내려받아 프로젝트 루트에서 LLM 애플리케이션을 실행하면 `.claude/skills`의 스킬을 사용할 수 있다.

```text
/interview 구현할 기능의 요구사항을 명세로 정리
/code-review 현재 변경에서 수정이 필요한 문제만 검토
```
