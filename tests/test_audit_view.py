from app.models import SessionLocal, AuditLog
from app.services import audit_view as av


def test_describe_and_details():
    assert av.describe("stock.archive") == "Документ складу перенесено в архів"
    assert av.describe("zzz.save") == "zzz: збережено"
    d = dict(av.details({"kind": "supply", "note": "помилка", "number": "П-0049", "was": "posted"}))
    assert d == {"Тип": "поставка", "Примітка": "помилка", "Номер": "П-0049", "Було": "проведено"}


def test_audit_page(client_owner=None):
    from fastapi.testclient import TestClient
    from app.main import app
    from app.config import settings
    with SessionLocal() as db:
        db.add(AuditLog(action="stock.archive", entity="stock_doc", entity_id=49, details={"kind": "supply", "number": "П-0049"}))
        db.commit()
    settings.admin_password = "owner-pass-1"
    with TestClient(app) as c:
        c.post("/login", data={"login": settings.owner_login, "password": "owner-pass-1"})
        h = c.get("/access/audit").text
        assert "Документ складу перенесено в архів" in h and "/stock/docs/49" in h and "поставка" in h
        assert "П-0049" in c.get("/access/audit?q=П-0049").text
