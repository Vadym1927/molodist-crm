"""Поставка «без оплати» (подарунок): не борг, платежі не розносяться; позначку не можна ставити на вже оплачену."""
from datetime import date

from fastapi.testclient import TestClient

from app.config import settings
from app.main import app

from app.models import SessionLocal, StockDoc, StockDocLine, Product
from app.services import payments as pay


def _doc(db, sup, cost):
    p = Product(name=f"NP {sup} {cost}", name_norm=f"np {sup} {cost}".lower(), cost=cost); db.add(p); db.flush()
    d = StockDoc(kind="supply", number=f"NP-{cost}", status="posted", supplier=sup, doc_date=date(2026, 12, 4), wh_to="vitrina")
    db.add(d); db.flush()
    db.add(StockDocLine(doc_id=d.id, product_id=p.id, qty=2, unit_cost=cost)); db.commit()
    return d


def test_no_pay():
    settings.admin_password = "owner-pass-1"
    with TestClient(app) as client:
        client.post("/login", data={"login": settings.owner_login, "password": "owner-pass-1"})
        _run(client)


def _run(client):
    db = SessionLocal()
    try:
        gift, paid = _doc(db, "NoPay Sup", 100), _doc(db, "NoPay Sup", 300)
        gid, pid = gift.id, paid.id
        assert round(sum(g.left for g in pay.groups(db, "NoPay Sup", only_open=True))) == 800
    finally:
        db.close()
    r = client.post(f"/stock/docs/{gid}/no-pay", data={"on": "1"}, follow_redirects=False)
    assert r.status_code == 303
    db = SessionLocal()
    try:
        gs = pay.groups(db, "NoPay Sup", only_open=True)
        assert [x.id for g in gs for x in g.docs] == [pid] and round(sum(g.left for g in gs)) == 600
        assert pay.find_group(db, pay.group_key(db.get(StockDoc, gid))) is None
    finally:
        db.close()
    h = client.get(f"/stock/docs/{gid}").text
    assert "Без оплати" in h and 'id="pay"' not in h
    # оплачену — не можна
    client.post(f"/stock/docs/{pid}/pay", data={"action": "paid", "fop": "", "amount": "100"}, follow_redirects=False)
    client.post(f"/stock/docs/{pid}/no-pay", data={"on": "1"}, follow_redirects=False)
    db = SessionLocal()
    try:
        assert not db.get(StockDoc, pid).no_pay
    finally:
        db.close()
    client.post(f"/stock/docs/{gid}/no-pay", data={}, follow_redirects=False)
    db = SessionLocal()
    try:
        assert len(pay.groups(db, "NoPay Sup", only_open=True)) == 2
    finally:
        db.close()
