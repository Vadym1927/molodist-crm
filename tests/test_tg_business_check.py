from app.config import settings
from app.models import SessionLocal
from app.services import tg_business as tb


class _R:
    def __init__(self, js): self._js = js
    def json(self): return self._js


class _Http:
    def __init__(self, conn): self.conn = conn
    def get(self, url, **kw): return _R({"ok": True, "result": {"username": "crm_bot"}})
    def post(self, url, **kw): return _R(self.conn)


def test_refresh_updates_state():
    old, settings.telegram_bot_token = settings.telegram_bot_token, "T:1"
    try:
        _run()
    finally:
        settings.telegram_bot_token = old


def _run():
    with SessionLocal() as db:
        tb.save_cfg(db, {"connection_id": "c1", "enabled": False, "can_reply": False, "account": "MOLODIST"})
        ok, msg = tb.refresh(db, _Http({"ok": True, "result": {"id": "c1", "is_enabled": True, "user": {"id": 5, "first_name": "MOLODIST"},
                                                              "rights": {"can_reply": True}}}))
        assert ok and "Підключено" in msg and tb.cfg(db)["enabled"] and tb.cfg(db)["can_reply"]
        ok, msg = tb.refresh(db, _Http({"ok": True, "result": {"id": "c1", "is_enabled": False, "user": {"id": 5}}}))
        assert not ok and "вимкнено" in msg and not tb.cfg(db)["enabled"]
        ok, msg = tb.refresh(db, _Http({"ok": False, "description": "Bad Request: BUSINESS_CONNECTION_INVALID"}))
        assert not ok and "недійсне" in msg
        tb.save_cfg(db, {})
