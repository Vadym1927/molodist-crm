from datetime import date

from app.models import SessionLocal, ConsignLot, Product, StockDoc, StockDocLine, Supplier
from app.services import consign as cs, stock


def test_return_reduces_consignment_and_cancel_restores():
    with SessionLocal() as db:
        db.add(Supplier(name="КОНС ПОВЕРН", consignment=True))
        p = Product(name="Крем поверн", name_norm="крем поверн", supplier="КОНС ПОВЕРН")
        db.add(p)
        db.flush()
        a = ConsignLot(supplier="КОНС ПОВЕРН", invoice="R1", inv_date=date(2026, 1, 1), product_id=p.id, name=p.name, qty=3, cost=1000, sold=2)
        b = ConsignLot(supplier="КОНС ПОВЕРН", invoice="R2", inv_date=date(2026, 6, 1), product_id=p.id, name=p.name, qty=5, cost=1100)
        db.add_all([a, b])
        d = StockDoc(kind="return", number="RET-T1", doc_date=date(2026, 12, 2), supplier="конс поверн", reason="supplier", wh_from="vitrina")
        d.lines.append(StockDocLine(product_id=p.id, qty=3))
        db.add(d)
        db.commit()
        assert cs.overview(db, "КОНС ПОВЕРН")["on_hand_qty"] == 6
        stock.post(db, d)
        v = cs.overview(db, "КОНС ПОВЕРН")
        assert (a.qty, b.qty) == (2, 3) and v["on_hand_qty"] == 3 and v["on_hand"] == 3300 and v["to_pay"] == 0
        assert cs.apply_return(db, d) == [] and cs.backfill_returns(db, date(2026, 12, 1)) == 0      # двічі не застосовується
        stock.cancel(db, d)
        assert (a.qty, b.qty) == (3, 5) and cs.overview(db, "КОНС ПОВЕРН")["on_hand_qty"] == 6
