"""Helpers that build small test PDFs with PyMuPDF."""

import pymupdf

BLACK = (0, 0, 0)
WHITE = (1, 1, 1)

TITLE = "Sparse Attention for Long Documents"
BODY_1 = "We study sparse attention for long documents and report consistent gains."
BODY_2 = "Our results hold across three benchmarks and two model sizes."
REFS = ["[1] Vaswani et al. Attention is all you need. 2017.", "[2] Devlin et al. BERT. 2019."]

Extra = tuple[int, tuple[float, float], str, float, tuple[float, float, float]]


def build_pdf(extra: list[Extra] = (), metadata_title: str | None = None,
              bands: list[tuple[int, tuple[float, float, float, float], tuple[float, float, float]]] = ()) -> bytes:
    """Clean 2-page paper; `extra` adds (page_index, (x, y), text, size, rgb) spans."""
    doc = pymupdf.open()
    p1 = doc.new_page()
    p1.insert_text((72, 80), TITLE, fontsize=20, color=BLACK)
    p1.insert_text((72, 130), BODY_1, fontsize=11, color=BLACK)
    p2 = doc.new_page()
    p2.insert_text((72, 80), BODY_2, fontsize=11, color=BLACK)
    p2.insert_text((72, 120), "References", fontsize=14, color=BLACK)
    for i, ref in enumerate(REFS):
        p2.insert_text((72, 145 + 16 * i), ref, fontsize=10, color=BLACK)
    for page_index, rect, rgb in bands:  # filled rectangles drawn first, so later text sits on top
        doc[page_index].draw_rect(pymupdf.Rect(*rect), color=None, fill=rgb)
    for page_index, pos, text, size, rgb in extra:
        doc[page_index].insert_text(pos, text, fontsize=size, color=rgb)
    if metadata_title is not None:
        doc.set_metadata({"title": metadata_title})
    data = doc.tobytes()
    doc.close()
    return data


def empty_pdf() -> bytes:
    doc = pymupdf.open()
    doc.new_page()
    data = doc.tobytes()
    doc.close()
    return data


def long_pdf(pages: int = 25) -> bytes:
    """Many pages of tiny-but-legible filler, well over 200 000 characters."""
    doc = pymupdf.open()
    for _ in range(pages):
        page = doc.new_page()
        page.insert_textbox(pymupdf.Rect(20, 20, 580, 820), "lorem " * 1500, fontsize=2.5)
    data = doc.tobytes()
    doc.close()
    return data
