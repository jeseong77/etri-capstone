const { useCallback, useEffect, useMemo, useState } = React;

const LIST_ROUTE = { name: "list" };
const DETAIL_HASH = /^#\/reports\/(\d+)$/;

function parseRoute(hash) {
  const matched = hash.match(DETAIL_HASH);
  return matched ? { name: "detail", reportId: Number(matched[1]) } : LIST_ROUTE;
}

/** 주소의 해시로 목록과 상세를 오간다. 브라우저 뒤로 가기가 그대로 동작한다. */
function useHashRoute() {
  const [route, setRoute] = useState(() => parseRoute(window.location.hash));

  useEffect(() => {
    const syncRoute = () => setRoute(parseRoute(window.location.hash));
    window.addEventListener("hashchange", syncRoute);
    return () => window.removeEventListener("hashchange", syncRoute);
  }, []);

  return route;
}

/** 조회 API 호출을 로딩·에러 상태와 함께 다룬다. */
function useJson(url) {
  const [state, setState] = useState({ status: "loading" });

  useEffect(() => {
    let cancelled = false;
    setState({ status: "loading" });

    fetch(url)
      .then(async (response) => {
        const payload = await response.json();
        if (!response.ok) {
          throw new Error(payload.error || `요청이 실패했습니다 (HTTP ${response.status})`);
        }
        return payload;
      })
      .then((data) => {
        if (!cancelled) {
          setState({ status: "ready", data });
        }
      })
      .catch((error) => {
        if (!cancelled) {
          setState({ status: "error", message: error.message });
        }
      });

    return () => {
      cancelled = true;
    };
  }, [url]);

  return state;
}

function formatDateTime(isoText) {
  return new Date(isoText).toLocaleString("ko-KR", {
    dateStyle: "long",
    timeStyle: "short",
  });
}

/* ── 본문 마크다운 분석 ─────────────────────────────────────────── */

