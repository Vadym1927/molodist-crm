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
