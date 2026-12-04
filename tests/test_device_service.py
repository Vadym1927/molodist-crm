from datetime import date

from fastapi.testclient import TestClient

from app.config import settings
from app.main import app
from app.models import SessionLocal, ServiceDevice
from app.services import device_service as ds


def test_device_service_flow():
    settings.admin_password = "owner-pass-1"
    with TestClient(app) as c:
        c.post("/login", data={"login": settings.owner_login, "password": "owner-pass-1"})
        c.post("/equipment/service", data={"name": "Лазер ТЕСТ-ТО", "vendor": "Сервіс Плюс", "phone": "0440000000", "interval_months": "6",
                                           "last_date": "2026-01-10"})
        h = c.get("/equipment/service").text
        assert "Лазер ТЕСТ-ТО" in h and "Сервіс Плюс" in h and "10.07.2026" in h
    with SessionLocal() as db:
        x = db.query(ServiceDevice).filter_by(name="Лазер ТЕСТ-ТО").one()
        assert ds.state(x, date(2026, 7, 1))["k"] == "soon" and ds.state(x, date(2026, 8, 1))["k"] == "over" and ds.state(x, date(2026, 3, 1))["k"] == "ok"
        msgs = ds.due_alerts(db, date(2026, 8, 1))
        assert any("Лазер ТЕСТ-ТО" in m and "прострочено" in m for m in msgs)
        assert not any("Лазер ТЕСТ-ТО" in m for m in ds.due_alerts(db, date(2026, 8, 3)))        # не частіше ніж раз на 7 днів
        ds.add_log(db, x, date(2026, 8, 5), "to", "Планове ТО, заміна фільтрів", 3500, "Сервіс Плюс", None)
        assert x.last_date == date(2026, 8, 5) and ds.next_due(x) == date(2027, 2, 5) and ds.overview(db, date(2026, 8, 6))
        x.active = False
        db.commit()