const SECTION_HEADING = /^##\s+(.+)$/;
const DOCUMENT_HEADING = /^#\s+/;
const CODE_FENCE = /^\s*(?:```|~~~)/;

/** 본문을 `##` 단위 섹션으로 나눈다. 개요 추출과 본문 렌더링이 같은 결과를 쓴다. */
function parseDocument(markdown) {
  const leadLines = [];
  const sections = [];
  let current = null;
  // 코드 블록 안의 `#` 줄은 제목이 아니므로 펜스 상태를 따라간다.
  let insideCodeFence = false;

  for (const line of markdown.split("\n")) {
    if (CODE_FENCE.test(line)) {
      insideCodeFence = !insideCodeFence;
    }

    const heading = insideCodeFence ? null : line.match(SECTION_HEADING);
    if (heading) {
      current = { id: `section-${sections.length}`, title: heading[1].trim(), lines: [] };
      sections.push(current);
      continue;
    }

    if (current) {
      current.lines.push(line);
    } else if (insideCodeFence || !DOCUMENT_HEADING.test(line)) {
      // 문서 제목(`# ...`)은 화면 상단에 이미 표시하므로 본문에서 뺀다.
      leadLines.push(line);
    }
  }

  return {
    lead: leadLines.join("\n").trim(),
    sections: sections.map((section) => ({
      id: section.id,
      title: section.title,
      body: section.lines.join("\n").trim(),
    })),
  };
}

/** 개요 카드에 넣을 한 줄 텍스트를 만들기 위해 마크다운 표기를 걷어낸다. */
function plainText(markdown) {
  return markdown
    .replace(/!?\[([^\]]*)\]\([^)]*\)/g, "$1")
    .replace(/[*`>#|]/g, "")
    .replace(/^\s*(?:[-+]|\d+[.)])\s+/gm, "")
    .replace(/\s+/g, " ")
    .trim();
}

/** 표에서는 문단을 뽑을 수 없으므로 머리글을 비교 항목으로 보여 준다. */
function tableSummary(block) {
  const [headerLine] = block.split("\n");
  return headerLine
    .split("|")
    .map((cell) => cell.trim())
    .filter(Boolean)
    .join(" · ");
}

/** 섹션을 대표하는 문단을 고른다. 표만 있는 섹션은 표 머리글로 대신한다. */
function firstParagraph(body) {
  const blocks = body
    .split(/\n\s*\n/)
    .map((part) => part.trim())
    .filter(Boolean);

  const paragraph = blocks.find((block) => !block.startsWith("|"));
  if (paragraph) {
    return plainText(paragraph);
  }

  return blocks.length > 0 ? tableSummary(blocks[0]) : "";
}

// 문장이 이보다 짧게 잘리면 약어나 번호에서 끊긴 것으로 보고 문단을 그대로 쓴다.
const MIN_SENTENCE_LENGTH = 25;

function firstSentence(text) {
  const [sentence] = text.split(/(?<=[^0-9][.!?])\s+/);
  return sentence && sentence.length >= MIN_SENTENCE_LENGTH ? sentence : text;
}

function truncate(text, limit) {
  return text.length > limit ? `${text.slice(0, limit).trim()}…` : text;
}

// 리포트는 자유 형식이므로 섹션 제목의 키워드로 개요 항목을 찾는다.
const CAUSE_HEADING = /원인|문제|배경|동기|과제|출발/;
const SUMMARY_HEADING = /요약|개요|정리/;
const SOLUTION_HEADING = /해결|방법|해석|결론|제안|대안/;

function findEntry(sections, pattern, limit) {
  const section = sections.find((candidate) => pattern.test(candidate.title));
  if (!section) {
    return null;
  }

  return { section, text: truncate(firstParagraph(section.body), limit) };
}

function buildOverview(parsed) {
  const summary = findEntry(parsed.sections, SUMMARY_HEADING, 220);

  return {
    cause: findEntry(parsed.sections, CAUSE_HEADING, 220),
    solution: findEntry(parsed.sections, SOLUTION_HEADING, 220),
    // 요약 섹션이 따로 없으면 섹션마다 첫 문장을 모아 본문 다이제스트를 만든다.
    summary: summary
      ? [summary]
      : parsed.sections.map((section) => ({
          section,
          text: truncate(firstSentence(firstParagraph(section.body)), 130),
        })),
    // 소제목이 없는 리포트는 다이제스트를 만들 수 없어 도입부로 대신한다.
    summaryFallback: truncate(firstParagraph(parsed.lead), 220),
  };
}

/* ── 공통 컴포넌트 ──────────────────────────────────────────────── */

function Status({ children, isError }) {
  return <p className={isError ? "status status-error" : "status"}>{children}</p>;
}

function TopBar({ showBack, title }) {
  return (
    <header className="topbar">
      <div className="topbar-inner">
        {showBack && (
          <button
            className="topbar-back"
            onClick={() => {
              window.location.hash = "#/";
            }}
          >
            ← 목록
          </button>
        )}
        <span className="topbar-title">{title}</span>
      </div>
    </header>
  );
}

const HTML_ESCAPES = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
const SAFE_LINK_PROTOCOL = /^(?:https?:|mailto:|#)/i;

function escapeHtml(text) {
  return text.replace(/[&<>"']/g, (character) => HTML_ESCAPES[character]);
}

// 본문에는 OpenAlex에서 받은 제3자 문자열(논문 제목 등)이 LLM을 거쳐 섞여 들어온다.
// 그것이 실행 가능한 마크업이 되지 않도록, 원시 HTML은 글자 그대로 보여 주고
// 링크는 http(s)·mailto·문서 내 앵커만 남긴다.
marked.use({
  renderer: {
    html: (raw) => escapeHtml(raw),
    link(href, title, text) {
      if (!SAFE_LINK_PROTOCOL.test(href || "")) {
        return text;
      }

      const titleAttribute = title ? ` title="${escapeHtml(title)}"` : "";
      return `<a href="${escapeHtml(href)}"${titleAttribute} target="_blank" rel="noreferrer">${text}</a>`;
    },
  },
});

function Markdown({ text }) {
  const html = useMemo(() => marked.parse(text, { gfm: true }), [text]);
  return <div className="markdown" dangerouslySetInnerHTML={{ __html: html }} />;
}

function scrollToSection(sectionId) {
  const element = document.getElementById(sectionId);
  if (element) {
    element.scrollIntoView({ behavior: "smooth", block: "start" });
  }
}

/* ── 목록 화면 ──────────────────────────────────────────────────── */

function ReportListPage() {
  const state = useJson("/api/reports");

  const openReport = useCallback((reportId) => {
    window.location.hash = `#/reports/${reportId}`;
  }, []);

  return (
    <>
      <TopBar title="OpenAlex 리포트 뷰어" />
      <main className="page">
        {state.status === "loading" && <Status>리포트 목록을 불러오는 중입니다…</Status>}
        {state.status === "error" && <Status isError>{state.message}</Status>}

        {state.status === "ready" && (
          <>
            <h1 className="page-title">저장된 리포트</h1>
            <p className="page-meta">{state.data.reports.length}건 · 최신순</p>

            {state.data.reports.length === 0 ? (
              <Status>아직 저장된 리포트가 없습니다.</Status>
            ) : (
              state.data.reports.map((report, index) => (
                <button
                  key={report.report_id}
                  className="report-card"
                  onClick={() => openReport(report.report_id)}
                >
                  <span className="report-index">{index + 1}</span>
                  <span className="report-card-text">
                    <span className="report-card-title">{report.title}</span>
                    <span className="report-card-meta">
                      {formatDateTime(report.created_at)} · 참고 논문 {report.paper_count}건
                    </span>
                  </span>
                </button>
              ))
            )}
          </>
        )}
      </main>
    </>
  );
}

