from datetime import date, datetime, timedelta

from app.integrations import messaging
from app.models import Appointment, Patient, SessionLocal
from app.services import care_bot as cb


def test_sms_fallback_and_per_feature_live(monkeypatch):
    tg, sms = [], []
    monkeypatch.setattr(messaging, "send_to_patient", lambda p, t, **k: tg.append(p.id) or messaging.SendResult(False, "telegram", error="немає"))
    monkeypatch.setattr(messaging, "send_telegram", lambda chat, t, **k: tg.append(chat) or messaging.SendResult(True, "telegram"))
    monkeypatch.setattr(messaging, "send_turbosms", lambda ph, t, ch, *a, **k: sms.append((ph, t, ch, k.get("internal"))) or messaging.SendResult(True, "sms"))
    now = datetime(2031, 5, 10, 10, 0)
    with SessionLocal() as db:
        a_p = Patient(full_name="Смсенко Ірина Петрівна", phone="+380501110001", birthday=date(1990, 5, 10))
        b_p = Patient(full_name="Ботенко Ольга Іванівна", phone="+380501110002", telegram_chat_id="tg-777001")
        db.add_all([a_p, b_p]); db.flush()
        t1 = datetime(2031, 5, 11, 14, 30)
        a1 = Appointment(patient_id=a_p.id, start=t1, end=t1 + timedelta(hours=1), status="booked")
        a2 = Appointment(patient_id=b_p.id, start=t1, end=t1 + timedelta(hours=1), status="booked")
        a3 = Appointment(patient_id=a_p.id, start=now + timedelta(minutes=100), end=now + timedelta(minutes=160), status="booked")
        db.add_all([a1, a2, a3]); db.commit()
        c = cb.cfg(db)
        c["features"].update({"reminders": True, "remind_2h": True, "birthday": True})
        c.update({"test_only": True, "testers": "", "sms_fallback": True, "clinic_phone": "0931112233", "remind_hour": 10,
                  "live": {"reminders": False, "remind_2h": True, "birthday": False}})
        cb.save_cfg(db, c)
        assert a1 not in cb.due_reminders(db, now)                           # напередодні — ще лише тестувальникам
        r = cb.send_2h(db, now)                                              # за 2 години — уже всім, Telegram не доставив → SMS
        assert r["sent"] >= 1 and any(ph == "+380501110001" and "сьогодні о 11:40" in t and ch == ["sms"] and internal for ph, t, ch, internal in sms)
        n = len(sms)
        cb.send_birthdays(db, now)
        assert len(sms) == n                                                 # день народження не «усім» → нічого
        c["live"]["reminders"] = True
        cb.save_cfg(db, c)
        due = cb.due_reminders(db, now)
        assert a1 in due and a2 in due
        c["sms_types"] = {"reminders": False, "remind_2h": True, "birthday": True}       # напередодні — без SMS: лише ті, хто в боті
        cb.save_cfg(db, c)
        assert a1 not in cb.due_reminders(db, now) and a2 in cb.due_reminders(db, now)
        c["sms_types"]["reminders"] = True
        cb.save_cfg(db, c)
        cb.send_reminders(db, now)
        assert "tg-777001" in tg and a2.bot_remind_at and a1.bot_remind_at
        txt = [t for ph, t, *_ in sms if ph == "+380501110001" and "11.05" in t][0]
        assert txt == "MOLODIST: чекаємо вас 11.05 о 14:30. Змінити час: 0931112233" and len(txt) <= 70
        assert not any(ph == "+380501110002" for ph, *_ in sms)              # у кого є бот — SMS не йде
        c["sms_fallback"] = False; c["sms_types"] = {}; c["features"] = {k: False for k in c["features"]}; c["live"] = {}; cb.save_cfg(db, c)
