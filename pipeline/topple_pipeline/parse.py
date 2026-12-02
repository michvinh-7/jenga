"""Stage 1: extract text and font/colour/position spans from a PDF or pasted text.

The server never parses a PDF itself: `parse_pdf_safe` runs `parse_pdf` in a child process
(`topple_pipeline.parse_worker`) under a memory and CPU limit, because a tiny PDF can expand to
gigabytes inside the extractor.
"""

import asyncio
import json
import sys
import weakref
from contextlib import suppress
from dataclasses import dataclass, field

import pymupdf

from topple_pipeline.config import get_settings

MAX_CHARS = 200_000
MAX_PAGES = 300
MAX_OUTPUT_BYTES = 64 * 2**20  # the worker's JSON answer; a bigger one is treated as a failure
TIMEOUT_ERROR = "This PDF took too long to read"
WORKER_ERROR = "Couldn't read this PDF"
MAX_SPANS = 400_000
MAX_TITLE = 300
TINY_PT = 2
WHITE_MIN = 0xF0
MAX_PASTED_TITLE = 120

# get_text() clips to the page rectangle by default, which silently drops
# off-page text; the hidden-text scan needs to see it. In PyMuPDF 2.x the
# mediabox-clip flag alone is not enough: an infinite clip rect is also needed.
_NO_CLIP_RECT = pymupdf.INFINITE_RECT()
# Images are not needed (image blocks carry no text lines) and decoding them costs memory.
_NO_CLIP = pymupdf.TEXTFLAGS_DICT & ~pymupdf.TEXT_MEDIABOX_CLIP & ~pymupdf.TEXT_PRESERVE_IMAGES
_NO_CLIP_TEXT = pymupdf.TEXTFLAGS_TEXT & ~pymupdf.TEXT_MEDIABOX_CLIP

Rect = tuple[float, float, float, float]


class ParseError(Exception):
    pass


def is_white(color: int) -> bool:
    return all(((color >> shift) & 0xFF) >= WHITE_MIN for shift in (16, 8, 0))


def _color_bands(page: "pymupdf.Page") -> list[Rect]:
    """Rectangles of the page's non-white filled shapes."""
    bands: list[Rect] = []
    for d in page.get_drawings():
        fill = d.get("fill")
        if fill and len(fill) >= 3 and not all(c * 255 >= WHITE_MIN for c in fill[:3]):
            bands.append(tuple(d["rect"]))
    return bands


def _on_band(bbox: Rect, bands: list[Rect], slack: float = 1.0) -> bool:
    x0, y0, x1, y1 = bbox
    return any(b[0] - slack <= x0 and b[1] - slack <= y0 and x1 <= b[2] + slack and y1 <= b[3] + slack
               for b in bands)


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
    backed: bool = False  # sits wholly on a visibly colored (non-white) filled shape: white lettering there is readable


@dataclass
class ParsedDoc:
    text: str  # "[page N]" marker before each page's text, pages joined by blank lines
    pages: list[str] = field(default_factory=list)  # raw per-page text, no markers
    spans: list[Span] = field(default_factory=list)
    title: str | None = None
    # Set by parse_pdf_safe: the hidden-text scan, done in the worker, which returns no spans.
    integrity: dict | None = None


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
        if doc.page_count > MAX_PAGES:
            raise ParseError(f"This PDF has more than {MAX_PAGES} pages")
        for number, page in enumerate(doc, start=1):
            page_rect = tuple(page.rect)
            page_text = page.get_text("text", flags=_NO_CLIP_TEXT, clip=_NO_CLIP_RECT)
            if len(page_text) > MAX_CHARS - total_chars:  # stop before extracting this page's spans
                raise ParseError("Paper is too long")
            pages.append(page_text)
            total_chars += len(page_text)
            bands: list[Rect] | None = None  # computed only if the page has white text
            for block in page.get_text("dict", flags=_NO_CLIP, clip=_NO_CLIP_RECT)["blocks"]:
                for line in block.get("lines", ()):
                    title_text = ""  # visible spans only: hidden big text must not become the title
                    title_size = 0.0
                    for s in line["spans"]:
                        if not s["text"].strip():
                            continue
                        bbox = tuple(s["bbox"])
                        backed = False
                        if is_white(s["color"]):
                            if bands is None:
                                bands = _color_bands(page)
                            backed = _on_band(bbox, bands)
                        spans.append(Span(number, s["text"], s["size"], s["color"], bbox, page_rect, backed))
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


# ---- isolated parsing -------------------------------------------------------------------------

