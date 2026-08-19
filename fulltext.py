from __future__ import annotations

import html
import re
from collections import OrderedDict
from io import BytesIO
from typing import Any
from urllib.request import Request, urlopen

from pypdf import PdfReader


AR5IV_URL = "https://ar5iv.labs.arxiv.org/html/{arxiv_id}"
USER_AGENT = "etri-capstone/1.0"
MAX_DOWNLOAD_BYTES = 20 * 1024 * 1024
CACHE_LIMIT = 8
PAGES_PER_CHUNK = 5

# 같은 논문의 절을 연달아 읽을 때 문서를 다시 내려받지 않기 위한 프로세스 캐시.
# 디스크에 쓰지 않으므로 저장 스키마와 무관하며 서버 종료와 함께 사라진다.
_documents: OrderedDict[str, dict[str, Any]] = OrderedDict()


def _download(url: str) -> bytes:
    """문서를 내려받는다. 상한을 넘으면 OSError를 올린다."""

    request = Request(url, headers={"User-Agent": USER_AGENT})
    with urlopen(request, timeout=40) as response:
        data = response.read(MAX_DOWNLOAD_BYTES + 1)

    if len(data) > MAX_DOWNLOAD_BYTES:
        raise OSError(f"문서가 상한 {MAX_DOWNLOAD_BYTES} 바이트를 넘습니다.")
    return data


def _arxiv_id(pdf_url: str) -> str | None:
    """arXiv 주소에서 식별자만 뽑는다. 신형과 구형 형식을 모두 받는다."""

    match = re.search(r"arxiv\.org/(?:pdf|abs)/([a-z-]+/\d{7}|\d{4}\.\d{4,5})", pdf_url)
    return match.group(1) if match else None


def _plain_text(fragment: str) -> str:
    """HTML 조각에서 본문만 남긴다. 수식은 alttext의 LaTeX로 대체한다."""

    with_math = re.sub(
        r'<math[^>]*alttext="([^"]*)"[^>]*>.*?</math>',
        lambda match: html.unescape(match.group(1)),
        fragment,
        flags=re.S,
    )
    without_noise = re.sub(r"<(script|style)\b.*?</\1>", " ", with_math, flags=re.S | re.I)
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", without_noise)).split())


def _ar5iv_sections(page: str) -> list[dict[str, str]]:
    """ar5iv HTML에서 최상위 절을 잘라낸다. 참고문헌과 부록은 제외한다."""

    tail = re.search(r'<section[^>]*class="ltx_(?:bibliography|appendix)"', page)
    limit = tail.start() if tail else len(page)

    starts = [
        (match.group(1), match.start(), match.end())
        for match in re.finditer(r'<section id="(S\d+)" class="ltx_section">', page)
        if match.start() < limit
    ]

    sections: list[dict[str, str]] = []
    for index, (section_id, _, body_start) in enumerate(starts):
        body_end = starts[index + 1][1] if index + 1 < len(starts) else limit
        body = page[body_start:body_end]

        title = re.search(r"<h[1-6][^>]*ltx_title_section[^>]*>(.*?)</h[1-6]>", body, re.S)
        sections.append(
            {
                "id": section_id,
                "title": _plain_text(title.group(1)) if title else section_id,
                "text": _plain_text(body),
            }
        )
    return sections


def _page_chunks(pages: list[str]) -> list[dict[str, str]]:
    """절 제목을 찾지 못했을 때 쓰는 최후 수단. 쪽 묶음으로 나눈다."""

    chunks: list[dict[str, str]] = []
    for start in range(0, len(pages), PAGES_PER_CHUNK):
        block = pages[start : start + PAGES_PER_CHUNK]
        last = start + len(block)
        chunks.append(
            {
                "id": f"p{start + 1}-{last}",
                "title": f"{start + 1}-{last} 쪽",
                "text": " ".join(" ".join(page.split()) for page in block),
            }
        )
    return chunks


def _plausible_headings(text: str) -> list[re.Match[str]]:
    """번호가 차례로 늘어나는 것만 절 제목으로 인정한다.

    본문에 섞인 숫자가 제목으로 오인되면 절 경계가 통째로 어긋나므로,
    번호 자릿수를 제한하고 최상위 번호가 역행하거나 건너뛰면 버린다.
    """

    accepted: list[re.Match[str]] = []
    expected_top = 1

    for candidate in re.finditer(
        r"^\s*(\d{1,2}(?:\.\d{1,2}){0,2})\.?\s+([A-Z][^\n]{2,60})$", text, re.M
    ):
        top = int(candidate.group(1).split(".")[0])
        is_subsection = "." in candidate.group(1)

        if is_subsection:
            if top == expected_top - 1:
                accepted.append(candidate)
            continue

        if top == expected_top:
            accepted.append(candidate)
            expected_top += 1

    return accepted


def _pdf_sections(data: bytes) -> list[dict[str, str]]:
    """PDF 평문에서 번호 붙은 제목을 찾아 절을 나눈다. 실패하면 쪽 묶음으로 돌아간다."""

    try:
        reader = PdfReader(BytesIO(data))
        pages = [page.extract_text() or "" for page in reader.pages]
    except Exception as error:
        raise ValueError(f"PDF에서 텍스트를 추출하지 못했습니다: {error}") from error

    text = "\n".join(pages)
    headings = _plausible_headings(text)
    if len(headings) < 2:
        return _page_chunks(pages)

    sections: list[dict[str, str]] = []
    for index, heading in enumerate(headings):
        end = headings[index + 1].start() if index + 1 < len(headings) else len(text)
        sections.append(
            {
                "id": heading.group(1),
                "title": " ".join(heading.group(2).split()),
                "text": " ".join(text[heading.start() : end].split()),
            }
        )
    return sections


def _build(pdf_url: str) -> dict[str, Any]:
    """arXiv면 구조가 살아 있는 ar5iv를 먼저 쓰고, 아니면 PDF에서 뽑는다."""

    arxiv_id = _arxiv_id(pdf_url)
    if arxiv_id:
        try:
            page = _download(AR5IV_URL.format(arxiv_id=arxiv_id)).decode("utf-8", "replace")
            sections = _ar5iv_sections(page)
            if sections:
                return {"source": "ar5iv", "outline_source": "structured", "sections": sections}
        except OSError:
            pass  # ar5iv는 arXiv 공식 서비스가 아니므로 실패하면 PDF로 내려간다

    return {
        "source": "pdf",
        "outline_source": "heuristic",
        "sections": _pdf_sections(_download(pdf_url)),
    }


def load(openalex_id: str, pdf_url: str) -> dict[str, Any]:
    """전문을 절 단위로 나눠 돌려준다. 같은 논문을 다시 요청하면 내려받지 않는다."""

    document = _documents.get(openalex_id)
    if document is None:
        document = _build(pdf_url)
        _documents[openalex_id] = document
        while len(_documents) > CACHE_LIMIT:
            _documents.popitem(last=False)

    _documents.move_to_end(openalex_id)
    return document


def is_cached(openalex_id: str) -> bool:
    return openalex_id in _documents
