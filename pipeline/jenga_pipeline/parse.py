"""Stage 1: extract text and font/colour/position spans from a PDF or pasted text."""

from dataclasses import dataclass, field

import pymupdf

MAX_CHARS = 200_000
MAX_SPANS = 400_000
MAX_TITLE = 300
TINY_PT = 2
WHITE_MIN = 0xF0
MAX_PASTED_TITLE = 120

# get_text() clips to the page rectangle by default, which silently drops
# off-page text; the hidden-text scan needs to see it. In PyMuPDF 2.x the
# mediabox-clip flag alone is not enough: an infinite clip rect is also needed.
_NO_CLIP_RECT = pymupdf.INFINITE_RECT()
_NO_CLIP = pymupdf.TEXTFLAGS_DICT & ~pymupdf.TEXT_MEDIABOX_CLIP
_NO_CLIP_TEXT = pymupdf.TEXTFLAGS_TEXT & ~pymupdf.TEXT_MEDIABOX_CLIP

Rect = tuple[float, float, float, float]


class ParseError(Exception):
    pass


def is_white(color: int) -> bool:
    return all(((color >> shift) & 0xFF) >= WHITE_MIN for shift in (16, 8, 0))


def is_tiny(size: float) -> bool:
    return size < TINY_PT


def is_off_page(bbox: Rect, page_rect: Rect) -> bool:
    x0, y0, x1, y1 = bbox
    px0, py0, px1, py1 = page_rect
    return x1 < px0 or x0 > px1 or y1 < py0 or y0 > py1


@dataclass
class Span:
    page: int  # 1-based
    text: str
    size: float
    color: int  # sRGB int
    bbox: Rect
    page_rect: Rect


@dataclass
class ParsedDoc:
    text: str  # "[page N]" marker before each page's text, pages joined by blank lines
    pages: list[str] = field(default_factory=list)  # raw per-page text, no markers
    spans: list[Span] = field(default_factory=list)
    title: str | None = None


def _assemble(pages: list[str], spans: list[Span], title: str | None) -> ParsedDoc:
    if not any(p.strip() for p in pages):
        raise ParseError("Couldn't read any text from this PDF")
    text = "\n\n".join(f"[page {i}]\n\n{p}" for i, p in enumerate(pages, start=1))
    if len(text) > MAX_CHARS:
        raise ParseError("Paper is too long")
    return ParsedDoc(text=text, pages=pages, spans=spans, title=title)


def parse_text(text: str) -> ParsedDoc:
    """Pasted text: one page, no spans; title is the first line if it is short."""
    first = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")
    title = first if first and len(first) <= MAX_PASTED_TITLE else None
    return _assemble([text], [], title)


def _metadata_title(doc: pymupdf.Document) -> str | None:
    title = ((doc.metadata or {}).get("title") or "").strip()
    if not title or title.lower().endswith((".pdf", ".doc", ".docx")):
        return None
    return title[:MAX_TITLE]


def parse_pdf(data: bytes) -> ParsedDoc:
    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception as exc:
        raise ParseError("Couldn't read this file as a PDF") from exc
    try:
        pages: list[str] = []
        spans: list[Span] = []
        total_chars = 0
        best_line: tuple[float, str] | None = None  # largest-font line on page 1
        for number, page in enumerate(doc, start=1):
            page_rect = tuple(page.rect)
            page_text = page.get_text("text", flags=_NO_CLIP_TEXT, clip=_NO_CLIP_RECT)
            pages.append(page_text)
            total_chars += len(page_text)
            if total_chars > MAX_CHARS:
                raise ParseError("Paper is too long")
            for block in page.get_text("dict", flags=_NO_CLIP, clip=_NO_CLIP_RECT)["blocks"]:
                for line in block.get("lines", ()):
                    title_text = ""  # visible spans only: hidden big text must not become the title
                    title_size = 0.0
                    for s in line["spans"]:
                        if not s["text"].strip():
                            continue
                        bbox = tuple(s["bbox"])
                        spans.append(Span(number, s["text"], s["size"], s["color"], bbox, page_rect))
                        if not (is_white(s["color"]) or is_tiny(s["size"]) or is_off_page(bbox, page_rect)):
                            title_text += s["text"]
                            title_size = max(title_size, s["size"])
                    if len(spans) > MAX_SPANS:
                        raise ParseError("Paper is too long")
                    if number == 1 and title_text.strip() and (best_line is None or title_size > best_line[0]):
                        best_line = (title_size, title_text.strip())
        title = _metadata_title(doc) or (best_line[1][:MAX_TITLE] if best_line else None)
    except ParseError:
        raise
    except Exception as exc:
        raise ParseError("Couldn't read this file as a PDF") from exc
    finally:
        doc.close()
    return _assemble(pages, spans, title)
