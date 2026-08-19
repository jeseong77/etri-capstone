import { useState } from "react";
import { searchPapers, savePaper } from "../api.js";

function PaperSearch({ savedIds, onPaperSaved }) {
  const [title, setTitle] = useState("");
  const [limit, setLimit] = useState(5);
  const [results, setResults] = useState([]);
  const [error, setError] = useState(null);
  const [loading, setLoading] = useState(false);

  async function handleSearch(event) {
    event.preventDefault();
    if (!title.trim()) {
      return;
    }

    setLoading(true);
    setError(null);
    try {
      const data = await searchPapers(title.trim(), limit);
      if (data.error) {
        setError(data.error);
        setResults([]);
      } else {
        setResults(data.papers);
      }
    } catch (err) {
      setError(err.message);
      setResults([]);
    } finally {
      setLoading(false);
    }
  }

  async function handleSave(paper) {
    await savePaper(paper);
    onPaperSaved();
  }

  return (
    <section>
      <h2>논문 검색</h2>
      <form onSubmit={handleSearch}>
        <input
          type="text"
          value={title}
          onChange={(event) => setTitle(event.target.value)}
          placeholder="검색할 논문명을 입력하세요"
        />
        <input
          type="number"
          min={1}
          max={10}
          value={limit}
          onChange={(event) => setLimit(Number(event.target.value))}
        />
        <button type="submit" disabled={loading}>
          {loading ? "검색 중..." : "검색"}
        </button>
      </form>

      {error && <p className="error">{error}</p>}

      <ul className="paper-list">
        {results.map((paper) => (
          <li key={paper.openalex_id}>
            <div className="paper-title">{paper.title}</div>
            <div className="paper-meta">
              {paper.publication_year ?? "연도 미상"} · {(paper.authors || []).join(", ") || "저자 미상"} ·
              피인용 {paper.cited_by_count ?? 0}회
            </div>
            {paper.abstract && <p className="paper-abstract">{paper.abstract}</p>}
            <button
              type="button"
              disabled={savedIds.has(paper.openalex_id)}
              onClick={() => handleSave(paper)}
            >
              {savedIds.has(paper.openalex_id) ? "저장됨" : "저장"}
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}

export default PaperSearch;
