import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";

import { fetchReport } from "./api.js";

export default function ReportDetail() {
  const { reportId } = useParams();
  const [report, setReport] = useState(null);
  const [error, setError] = useState(null);

  useEffect(() => {
    setReport(null);
    setError(null);
    fetchReport(reportId)
      .then(setReport)
      .catch((cause) => setError(cause.message));
  }, [reportId]);

  if (error) {
    return (
      <main className="page">
        <Link to="/" className="back">목록으로</Link>
        <p className="notice error">{error}</p>
      </main>
    );
  }
  if (report === null) {
    return <p className="notice">불러오는 중입니다.</p>;
  }

  return (
    <main className="page">
      <Link to="/" className="back">목록으로</Link>

      <header className="page-header">
        <h1>{report.title}</h1>
        <div className="meta">
          <span className={`status status-${report.status}`}>{report.status}</span>
          <span>v{report.version}</span>
          <span>{report.updated_at}</span>
          {report.tags.map((tag) => (
            <span key={tag} className="tag">
              {tag}
            </span>
          ))}
        </div>
      </header>

      {report.research_question && (
        <section className="block">
          <h3>연구 질문</h3>
          <p>{report.research_question}</p>
        </section>
      )}

      <section className="block">
        <h3>본문</h3>
        <pre className="content">{report.content}</pre>
      </section>

      <section className="block">
        <h3>참고문헌 {report.papers.length}건</h3>
        {report.papers.length === 0 ? (
          <p className="notice">참고문헌이 없습니다.</p>
        ) : (
          <ol className="papers">
            {report.papers.map((paper) => (
              <li key={paper.openalex_id}>
                <a href={paper.openalex_url} target="_blank" rel="noreferrer">
                  {paper.cited_title}
                </a>
                {paper.cited_year && <span className="year"> ({paper.cited_year})</span>}
              </li>
            ))}
          </ol>
        )}
      </section>
    </main>
  );
}
