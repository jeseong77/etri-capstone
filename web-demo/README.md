# web-demo

capstone MCP 서버(`server.py`, `SPEC.md`)와는 별개인 데모 프로젝트다. 같은 기능
(OpenAlex 논문 검색, 논문/리포트 저장·조회·삭제)을 MCP Tool 대신 React 웹 UI로
확인해 보기 위한 것으로, capstone 제출 산출물에는 포함되지 않는다. 저장 데이터도
`web-demo/backend/demo.db`에 별도로 쌓이며 capstone의 `capstone.db`와는 무관하다.

## 구조

```text
web-demo/
  backend/   FastAPI REST API (포트 8000)
  frontend/  React(Vite) 프론트엔드 (포트 3000)
```

## 실행

### 백엔드

```powershell
cd web-demo/backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn main:app --reload --port 8000
```

### 프론트엔드

```powershell
cd web-demo/frontend
npm install
npm run dev
```

브라우저에서 `http://localhost:3000`을 열면 확인할 수 있다. 프론트엔드는
`http://localhost:8000`의 백엔드 API를 호출하므로 두 서버를 모두 띄워야 한다.
