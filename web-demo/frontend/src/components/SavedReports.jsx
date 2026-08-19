import { useState } from "react";
import { getReport, deleteReport } from "../api.js";

function SavedReports({ reports, onChanged }) {
  const [openReport, setOpenReport] = useState(null);

  async function handleView(reportId) {
    const report = await getReport(reportId);
    setOpenReport(report);
  }

  async function handleDelete(reportId, event) {
    event.stopPropagation();
    await deleteReport(reportId);
    if (openReport?.id === reportId) {
      setOpenReport(null);
    }
    onChanged();
  }

  return (
    <section>
      <h2>저장된 리포트 ({reports.length})</h2>
      <ul className="report-list">
        {reports.map((report) => (
          <li
            key={report.id}
            className="report-list-item"
            onClick={() => handleView(report.id)}
          >
            <div className="report-title">{report.title}</div>
            <div className="report-meta">
              {report.created_at} · {report.excerpt}
            </div>
            <button type="button" onClick={(event) => handleDelete(report.id, event)}>
              삭제
            </button>
          </li>
        ))}
      </ul>

      {openReport && (
        <article className="report-detail">
          <h3>{openReport.title}</h3>
          <pre>{openReport.content}</pre>
        </article>
      )}
    </section>
  );
}

export default SavedReports;
