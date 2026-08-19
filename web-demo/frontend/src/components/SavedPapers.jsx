import { deletePaper } from "../api.js";

function SavedPapers({ papers, onChanged }) {
  async function handleDelete(openalexId) {
    await deletePaper(openalexId);
    onChanged();
  }

  return (
    <section>
      <h2>저장된 논문 ({papers.length})</h2>
      <ul className="paper-list">
        {papers.map((paper) => (
          <li key={paper.openalex_id}>
            <div className="paper-title">{paper.title}</div>
            <div className="paper-meta">
              {paper.publication_year ?? "연도 미상"} · 피인용 {paper.cited_by_count ?? 0}회 · 저장일{" "}
              {paper.saved_at}
            </div>
            <button type="button" onClick={() => handleDelete(paper.openalex_id)}>
              삭제
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}

export default SavedPapers;
