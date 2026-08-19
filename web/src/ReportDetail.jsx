import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";

import Markdown from "./Markdown.jsx";

const OPENALEX_URL = "https://openalex.org/";

export default function ReportDetail() {
  const { reportId } = useParams();
  const [report, setReport] = useState(null);
  const [error, setError] = useState(null);

  useEffect(() => {
    setReport(null);
    setError(null);

    fetch(`/api/reports/${reportId}`)
      .then(async (response) => {
        const data = await response.json();
        if (!response.ok) {
          throw new Error(data.error ?? `API가 ${response.status}를 반환했습니다.`);
        }
        return data;
      })
      .then((data) => setReport(data.report))
      .catch((cause) => setError(cause.message));
  }, [reportId]);

  if (error) {
    return (
      <main>
        <Link className="back" to="/">
          ← 목록으로
        </Link>
        <p className="empty">{error}</p>
      </main>
    );
  }

  if (report === null) {
    return (
      <main>
        <Link className="back" to="/">
          ← 목록으로
        </Link>
        <p className="empty">불러오는 중…</p>
      </main>
    );
  }

  return (
    <main>
      <Link className="back" to="/">
        ← 목록으로
      </Link>

      <header>
        <h1>{report.title}</h1>
        <p className="sub">
          {report.created_at} · 리포트 #{report.report_id}
        </p>
      </header>

      <article className="content">
        <Markdown text={report.content} />
      </article>

      <section className="refs">
        <h2>출처 {report.references.length}건</h2>
        {report.references.length === 0 ? (
          <p className="empty">
            연결된 참고 논문이 없습니다. 출처로 지정된 논문이 삭제되면 이렇게 됩니다.
          </p>
        ) : (
          <ul>
            {report.references.map((reference) => (
              <li key={reference.openalex_id}>
                <a
                  href={`${OPENALEX_URL}${reference.openalex_id}`}
                  target="_blank"
                  rel="noreferrer"
                >
                  {reference.openalex_id}
                </a>
                <div className="note">{reference.note || "메모 없음"}</div>
                <div className="saved">기록 {reference.saved_at}</div>
              </li>
            ))}
          </ul>
        )}
      </section>
    </main>
  );
}
