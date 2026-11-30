# Build from the repo root: docker build -f pipeline/Dockerfile .
# Only core/ and pipeline/ are copied (see .dockerignore at the repo root).
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN useradd --create-home --uid 10001 app \
 && mkdir -p /tmp/uploads \
 && chown app:app /tmp/uploads

WORKDIR /src
COPY core ./core
COPY pipeline ./pipeline
# core first: pipeline does not depend on it in its metadata.
# pydantic pinned to the version CI tests against (contract/graph.schema.json is generated with it);
# every other runtime dependency is pinned by pipeline/constraints.txt (the tested versions).
RUN pip install -c pipeline/constraints.txt "pydantic==2.13.5" ./core ./pipeline

USER app
WORKDIR /home/app

ENV PORT=8000 \
    UPLOAD_DIR=/tmp/uploads

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD ["python", "-c", "import os,urllib.request as u; u.urlopen('http://127.0.0.1:%s/healthz' % os.environ.get('PORT','8000'), timeout=4).read()"]

# One worker only: run locks, the event bus and run slots live in process memory.
# Shell form so ${PORT} expands; exec makes uvicorn PID 1 so it receives SIGTERM.
CMD exec uvicorn topple_pipeline.main:app --host 0.0.0.0 --port ${PORT} --workers 1
