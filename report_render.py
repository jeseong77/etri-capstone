"""리포트를 사람이 볼 수 있는 파일로 바꾸는 층.

html은 templates/report.html 골격을 읽어 토큰만 값으로 바꿔 만든다.
서식을 코드 문자열에 섞지 않으면 디자인만 따로 고칠 수 있다.
"""
from __future__ import annotations

import html
import os
import re
from pathlib import Path
from typing import Any

TEMPLATE_PATH = Path(__file__).resolve().parent / "templates" / "report.html"
DEFAULT_EXPORT_DIR = "exports"
DASH = "—"          # 값이 없을 때 표에 넣는 줄표
ELLIPSIS = "…"

# 차트 크기. 숫자를 바꾸면 그래프 비율이 바뀐다.
BAND_HEIGHT = 34         # 막대 하나가 차지하는 줄 높이
BAR_HEIGHT = 18          # 막대 두께. 24를 넘기지 않는다.
LABEL_WIDTH = 200        # 왼쪽 제목 칸
BAR_START_X = 208
BAR_MAX_WIDTH = 330
CHART_TOP = 24
TITLE_MAX_CHARS = 30


def _esc(value: Any) -> str:
    if value is None:
        return ""
    return html.escape(str(value))


def _num(value: Any) -> str:
    if value is None:
        return DASH
    return format(value, ",")


# ---------- Markdown 부분집합을 HTML로 ----------
def _inline(text: str) -> str:
    text = html.escape(text)
    text = re.sub(r"`([^`]+)`", r"<code>\1</code>", text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"<em>\1</em>", text)
    text = re.sub(LINK_PATTERN, _link, text)
    return text


# 주소 안에 괄호가 한 겹 들어가도 끝까지 읽는다. 위키백과나 일부 DOI 주소에는
# Segmentation_(image) 처럼 괄호가 들어 있어서, 첫 닫는 괄호에서 멈추면 잘린다.
LINK_PATTERN = re.compile(r"\[([^\]]+)\]\(((?:[^()]|\([^()]*\))*)\)")

# 링크로 허용할 주소 종류. javascript: 같은 것을 그대로 두면 리포트 파일을
# 열어 본 사람이 눌렀을 때 스크립트가 실행된다.
SAFE_LINK_PREFIXES = ("http://", "https://", "mailto:", "#", "/")


def _link(match: re.Match[str]) -> str:
    label, url = match.group(1), match.group(2).strip()
    # // 로 시작하는 주소는 같은 규약으로 밖에 나가는 링크가 된다. 슬래시
    # 하나로 시작하는 같은 서버 안의 주소만 허용하고 이것은 막는다.
    if url.startswith("//"):
        return match.group(0)
    if not url.lower().startswith(SAFE_LINK_PREFIXES):
        # 허용하지 않는 주소는 링크로 만들지 않고 원래 글자를 그대로 남긴다.
        return match.group(0)
    return '<a href="%s">%s</a>' % (url, label)


