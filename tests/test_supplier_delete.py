from fastapi.testclient import TestClient

from app.config import settings
from app.main import app
from app.models import SessionLocal, Product, Supplier, User
from app.security import hash_password


def test_delete_empty_supplier_only():
    with SessionLocal() as db:
        a, b = Supplier(name="Випадковий ТЕСТ"), Supplier(name="З товаром ТЕСТ")
        db.add_all([a, b, Product(name="Товар пост тест", name_norm="товар пост тест", supplier="З товаром ТЕСТ")])
        u = db.query(User).filter_by(login=settings.owner_login).first()
        db.commit()
        ia, ib = a.id, b.id
    settings.admin_password = "owner-pass-1"
    with TestClient(app) as c:
        c.post("/login", data={"login": settings.owner_login, "password": "owner-pass-1"})
        with SessionLocal() as db:
            u = db.query(User).filter_by(login=settings.owner_login).first()
            u.delete_pw_hash = hash_password("del-pass-77")
            db.commit()
        c.post(f"/stock/suppliers/{ia}/delete", data={"del_password": "wrong"})
        c.post(f"/stock/suppliers/{ib}/delete", data={"del_password": "del-pass-77"})
        with SessionLocal() as db:
            assert db.get(Supplier, ia) and db.get(Supplier, ib)
        c.post(f"/stock/suppliers/{ia}/delete", data={"del_password": "del-pass-77"})
        with SessionLocal() as db:
            assert db.get(Supplier, ia) is None and db.get(Supplier, ib)
