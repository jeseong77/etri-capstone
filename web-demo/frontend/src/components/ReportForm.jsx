import { useState } from "react";
import { saveReport } from "../api.js";

function ReportForm({ onReportSaved }) {
  const [title, setTitle] = useState("");
  const [content, setContent] = useState("");
  const [saving, setSaving] = useState(false);

  async function handleSubmit(event) {
    event.preventDefault();
    if (!title.trim() || !content.trim()) {
      return;
    }

    setSaving(true);
    try {
      await saveReport(title.trim(), content);
      setTitle("");
      setContent("");
      onReportSaved();
    } finally {
      setSaving(false);
    }
  }

  return (
    <section>
      <h2>리포트 작성</h2>
      <form onSubmit={handleSubmit}>
        <input
          type="text"
          value={title}
          onChange={(event) => setTitle(event.target.value)}
          placeholder="리포트 제목"
        />
        <textarea
          value={content}
          onChange={(event) => setContent(event.target.value)}
          placeholder="리포트 본문(Markdown). 참고한 논문의 제목·저자·연도·DOI를 출처로 포함하세요."
          rows={10}
        />
        <button type="submit" disabled={saving}>
          {saving ? "저장 중..." : "리포트 저장"}
        </button>
      </form>
    </section>
  );
}

export default ReportForm;
