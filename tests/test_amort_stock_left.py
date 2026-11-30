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


def test_inventory_list_sum_uses_product_cost():
    from app.models import StockDoc, StockDocLine
    from app.services import stock as st
    with SessionLocal() as db:
        p = Product(name="Інв сума тест", name_norm="інв сума тест", warehouse="vitrina", price=0, cost=300, coef=2, active=True)
        db.add(p); db.flush()
        d = st.new_doc(db, "inventory", wh_from="vitrina")
        d.lines.append(StockDocLine(product_id=p.id, qty=4))
        db.commit()
        r = next(x for x in st.doc_rows(db, "inventory") if x.doc.id == d.id)
        assert r.total == 600


def test_prev_half_counted_before_accrual():
    from datetime import date as _d
    with SessionLocal() as db:
        p = Product(name="Апарат півмісяць тест", name_norm="апарат півмісяць тест", warehouse="equip", price=0, active=True)
        db.add(p); db.flush()
        a = AmortAsset(name="Апарат півмісяць", kind="device", cost=10000, life_years=5, rate=100, product_id=p.id, active=True)
        db.add(a); db.flush()
        db.add(StockMove(product_id=p.id, warehouse="equip", qty=-3, kind="procedure", at=datetime(2026, 11, 20, 12), ref="proc:1"))
        db.commit()
        t = am.totals(db, a, _d(2026, 12, 1))
        assert t["fixed"] == 300 and t["diff"] == 300
