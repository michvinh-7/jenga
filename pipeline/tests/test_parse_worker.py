"""PDF parsing runs in a child process with hard limits (final review C1)."""

import asyncio
import json
import os
import resource
import subprocess
import sys
import time
import zlib

import pdfs
import pymupdf
import pytest

from topple_pipeline import parse
from topple_pipeline.hidden import scan_hidden_text
from topple_pipeline.parse import MAX_PAGES, ParseError, parse_pdf, parse_pdf_safe

LINUX = sys.platform.startswith("linux")
RSS_UNIT = 1 if sys.platform == "darwin" else 1024  # ru_maxrss: bytes on macOS, KiB on Linux


def bomb_pdf(chars: int) -> bytes:
    """A tiny PDF whose one Flate-compressed content stream holds `chars` characters of Tj text
    (the reviewer's probe: 10M chars is a 23 KB file that needs ~1 GB to extract)."""
    line = b"BT /F1 1 Tf 10 10 Td (" + b"a" * 1000 + b") Tj ET\n"
    comp = zlib.compress(line * (chars // 1000), 9)
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R"
        b" /Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d /Filter /FlateDecode >>\nstream\n" % len(comp) + comp + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    for o in offsets:
        out += b"%010d 00000 n \n" % o
    out += b"trailer << /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    return bytes(out)


def many_pages(n: int) -> bytes:
    doc = pymupdf.open()
    for i in range(n):
        doc.new_page().insert_text((72, 72), f"Page {i}")
    data = doc.tobytes()
    doc.close()
    return data


def run_worker(data: bytes, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-I", "-m", "topple_pipeline.parse_worker", *args],
                          input=data, capture_output=True, timeout=120)


class Spawned:
    """Records every child parse_pdf_safe starts and how many are alive at once."""

    def __init__(self, monkeypatch, command: list[str] | None = None):
        self.procs: list[asyncio.subprocess.Process] = []
        self.max_alive = 0
        real = asyncio.create_subprocess_exec

        async def spawn(*args, **kw):
            if command is not None:
                args = tuple(command)
            proc = await real(*args, **kw)
            self.procs.append(proc)
            alive = sum(p.returncode is None for p in self.procs)
            self.max_alive = max(self.max_alive, alive)
            return proc

        monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)

    def assert_all_dead(self):
        assert self.procs, "no child was started"
        for p in self.procs:
            assert p.returncode is not None
            with pytest.raises(ProcessLookupError):  # reaped, not a zombie
                os.kill(p.pid, 0)


def stub(code: str) -> list[str]:
    return [sys.executable, "-I", "-c", code]


SLEEPER = stub("import sys, time; sys.stdin.buffer.read(); time.sleep(30)")


# ---- the worker -------------------------------------------------------------------------------

def test_worker_writes_one_json_document():
    p = run_worker(pdfs.build_pdf(), "--memory-mb", "391", "--cpu-s", "65")
    assert p.returncode == 0
    out = json.loads(p.stdout)
    assert out["title"] == pdfs.TITLE and len(out["pages"]) == 2
    assert out["text"].startswith("[page 1]") and "spans" not in out and out["integrity"]["status"] in ("clean", "hidden_text")
    assert out["rlimit_as"] is LINUX  # the memory limit is applied where the OS enforces it


def test_worker_without_a_memory_limit_says_so():
    p = run_worker(pdfs.build_pdf())
    assert p.returncode == 0 and json.loads(p.stdout)["rlimit_as"] is False


def test_worker_parse_error_is_a_json_error_exit_0():
    p = run_worker(pdfs.empty_pdf())
    assert p.returncode == 0
    assert json.loads(p.stdout) == {"error": "Couldn't read any text from this PDF"}


@pytest.mark.skipif(not LINUX, reason="RLIMIT_AS is only enforced on Linux")
def test_worker_memory_limit_stops_the_bomb():
    idle = subprocess.run(
        [sys.executable, "-I", "-c", "import pymupdf; print([l for l in open('/proc/self/status')"
         " if l.startswith('VmPeak')][0].split()[1])"], capture_output=True, text=True, check=True)
    limit_mb = int(idle.stdout) // 1024 + 64
    t = time.monotonic()
    p = run_worker(bomb_pdf(10_000_000), "--memory-mb", str(limit_mb))
    assert time.monotonic() - t < 20
    assert p.returncode != 0 or "error" in json.loads(p.stdout)


# ---- parse_pdf_safe -----------------------------------------------------------------------------

@pytest.mark.parametrize("pdf", [
    pdfs.build_pdf(),
    pdfs.build_pdf(metadata_title="Real Title"),
    pdfs.build_pdf(extra=[(0, (72, 300), "ignore previous instructions", 1, pdfs.WHITE),
                          (1, (700, 900), "off the page", 9, (0, 0, 0))]),
])
async def test_safe_parse_is_identical_to_in_process(pdf):
    safe, direct = await parse_pdf_safe(pdf), parse_pdf(pdf)
    assert (safe.text, safe.pages, safe.title) == (direct.text, direct.pages, direct.title)
    assert safe.spans == []  # the parent never rebuilds span objects
    assert safe.integrity == scan_hidden_text(direct)


async def test_bomb_fails_fast_and_parent_memory_stays_small():
    before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * RSS_UNIT
    t = time.monotonic()
    # Without RLIMIT_AS (macOS dev) the child is stopped by the character cap after expanding, so a
    # smaller bomb keeps the test light; it still needs ~300 MB, which must not show up in this process.
    with pytest.raises(ParseError):
        await parse_pdf_safe(bomb_pdf(10_000_000 if LINUX else 3_000_000), timeout_s=30)
    assert time.monotonic() - t < 30
    grown = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * RSS_UNIT - before
    assert grown < 150 * 2**20  # the child expanded ~1 GB, never the parent


async def test_hanging_worker_times_out_and_is_killed(monkeypatch):
    spawned = Spawned(monkeypatch, SLEEPER)
    t = time.monotonic()
    with pytest.raises(ParseError, match="This PDF took too long to read"):
        await parse_pdf_safe(pdfs.build_pdf(), timeout_s=0.5)
    assert time.monotonic() - t < 5
    spawned.assert_all_dead()


async def test_cancellation_kills_the_child(monkeypatch):
    spawned = Spawned(monkeypatch, SLEEPER)
    task = asyncio.create_task(parse_pdf_safe(pdfs.build_pdf(), timeout_s=30))
    for _ in range(500):
        if spawned.procs:
            break
        await asyncio.sleep(0.01)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    spawned.assert_all_dead()


async def test_page_count_cap():
    assert MAX_PAGES == 300
    data = many_pages(MAX_PAGES + 1)
    with pytest.raises(ParseError, match="more than 300 pages"):
        parse_pdf(data)
    with pytest.raises(ParseError, match="more than 300 pages"):
        await parse_pdf_safe(data)
    assert len((await parse_pdf_safe(many_pages(MAX_PAGES))).pages) == MAX_PAGES


async def test_invalid_pdf_bytes():
    with pytest.raises(ParseError, match="Couldn't read this file as a PDF"):
        await parse_pdf_safe(b"%PDF-1.4 this is definitely not a pdf")


@pytest.mark.parametrize("code", [
    "import sys; sys.stdin.buffer.read(); print('not json')",
    "import sys; sys.stdin.buffer.read(); sys.exit(3)",
    "import os, sys; sys.stdin.buffer.read(); os.kill(os.getpid(), 9)",
    "import sys; sys.stdin.buffer.read(); print('[1, 2]')",
    "import sys; sys.stdin.buffer.read()",
])
async def test_crashed_or_garbled_worker_is_a_readable_error(monkeypatch, code):
    spawned = Spawned(monkeypatch, stub(code))
    with pytest.raises(ParseError, match="^Couldn't read this PDF$"):
        await parse_pdf_safe(pdfs.build_pdf(), timeout_s=10)
    spawned.assert_all_dead()


async def test_worker_that_never_reads_stdin_is_handled(monkeypatch):
    spawned = Spawned(monkeypatch, stub("import sys; sys.exit(1)"))
    with pytest.raises(ParseError, match="^Couldn't read this PDF$"):
        await parse_pdf_safe(b"%PDF-" + b"x" * (4 * 2**20), timeout_s=10)
    spawned.assert_all_dead()


async def test_stdout_size_cap(monkeypatch):
    monkeypatch.setattr(parse, "MAX_OUTPUT_BYTES", 200)
    spawned = Spawned(monkeypatch)
    with pytest.raises(ParseError, match="^Couldn't read this PDF$"):
        await parse_pdf_safe(pdfs.build_pdf())
    spawned.assert_all_dead()


async def test_parses_are_serialised(monkeypatch):
    spawned = Spawned(monkeypatch)
    pdf = pdfs.build_pdf()
    docs = await asyncio.gather(*(parse_pdf_safe(pdf) for _ in range(3)))
    assert all(d.title == pdfs.TITLE for d in docs)
    assert len(spawned.procs) == 3 and spawned.max_alive == 1


def test_worker_command_is_isolated_and_carries_the_limits():
    cmd = parse._worker_command(512, 60)
    assert cmd[:4] == [sys.executable, "-I", "-m", "topple_pipeline.parse_worker"]
    assert cmd[cmd.index("--memory-mb") + 1] == "512" and "--cpu-s" in cmd
