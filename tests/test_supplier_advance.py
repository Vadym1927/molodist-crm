from datetime import date

from fastapi.testclient import TestClient

from app.config import settings
from app.main import app
from app.models import SessionLocal, Supplier, StockDoc, StockDocLine, Product
from app.services import payments as pay


def test_supplier_advance_add_and_use():
    settings.admin_password = "owner-pass-1"
    with SessionLocal() as db:
        s = Supplier(name="Аванс Тест"); db.add(s)
        p = Product(name="Товар аванс", name_norm="товар аванс", warehouse="vitrina"); db.add(p); db.flush()
        d = StockDoc(kind="supply", number="П-9901", status="posted", supplier="Аванс Тест", wh_to="vitrina", doc_date=date.today())
        db.add(d); db.flush()
        db.add(StockDocLine(doc_id=d.id, product_id=p.id, qty=1, unit_cost=2923)); db.commit()
        sid, did = s.id, d.id
    with TestClient(app) as c:
        c.post("/login", data={"login": settings.owner_login, "password": "owner-pass-1"})
        c.post(f"/stock/suppliers/{sid}/advance", data={"action": "add", "amount": "859", "comment": "переплата"})
        assert "Передоплата (аванс)" in c.get(f"/stock/suppliers/{sid}/card").text
        c.post(f"/stock/suppliers/{sid}/advance", data={"action": "use", "doc": str(did)})
    with SessionLocal() as db:
        assert db.get(Supplier, sid).advance == 0
        g = pay.find_group(db, pay.group_key(db.get(StockDoc, did)))
        assert round(g.left, 2) == 2923 - 859