def md_to_html(markdown: str) -> str:
    """Markdown 부분집합을 HTML로 바꾼다.

    Markdown에서 문단 안의 줄바꿈은 화면 폭을 넘기지 않으려고 넣은 것이다.
    그래서 한 문단으로 이어붙이고 빈 줄이 나올 때만 문단을 끊는다.
    줄마다 문단을 만들면 한 문장이 여러 도막으로 갈라진다.
    """
    out: list[str] = []
    paragraph: list[str] = []
    bullets: list[str] = []
    code: list[str] = []
    in_code = False

    def flush_paragraph() -> None:
        if paragraph:
            out.append("<p>" + _inline(" ".join(paragraph)) + "</p>")
            paragraph.clear()

    def flush_bullets() -> None:
        if bullets:
            out.append("<ul>")
            out.extend("<li>" + _inline(item) + "</li>" for item in bullets)
            out.append("</ul>")
            bullets.clear()

    for line in markdown.split("\n"):
        stripped = line.strip()

        if stripped.startswith("```"):
            if in_code:
                out.append("<pre><code>" + html.escape("\n".join(code)) + "</code></pre>")
                code.clear()
            else:
                flush_paragraph()
                flush_bullets()
            in_code = not in_code
            continue
        if in_code:
            code.append(line)
            continue

        if not stripped:
            flush_paragraph()
            flush_bullets()
            continue

        heading = re.match(r"^(#{1,6})\s+(.*)$", stripped)
        if heading:
            flush_paragraph()
            flush_bullets()
            level = len(heading.group(1))
            out.append("<h%d>%s</h%d>" % (level, _inline(heading.group(2)), level))
            continue

        bullet = re.match(r"^[-*]\s+(.*)$", stripped)
        if bullet:
            flush_paragraph()
            bullets.append(bullet.group(1))
            continue

        if bullets:
            # 목록 항목의 이어지는 줄은 그 항목에 붙인다.
            bullets[-1] += " " + stripped
            continue

        paragraph.append(stripped)

    flush_paragraph()
    flush_bullets()
    if in_code and code:
        out.append("<pre><code>" + html.escape("\n".join(code)) + "</code></pre>")
    return "\n".join(out)


# ---------- 인용수 막대 그래프 ----------
def chart_svg(papers: list[dict[str, Any]]) -> str:
    """인용수를 가로 막대로 그린다.

    계열이 하나뿐이라 범례를 넣지 않고 막대 끝에 값을 바로 적는다.
    SVG는 글자로 된 그림이라 표준 라이브러리만으로 만들 수 있다.
    """
    if not papers:
        return '<svg viewBox="0 0 10 10" xmlns="http://www.w3.org/2000/svg"></svg>'

    width = BAR_START_X + BAR_MAX_WIDTH + 92
    height = CHART_TOP + BAND_HEIGHT * len(papers) + 34
    bottom = CHART_TOP + BAND_HEIGHT * len(papers)
    largest = max((p.get("cited_by_count") or 0) for p in papers) or 1

    parts = [
        '<svg viewBox="0 0 %d %d" role="img" '
        'aria-label="참고 논문 인용수 비교 막대 그래프" '
        'xmlns="http://www.w3.org/2000/svg">' % (width, height)
    ]

    for fraction in (0, 0.25, 0.5, 0.75, 1.0):
        x = BAR_START_X + BAR_MAX_WIDTH * fraction
        parts.append(
            '<line x1="%.1f" y1="%d" x2="%.1f" y2="%d" stroke="var(--grid)" stroke-width="1"/>'
            % (x, CHART_TOP - 6, x, bottom)
        )
        parts.append(
            '<text x="%.1f" y="%d" font-size="10" fill="var(--text-muted)" '
            'text-anchor="middle">%s</text>'
            % (x, bottom + 16, _num(round(largest * fraction)))
        )

    for index, paper in enumerate(papers):
        y = CHART_TOP + BAND_HEIGHT * index + (BAND_HEIGHT - BAR_HEIGHT) / 2
        cites = paper.get("cited_by_count") or 0
        bar_width = max(2.0, BAR_MAX_WIDTH * cites / largest)
        radius = min(4.0, bar_width)
        x1 = BAR_START_X + bar_width
        title = paper.get("title") or ""
        short = title if len(title) <= TITLE_MAX_CHARS else title[: TITLE_MAX_CHARS - 1] + ELLIPSIS

        parts.append("<g>")
        parts.append("<title>%s %s 인용 %s회</title>" % (_esc(title), DASH, _num(cites)))
        parts.append(
            '<text x="%d" y="%.1f" font-size="11" fill="var(--text-secondary)" '
            'text-anchor="end">%s</text>' % (LABEL_WIDTH, y + BAR_HEIGHT / 2 + 4, _esc(short))
        )
        # 데이터 끝만 둥글게 하고 기준선 쪽은 각지게 둔다.
        parts.append(
            '<path d="M%.1f,%.1f H%.1f Q%.1f,%.1f %.1f,%.1f V%.1f Q%.1f,%.1f %.1f,%.1f H%.1f Z" '
            'fill="var(--series-1)"/>'
            % (BAR_START_X, y, x1 - radius, x1, y, x1, y + radius,
               y + BAR_HEIGHT - radius, x1, y + BAR_HEIGHT, x1 - radius,
               y + BAR_HEIGHT, BAR_START_X)
        )
        parts.append(
            '<text x="%.1f" y="%.1f" font-size="11" fill="var(--text-primary)" '
            'style="font-variant-numeric:tabular-nums">%s</text>'
            % (x1 + 8, y + BAR_HEIGHT / 2 + 4, _num(cites))
        )
        parts.append("</g>")

    parts.append(
        '<line x1="%d" y1="%d" x2="%d" y2="%d" stroke="var(--border)" stroke-width="1"/>'
        % (BAR_START_X, CHART_TOP - 6, BAR_START_X, bottom)
    )
    parts.append("</svg>")
    return "\n".join("    " + part for part in parts)


