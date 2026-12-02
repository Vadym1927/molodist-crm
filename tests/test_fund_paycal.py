from datetime import date

from app.models import SessionLocal, AmortAsset, AmortTxn, PayItem, FinOp
from app.services import amort as am, paycal


def test_paycal_debt_from_fund_goes_to_fund_expenses():
    with SessionLocal() as db:
        db.add(AmortAsset(name="Апарат фонд тест", kind="device", cost=1000, life_years=5, rate=1, cashbox="Фонд тест каса", active=True))
        it = PayItem(name="Інвертор тест · 3", group="debt", article="Зобовʼязання Розтермінування", amount=7904, due=date(2026, 12, 2),
                     status="planned", cashbox="Фонд тест каса")
        db.add(it); db.commit()
        op = paycal.pay(db, it, 7904, date(2026, 12, 2), "Фонд тест каса", None)
        t = db.query(AmortTxn).filter(AmortTxn.finop_id == op.id).one()
        assert t.kind == "expense" and t.amount == 7904 and t.note == "Інвертор тест · 3"
        assert am.sync_paycal_expenses(db) == 0
        db.get(FinOp, op.id).deleted_at = __import__("datetime").datetime.utcnow(); db.commit()
        assert t.id not in [x.id for x in am.txns(db, kind="expense")]
