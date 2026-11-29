from datetime import datetime

from app.models import SessionLocal, Product, StockMove, AmortAsset, AmortPeriod, SyncState
from app.services import amort as am


def test_consumable_left_from_stock():
    with SessionLocal() as db:
        p = Product(name="Мотор тест залишок", name_norm="мотор тест залишок", warehouse="equip", price=0, active=True)
        db.add(p); db.flush()
        a = AmortAsset(name="Мотор тест", kind="consumable", cost=62000, resource=24000, unit="хвилина", rate=2.5833, product_id=p.id, active=True)
        db.add(a); db.flush()
        db.add(AmortPeriod(asset_id=a.id, year=2025, month=11, half=1, procs=500, qty=24430, amount=63000, source="sheet"))
        db.add(StockMove(product_id=p.id, warehouse="equip", qty=24000, kind="opening", at=datetime(2025, 11, 1)))
        db.add(StockMove(product_id=p.id, warehouse="equip", qty=-23189, kind="procedure", at=datetime(2025, 11, 2)))
        old = db.get(SyncState, "stock_ledger_start")
        prev = old.value if old else None
        db.merge(SyncState(key="stock_ledger_start", value="2025-11-01T00:00:00"))
        db.commit()
        try:
            t = am.totals(db, a)
            assert t["resource_left"] == 811 and t["from_stock"] and not t["over"] and t["used_periods"] == 24430
        finally:
            st = db.get(SyncState, "stock_ledger_start")
            if prev is None:
                db.delete(st)
            else:
                st.value = prev
            db.commit()
