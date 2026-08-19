/* 저장된 연구 리포트를 보는 화면.
 *
 * 자료는 web_api.py 가 내주는 /api 주소에서 받아온다. 그 서버는 MCP 서버와
 * 같은 SQLite 파일을 읽으므로, MCP Tool 로 저장한 리포트가 여기 바로 보인다.
 *
 * 주소는 # 뒤에 붙인다. #/reports/3 을 그대로 북마크할 수 있다.
 */
const { useCallback, useEffect, useRef, useState } = React;

/* ---------- 자료 주고받기 ---------- */

async function getJson(path) {
  const response = await fetch(path);
  const data = await response.json();
  if (!response.ok || data.error) {
    throw new Error(data.error || "서버가 " + response.status + " 를 돌려주었습니다.");
  }
  return data;
}

/** 자료를 바꾸는 요청. Content-Type 을 붙여야 서버가 이 화면에서 온 것으로 인정한다. */
async function postJson(path, body) {
  const response = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body || {}),
  });
  const data = await response.json();
  if (!response.ok || data.error) {
    throw new Error(data.error || "서버가 " + response.status + " 를 돌려주었습니다.");
  }
  return data;
}

/** 주소의 # 뒤를 읽어 지금 어느 화면인지 정한다. */
function readRoute() {
  const match = /^#\/reports\/(\d+)$/.exec(window.location.hash);
  return match ? { name: "detail", reportId: Number(match[1]) } : { name: "list" };
}

function useRoute() {
  const [route, setRoute] = useState(readRoute);
  useEffect(() => {
    const onChange = () => setRoute(readRoute());
    window.addEventListener("hashchange", onChange);
    return () => window.removeEventListener("hashchange", onChange);
  }, []);
  return route;
}

function go(hash) {
  window.location.hash = hash;
  window.scrollTo(0, 0);
}

/* ---------- 값 다듬기 ---------- */

const DASH = "—";

function num(value) {
  return value === null || value === undefined ? DASH : value.toLocaleString("ko-KR");
}

function day(value) {
  return value ? String(value).slice(0, 10) : DASH;
}

function minute(value) {
  return value ? String(value).slice(0, 16).replace("T", " ") : DASH;
}

/* ---------- 그림 ---------- */

function IconChevron() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <path d="M9 6l6 6-6 6" stroke="currentColor" strokeWidth="1.6"
            strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

function IconBack() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <path d="M15 18l-6-6 6-6" stroke="currentColor" strokeWidth="1.6"
            strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

function IconPencil() {
  return (
    <svg width="15" height="15" viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <path d="M4 20h4l10-10-4-4L4 16v4z" stroke="currentColor" strokeWidth="1.6"
            strokeLinecap="round" strokeLinejoin="round" />
      <path d="M13.5 6.5l4 4" stroke="currentColor" strokeWidth="1.6"
            strokeLinecap="round" />
    </svg>
  );
}

