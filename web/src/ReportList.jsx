import { useEffect, useState } from "react";
import { Link } from "react-router-dom";

import { fetchReports } from "./api.js";

export default function ReportList() {
  const [reports, setReports] = useState(null);
  const [error, setError] = useState(null);

  useEffect(() => {
    fetchReports()
      .then((data) => setReports(data.reports))
      .catch((cause) => setError(cause.message));
  }, []);

  if (error) {
    return <p className="notice error">{error}</p>;
  }
  if (reports === null) {
    return <p className="notice">불러오는 중입니다.</p>;
  }

  return (
    <main className="page">
      <header className="page-header">
        <h1>연구 리포트</h1>
        <p className="count">{reports.length}건</p>
      </header>

      {reports.length === 0 ? (
        <p className="notice">아직 저장된 리포트가 없습니다.</p>
      ) : (
        <ul className="report-list">
          {reports.map((report) => (
            <li key={report.id}>
              <Link to={`/reports/${report.id}`} className="report-card">
                <div className="report-card-head">
                  <h2>{report.title}</h2>
                  <span className={`status status-${report.status}`}>{report.status}</span>
                </div>
                {report.research_question && (
                  <p className="question">{report.research_question}</p>
                )}
                <div className="meta">
                  <span>v{report.version}</span>
                  <span>{report.updated_at}</span>
                  {report.tags.map((tag) => (
                    <span key={tag} className="tag">
                      {tag}
                    </span>
                  ))}
                </div>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </main>
  );
}
