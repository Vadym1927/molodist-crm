from datetime import date, datetime

from app.models import SessionLocal, User, Doctor, Appointment, Patient
from app.services import calendar as cal, tg_notify as tn


def test_chief_sees_all_appointments():
    with SessionLocal() as db:
        d1, d2 = Doctor(name="Лікар Чіф Тест"), Doctor(name="Лікар Інший Тест")
        db.add_all([d1, d2]); db.flush()
        p = Patient(full_name="Пацієнт Календар Чіф")
        db.add(p); db.flush()
        day = date(2027, 3, 3)
        db.add(Appointment(patient_id=p.id, doctor_id=d2.id, start=datetime(2027, 3, 3, 10), end=datetime(2027, 3, 3, 11), status="booked"))
        u = User(login="chief_test_doc", name="Чіф", role="doctor", doctor_id=d1.id, password_hash="x")
        db.add(u); db.commit()
        assert cal.own_only(db, u)
        n0 = sum(1 for e in cal.events(db, u, day, 1)[day] if e.patient_id == p.id)
        tn.set_chief(db, d1.id, True)
        assert not cal.own_only(db, u)
        n1 = sum(1 for e in cal.events(db, u, day, 1)[day] if e.patient_id == p.id)
        tn.set_chief(db, d1.id, False)
        assert n0 == 0 and n1 >= 1