function IconRefresh() {
  return (
    <svg width="15" height="15" viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <path d="M20 12a8 8 0 1 1-2.3-5.6" stroke="currentColor" strokeWidth="1.6"
            strokeLinecap="round" />
      <path d="M20 4v4h-4" stroke="currentColor" strokeWidth="1.6"
            strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

/* ---------- 공통 조각 ---------- */

function Keywords({ words }) {
  if (!words || words.length === 0) return null;
  return (
    <ul className="keywords">
      {words.map((word) => (
        <li key={word}>{word}</li>
      ))}
    </ul>
  );
}

function Loading({ what }) {
  return <div className="state">{what}을 불러오고 있습니다…</div>;
}

function Failed({ message }) {
  return (
    <div className="state">
      <h2>불러오지 못했습니다</h2>
      <p>{message}</p>
      <p>
        서버가 켜져 있는지 확인해 주세요: <code>python web_api.py</code>
      </p>
    </div>
  );
}

function Empty() {
  return (
    <div className="state">
      <h2>아직 저장된 리포트가 없습니다</h2>
      <p>
        MCP Tool <code>save_report</code> 로 리포트를 저장하면 여기 나타납니다.
      </p>
    </div>
  );
}

/* ---------- 목록 화면 ---------- */

function ReportList() {
  const [state, setState] = useState({ status: "loading" });

  useEffect(() => {
    let alive = true;
    Promise.all([
      getJson("/api/reports"),
      getJson("/api/papers"),
      getJson("/api/comparisons"),
    ])
      .then(([reports, papers, comparisons]) => {
        if (alive) setState({ status: "ready", reports, papers, comparisons });
      })
      .catch((error) => {
        if (alive) setState({ status: "failed", message: error.message });
      });
    return () => {
      alive = false;
    };
  }, []);

  if (state.status === "loading") return <Loading what="리포트 목록" />;
  if (state.status === "failed") return <Failed message={state.message} />;

  const { reports, papers, comparisons } = state;

  return (
    <React.Fragment>
      <header className="masthead">
        <h1>연구 리포트</h1>
        <div className="counts">
          <span>리포트 <b>{num(reports.total)}</b></span>
          <span>논문 <b>{num(papers.total)}</b></span>
          <span>비교 <b>{num(comparisons.total)}</b></span>
        </div>
      </header>

      {reports.reports.length === 0 ? (
        <Empty />
      ) : (
        <div className="rows">
          {reports.reports.map((report) => (
            <button
              key={report.report_id}
              className="row"
              onClick={() => go("#/reports/" + report.report_id)}
            >
              <span>
                <span className="title">{report.title}</span>
                <span className="meta">
                  <span>작성 {day(report.created_at)}</span>
                  {report.updated_at ? <span>수정 {day(report.updated_at)}</span> : null}
                  <span>참고 논문 {num(report.paper_count)}건</span>
                </span>
                <Keywords words={report.keywords} />
              </span>
              <span className="go">
                <IconChevron />
              </span>
            </button>
          ))}
        </div>
      )}
    </React.Fragment>
  );
}

/* ---------- 상세 화면의 조각들 ---------- */

/** 제목을 그 자리에서 고친다. 저장하면 서버가 돌려준 리포트로 갈아 끼운다. */
function TitleEditor({ report, onSaved }) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(report.title);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const inputRef = useRef(null);

  useEffect(() => {
    if (editing && inputRef.current) inputRef.current.focus();
  }, [editing]);

  const start = () => {
    setDraft(report.title);
    setError(null);
    setEditing(true);
  };

  const cancel = () => {
    setEditing(false);
    setError(null);
  };

  const save = async () => {
    const title = draft.trim();
    if (!title || title === report.title) {
      cancel();
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const fresh = await postJson("/api/reports/" + report.id + "/title", { title });
      onSaved(fresh);
      setEditing(false);
    } catch (problem) {
      setError(problem.message);
    } finally {
      setBusy(false);
    }
  };

  if (!editing) {
    return (
      <div className="title-line">
        <h1 className="doc-title">{report.title}</h1>
        <button className="ghost" onClick={start} title="제목 수정">
          <IconPencil /> 제목 수정
        </button>
      </div>
    );
  }

  return (
    <div className="title-edit">
      <input
        ref={inputRef}
        value={draft}
        disabled={busy}
        maxLength={300}
        onChange={(event) => setDraft(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === "Enter") save();
          if (event.key === "Escape") cancel();
        }}
        aria-label="리포트 제목"
      />
      <div className="title-edit-actions">
        <button className="primary" onClick={save} disabled={busy}>
          {busy ? "저장 중…" : "저장"}
        </button>
        <button className="ghost" onClick={cancel} disabled={busy}>
          취소
        </button>
      </div>
      {error ? <p className="inline-error">{error}</p> : null}
    </div>
  );
}

