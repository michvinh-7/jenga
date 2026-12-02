"""The `topple` command: one front door to the pipeline's tools, with plain-language help.

    topple                 show what you can do
    topple doctor          check your setup (no network, no cost)
    topple serve           start the API server
    topple precompute ...  build the demo paper (spends Claude money)
    topple eval ...        measure accuracy on your labelled examples (spends Claude money)
"""

from __future__ import annotations

import argparse
import importlib
import os
import sys
from pathlib import Path

HOME_HELP = """\
topple: check how solid a research paper's sources are.

WHAT YOU CAN DO
  topple doctor       Check your setup. Free, takes a second. Start here.
  topple serve        Start the server the web app talks to.
  topple precompute   Run one paper through the whole check and save it as the demo.
                     Costs real Claude money.
  topple eval         Measure how accurate the checks are on examples you labelled.
                     Costs real Claude money, and asks first when it could be a lot.

FIRST TIME
  1. export ANTHROPIC_API_KEY=sk-ant-...      (your key, kept out of the code)
  2. topple doctor                             (tells you what is missing)
  3. topple serve                              (then run the web app: npm run dev -w web)

GET HELP ON ONE COMMAND
  topple serve --help
  topple precompute --help
  topple eval --help

Nothing here changes your files or spends money unless the command says it does.
More detail: pipeline/README.md (deploying) and eval/README.md (labelled examples).
"""

SERVE_HELP = """\
Start the server the web app talks to.

The web app (npm run dev -w web) sends papers here to be checked. Leave this running
in its own terminal window and press Ctrl+C to stop it.

Needs ANTHROPIC_API_KEY, or it will start but refuse to check papers.
It always runs one worker: runs and rate limits are kept in memory, so more would split them.
"""

SERVE_EXAMPLES = """\
examples:
  topple serve                    http://127.0.0.1:8000
  topple serve --port 8001        use another port (8001 may be taken by another project)
  topple serve --reload           restart on code changes, for development

then point the web app at it:
  NEXT_PUBLIC_API_URL=http://127.0.0.1:8000 npm run dev -w web
"""

DOCTOR_HELP = """\
Check that everything needed to run the pipeline is in place. Free and offline:
it looks at your environment but never calls Claude or any website.
Exit code 0 means ready, 1 means something needs fixing."""


def _ok(msg: str) -> None:
    print(f"  ok       {msg}")


def _bad(msg: str) -> None:
    print(f"  FIX      {msg}")


def _note(msg: str) -> None:
    print(f"  note     {msg}")


def doctor(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="topple doctor", description=DOCTOR_HELP,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.parse_args(argv)
    from topple_pipeline.config import Settings

    problems = 0
    print("Checking your setup\n")

    if sys.version_info >= (3, 12):
        _ok(f"Python {sys.version_info.major}.{sys.version_info.minor}")
    else:
        _bad(f"Python 3.12 or newer is needed (this is {sys.version_info.major}.{sys.version_info.minor})")
        problems += 1

    settings = Settings()
    if settings.anthropic_api_key:
        _ok("ANTHROPIC_API_KEY is set")
    else:
        _bad("ANTHROPIC_API_KEY is not set. Run: export ANTHROPIC_API_KEY=sk-ant-...")
        problems += 1

    for name, label in (("pymupdf", "PDF reader (PyMuPDF)"), ("fastapi", "web framework (FastAPI)"),
                        ("uvicorn", "server (uvicorn)"), ("topple_core", "scoring engine (topple_core)")):
        try:
            importlib.import_module(name)
            _ok(label)
        except ImportError:
            hint = "pip install -e core" if name == "topple_core" else "pip install -e 'pipeline[dev]' -c pipeline/constraints.txt"
            _bad(f"{label} is missing. Run: {hint}")
            problems += 1

    db = settings.database_url
    if db.startswith("sqlite"):
        _ok("database: a local file (fine for trying things out)")
    else:
        _ok("database: a hosted Postgres (production)")
        _note("precompute and eval will write to this database, so check it is the one you mean")

    if settings.contact_email:
        _ok("CONTACT_EMAIL is set (registries can reach you if you misbehave)")
    else:
        _note("CONTACT_EMAIL is not set. Optional, but public registries ask for it. Set it before going live")

    print(f"\n  cap      ${settings.daily_spend_cap_usd:g} a day, ${settings.run_budget_usd:g} per paper")
    print(f"  models   read and grade: {settings.extract_model}; demo grading: {settings.grade_model_demo}")

    if problems:
        print(f"\n{problems} thing(s) to fix. Then run `topple doctor` again.")
        return 1
    print("\nAll good. Next: `topple serve`")
    return 0


def serve(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="topple serve", description=SERVE_HELP, epilog=SERVE_EXAMPLES,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--host", default="127.0.0.1",
                    help="address to listen on (default 127.0.0.1, only this computer)")
    ap.add_argument("--port", type=int, default=8000, help="port to listen on (default 8000)")
    ap.add_argument("--reload", action="store_true", help="restart when code changes (development only)")
    args = ap.parse_args(argv)
    if not os.environ.get("ANTHROPIC_API_KEY"):
        print("Note: ANTHROPIC_API_KEY is not set, so papers can't be checked yet. Run `topple doctor`.\n",
              file=sys.stderr)
    import uvicorn

    print(f"Starting on http://{args.host}:{args.port}  (Ctrl+C to stop)")
    uvicorn.run("topple_pipeline.main:app", host=args.host, port=args.port, workers=1, reload=args.reload)
    return 0


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    from topple_pipeline.config import load_env_file

    load_env_file()  # a .env in the folder you run `topple` from; real environment variables win
    if not args or args[0] in ("-h", "--help", "help"):
        print(HOME_HELP)
        return 0
    cmd, rest = args[0], args[1:]
    if cmd == "doctor":
        return doctor(rest)
    if cmd == "serve":
        return serve(rest)
    if cmd == "precompute":
        from topple_pipeline import precompute
        return precompute.main(rest, prog="topple precompute")
    if cmd == "eval":
        from topple_pipeline import eval as eval_mod
        return eval_mod.main(rest, prog="topple eval")
    print(f"topple: '{cmd}' is not a command.\n", file=sys.stderr)
    print("Commands: doctor, serve, precompute, eval. Run `topple` to see what each does.", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
