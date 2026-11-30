"""Child process that parses one PDF: `python -I -m topple_pipeline.parse_worker [--memory-mb N] [--cpu-s N]`.

Reads the PDF bytes from stdin and writes ONE JSON document to stdout: the ParsedDoc fields
(text, pages, title and the hidden-text scan; no spans, plus `rlimit_as`: whether the memory limit was applied), or `{"error": "..."}`
for a ParseError; both exit 0. Anything else (a MemoryError, a crash, being killed at the limit)
exits non-zero with nothing on stdout, and the server reports "Couldn't read this PDF".

The limits are set before PyMuPDF is imported. RLIMIT_AS counts virtual memory and is enforced
on Linux (the production target); elsewhere the worker runs without it.
"""

from __future__ import annotations

import argparse
import json
import sys


def _limit(memory_mb: int, cpu_s: int) -> bool:
    """Apply the limits; True if the memory limit is in force."""
    if not sys.platform.startswith("linux"):
        return False
    import resource

    applied = False
    if memory_mb > 0:
        cap = memory_mb * 2**20
        try:
            resource.setrlimit(resource.RLIMIT_AS, (cap, cap))
            applied = True
        except (ValueError, OSError):
            pass
    if cpu_s > 0:
        try:
            resource.setrlimit(resource.RLIMIT_CPU, (cpu_s, cpu_s + 1))
        except (ValueError, OSError):
            pass
    try:  # if the container itself runs out of memory, the kernel should pick this process
        with open("/proc/self/oom_score_adj", "w") as f:
            f.write("1000")
    except OSError:
        pass
    return applied


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="topple_pipeline.parse_worker")
    ap.add_argument("--memory-mb", type=int, default=0)
    ap.add_argument("--cpu-s", type=int, default=0)
    args = ap.parse_args(argv)
    limited = _limit(args.memory_mb, args.cpu_s)

    data = sys.stdin.buffer.read()
    from topple_pipeline.hidden import scan_hidden_text
    from topple_pipeline.parse import ParseError, doc_to_json, parse_pdf  # imports PyMuPDF

    try:
        doc = parse_pdf(data)
        out = doc_to_json(doc, scan_hidden_text(doc))
        out["rlimit_as"] = limited
    except ParseError as e:
        out = {"error": str(e)}
    text = json.dumps(out, separators=(",", ":"))
    sys.stdout.write(text)
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