def doc_to_json(doc: ParsedDoc, integrity: dict) -> dict:
    """What the worker sends: no spans (the parent would rebuild millions of objects), only the
    hidden-text scan the worker ran over them."""
    return {"text": doc.text, "pages": doc.pages, "title": doc.title, "integrity": integrity}


def doc_from_json(obj: object) -> ParsedDoc:
    """The worker's answer, shape-checked; ValueError if it is not one."""
    if not isinstance(obj, dict):
        raise ValueError("not an object")
    text, pages, title, integrity = obj.get("text"), obj.get("pages"), obj.get("title"), obj.get("integrity")
    if not (isinstance(text, str) and isinstance(pages, list) and all(isinstance(p, str) for p in pages)
            and (title is None or isinstance(title, str)) and isinstance(integrity, dict)
            and isinstance(integrity.get("hidden_text"), list) and isinstance(integrity.get("status"), str)):
        raise ValueError("bad document")
    return ParsedDoc(text=text, pages=pages, spans=[], title=title, integrity=integrity)


def _worker_command(memory_mb: int, cpu_s: int) -> list[str]:
    # Isolated mode (-I): no cwd or PYTHON* environment on the child's import path; never a shell.
    return [sys.executable, "-I", "-m", "topple_pipeline.parse_worker",
            "--memory-mb", str(memory_mb), "--cpu-s", str(cpu_s)]


# One parse at a time (extraction and grading of other runs still overlap). One semaphore per
# event loop: an asyncio primitive is bound to the loop that first waits on it.
_slots: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore]" = weakref.WeakKeyDictionary()


def _parse_slot() -> asyncio.Semaphore:
    loop = asyncio.get_running_loop()
    sem = _slots.get(loop)
    if sem is None:
        sem = _slots[loop] = asyncio.Semaphore(1)
    return sem


async def _exchange(proc: asyncio.subprocess.Process, data: bytes) -> bytes | None:
    """Feed the PDF, read the answer. None when the answer is too big or the worker failed."""
    assert proc.stdin is not None and proc.stdout is not None
    stdin, stdout = proc.stdin, proc.stdout

    async def feed() -> None:
        try:
            stdin.write(data)
            await stdin.drain()
        except (BrokenPipeError, ConnectionResetError):
            pass  # the worker died early; its exit status tells the story
        finally:
            with suppress(Exception):
                stdin.close()

    feeder = asyncio.ensure_future(feed())
    try:
        chunks: list[bytes] = []
        size = 0
        while chunk := await stdout.read(1 << 16):
            size += len(chunk)
            if size > MAX_OUTPUT_BYTES:
                return None
            chunks.append(chunk)
        await feeder
        await proc.wait()
    finally:
        if not feeder.done():
            feeder.cancel()
            with suppress(asyncio.CancelledError):
                await feeder
    return b"".join(chunks) if proc.returncode == 0 else None


async def _reap(proc: asyncio.subprocess.Process) -> None:
    if proc.returncode is None:
        with suppress(ProcessLookupError):
            proc.kill()
    await proc.wait()


async def parse_pdf_safe(data: bytes, *, memory_mb: int | None = None, timeout_s: float | None = None) -> ParsedDoc:
    """`parse_pdf` in a child process with a memory limit (`PARSE_MEMORY_MB`, enforced on Linux), a
    CPU limit and a wall-clock timeout (`PARSE_TIMEOUT_S`). The child is always killed and reaped:
    on timeout, on cancellation and on any failure. Raises ParseError for every failure."""
    if memory_mb is None or timeout_s is None:
        settings = get_settings()
        memory_mb = settings.parse_memory_mb if memory_mb is None else memory_mb
        timeout_s = settings.parse_timeout_s if timeout_s is None else timeout_s
    cmd = _worker_command(memory_mb, int(timeout_s) + 5)
    async with _parse_slot():
        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
            )
        except OSError:
            raise ParseError(WORKER_ERROR) from None
        try:
            out = await asyncio.wait_for(_exchange(proc, data), timeout_s)
        except TimeoutError:
            raise ParseError(TIMEOUT_ERROR) from None
        finally:
            await _reap(proc)
    if out is None:
        raise ParseError(WORKER_ERROR)
    try:
        obj = json.loads(out)
    except ValueError:
        raise ParseError(WORKER_ERROR) from None
    if isinstance(obj, dict) and set(obj) == {"error"} and isinstance(obj["error"], str):
        raise ParseError(obj["error"][:300] or WORKER_ERROR)
    try:
        return doc_from_json(obj)
    except ValueError:
        raise ParseError(WORKER_ERROR) from None
