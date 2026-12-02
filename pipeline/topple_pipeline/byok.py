"""A visitor's own provider settings, read from request headers (never stored, never logged)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from fastapi import HTTPException
from starlette.requests import Request

from topple_pipeline.config import Settings

PROVIDERS = ("anthropic", "gemini")
H_PROVIDER = "x-topple-provider"
H_KEY = "x-topple-key"
H_EXTRACT = "x-topple-extract-model"
H_GRADE = "x-topple-grade-model"
H_BUDGET = "x-topple-run-budget"
H_LINKS = "x-topple-max-graded-links"
H_CONTACT = "x-topple-contact"
H_ADMIN = "x-topple-admin"  # the owner's library token (see api.py); never a visitor's provider setting
CORS_HEADERS = [H_PROVIDER, H_KEY, H_EXTRACT, H_GRADE, H_BUDGET, H_LINKS, H_CONTACT, H_ADMIN]

MAX_BUDGET_USD = 50.0
_MODEL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,79}$")
_KEY = re.compile(r"^[\x21-\x7e]{8,300}$")  # printable ASCII, no spaces
_EMAIL = re.compile(r"^[^@\s<>\"',;]{1,64}@[^@\s<>\"',;]{1,120}\.[^@\s<>\"',;]{2,20}$")


@dataclass(frozen=True)
class RunConfig:
    provider: str
    api_key: str = field(repr=False)
    extract_model: str | None = None
    grade_model: str | None = None
    run_budget_usd: float | None = None
    max_graded_links: int | None = None
    contact: str | None = None


def _bad(msg: str) -> HTTPException:
    return HTTPException(400, msg)  # never includes the key or the offending value


def read_run_config(request: Request, settings: Settings) -> RunConfig | None:
    """None when the visitor sent no key (the site's own key is used). Otherwise a validated config;
    limits are clamped to what the server allows, because a visitor's key does not lift server limits."""
    h = request.headers
    key = h.get(H_KEY)
    if not key:
        return None
    provider = (h.get(H_PROVIDER) or "").lower()
    if provider not in PROVIDERS:
        raise _bad("Choose Anthropic or Gemini")
    if not _KEY.match(key):
        raise _bad("That API key doesn't look right")

    def model(name: str, label: str) -> str | None:
        v = h.get(name)
        if not v:
            return None
        if not _MODEL.match(v):
            raise _bad(f"That {label} model name doesn't look right")
        return v

    budget = None
    if h.get(H_BUDGET):
        try:
            budget = float(h[H_BUDGET])
        except ValueError:
            raise _bad("The spend limit must be a number") from None
        if not (0 < budget <= MAX_BUDGET_USD):
            raise _bad(f"The spend limit must be between 0 and {MAX_BUDGET_USD:g} USD")
    links = None
    if h.get(H_LINKS):
        try:
            links = int(h[H_LINKS])
        except ValueError:
            raise _bad("Graded links must be a whole number") from None
        if links < 1:
            raise _bad("Graded links must be at least 1")
        links = min(links, settings.max_links)
    contact = h.get(H_CONTACT) or None
    if contact is not None and not _EMAIL.match(contact):
        raise _bad("That contact email doesn't look right")
    return RunConfig(
        provider=provider, api_key=key,
        extract_model=model(H_EXTRACT, "extraction"), grade_model=model(H_GRADE, "grading"),
        run_budget_usd=budget, max_graded_links=links, contact=contact,
    )
