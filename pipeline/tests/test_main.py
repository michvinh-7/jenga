import sys

import httpx

from jenga_pipeline.config import get_settings


async def test_main_exposes_a_working_app(monkeypatch, tmp_path):
    monkeypatch.setenv("DATABASE_URL", "sqlite:///:memory:")
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path / "up"))
    get_settings.cache_clear()
    sys.modules.pop("jenga_pipeline.main", None)
    try:
        from jenga_pipeline import main
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://t") as c:
            r = await c.get("/healthz")
        assert r.status_code == 200 and r.json() == {"ok": True}
    finally:
        sys.modules.pop("jenga_pipeline.main", None)
        get_settings.cache_clear()
