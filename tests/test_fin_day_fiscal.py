from datetime import datetime

from fastapi.testclient import TestClient

from app.config import settings
from app.main import app
from app.models import SessionLocal, Sale, User
from app.security import hash_password
from app.services import finops as fo


def test_fiscal_state_and_admin_access():
    now = datetime.now().replace(microsecond=0)
    with SessionLocal() as db:
        a = Sale(at=now, total=100, status="paid", fiscal={"fiscal_code": "TST-1", "url": "https://check.checkbox.ua/x"})
        b = Sale(at=now, total=200, status="paid", fiscal={"error": "зміна не відкрита"})
        c = Sale(at=now, total=300, status="paid")
        d = Sale(at=now, total=50, status="paid", fiscal={"no_rro": True})
        db.add_all([a, b, c, d])
        if not db.query(User).filter_by(login="adm_fday").first():
            db.add(User(login="adm_fday", name="Адмін День", role="admin", active=True, password_hash=hash_password("adm-pass-12")))
        db.commit()
        assert [fo.fiscal_state(x)["k"] for x in (a, b, c, d)] == ["ok", "error", "none", "norro"]
        fc = fo.fiscal_counts(fo.crm_checks(db, now.date(), now.date()))
        assert fc["problem"] >= 2 and fc["problem_sum"] >= 500 and fc["ok"] >= 1
    with TestClient(app) as cl:
        cl.post("/login", data={"login": "adm_fday", "password": "adm-pass-12"})
        h = cl.get("/finance/day").text
        assert "Фіскалізація" in h and "зміна не відкрита" in h and "Не фіскалізовано" in h and "TST-1" in h
        assert "/finance/pnl" not in h and "Взаєморозрахунки" not in h
        assert cl.get("/finance/sales").status_code == 403
