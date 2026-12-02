"""Scan parsed text for concealed content that could carry planted instructions."""

import re
import unicodedata

from topple_pipeline.parse import ParsedDoc, is_off_page, is_tiny, is_white

MAX_SNIPPET = 200

INSTRUCTION_PATTERNS = [
    re.compile(p, re.IGNORECASE)
    for p in (
        r"ignore (all |any )?(previous|prior) instructions",
        r"you are an? (ai|language model|llm)",
        r"(give|write) (a )?positive review",
        r"do not (mention|flag)",
    )
]


def _squash(text: str, cf: str = "") -> str:
    """Fold ligatures/NBSP (NFKC), replace zero-width (Cf) chars with `cf`, collapse whitespace."""
    text = unicodedata.normalize("NFKC", text)
    text = "".join(cf if unicodedata.category(c) == "Cf" else c for c in text)
    return re.sub(r"\s+", " ", text).strip()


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

    covered: set[tuple[int, str]] = set()  # (page, matched phrase) already reported

    def check_instructions(page: int, raw: str) -> None:
        # Zero-width characters are dropped (one hidden inside a word) and, in a second pass,
        # read as spaces (one standing in for the space between words).
        for text in dict.fromkeys((_squash(raw), _squash(raw, " "))):
            for pattern in INSTRUCTION_PATTERNS:
                for m in pattern.finditer(text):
                    key = (page, m.group(0).lower())
                    if key not in covered:
                        covered.add(key)
                        add(page, "instruction_like", _snippet(text, m))

    for s in doc.spans:
        if not s.text.strip():
            continue
        if is_white(s.color) and not s.backed:  # white on a colored band is a visible banner, not hidden
            add(s.page, "white_text", s.text)
        if is_tiny(s.size):
            add(s.page, "tiny_text", s.text)
        if is_off_page(s.bbox, s.page_rect):
            add(s.page, "off_page", s.text)
        check_instructions(s.page, s.text)

    # Phrases wrapped across lines or split across spans only show up in the joined page text.
    for number, page_text in enumerate(doc.pages, start=1):
        check_instructions(number, page_text)

    return {"status": "hidden_text" if found else "clean", "hidden_text": found}