# ---------- 표와 주제 목록 ----------
def paper_rows(papers: list[dict[str, Any]]) -> str:
    rows = []
    for paper in papers:
        fwci = paper.get("fwci")
        link = paper.get("doi") or paper.get("landing_page_url") or ""
        title = _esc(paper.get("title"))
        title_cell = '<a href="%s">%s</a>' % (_esc(link), title) if link else title
        rows.append(
            "        <tr>"
            '<th scope="row" style="font-weight:400">%s</th>'
            '<td class="num">%s</td>'
            '<td class="nowrap">%s</td>'
            '<td class="venue">%s</td>'
            '<td class="num">%s</td>'
            '<td class="num">%s</td>'
            '<td class="nowrap">%s</td>'
            '<td class="muted nowrap">%s</td>'
            "</tr>"
            % (
                title_cell,
                _esc(paper.get("publication_year")),
                _esc(paper.get("type") or DASH),
                _esc(paper.get("venue") or DASH),
                _num(paper.get("cited_by_count")),
                DASH if fwci is None else format(fwci, ",.1f"),
                "예" if paper.get("is_oa") else "아니오",
                _esc((paper.get("fetched_at") or "")[:16]),
            )
        )
    return "\n".join(rows)


def paper_notes(papers: list[dict[str, Any]]) -> str:
    """논문별 대표 주제와 contribution 목록을 만든다."""
    notes = []
    for paper in papers:
        notes.append("    <dt>%s</dt>" % _esc(paper.get("title")))
        topic = paper.get("main_topic")
        contribution = paper.get("contribution")
        if topic:
            notes.append('    <dd class="topic">주제: %s</dd>' % _esc(topic))
        if contribution:
            notes.append("    <dd>%s</dd>" % _esc(contribution))
        if not topic and not contribution:
            notes.append(
                '    <dd class="missing">아직 요약하지 않았다. '
                "summarize_paper 또는 annotate_paper로 채울 수 있다.</dd>"
            )
    return "\n".join(notes)


# ---------- 내보내기 ----------
def _slug(text: str) -> str:
    """파일 이름에 쓸 수 있게 다듬는다. 공백은 붙임표로, 특수문자는 버린다."""
    cleaned = re.sub(r"[^0-9A-Za-z가-힣]+", "-", text).strip("-")
    return (cleaned[:40] or "report").lower()


def export_dir() -> Path:
    raw = os.getenv("OPENALEX_EXPORT_DIR")
    base = Path(raw) if raw else Path(__file__).resolve().parent / DEFAULT_EXPORT_DIR
    base.mkdir(parents=True, exist_ok=True)
    return base


