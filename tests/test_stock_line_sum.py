from datetime import date

from fastapi.testclient import TestClient

from app.config import settings
from app.main import app
from app.models import SessionLocal, Product, StockDoc, StockDocLine


def test_supply_line_total_sets_unit_cost():
    with SessionLocal() as db:
        p = Product(name="Сума рядка тест", name_norm="сума рядка тест")
        db.add(p)
        db.flush()
        d = StockDoc(kind="supply", number="SUM-T1", doc_date=date(2026, 12, 3), wh_to="vitrina")
        d.lines.append(StockDocLine(product_id=p.id, qty=3, unit_cost=100))
        db.add(d)
        db.commit()
        did, lid = d.id, d.lines[0].id
    settings.admin_password = "owner-pass-1"
    with TestClient(app) as c:
        c.post("/login", data={"login": settings.owner_login, "password": "owner-pass-1"})
        h = c.get(f"/stock/docs/{did}").text
        assert f'name="sum_{lid}"' in h and 'value="300.00"' in h
        c.post(f"/stock/docs/{did}", data={f"qty_{lid}": "3", f"cost_{lid}": "100", f"sum_{lid}": "1000"})
        with SessionLocal() as db:
            assert abs(db.get(StockDocLine, lid).unit_cost - 333.333333) < 1e-5
        c.post(f"/stock/docs/{did}", data={f"qty_{lid}": "4", f"cost_{lid}": "250", f"sum_{lid}": "1000"})
        with SessionLocal() as db:
            assert db.get(StockDocLine, lid).unit_cost == 250       # сума збігається з к-сть × ціна — ціна як є