/** 참고 논문의 지표를 출처에서 다시 받아온다. */
function RefreshButton({ reportId, onRefreshed }) {
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState(null);
  const [error, setError] = useState(null);

  const run = async () => {
    setBusy(true);
    setError(null);
    setResult(null);
    try {
      const fresh = await postJson("/api/reports/" + reportId + "/refresh");
      onRefreshed(fresh);
      setResult(fresh.refresh);
    } catch (problem) {
      setError(problem.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <React.Fragment>
      <button className="ghost" onClick={run} disabled={busy} title="지표 다시 받기">
        <IconRefresh /> {busy ? "새로 받는 중…" : "지표 새로 받기"}
      </button>
      {result ? (
        <p className="inline-note">
          {result.updated}건을 새로 받았습니다.
          {result.failed.length > 0
            ? " " + result.failed.length + "건은 실패했습니다: " +
              result.failed.map((f) => f.reason).join(" / ")
            : ""}
        </p>
      ) : null}
      {error ? <p className="inline-error">{error}</p> : null}
    </React.Fragment>
  );
}

function PaperTable({ papers }) {
  return (
    <div className="table-scroll">
      <table>
        <thead>
          <tr>
            <th>논문</th>
            <th className="num">연도</th>
            <th className="nowrap">유형</th>
            <th>게재처</th>
            <th className="num">인용수</th>
            <th className="num">FWCI</th>
            <th className="nowrap">출처</th>
            <th className="nowrap">조회 시각</th>
          </tr>
        </thead>
        <tbody>
          {papers.map((paper) => {
            const link = paper.doi || paper.landing_page_url;
            return (
              <tr key={paper.id}>
                <th scope="row">
                  {link ? <a href={link}>{paper.title}</a> : paper.title}
                </th>
                <td className="num">{paper.publication_year || DASH}</td>
                <td className="nowrap">{paper.type || DASH}</td>
                <td className="venue">{paper.venue || DASH}</td>
                <td className="num">{num(paper.cited_by_count)}</td>
                <td className="num">
                  {paper.fwci === null || paper.fwci === undefined
                    ? DASH
                    : paper.fwci.toFixed(1)}
                </td>
                <td className="nowrap">
                  <span className="tag">{paper.source}</span>
                </td>
                <td className="muted nowrap">{minute(paper.fetched_at)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function PaperNotes({ papers }) {
  return (
    <dl className="notes">
      {papers.map((paper) => (
        <React.Fragment key={paper.id}>
          <dt>{paper.title}</dt>
          {paper.main_topic ? (
            <dd className="topic">주제: {paper.main_topic}</dd>
          ) : null}
          {paper.contribution ? <dd>{paper.contribution}</dd> : null}
          {!paper.main_topic && !paper.contribution ? (
            <dd className="missing">
              아직 요약하지 않았다. summarize_paper 또는 annotate_paper로 채울 수 있다.
            </dd>
          ) : null}
        </React.Fragment>
      ))}
    </dl>
  );
}

/* ---------- 상세 화면 ---------- */

function ReportDetail({ reportId }) {
  const [state, setState] = useState({ status: "loading" });

  useEffect(() => {
    let alive = true;
    setState({ status: "loading" });
    getJson("/api/reports/" + reportId)
      .then((report) => alive && setState({ status: "ready", report }))
      .catch((error) => alive && setState({ status: "failed", message: error.message }));
    return () => {
      alive = false;
    };
  }, [reportId]);

  const back = useCallback(() => go("#/"), []);
  const replace = useCallback(
    (report) => setState({ status: "ready", report }),
    []
  );

  if (state.status === "loading") return <Loading what="리포트" />;
  if (state.status === "failed") {
    return (
      <React.Fragment>
        <button className="backlink" onClick={back}>
          <IconBack /> 목록으로
        </button>
        <Failed message={state.message} />
      </React.Fragment>
    );
  }

  const { report } = state;
  const papers = report.papers || [];

  return (
    <React.Fragment>
      <button className="backlink" onClick={back}>
        <IconBack /> 목록으로
      </button>

      <TitleEditor report={report} onSaved={replace} />

      <div className="doc-meta">
        <span>작성 {day(report.created_at)}</span>
        {report.updated_at ? <span>수정 {day(report.updated_at)}</span> : null}
        <span>참고 논문 {num(papers.length)}건</span>
        <RefreshButton reportId={report.id} onRefreshed={replace} />
      </div>

      <Keywords words={report.keywords} />

      {/* 본문 HTML은 서버가 report_render.md_to_html 로 만든 것이다.
          내보낸 리포트 파일과 같은 코드를 쓰므로 두 결과가 어긋나지 않는다. */}
      <div className="body" dangerouslySetInnerHTML={{ __html: report.body_html }} />

      {papers.length > 0 ? (
        <React.Fragment>
          <h2 className="section-title">인용수 비교</h2>
          <figure>
            <div dangerouslySetInnerHTML={{ __html: report.chart_svg }} />
            <figcaption>
              참고 논문 {num(papers.length)}건의 인용수. 표의 조회 시각이 기준이다.
            </figcaption>
          </figure>

          <h2 className="section-title">참고 논문</h2>
          <PaperTable papers={papers} />

          <h2 className="section-title">논문별 대표 주제와 기여</h2>
          <PaperNotes papers={papers} />
        </React.Fragment>
      ) : null}
    </React.Fragment>
  );
}

/* ---------- 앱 ---------- */

function App() {
  const route = useRoute();
  return (
    <div className="shell">
      {route.name === "detail" ? (
        <ReportDetail reportId={route.reportId} />
      ) : (
        <ReportList />
      )}
    </div>
  );
}

ReactDOM.createRoot(document.getElementById("root")).render(<App />);
