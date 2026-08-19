import { useEffect, useState, useMemo } from "react";
import PaperSearch from "./components/PaperSearch.jsx";
import SavedPapers from "./components/SavedPapers.jsx";
import ReportForm from "./components/ReportForm.jsx";
import SavedReports from "./components/SavedReports.jsx";
import { listPapers, listReports } from "./api.js";

function App() {
  const [papers, setPapers] = useState([]);
  const [reports, setReports] = useState([]);

  async function refreshPapers() {
    const data = await listPapers();
    setPapers(data.papers);
  }

  async function refreshReports() {
    const data = await listReports();
    setReports(data.reports);
  }

  useEffect(() => {
    refreshPapers();
    refreshReports();
  }, []);

  const savedIds = useMemo(
    () => new Set(papers.map((paper) => paper.openalex_id)),
    [papers]
  );

  return (
    <main>
      <h1>OpenAlex 연구 지원 데모</h1>
      <p className="subtitle">
        capstone MCP 서버(server.py)와 별개인 React + FastAPI 데모 프로젝트입니다.
      </p>

      <PaperSearch savedIds={savedIds} onPaperSaved={refreshPapers} />
      <SavedPapers papers={papers} onChanged={refreshPapers} />
      <ReportForm onReportSaved={refreshReports} />
      <SavedReports reports={reports} onChanged={refreshReports} />
    </main>
  );
}

export default App;