/* ── 상세 화면 ──────────────────────────────────────────────────── */

function OverviewCard({ label, entry }) {
  return (
    <article className="card">
      <span className="overview-label">{label}</span>
      {entry ? (
        <>
          <p className="overview-text">{entry.text}</p>
          <button className="link-button" onClick={() => scrollToSection(entry.section.id)}>
            본문의 “{entry.section.title}” 보기 →
          </button>
        </>
      ) : (
        <p className="overview-empty">본문에서 해당 내용을 찾지 못했습니다.</p>
      )}
    </article>
  );
}

function SummaryCard({ entries, fallbackText }) {
  if (entries.length === 0) {
    return (
      <article className="card summary-card">
        <span className="overview-label">본문 요약</span>
        {fallbackText ? (
          <p className="overview-text">{fallbackText}</p>
        ) : (
          <p className="overview-empty">본문에서 해당 내용을 찾지 못했습니다.</p>
        )}
      </article>
    );
  }

  return (
    <article className="card summary-card">
      <span className="overview-label">본문 요약</span>
      <ol className="digest">
        {entries.map((entry) => (
          <li className="digest-item" key={entry.section.id}>
            <button className="digest-button" onClick={() => scrollToSection(entry.section.id)}>
              <span className="digest-title">{entry.section.title}</span>
              <span className="digest-text">{entry.text}</span>
            </button>
          </li>
        ))}
      </ol>
    </article>
  );
}

function PaperItem({ paper }) {
  const link = paper.landing_page_url || paper.doi;

  return (
    <li className="paper-item">
      <div className="paper-title">{paper.title}</div>
      <div className="paper-meta">
        {paper.authors.join(", ") || "저자 정보 없음"}
        {paper.publication_year ? ` · ${paper.publication_year}` : ""}
        {link ? (
          <>
            {" · "}
            <a href={link} target="_blank" rel="noreferrer">
              원문 보기
            </a>
          </>
        ) : null}
      </div>
    </li>
  );
}

function ReportDocument({ report }) {
  const parsed = useMemo(() => parseDocument(report.content), [report.content]);
  const overview = useMemo(() => buildOverview(parsed), [parsed]);

  return (
    <>
      <h1 className="page-title">{report.title}</h1>
      <p className="page-meta">
        {formatDateTime(report.created_at)} · 참고 논문 {report.papers.length}건
      </p>

      <div className="overview-grid">
        <OverviewCard label="문제의 원인" entry={overview.cause} />
        <OverviewCard label="해결 방법" entry={overview.solution} />
      </div>
      <SummaryCard entries={overview.summary} fallbackText={overview.summaryFallback} />

      <p className="section-label">본문</p>
      {parsed.lead && (
        <section className="doc-section">
          <Markdown text={parsed.lead} />
        </section>
      )}
      {parsed.sections.map((section) => (
        <section className="doc-section" id={section.id} key={section.id}>
          <h2>{section.title}</h2>
          <Markdown text={section.body} />
        </section>
      ))}

      <p className="section-label">참고 논문 {report.papers.length}건</p>
      <ul className="paper-list">
        {report.papers.map((paper) => (
          <PaperItem key={paper.openalex_id} paper={paper} />
        ))}
      </ul>
    </>
  );
}

function ReportDetailPage({ reportId }) {
  const state = useJson(`/api/reports/${reportId}`);

  useEffect(() => {
    window.scrollTo(0, 0);
  }, [reportId]);

  return (
    <>
      <TopBar showBack title={state.status === "ready" ? state.data.title : ""} />
      <main className="page">
        {state.status === "loading" && <Status>리포트를 불러오는 중입니다…</Status>}
        {state.status === "error" && <Status isError>{state.message}</Status>}
        {state.status === "ready" && <ReportDocument report={state.data} />}
      </main>
    </>
  );
}

function App() {
  const route = useHashRoute();

  return route.name === "detail" ? (
    <ReportDetailPage reportId={route.reportId} />
  ) : (
    <ReportListPage />
  );
}

ReactDOM.createRoot(document.getElementById("root")).render(<App />);
