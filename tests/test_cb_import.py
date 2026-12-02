from datetime import date

from app.models import SessionLocal, Appointment, Patient
from app.integrations import cleverbox as cbx


class FakeCB:
    def __init__(self):
        self.days = []

    def visits_on(self, day):
        self.days.append(day)
        if day == date(2026, 12, 4):
            return [{"id": 990202, "client_id": 7770001, "client": {"name": "Тест Імпорт Анна", "phone": "380500000001"},
                     "date_start": "2026-12-04 15:00:00", "date_end": "2026-12-04 16:00:00", "total": "2400",
                     "services": [{"id": 1, "name": "Лазер Basic"}], "master": "Невідомий Лікар"},
                    {"id": 1, "client_id": 1, "date_start": "2026-12-04 10:00:00"}]
        return []


def test_parse_and_import():
    w = cbx.parse_visit_lines("Анна Константинова\t990202\t04.12.26 15:00\tДзеціна\t2400.00\nХтось 990299 12.12.26 12:00")
    assert w == {990202: date(2026, 12, 4), 990299: date(2026, 12, 12)}
    with SessionLocal() as db:
        fake = FakeCB()
        rep = cbx.import_visits(db, w, cb=fake)
        assert rep["added"] == [990202] and rep["missing"] == [990299]
        a = db.query(Appointment).filter(Appointment.cb_record_id == 990202).one()
        assert a.start.hour == 15 and a.end.hour == 16 and db.get(Patient, a.patient_id).full_name == "Тест Імпорт Анна"
        rep2 = cbx.import_visits(db, {990202: date(2026, 12, 4)}, cb=fake)
        assert rep2["exists"] == [990202] and not rep2["added"]


def test_reconcile():
    from datetime import datetime
    class CB:
        def visits_on(self, day):
            if day == date(2026, 12, 4):
                return [{"id": 990301, "client_id": 7770002, "client": {"name": "Звірка Нова"}, "date_start": "2026-12-04 10:00:00",
                         "date_end": "2026-12-04 11:00:00", "services": [{"id": 1, "name": "Пілінг"}]},
                        {"id": 990302, "client_id": 7770003, "client": {"name": "Звірка Скасована"}, "date_start": "2026-12-04 12:00:00",
                         "status": 6, "services": [{"id": 1, "name": "Пілінг"}]},
                        {"id": 990303, "client_id": 7770004, "client": {"name": "Звірка Ручна"}, "date_start": "2026-12-04 14:00:00",
                         "services": [{"id": 1, "name": "Пілінг"}]}]
            return []
    with SessionLocal() as db:
        p = Patient(full_name="Звірка Ручна", cleverbox_id=7770004)
        db.add(p); db.flush()
        db.add(Appointment(patient_id=p.id, start=datetime(2026, 12, 4, 14), end=datetime(2026, 12, 4, 15), status="booked"))
        db.commit()
        r = cbx.reconcile_visits(db, date(2026, 12, 4), date(2026, 12, 5), cb=CB())
        assert r["total"] == 2 and r["ok"] == 1 and [m["id"] for m in r["missing"]] == [990301] and not r["added"]
        r = cbx.reconcile_visits(db, date(2026, 12, 4), date(2026, 12, 5), apply=True, cb=CB())
        assert r["added"] == [990301] and not r["missing"]
        a = db.query(Appointment).filter(Appointment.cb_record_id == 990301).one()
        a.start = datetime(2026, 12, 4, 11); db.commit()
        r = cbx.reconcile_visits(db, date(2026, 12, 4), date(2026, 12, 4), cb=CB())
        assert [m["id"] for m in r["moved"]] == [990301]
        a.cb_record_id = 990399; db.commit()
        r = cbx.reconcile_visits(db, date(2026, 12, 4), date(2026, 12, 4), cb=CB())
        assert [m["id"] for m in r["gone"]] == [990399] and [m["id"] for m in r["sameday"]] == [990301]


def test_reconcile_sameday_and_stale():
    from datetime import datetime
    from app.models import Visit
    class CB:
        def visits_on(self, day):
            return [{"id": 990401, "client_id": 7770010, "client": {"name": "Той Самий День"}, "date_start": "2026-12-04 16:00:00", "status": 1,
                     "services": [{"id": 1, "name": "Пілінг"}]}] if day == date(2026, 12, 4) else []
    with SessionLocal() as db:
        p = Patient(full_name="Той Самий День", cleverbox_id=7770010)
        p2 = Patient(full_name="Застарілий Рядок", cleverbox_id=7770011)
        db.add_all([p, p2]); db.flush()
        db.add(Appointment(patient_id=p.id, start=datetime(2026, 12, 4, 10), end=datetime(2026, 12, 4, 11), status="booked"))
        db.add(Visit(source="cb_visit", external_id="990402-1", patient_id=p2.id, service_name="Лазер", starts_at=datetime(2026, 12, 4, 15),
                     status="booked"))
        db.commit()
        r = cbx.reconcile_visits(db, date(2026, 12, 4), date(2026, 12, 4), apply=True, cb=CB())
        assert [x["id"] for x in r["sameday"]] == [990401] and not r["added"] and [x["id"] for x in r["stale"]] == [990402]
        assert [x["name"] for x in r["crm_only"]] == ["Той Самий День"]
        r = cbx.reconcile_visits(db, date(2026, 12, 4), date(2026, 12, 4), cb=CB(), prune=True)
        assert r["pruned"] == 1 and db.query(Visit).filter(Visit.external_id == "990402-1").count() == 0
