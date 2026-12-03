import pytest

from topple_pipeline import http


@pytest.fixture(autouse=True)
def no_pacing(monkeypatch):
    """Fake registries need no pacing. tests/test_crossref_pacing.py installs its own clock."""
    async def instant(seconds):
        return None

    monkeypatch.setattr(http, "pace_sleep", instant, raising=False)
