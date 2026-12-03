from fastapi.testclient import TestClient

from app.main import app
from app.config import settings
from app.models import SessionLocal
from app.services import errlog


def _boom():
    raise ValueError("тестовий збій 123")


def test_unhandled_error_is_logged_and_friendly(monkeypatch):
    sent = []
    from app.services import alerts
    monkeypatch.setattr(alerts, "send", lambda t: sent.append(t) or 1)
    errlog._sent.clear()
    if not any(getattr(r, "path", "") == "/__boom" for r in app.routes):
        app.add_api_route("/__boom", _boom)
    settings.admin_password = "owner-pass-1"
    with TestClient(app, raise_server_exceptions=False) as c:
        c.post("/login", data={"login": settings.owner_login, "password": "owner-pass-1"})
        r = c.get("/__boom")
        assert r.status_code == 500 and "Internal Server Error" not in r.text and "журналі збоїв" in r.text
        c.get("/__boom")
        import threading
        for t in [t for t in threading.enumerate() if t.name == "errlog"]:
            t.join(10)
        h = c.get("/data/errors").text
        assert "ValueError" in h and "тестовий збій 123" in h and "/__boom" in h
        assert "Журнал збоїв" in c.get("/data").text
    assert len(sent) == 1 and "Збій у CRM" in sent[0] and "тестовий" not in sent[0]
    with SessionLocal() as db:
        assert len(errlog.recent(db)) == 2


def test_checkbox_settings_with_null_fiscal():
    from app.models import Sale
    from sqlalchemy import null
    from sqlalchemy.dialects import sqlite  # noqa: F401
    with SessionLocal() as db:
        db.add(Sale(total=100, fiscal={"topup_done": True}))
        db.add(Sale(total=200, fiscal={"fiscal_code": "ТЕСТ-1", "rro_name": "Каса"}))
        s3 = Sale(total=1, fiscal={"x": 1})
        db.add(s3); db.commit()
        db.execute(__import__("sqlalchemy").text(f"update sales set fiscal='null' where id={s3.id}"))
        db.commit()
    settings.admin_password = "owner-pass-1"
    with TestClient(app) as c:
        c.post("/login", data={"login": settings.owner_login, "password": "owner-pass-1"})
        r = c.get("/settings/checkbox")
        assert r.status_code == 200 and "ТЕСТ-1" in r.text