def to_markdown(report: dict[str, Any]) -> str:
    """본문에 참고 논문 출처 절을 덧붙인다."""
    found = report.get("keywords") or []
    lines = ["# " + report["title"], ""]
    if found:
        lines += ["대표 키워드: " + ", ".join(found), ""]
    lines += [report["body_markdown"].rstrip(), "", "## 참고 논문", ""]
    for paper in report["papers"]:
        link = paper.get("doi") or paper.get("landing_page_url") or ""
        bits = [
            str(paper.get("publication_year") or DASH),
            paper.get("venue") or paper.get("type") or DASH,
            "인용 %s회" % _num(paper.get("cited_by_count")),
        ]
        lines.append("- %s (%s)" % (paper.get("title"), ", ".join(bits)))
        if paper.get("main_topic"):
            lines.append("  - 주제: %s" % paper["main_topic"])
        if paper.get("contribution"):
            lines.append("  - 기여: %s" % paper["contribution"])
        if link:
            lines.append("  - 출처: %s" % link)
        lines.append("  - 조회 시각: %s" % (paper.get("fetched_at") or DASH))
    lines += [
        "",
        "모든 논문 정보의 출처는 OpenAlex다. 인용수와 FWCI는 조회 시각 기준이며 계속 변한다.",
    ]
    return "\n".join(lines) + "\n"


TOKEN_PATTERN = re.compile(r"\{\{([A-Z_]+)\}\}")


def _fill(template: str, values: dict[str, str]) -> str:
    """골격의 토큰을 값으로 바꾼다.

    골격 전체를 한 번만 훑는다. 값을 넣은 뒤 다시 훑으면 리포트 본문에 적힌
    {{...}} 글자까지 토큰으로 오해해서, 본문에 그래프가 끼어들거나 채우지
    못한 토큰이 있다며 내보내기가 실패한다.
    """

    def pick(match: re.Match[str]) -> str:
        token = match.group(1)
        if token not in values:
            raise ValueError("골격에 알 수 없는 토큰이 있습니다: {{%s}}" % token)
        return values[token]

    return TOKEN_PATTERN.sub(pick, template)


def to_html(report: dict[str, Any], generated_at: str) -> str:
    papers = report["papers"]
    template = TEMPLATE_PATH.read_text(encoding="utf-8")
    stamp = generated_at[:16]
    updated = report.get("updated_at")
    found = report.get("keywords") or []
    values = {
        "KEYWORDS_BLOCK": (
            '<ul class="keywords">'
            + "".join("<li>%s</li>" % _esc(word) for word in found)
            + "</ul>"
        ) if found else "",
        "TITLE": _esc(report["title"]),
        "CREATED_AT": _esc((report.get("created_at") or "")[:10]),
        "UPDATED_AT_BLOCK": "<span>수정 %s</span>" % _esc(updated[:10]) if updated else "",
        "PAPER_COUNT": str(len(papers)),
        "BODY_HTML": md_to_html(report["body_markdown"]),
        "CHART_SVG": chart_svg(papers),
        "CHART_CAPTION": "참고 논문 %d건의 OpenAlex 인용수. 표의 조회 시각이 기준이다."
        % len(papers),
        "TABLE_CAPTION": "본문 서술의 근거가 된 논문 전체. 제목을 누르면 원문으로 이동한다.",
        "PAPER_ROWS": paper_rows(papers),
        "PAPER_NOTES": paper_notes(papers),
        "GENERATED_AT": _esc(stamp),
    }
    return _fill(template, values)


def export(report: dict[str, Any], fmt: str, generated_at: str) -> dict[str, Any]:
    if fmt not in ("html", "md"):
        raise ValueError("format은 html 또는 md만 됩니다. 받은 값: %r" % fmt)
    name = "report-%d-%s.%s" % (report["id"], _slug(report["title"]), fmt)
    path = export_dir() / name
    content = to_html(report, generated_at) if fmt == "html" else to_markdown(report)
    path.write_text(content, encoding="utf-8")
    return {"format": fmt, "path": str(path), "bytes": path.stat().st_size}
