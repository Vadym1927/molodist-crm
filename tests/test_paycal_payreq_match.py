from datetime import date

from app.models import SessionLocal, FinOp, PayItem
from app.services import paycal as pc


def test_payreq_item_closes_by_exact_amount_other_article():
    with SessionLocal() as db:
        it = PayItem(due=date(2031, 3, 5), name="Рахунок ТЕСТ-1 · ФОП Тест", group="purchase", article="Закупка товара", cashbox="Бондар-тест",
                     amount=3274.21, status="approved", source="payreq", ref="payreq:999001")
        other = PayItem(due=date(2031, 3, 5), name="Рахунок ТЕСТ-2", group="purchase", article="Закупка товара", cashbox="Бондар-тест",
                        amount=500.00, status="approved", source="payreq", ref="payreq:999002")
        op = FinOp(day=date(2031, 3, 4), kind="expense", category="Закупка косметика вітрина", amount=3274.21, cashbox="Фонд-тест")
        db.add_all([it, other, op])
        db.commit()
        assert pc.match_paid(db, [it, other]) == 1
        assert it.status == "paid" and it.finop_id == op.id and it.cashbox == "Фонд-тест" and other.status == "approved"
