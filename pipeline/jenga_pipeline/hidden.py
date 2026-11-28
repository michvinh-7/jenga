"""Scan parsed text for concealed content that could carry planted instructions."""

import re

from jenga_pipeline.parse import ParsedDoc

MAX_SNIPPET = 200
TINY_PT = 2
WHITE_MIN = 0xF0

INSTRUCTION_PATTERNS = [
    re.compile(p, re.IGNORECASE)
    for p in (
        r"ignore (all |any )?(previous|prior) instructions",
        r"you are an? (ai|language model|llm)",
        r"(give|write) (a )?positive review",
        r"do not (mention|flag)",
    )
]


def _is_white(color: int) -> bool:
    return all(((color >> shift) & 0xFF) >= WHITE_MIN for shift in (16, 8, 0))


def _off_page(bbox, page_rect) -> bool:
    x0, y0, x1, y1 = bbox
    px0, py0, px1, py1 = page_rect
    return x1 < px0 or x0 > px1 or y1 < py0 or y0 > py1


def _snippet(text: str, m: re.Match) -> str:
    """The text itself if short, else <= 200 chars centred on the match."""
    text = text.strip()
    if len(text) <= MAX_SNIPPET:
        return text
    start = max(0, m.start() - (MAX_SNIPPET - (m.end() - m.start())) // 2)
    return text[start : start + MAX_SNIPPET].strip()


def scan_hidden_text(doc: ParsedDoc) -> dict:
    found: list[dict] = []
    seen: set[tuple[int, str, str]] = set()

    def add(page: int, reason: str, text: str) -> None:
        text = text.strip()[:MAX_SNIPPET]
        key = (page, reason, text)
        if text and key not in seen:
            seen.add(key)
            found.append({"page": page, "reason": reason, "text": text})

    for s in doc.spans:
        if not s.text.strip():
            continue
        if _is_white(s.color):
            add(s.page, "white_text", s.text)
        if s.size < TINY_PT:
            add(s.page, "tiny_text", s.text)
        if _off_page(s.bbox, s.page_rect):
            add(s.page, "off_page", s.text)
        for pattern in INSTRUCTION_PATTERNS:
            m = pattern.search(s.text)
            if m:
                add(s.page, "instruction_like", _snippet(s.text, m))
                break

    # Phrases split across spans only show up in the joined page text.
    for number, page_text in enumerate(doc.pages, start=1):
        for pattern in INSTRUCTION_PATTERNS:
            for m in pattern.finditer(page_text):
                already = any(
                    h["page"] == number and h["reason"] == "instruction_like" and m.group(0).lower() in h["text"].lower()
                    for h in found
                )
                if not already:
                    add(number, "instruction_like", _snippet(page_text, m))

    return {"status": "hidden_text" if found else "clean", "hidden_text": found}
