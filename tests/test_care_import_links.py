from app.models import SessionLocal, Patient
from app.services import care_bot as cb


def test_import_links_by_phone():
    with SessionLocal() as db:
        a = Patient(full_name="Імпортенко Алла Іванівна", phone="+38 (050) 777-00-11")
        b = Patient(full_name="Старий Власник", phone="+380507770022", telegram_chat_id="900001")
        db.add_all([a, b]); db.commit()
        r = cb.import_links(db, "900001\tallaim\tAlla\t380507770011\n900002\t\tNo Phone\n900003\tx\tГість\t380507779999\nсміття")
        assert r["linked"] == ["Імпортенко Алла Іванівна"] and r["no_phone"] == ["No Phone"] and len(r["no_card"]) == 1 and r["bad"] == 1
        db.refresh(a); db.refresh(b)
        assert a.telegram_chat_id == "900001" and a.telegram_username == "allaim" and b.telegram_chat_id is None
        assert cb.import_links(db, "900001;allaim;Alla;380507770011")["same"] == 1
