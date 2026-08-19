import { useEffect, useState } from "react";
import { Link } from "react-router-dom";

export default function ReportList() {
  const [reports, setReports] = useState(null);
  const [error, setError] = useState(null);

  useEffect(() => {
    fetch("/api/reports")
      .then((response) => {
        if (!response.ok) {
          throw new Error(`API가 ${response.status}를 반환했습니다.`);
        }
        return response.json();
      })
      .then((data) => setReports(data.reports))
      .catch((cause) => setError(cause.message));
  }, []);

  if (error) {
    return (
      <main>
        <header>
          <h1>저장된 리포트</h1>
        </header>
        <p className="empty">
          목록을 불러오지 못했습니다: {error}
          <br />
          파이썬 API가 떠 있는지 확인해 주세요 (<code>python api.py</code>).
        </p>
      </main>
    );
  }

  if (reports === null) {
    return (
      <main>
        <header>
          <h1>저장된 리포트</h1>
        </header>
        <p className="empty">불러오는 중…</p>
      </main>
    );
  }

  return (
    <main>
      <header>
        <h1>저장된 리포트</h1>
        <p className="sub">{reports.length}건 · research.db</p>
      </header>

      {reports.length === 0 ? (
        <p className="empty">
          저장된 리포트가 없습니다. MCP 서버의 save_report로 리포트를 저장하면
          여기에 나타납니다.
        </p>
      ) : (
        <ul className="reports">
          {reports.map((report) => (
            <li key={report.report_id}>
              <Link to={`/reports/${report.report_id}`}>
                <span className="title">{report.title}</span>
                <span className="meta">
                  {report.created_at} · 출처 {report.reference_count}건
                </span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </main>
  );
}
