from datetime import datetime

from app.models import SessionLocal, Product, StockMove, Task
from app.services import price_tags as pt, tg_notify


def test_price_tag_task_on_change(monkeypatch):
    monkeypatch.setattr(tg_notify, "send_text", lambda chat, text: True)
    with SessionLocal() as db:
        a = Product(name="Крем цінник ТЕСТ", name_norm="крем цінник тест", price=1000)
        b = Product(name="Не на вітрині ТЕСТ", name_norm="не на вітрині тест", price=500)
        db.add_all([a, b]); db.flush()
        db.add(StockMove(product_id=a.id, warehouse="vitrina", qty=2, kind="supply", at=datetime.now()))
        db.commit()
        pt.check(db)                                             # перший запуск — лише запамʼятати
        assert not [c for c in pt.check(db) if c["id"] == a.id]
        a.price, b.price = 1150, 600
        db.commit()
        ch = pt.check(db)
        assert [c for c in ch if c["id"] == a.id and c["old"] == 1000 and c["new"] == 1150] and not [c for c in ch if c["id"] == b.id]
        t = db.query(Task).filter(Task.source_key == f"pricetag:{a.id}:1150.00").one()
        assert "Перебити цінник" in t.title and "1 000" in t.description and t.assignee_role == "admin"
        assert not [c for c in pt.check(db) if c["id"] == a.id]  # удруге не повторює
