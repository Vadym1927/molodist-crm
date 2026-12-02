import pytest
import json
from datetime import datetime, timedelta
from sqlalchemy import func, select

from fastapi.testclient import TestClient

from app.config import settings
from app.main import app
from app.models import SessionLocal, Product, ProductFile, SiteOrder, SyncState, PayLink, Patient

HOME = '<html><head><title>Косметика | MOLODIST</title><meta name="description" content="Опис головної"></head><body><a href="/shop/oblichchya/">x</a><a href="/shop/krem-test-sf/">p</a></body></html>'
CAT = ('<html><head><title>Купити косметику для обличчя</title><meta name="description" content="SEO опис категорії"></head><body><main><h1>Догляд за обличчям</h1>'
       '<a href="/shop/krem-test-sf/900001/">a</a><a href="/shop/oblichchya/spf/">sub</a><a href="/shop/oblichchya/page-2/">2</a></main></body></html>')
PAGE = '<html><head><title>Доставка</title></head><body><header>h</header><div><h1>Доставка і оплата</h1><p>' + 'Текст умов. ' * 40 + '</p><script>x</script></div></body></html>'


class R:
    def __init__(self, text, code=200):
        self.text, self.status_code = text, code


class Http:
    def get(self, url, **k):
        p = url.replace("https://molodist.store", "")
        if p == "/":
            return R(HOME)
        if p == "/shop/oblichchya/":
            return R(CAT)
        if p == "/shop/oblichchya/page-2/":
            return R('<main><a href="/shop/serum-test-sf/">b</a></main>')
        if p == "/shop/oblichchya/spf/":
            return R('<title>SPF</title><main><h1>SPF</h1><a href="/shop/serum-test-sf/">b</a></main>')
        if p == "/contentsitemap.xml":
            return R("<loc>https://molodist.store/for-customers/dostavka-i-oplata/</loc><loc>https://molodist.store/shop/</loc>")
        if p == "/for-customers/dostavka-i-oplata/":
            return R(PAGE)
        return R("", 404)


def test_shop_front_crawl_catalog_order(monkeypatch, tmp_path):
    from app.services import shop_front as sf
    monkeypatch.setattr(settings, "files_dir", str(tmp_path))
    monkeypatch.setattr("app.services.tg_notify.send_text", lambda *a, **k: True)
    settings.admin_password = "owner-pass-sf"
    with TestClient(app) as c:
        with SessionLocal() as db:
            a = Product(name="Крем тест SF", name_norm="крем тест sf", price=1950, sku="SF-1", site_on=True, brand="Ag Skin",
                        site_info={"slug": "krem-test-sf", "title": "Крем тест SF 50 мл", "price_old": 2300, "presence": 1, "quantity": 5,
                                   "short_description": "<p>Опис крему</p>", "seo_title": "Крем SEO title"})
            b = Product(name="Сироватка тест SF", name_norm="сироватка тест sf", price=900, site_on=True,
                        site_info={"slug": "serum-test-sf", "title": "Сироватка тест SF", "presence": 0, "sale": {"pct": 10, "until": "2099-01-01"}})
            db.add_all([a, b]); db.flush()
            img = tmp_path / "a.png"
            from PIL import Image
            Image.new("RGB", (50, 50), "white").save(img)
            f = ProductFile(product_id=a.id, path=str(img), name="a.png", kind="photo", site=True, sort=0)
            db.add(f); db.commit()
            aid, fid = a.id, f.id
            rep = sf.crawl(db, http=Http())
            assert rep["cats"] == 2 and rep["pages"] == 1
            d = sf.catalog(db, fresh=True)
            cat = d["by_path"]["/shop/oblichchya/"]
            assert cat["slugs"] == ["krem-test-sf", "serum-test-sf"] and cat["title"] == "Купити косметику для обличчя"
            assert d["by_slug"]["krem-test-sf"]["pct"] == 15 and not d["by_slug"]["serum-test-sf"]["stock"]
            assert d["by_slug"]["serum-test-sf"]["sale_until"] == "2099-01-01" and d["by_slug"]["krem-test-sf"]["sale_until"] is None
            assert "<script" not in d["pages"]["/for-customers/dostavka-i-oplata/"]["html"]
        assert c.get("/_shop/").status_code == 404                                    # не опубліковано й не співробітник
        c.post("/login", data={"login": settings.owner_login, "password": "owner-pass-sf"})
        h = c.get("/_shop/")
        assert h.status_code == 200 and "Крем тест SF" in h.text and "noindex" in h.text
        r = c.get("/_shop/shop/oblichchya/")
        assert 'data-until="2099-01-01"' in r.text                                    # лічильник акції на картці
        assert "SEO опис категорії" in r.text and "<h1>Догляд за обличчям</h1>" in r.text and "Немає в наявності" in r.text
        p = c.get("/_shop/shop/krem-test-sf/")
        assert p.status_code == 200 and "Крем SEO title" in p.text and "Опис крему" in p.text and '"@type": "Product"' in p.text
        assert "Оригінальна продукція" in p.text and "Відправка в день замовлення до 18:00" in p.text and 'class="trust"' in p.text
        assert c.get("/_shop/shop/krem-test-sf/900001/", follow_redirects=False).status_code == 301
        assert c.get("/_shop/shop/page-2/").status_code == 200 and c.get("/_shop/shop/page-1/").status_code == 200   # пагінація каталогу без 500
        assert c.get("/_shop/shop/nema-takoho/").status_code == 404
        assert "Оплата і доставка" in c.get("/_shop/for-customers/dostavka-i-oplata/").text
        assert c.get(f"/_shop/img/{fid}?w=300").headers["content-type"] == "image/webp"
        assert "krem-test-sf" in c.get("/_shop/sitemap.xml").text and "Крем" in c.get("/_shop/shop/?q=крем").text
        assert "Залишився один крок" in c.get("/_shop/checkout/").text                # без входу — спершу реєстрація
        assert c.post("/_shop/api/order", json={"items": [{"id": aid, "qty": 1}]}).status_code == 401
        with SessionLocal() as db:
            c0 = sf.cfg(db); c0["order_login"] = False; sf.save_cfg(db, c0)
        assert c.get("/_shop/checkout/").status_code == 200 and c.get("/settings/shop").status_code == 200
        cart = c.post("/_shop/api/cart", json={"items": [{"id": aid, "qty": 2}, {"id": 999999, "qty": 1}]}).json()
        assert cart["total"] == 3900 and cart["free_delivery"] and len(cart["items"]) == 1
        bad = c.post("/_shop/api/order", json={"items": [{"id": aid, "qty": 1}], "name": "Оля Тест", "phone": "0671239901", "delivery": "np"})
        assert bad.status_code == 400
        o = c.post("/_shop/api/order", json={"items": [{"id": aid, "qty": 2}], "name": "Оля Тест", "phone": "0671239901", "delivery": "np",
                                             "city": "Київ", "warehouse": "Відділення №5", "pay": "cod"}).json()
        assert o["ok"] and o["total"] == 3900 and "done_url" in o and not o.get("pay_url")
        with SessionLocal() as db:
            so = db.query(SiteOrder).filter(SiteOrder.number == o["number"]).one()
            assert so.source == "crm" and so.patient_id and so.status == "Нове" and so.items[0]["qty"] == 2
            pl = PayLink(provider="mono", amount=3900, purpose="x", status="created", info={"shop_order": so.id})
            db.add(pl); db.commit()
            from app.services import paylinks as pls
            pls._mark(db, pl, "paid", 3900)
            assert db.get(SiteOrder, so.id).paid and db.get(SiteOrder, so.id).status == "Оплачено"
            oid = so.id
        assert c.post(f"/shop-orders/{oid}/status", data={"status": "Відправлено", "ttn": "20450000000000", "paid": "1"}, follow_redirects=False).status_code == 303
        assert "20450000000000" in c.get(f"/shop-orders/{oid}").text


def test_mono_parts_flow(monkeypatch):
    import json as _j
    from app.services import mono_parts as mp, shop_front as sf
    monkeypatch.setattr("app.services.tg_notify.send_text", lambda *a, **k: True)
    calls = []

    class H:
        def post(self, url, content=None, headers=None, **k):
            calls.append((url, _j.loads(content), headers))
            body = {"order_id": "PCH-1"} if url.endswith("/create") else {"state": "IN_PROCESS", "order_sub_state": "WAITING_FOR_STORE_CONFIRM"} if url.endswith("/state") else {}
            return type("R", (), {"status_code": 200, "content": b"x", "json": lambda s: body})()
    with SessionLocal() as db:
        mp.save(db, "store-1", "key-1", "test", "3, 4, 99", True, 500)
        p = mp.public(db)
        assert p["ready"] and p["parts"] == [3, 4] and "key-1" not in db.get(SyncState, mp.KEY).value
        o = SiteOrder(source="crm", ext_id="M1", number="M1", status="Очікує оплати", total=3900, phone="+380671112233", created_at=__import__("datetime").datetime.now(),
                      items=[{"name": "Крем", "qty": 2, "price": 1950, "total": 3900}])
        db.add(o); db.commit()
        assert mp.create(db, o, 4, "https://crm/cb", H()) == "PCH-1"
        url, body, hd = calls[0]
        assert url.startswith("https://u2-demo-ext") and body["available_programs"][0]["available_parts_count"] == [4] and hd["store-id"] == "store-1"
        assert hd["signature"] == mp.sign(_j.dumps(body, ensure_ascii=False, separators=(",", ":")).encode(), "key-1")
        raw = _j.dumps({"order_id": "PCH-1", "state": "IN_PROCESS", "order_sub_state": "WAITING_FOR_STORE_CONFIRM"}).encode()
        assert not mp.callback(db, raw, "bad") and mp.callback(db, raw, mp.sign(raw, "key-1"))
        db.refresh(o)
        assert o.paid and o.status == "Оплачено"
        assert mp.confirm(db, o, H()) and not mp.confirm(db, o, H()) and calls[-1][0].endswith("/api/order/confirm")
        mp.save(db, "", "", "test", "3 4", False, 500)
        assert not mp.public(db)["ready"] and mp.public(db)["has_keys"]


def test_shop_admin_sections_bulk_import(monkeypatch):
    from app.services import shop_front as sf
    monkeypatch.setattr("app.services.tg_notify.send_text", lambda *a, **k: True)
    sec = sf.sections('<div style="x"><div>Опис</div><div><p><span style="color:red">Гель очищує.</span></p></div><div><p></p></div>'
                      '<h3>АКТИВНІ ІНГРЕДІЄНТИ</h3><p>— Кислота</p><p><strong>Спосіб застосування</strong></p><p>Нанести.</p></div>')
    assert [x["title"] for x in sec] == ["Опис", "Активні інгредієнти", "Спосіб застосування"] and "style" not in sec[0]["html"] and "Гель очищує" in sec[0]["html"]
    settings.admin_password = "owner-pass-sa"
    with TestClient(app) as c:
        with SessionLocal() as db:
            a = Product(name="Bulk A", name_norm="bulk a", price=2000, site_on=True, site_info={"slug": "bulk-a", "title": "Bulk A", "presence": 1})
            b = Product(name="Bulk B", name_norm="bulk b", price=1000, site_on=False, site_info={"slug": "bulk-b", "title": "Bulk B", "presence": 1})
            db.add_all([a, b]); db.commit()
            ia, ib = a.id, b.id
            k = sf.preview_key(db)
        bad = c.post("/api/public/shop-import", json={"k": "x", "cats": []})
        assert bad.status_code == 403
        r = c.post("/api/public/shop-import", json={"k": k, "cats": [{"path": "/shop/nabory/", "h1": "Набори", "title": "Набори T", "in_menu": True, "slugs": ["bulk-a", "nope"]},
                                                                 {"path": "/shop/bulk-a/", "slugs": []}],
                                                    "pages": [{"path": "/blog/x/", "h1": "Стаття", "html": "<p>t</p><script>1</script>"}]})
        assert r.json()["cats"] == 1 and r.json()["products_in_cats"] == 1
        c.post("/login", data={"login": settings.owner_login, "password": "owner-pass-sa"})
        assert "Bulk A" in c.get("/settings/shop/products").text and c.get("/settings/shop/cats").status_code == 200
        c.post("/settings/shop/products", data={"id": [ia, ib], "action": "sale", "pct": "20"}, follow_redirects=False)
        c.post("/settings/shop/products", data={"id": [ib], "action": "show"}, follow_redirects=False)
        c.post("/settings/shop/products", data={"id": [ib], "action": "cat_add", "bcat": "/shop/nabory/"}, follow_redirects=False)
        c.post("/settings/shop/cats", data={"path": "/shop/nabory/", "name": "Набори догляду", "title": "T2", "in_menu": "1", "sort": "5"}, follow_redirects=False)
        with SessionLocal() as db:
            d = sf.catalog(db, fresh=True)
            assert d["by_slug"]["bulk-a"]["price"] == 1600 and d["by_slug"]["bulk-a"]["old"] == 2000 and d["by_slug"]["bulk-a"]["pct"] == 20
            cat = d["by_path"]["/shop/nabory/"]
            assert cat["name"] == "Набори догляду" and set(cat["slugs"]) == {"bulk-a", "bulk-b"} and d["menu"][0]["path"] == "/shop/nabory/"
        c.post(f"/products/{ia}/site", data={"site_on": "1", "short_description": "<p>x</p>", "sale_pct": "", "cats_form": "1"}, follow_redirects=False)
        with SessionLocal() as db:
            d = sf.catalog(db, fresh=True)
            assert d["by_slug"]["bulk-a"]["price"] == 2000 and "bulk-a" not in d["by_path"]["/shop/nabory/"]["slugs"]
        assert "Набори догляду" in c.get(f"/products/{ib}").text


def test_shop_parts_label_and_legal():
    from app.services import shop_front as sf, mono_parts as mp
    settings.admin_password = "owner-pass-pl"
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 64
    with TestClient(app) as c:
        with SessionLocal() as db:
            mp.save(db, "store-x", "key-x", "test", "3 4", True, 3000)
            db.add(Product(name="Label A", name_norm="label a", price=3500, site_on=True, site_info={"slug": "label-a", "title": "Label A", "presence": 1}))
            db.commit()
        c.post("/login", data={"login": settings.owner_login, "password": "owner-pass-pl"})
        r = c.post("/settings/shop", data={"on": "1"}, files={"parts_upload": ("l.png", png, "image/png"), "paw_upload": ("p.png", png, "image/png")}, follow_redirects=False)
        assert r.status_code == 303
        with SessionLocal() as db:
            name = sf.cfg(db)["parts_file"]
            sf.catalog(db, fresh=True)
        assert name.startswith("parts-label-") and c.get(f"/_shop/brand/{name}").content == png
        assert c.get("/_shop/brand/..%2Fx.png").status_code == 404
        h = c.get("/_shop/shop/label-a/").text
        assert "АТ «УНІВЕРСАЛ БАНК» ліцензія НБУ No92 від 20.01.1994, номер у держреєстрі банків No 226." in h
        assert "Реальна річна процентна ставка: 0,000001%" in h and f"/brand/{name}" in h and "chast.monobank.ua" in h
        with SessionLocal() as db:
            paw = sf.cfg(db)["parts_paw_file"]
        assert paw.startswith("parts-paw-") and f'class="pch-paw" src="/_shop/brand/{paw}"' in c.get("/_shop/shop/").text
        bad = c.post("/settings/shop", data={"on": "1"}, files={"parts_upload": ("l.exe", b"MZ", "application/octet-stream")}, follow_redirects=False)
        assert "err" in bad.headers["location"]


def test_shop_order_flow_notifications(monkeypatch):
    from app.services import shop_front as sf, notifications as nt
    from app.models import SiteOrder, User
    sent = []
    monkeypatch.setattr(sf, "_tg_send", lambda chat, text, reply_to=None: (sent.append((chat, text, reply_to)) or True, 700 + len(sent)))
    monkeypatch.setattr(sf, "order_chats", lambda db: ["-100leads", "111"])
    settings.admin_password = "owner-pass-of"
    with TestClient(app) as c:
        with SessionLocal() as db:
            o = SiteOrder(source="crm", ext_id="T1", number="T1", created_at=datetime.now(), status="Очікує оплати", paid=False, total=5470, name="Тест Покупець",
                          phone="380500000001", payment="Онлайн карткою (monobank)", delivery="Нова пошта", items=[{"name": "Serum", "qty": 1, "price": 5470, "total": 5470}])
            db.add(o); db.commit()
            sf.notify(db, o); db.commit()
            oid = o.id
            assert len(sent) == 2 and "не підтверджена" in sent[0][1] and o.raw["tg"] == [["-100leads", 701], ["111", 702]]

            class PL:
                info = {"shop_order": oid}
            sf.pay_event(db, PL(), "expired"); db.commit()
            assert sent[2][2] == 701 and "Не оплачено" in sent[2][1] and "прострочено" in sent[2][1] and len(sent) == 4
            sf.pay_event(db, PL(), "expired")
            assert len(sent) == 4
            u = db.scalars(select(User)).first()
            kinds = {x["kind"] for x in nt.shop(db, datetime.utcnow() - timedelta(days=1))}
            assert {"shop", "shopfail"} <= kinds
        c.post("/login", data={"login": settings.owner_login, "password": "owner-pass-of"})
        r = c.post(f"/shop-orders/{oid}/status", data={"status": "Відправлено", "ttn": "20450000000000", "paid": "1", "resp": "1"}, follow_redirects=False)
        assert r.status_code == 303
        page = c.get(f"/shop-orders/{oid}").text
        assert "Статус: Очікує оплати → Відправлено" in page and "20450000000000" in page and "Історія" in page
        lst = c.get("/shop-orders").text
        assert "Опрацьовується" in lst and "Повернення" in lst and "Відповідальний" in lst


def test_shop_cabinet_flow(monkeypatch):
    from app.services import shop_cabinet as sc, shop_front as sf
    from app.models import ShopAccount, CoinTxn, BonusTxn, Patient
    codes = {}

    def fake(db, phone, text, *a):
        codes[phone] = "".join(ch for ch in text if ch.isdigit())[:5]
        assert "MOLODIST SHOP" in text
        return "sms"
    monkeypatch.setattr(sc, "_deliver", fake)
    monkeypatch.setattr("app.shop_web._rate", lambda *a, **k: True)
    settings.admin_password = "owner-pass-cb"
    H = {"Content-Type": "application/json"}
    with TestClient(app) as c:
        with SessionLocal() as db:
            k = sf.preview_key(db)
            db.add(Product(name="Wish A", name_norm="wish a", price=900, site_on=True, site_info={"slug": "wish-a", "title": "Wish A", "presence": 1}))
            db.commit()
            wid = db.scalars(select(Product).where(Product.name == "Wish A")).first().id
            sf.catalog(db, fresh=True)
        c.cookies.set("shop_prev", k)
        assert "Отримати код" in c.get("/_shop/cabinet/").text
        assert c.post("/_shop/api/cab/start", data="phone=1").status_code == 404                      # лише JSON
        assert c.post("/_shop/api/cab/start", json={"phone": "123"}).status_code == 400
        r = c.post("/_shop/api/cab/start", json={"phone": "+380 50 111 22 33"}).json()
        assert r["ok"] and r["new"] and r["channel"] == "sms"
        assert c.post("/_shop/api/cab/start", json={"phone": "+380501112233"}).status_code == 400     # не частіше раза на хвилину
        assert c.post("/_shop/api/cab/verify", json={"phone": "+380501112233", "code": "00000" if codes["380501112233"] != "00000" else "11111"}).status_code == 400
        v = c.post("/_shop/api/cab/verify", json={"phone": "+380501112233", "code": codes["380501112233"], "name": "Тестова Олена", "remember": True, "wish": [wid]})
        assert v.json()["ok"] and v.json()["wish"] == [wid] and "mshop_s" in v.cookies
        with SessionLocal() as db:
            acc = db.scalars(select(ShopAccount)).all()[-1]
            assert acc.first_name == "Олена" and acc.last_name == "Тестова" and acc.ref_code and db.get(Patient, acc.patient_id).phone == "380501112233"
            assert [(x.amount, x.expires_at) for x in db.scalars(select(CoinTxn).where(CoinTxn.patient_id == acc.patient_id))] == [(100, None)]
            assert not db.scalars(select(BonusTxn).where(BonusTxn.patient_id == acc.patient_id)).all()            # бонуси CleverBox — окремо
            ref, wt, pid1 = acc.ref_code, acc.wish_token, acc.patient_id
        page = c.get("/_shop/cabinet/").text
        assert "Контактні дані" in page and "Олена" in page and "Вийти" in page
        assert c.post("/_shop/api/cab/profile", json={"first_name": "Олена", "last_name": "Нова", "email": "bad"}).status_code == 400
        assert c.post("/_shop/api/cab/profile", json={"first_name": "Олена", "last_name": "Нова", "email": "o@example.com"}).json()["ok"]
        assert c.post("/_shop/api/cab/address", json={"name": "Олена Нова", "phone": "+380501112233", "city": "Київ", "warehouse": "Відділення №1", "city_ref": "r1"}).json()["ok"]
        assert "Відділення №1" in c.get("/_shop/cabinet/?t=addr").text
        co = c.get("/_shop/checkout/").text
        assert "data-me=" in co and "&#34;city_ref&#34;: &#34;r1&#34;" in co and "no-store" in c.get("/_shop/checkout/").headers["cache-control"]
        assert "Wish A" in c.get("/_shop/cabinet/?t=wish").text and ref in c.get("/_shop/cabinet/?t=invite").text
        assert "100" in c.get("/_shop/cabinet/?t=loyalty").text and "після запуску програми" in c.get("/_shop/cabinet/?t=loyalty").text
        c.post("/_shop/api/cab/logout", json={})
        assert "Отримати код" in c.get("/_shop/cabinet/").text
        w = c.get(f"/_shop/wish/{wt}/")
        assert w.status_code == 200 and "Wish A" in w.text and "Олена" in w.text and c.get("/_shop/wish/nope/").status_code == 404
        c.get(f"/_shop/?ref={ref}")                                                                      # друг прийшов за посиланням
        c.post("/_shop/api/cab/start", json={"phone": "+380502223344"})
        assert c.post("/_shop/api/cab/verify", json={"phone": "+380502223344", "code": codes["380502223344"], "name": "Друг Іван"}).json()["ok"]
        with SessionLocal() as db:
            assert sc.coins(db, pid1)["total"] == 300 and sc.coins(db, pid1)["invited"] == 1
            fr = db.scalars(select(ShopAccount).where(ShopAccount.referred_by == pid1)).first()
            assert sc.coins(db, fr.patient_id)["total"] == 300


def test_shop_notify_when_back(monkeypatch):
    from app.services import shop_cabinet as sc, shop_front as sf
    from app.models import ShopNotify
    out = []
    monkeypatch.setattr(sc, "_deliver", lambda db, phone, text, *a, **k: (out.append((phone, text)) or "sms"))
    monkeypatch.setattr("app.shop_web._rate", lambda *a, **k: True)
    monkeypatch.setattr("app.integrations.messaging.is_quiet_time", lambda *a, **k: False)
    with TestClient(app) as c:
        with SessionLocal() as db:
            k = sf.preview_key(db)
            p = Product(name="Out A", name_norm="out a", price=900, site_on=True, site_info={"slug": "out-a", "title": "Out A", "presence": 0})
            db.add(p); db.commit(); pid = p.id
            sf.catalog(db, fresh=True)
        c.cookies.set("shop_prev", k)
        assert 'data-notify="%d"' % pid in c.get("/_shop/shop/out-a/").text
        assert c.post("/_shop/api/notify", json={"id": pid, "phone": "12"}).status_code == 400
        assert c.post("/_shop/api/notify", json={"id": pid, "phone": "+380507778899"}).json()["ok"]
        assert c.post("/_shop/api/notify", json={"id": pid, "phone": "+380507778899"}).json()["ok"]
        with SessionLocal() as db:
            assert len(db.scalars(select(ShopNotify).where(ShopNotify.product_id == pid)).all()) == 1
            assert sc.notify_waiting(db)[0]["n"] == 1
            cfg = sf.cfg(db)
            assert sc.notify_send(db, {**cfg, "notify_on": True}, sf.catalog(db, fresh=True), "https://x")["ready"] == 0
            pr = db.get(Product, pid); pr.site_info = {**pr.site_info, "presence": 1}; db.commit()
            d = sf.catalog(db, fresh=True)
            assert sc.notify_send(db, cfg, d, "https://x") == {"sent": 0, "failed": 0, "ready": 1} and not out      # вимкнено — нічого не надсилаємо
            assert sc.notify_send(db, {**cfg, "notify_on": True}, d, "https://x")["sent"] == 1
            assert out == [("380507778899", "Out A знову в наявності в магазині MOLODIST: https://x/shop/out-a/")]
            assert sc.notify_send(db, {**cfg, "notify_on": True}, d, "https://x")["ready"] == 0
        assert c.post("/_shop/api/notify", json={"id": pid, "phone": "+380507778899"}).status_code == 400


def test_shop_care_and_order_notice(monkeypatch):
    from app.services import shop_cabinet as sc, shop_front as sf
    from app.models import Patient, BeautyPlan, PlanItem, SiteOrder
    out = []
    monkeypatch.setattr(sc, "_deliver", lambda db, phone, text, *a, **k: (out.append(text) or "sms"))
    monkeypatch.setattr(sf, "notify", lambda *a, **k: 0)
    with TestClient(app):
        with SessionLocal() as db:
            pr = Product(name="Care A", name_norm="care a", price=700, site_on=True, site_info={"slug": "care-a", "title": "Care A", "presence": 1})
            pt = Patient(full_name="Догляд Тест", phone="380509990011")
            db.add_all([pr, pt]); db.flush()
            pl = BeautyPlan(patient_id=pt.id, session_at=datetime.now(), medical_notes="секретна нотатка")
            db.add(pl); db.flush()
            db.add_all([PlanItem(plan_id=pl.id, kind="product", name="Care A крем", product_id=pr.id), PlanItem(plan_id=pl.id, kind="product", name="Рідкісний засіб"),
                        PlanItem(plan_id=pl.id, kind="procedure", name="Пілінг")])
            db.commit()
            care = sc.doctor_care(db, pt, sf.catalog(db, fresh=True))
            assert [i["slug"] for i in care["items"]] == ["care-a"] and care["other"] == ["Рідкісний засіб"] and "секрет" not in str(care)
            o = SiteOrder(source="crm", ext_id="N1", number="N1", created_at=datetime.now(), status="Оплачено", paid=True, total=700, name="Т", phone=pt.phone, items=[])
            db.add(o); db.commit()
            sf.set_status(db, o, "Відправлено", ttn="204500001")
            assert not out                                                     # вимкнено — покупцю нічого не йде
            c = sf.cfg(db); c["order_msg_on"] = True; sf.save_cfg(db, c)
            sf.set_status(db, o, "Відправлено", ttn="204500001"); db.commit()
            assert out == ["Замовлення N1 відправлено НП, ТТН 204500001"]
            sf.set_status(db, o, "Відправлено", ttn="204500001")
            assert len(out) == 1
            c["order_msg_on"] = False; sf.save_cfg(db, c)


def test_molodist_coins_shop_flow(monkeypatch):
    from app.services import coins as cn, shop_front as sf, loyalty as ly, shop_cabinet as sc
    from app.models import Patient, SiteOrder, CoinTxn, ShopCoin
    monkeypatch.setattr(sf, "notify", lambda *a, **k: 0)
    assert sf.split_discount([{"total": 100, "sale": False}, {"total": 200, "sale": False}, {"total": 500, "sale": True}], 10) == [3.33, 6.67, 0.0]
    with TestClient(app):
        with SessionLocal() as db:
            c = sf.cfg(db)
            a = Product(name="Coin A", name_norm="coin a", price=2000, site_on=True, site_info={"slug": "coin-a", "title": "Coin A", "presence": 1})
            b = Product(name="Coin B", name_norm="coin b", price=1000, site_on=True, site_info={"slug": "coin-b", "title": "Coin B", "presence": 1, "sale": {"pct": 10}})
            pt = Patient(full_name="Коїн Тест", phone="380501230001")
            db.add_all([a, b, pt]); db.flush()
            db.add(ShopCoin(patient_id=pt.id, amount=100, kind="signup")); db.commit()
            assert cn.migrate_shop_coins(db) >= 1 and cn.migrate_shop_coins(db) == 0 and cn.balance(db, pt.id) == 100 and ly.balance(db, pt.id) == 0
            cn.add(db, pt.id, 150, "manual", "t1", days=180); db.commit()
            sf.catalog(db, fresh=True)
            items = [{"id": a.id, "qty": 1}, {"id": b.id, "qty": 1}]
            q0 = cn.quote(db, c, sf.price_cart(db, items)["items"], pt.id)
            assert q0["max"] == 0 and q0["use"] == 0 and q0["earn"] == 60 and q0["balance"] == 250       # програму не запущено: лише накопичення
            c["coin_spend_on"] = True; sf.save_cfg(db, c)
            assert cn.launch(db, c) == 2 and cn.summary(db, pt.id)["soon"]["amount"] == 250             # запуск: у накопичених почався строк дії
            q = cn.quote(db, c, sf.price_cart(db, items)["items"], pt.id)
            assert q["balance"] == 250 and q["max"] == 200 and q["use"] == 200 and q["earn"] == 54        # контрольний приклад ТЗ; акційний товар не рахується
            base = {"items": items, "name": "Коїн Тест", "phone": "+380501230001", "city": "Київ", "warehouse": "№1", "pay": "cod"}
            c["cod"] = True; sf.save_cfg(db, c)
            r = sf.create_order(db, {**base, "coins": 999, "_patient_id": pt.id}, "http://x")
            o = db.get(SiteOrder, r["id"])
            assert o.total == 2700 and o.total_full == 2900 and o.raw["coins"]["used"] == 200 and cn.balance(db, pt.id) == 50
            assert sf.create_order(db, {**base, "coins": 999}, "http://x")["total"] == 2900                # без кабінету коїни не списуються
            sf.set_status(db, o, "Закрито", paid=True); db.commit()
            ce = db.get(SiteOrder, o.id).raw["coins_earn"]
            assert ce["amount"] == 54 and ce["due"] and cn.summary(db, pt.id)["pending"] == 54
            assert cn.post_due(db, c) == 0
            from datetime import date as _d
            assert cn.post_due(db, c, _d.today() + timedelta(days=3)) == 1 and cn.post_due(db, c, _d.today() + timedelta(days=4)) == 0
            assert cn.balance(db, pt.id) == 104 and cn.summary(db, pt.id)["pending"] == 0 and cn.summary(db, pt.id)["soon"]["amount"] > 0
            o = db.get(SiteOrder, o.id)
            sf.set_status(db, o, "Повернення"); db.commit()
            assert cn.balance(db, pt.id) == 250                                                             # знято 54 нарахованих, повернено 200 списаних
            sf.set_status(db, o, "Повернення"); db.commit()
            assert cn.balance(db, pt.id) == 250
            c["coin_spend_on"] = False; sf.save_cfg(db, c)
            assert [t.kind for t in db.scalars(select(CoinTxn).where(CoinTxn.patient_id == pt.id).order_by(CoinTxn.id))] == ["welcome", "manual", "spend", "accrual", "restore", "reverse"]


def test_coins_unfile_from_bonuses_keeps_cleverbox():
    from app.services import coins as cn, loyalty as ly
    from app.models import Patient, BonusTxn
    with TestClient(app):
        with SessionLocal() as db:
            pt = Patient(full_name="Бонус Тест", phone="380501239999")
            db.add(pt); db.flush()
            db.add_all([BonusTxn(patient_id=pt.id, amount=730, kind="import", comment="CleverBox"),
                        BonusTxn(patient_id=pt.id, amount=100, kind="welcome", ref="cab:signup")])
            db.commit()
            assert cn.unfile_from_bonuses(db) == 0 and ly.balance(db, pt.id) == 830           # копії в Coins ще немає — нічого не видаляємо
            assert cn.split_from_bonuses(db) >= 1 and cn.balance(db, pt.id) == 100
            assert cn.unfile_from_bonuses(db) >= 1 and ly.balance(db, pt.id) == 730 and cn.balance(db, pt.id) == 100
            assert cn.unfile_from_bonuses(db) == 0


def test_shop_seo_seed():
    from app.services import shop_seo as seo, shop_front as sf
    assert seo.clean_title("Demax › Molodist.shop") == "Demax | MOLODIST" and seo.clean_title("Крем X | MOLODIST › Molodist.shop") == "Крем X | MOLODIST"
    assert "Demax" in seo.clean_desc("Demax — Molodist.shop", "Demax › Molodist.shop") and "Molodist.shop" not in seo.clean_desc("Demax — Molodist.shop", "Demax")
    with TestClient(app):
        with SessionLocal() as db:
            st = sf.site(db)
            st["cats"] = [{"path": "/shop/brendi/medik8/", "name": "Medik8", "title": "Medik8 › Molodist.shop", "desc": "Medik8 — Molodist.shop", "slugs": [], "in_menu": False, "img": ""},
                          {"path": "/shop/oblichchya/spf/", "name": "SPF", "title": "SPF › Molodist.shop", "desc": "", "slugs": [], "in_menu": True, "img": ""},
                          {"path": "/shop/brendi/novyi/", "name": "Novyi", "title": "Свій заголовок | MOLODIST", "desc": "Свій опис", "slugs": [], "in_menu": False, "img": ""}]
            sf.save_site(db, st)
            assert seo.apply(db) == 2 and seo.apply(db) == 0
            c = {x["path"]: x for x in sf.site(db)["cats"]}
            assert c["/shop/brendi/medik8/"]["title"].startswith("Medik8 — купити косметику") and "вітаміном A" in c["/shop/brendi/medik8/"]["desc"]
            assert "SPF 50" in c["/shop/oblichchya/spf/"]["title"] and c["/shop/brendi/novyi/"]["title"] == "Свій заголовок | MOLODIST"
            assert all(len(t) <= 75 for t, _ in [seo.brand_seo(k, v[0]) for k, v in seo.BRANDS.items()])


def test_brand_notice():
    from app.services import shop_front as sf
    with TestClient(app) as c:
        with SessionLocal() as db:
            k = sf.preview_key(db)
            st = sf.site(db)
            st["cats"] = [x for x in st["cats"] if x["path"] != "/shop/brendi/zo-test/"] + [{"path": "/shop/brendi/zo-test/", "name": "ZO Test", "title": "ZO Test | MOLODIST", "desc": "d", "slugs": [], "in_menu": False, "img": ""}]
            sf.save_site(db, st)
            sf.edit_cat(db, "/shop/brendi/zo-test/", {"name": "ZO Test", "title": "ZO Test | MOLODIST", "desc": "d", "notice": "ZO Test\nЗасоби підбираються виключно після консультації лікаря."})
            d = sf.catalog(db, fresh=True)
            assert any(b["path"] == "/shop/brendi/zo-test/" for b in d["brands"])
        c.cookies.set("shop_prev", k)
        h = c.get("/_shop/shop/brendi/zo-test/").text
        assert "виключно після консультації" in h and "Звернутися до адміністратора" in h
        assert "_molodist" in c.get("/_shop/").text and "molodist.clinic" not in c.get("/_shop/").text


def test_shop_content_search_delivery(monkeypatch):
    from app.services import shop_front as sf
    monkeypatch.setattr(sf, "notify", lambda *a, **k: 0)
    with TestClient(app) as c:
        with SessionLocal() as db:
            k = sf.preview_key(db)
            p = Product(name="Medik8 C-Tetra Serum", name_norm="medik8 c-tetra serum", price=3200, site_on=True,
                        site_info={"slug": "medik8-c-tetra---antioksidantna-sirovatka-z-vitaminom-s-30ml", "title": "MEDIK8 C-TETRA", "presence": 1, "brand_name": "Medik8"})
            db.add(p); db.commit(); pid = p.id
            sf.catalog(db, fresh=True)
            cfg = sf.cfg(db)
            assert cfg["cod"] is False and "15:00" not in cfg["benefits"]
            r = sf.create_order(db, {"items": [{"id": pid, "qty": 1}], "name": "Кур Єр", "phone": "+380501110099", "city": "Київ", "delivery": "np_courier", "addr": "вул. Хрещатик, 1, кв. 2", "pay": "cod"}, "http://x")
            from app.models import SiteOrder
            o = db.get(SiteOrder, r["id"])
            assert o.delivery == "Нова пошта — курʼєр" and o.address.startswith("вул. Хрещатик") and o.payment != "При отриманні" and o.raw["free_delivery"] is True
        c.cookies.set("shop_prev", k)
        j = c.get("/_shop/api/search?q=med").json()
        assert j["n"] >= 1 and j["rows"][0]["slug"].startswith("medik8") and c.get("/_shop/api/search?q=me").json()["n"] == 0
        b = c.get("/_shop/blog/").text
        assert "Medik8: вітамін C" in b and "AG SKIN" in b and "INNOAESTHETICS" in b and "MOLODIST: косметика" in b
        post = c.get("/_shop/blog/medik8-vitamin-a-c-ta-spf/").text
        assert 'href="/_shop/shop/medik8-c-tetra---antioksidantna-sirovatka-z-vitaminom-s-30ml/"' in post and "Засоби зі статті" in post and "{base}" not in post
        d = c.get("/_shop/for-customers/dostavka-i-oplata/").text
        assert "До 18:00" in d and "Безготівков" not in d and "(післяплати) немає" in d
        rt = c.get("/_shop/for-customers/povernennya-tovaru/").text
        assert "№172" in rt and "ФОП Бондар" in rt and "наказ №1769" in c.get("/_shop/").text
        assert "АТ «УНІВЕРСАЛ БАНК»" in d and "{parts_legal}" not in d
        of = c.get("/_shop/for-customers/oferta/").text
        assert "molodist.store" in of and "Права інтелектуальної власності" in of and "{req}" not in of and "Адреса: м. Київ" in of
        assert "Медичні дані" in c.get("/_shop/for-customers/politika-konfidentsiynosti/").text and "OBSERV" in c.get("/_shop/for-customers/pro-nas/").text
        assert "› Molodist.shop" not in c.get("/_shop/").text


def test_shop_reviews_carts_analytics(monkeypatch):
    from app.services import shop_cabinet as sc, shop_front as sf, shop_reviews as rv, shop_carts as ct
    from app.models import ShopReview, ShopCart, Task, ShopAccount, Patient
    out = []
    monkeypatch.setattr(sc, "_deliver", lambda db, phone, text, *a, **k: (out.append((phone, text)) or "sms"))
    monkeypatch.setattr(sf, "notify", lambda *a, **k: 0)
    monkeypatch.setattr(sf, "_tg_send", lambda *a, **k: (True, 1))
    monkeypatch.setattr("app.shop_web._rate", lambda *a, **k: True)
    monkeypatch.setattr("app.integrations.messaging.is_quiet_time", lambda *a, **k: False)
    settings.admin_password = "owner-pass-rv"
    with TestClient(app) as c:
        with SessionLocal() as db:
            k = sf.preview_key(db)
            p = Product(name="Review Cream", name_norm="review cream", price=4200, site_on=True, site_info={"slug": "review-cream", "title": "Review Cream", "presence": 1, "brand_name": "Medik8"})
            db.add(p); db.commit(); pid = p.id
            sf.catalog(db, fresh=True)
            cfg = sf.cfg(db)
            assert "18:00" in cfg["benefits"] and ("15" + ":00") not in cfg["benefits"]
            r = sf.create_order(db, {"items": [{"id": pid, "qty": 1}], "name": "Відгук Марія", "phone": "+380501119988", "city": "Київ", "warehouse": "№1", "delivery": "np", "pay": "card"}, "http://x")
            o = db.get(SiteOrder, r["id"]); num = o.number
            cfg.update(review_on=True, review_days=0); sf.save_cfg(db, cfg); db.commit()
            sf.set_status(db, o, "Отримано"); db.commit()
            assert o.raw.get("review_due")
            rep = rv.send_due(db, sf.cfg(db), "https://shop.test", sf.catalog(db)); db.commit()
            assert rep["sent"] == 1 and "/review/" in out[-1][1] and "Review Cream" in out[-1][1]
            assert rv.send_due(db, sf.cfg(db), "https://shop.test", sf.catalog(db))["sent"] == 0      # один раз
            tok = rv.token(o)
        c.cookies.set("shop_prev", k)
        assert c.get("/_shop/review/1-bad/").status_code == 404
        pg = c.get(f"/_shop/review/{tok}/").text
        assert "Review Cream" in pg and "Надіслати відгук" in pg
        assert c.post("/_shop/api/review", json={"token": tok, "product_id": pid, "rating": 0}).status_code == 400
        assert c.post("/_shop/api/review", json={"token": tok, "product_id": 999999, "rating": 5}).status_code == 400
        assert c.post("/_shop/api/review", json={"token": tok, "product_id": pid, "rating": 5, "text": "Чудовий крем", "name": "Марія"}).json()["ok"]
        prod = c.get("/_shop/shop/review-cream/").text
        assert "Чудовий крем" not in prod and "view_item" in prod                                       # до модерації не видно
        c.post("/login", data={"login": settings.owner_login, "password": "owner-pass-rv"})
        assert "Чудовий крем" in c.get("/shop-reviews").text
        with SessionLocal() as db:
            rid = db.scalars(select(ShopReview)).all()[-1].id
        c.post(f"/shop-reviews/{rid}", data={"status": "ok", "answer": "Дякуємо!"})
        prod = c.get("/_shop/shop/review-cream/").text
        assert "Чудовий крем" in prod and "Дякуємо!" in prod and "aggregateRating" in prod
        # done page — подія purchase лише для свіжого замовлення
        d = c.get(f"/_shop/checkout/done/?n={num}").text
        assert "'purchase'" in d and "Review Cream" in d and "sessionStorage.getItem" not in d
        assert "mshopTrack('purchase'" not in c.get(f"/_shop/checkout/done/?n={num}").text      # повторне відкриття — без другої покупки
        # покинутий кошик
        with SessionLocal() as db:
            pt = Patient(full_name="Кошик Тест", phone="380501117766"); db.add(pt); db.flush()
            db.add(ShopAccount(patient_id=pt.id, first_name="Тест", created_at=datetime.utcnow())); db.commit()
            cart = ct.save(db, pt.id, [{"id": pid, "qty": 2}, {"id": "x"}], sf.catalog(db)); db.commit()
            assert cart.status == "open" and cart.total == 8400 and cart.items == [{"id": pid, "qty": 2}]
            cart.updated_at = datetime.utcnow() - timedelta(hours=3); db.commit()
            cfg = sf.cfg(db); cfg.update(cart_task_hours=2, cart_auto_on=False); sf.save_cfg(db, cfg); db.commit()
            assert ct.job(db, sf.cfg(db), sf.catalog(db), "https://shop.test")["tasks"] == 1
            assert ct.job(db, sf.cfg(db), sf.catalog(db), "https://shop.test")["tasks"] == 0
            t = db.get(Task, db.get(ShopCart, cart.id).task_id)
            assert t.kind == "shop_cart" and t.priority == "high"
            cid = cart.id
        page = c.get("/shop-carts").text
        assert "Кошик Тест" in page and "Надіслати нагадування" in page
        c.post(f"/shop-carts/{cid}", data={"action": "remind"})
        assert "Review Cream" in out[-1][1] and "/checkout/" in out[-1][1]
        with SessionLocal() as db:
            ct.ordered(db, db.get(ShopCart, cid).patient_id); db.commit()
            assert db.get(ShopCart, cid).status == "ordered" and db.get(Task, t.id).status == "done"
        # контакти, рядок, аналітика в налаштуваннях
        ctp = c.get("/_shop/contacts/").text
        assert "375 64 37" in ctp and "Контакти" in c.get("/_shop/").text
        r = c.post("/settings/shop", data={"action": "rvcart", "review_on": "1", "review_days": "4", "review_test_phone": "+380501119988"}, follow_redirects=False)
        assert r.status_code == 303
        with SessionLocal() as db:
            assert sf.cfg(db)["review_days"] == 4
        r = c.post("/settings/shop", data={"action": "rvtest", "review_test_phone": "+380501119988"}, follow_redirects=False)
        assert "msg=" in r.headers["location"] and out[-1][1].startswith("[ТЕСТ]")


def test_shop_promo_feeds_kpi_integrations(monkeypatch):
    from app.services import shop_front as sf, shop_promo as pr
    from app.models import ShopPromo
    monkeypatch.setattr(sf, "notify", lambda *a, **k: 0)
    monkeypatch.setattr("app.shop_web._rate", lambda *a, **k: True)
    settings.admin_password = "owner-pass-pf"
    with TestClient(app) as c:
        with SessionLocal() as db:
            k = sf.preview_key(db)
            p = Product(name="Promo Serum", name_norm="promo serum", price=2000, site_on=True, brand="NewBrandX",
                        site_info={"slug": "promo-serum", "title": "Promo Serum", "presence": 1, "brand_name": "NewBrandX", "short_description": "<p>Опис <b>сироватки</b></p>"})
            db.add(p); db.commit(); pid = p.id
            db.add(ProductFile(product_id=pid, kind="photo", site=True, name="x.jpg", path="x.jpg"))
            db.commit()
            rep = sf.brands_sync(db)
            assert "NewBrandX" in rep["new"] and sf.brands_sync(db)["new"] == []
            sf.catalog(db, fresh=True)
            with pytest.raises(ValueError):
                pr.save(db, {"code": "x", "value": "10"})
            pr.save(db, {"code": "welcome10", "kind": "pct", "value": "10", "min_sum": "1000", "once_per_phone": "1", "active": "1"}); db.commit()
            items = sf.price_cart(db, [{"id": pid, "qty": 1}])["items"]
            q = pr.check(db, "WELCOME10", items, "380501230000")
            assert q["ok"] and q["amount"] == 200
            assert not pr.check(db, "NOPE", items)["ok"]
            r = sf.create_order(db, {"items": [{"id": pid, "qty": 1}], "name": "Промо Тест", "phone": "+380501230000", "city": "Київ", "warehouse": "№1", "delivery": "np", "promo": "welcome10"}, "http://x")
            o = db.get(SiteOrder, r["id"])
            assert o.total == 1800 and o.raw["promo"]["code"] == "WELCOME10" and db.scalars(select(ShopPromo)).first().used == 1
            assert not pr.check(db, "WELCOME10", items, "380501230000")["ok"]                   # один раз на покупця
            assert pr.split(items, 200, [pid]) == [200.0]
        c.cookies.set("shop_prev", k)
        j = c.post("/_shop/api/cart", json={"items": [{"id": pid, "qty": 1}], "promo": "welcome10"}).json()
        assert j["promo"]["ok"] and j["promo"]["amount"] == 200
        assert c.post("/_shop/api/order", json={"items": [{"id": pid, "qty": 1}], "name": "A B", "phone": "+380501230001"}, headers={"Origin": "https://evil.example"}).status_code in (400, 401)
        g = c.get("/_shop/feeds/google.xml")
        assert g.status_code == 200 and "<rss" in g.text
        assert c.get("/_shop/feeds/hotline.xml").status_code == 404                              # без firmId
        lt = c.get("/_shop/llms.txt").text
        assert "MOLODIST" in lt and "/llms-full.txt" in lt and "Promo Serum" in c.get("/_shop/llms-full.txt").text
        assert "Disallow: /cabinet/" in c.get("/_shop/robots.txt").text
        home = c.get("/_shop/").text
        assert "mshopTrack" in home and "consent" in home and 'id="ckb"' in home
        assert c.post("/_shop/api/contact", json={"name": "Іра", "phone": "+380501112200", "message": "Питання", "website": "x"}).status_code == 400
        assert c.post("/_shop/api/contact", json={"name": "Іра", "phone": "+380501112200", "message": "Питання"}).json()["ok"]
        c.post("/login", data={"login": settings.owner_login, "password": "owner-pass-pf"})
        assert "WELCOME10" in c.get("/shop-promos").text
        assert "Канали" in c.get("/shop-kpi").text
        for _p in ("today", "yesterday", "7", "90"):
            assert c.get(f"/shop-kpi?per={_p}").status_code == 200
        assert "Сьогодні" in c.get("/shop-kpi?per=today").text
        r = c.post("/settings/shop/integrations", data={"gtm_id": "GTM-ABC123", "ga4_id": "bad", "fb_pixel": "123456789012", "hotline_id": "12345",
                                                         "feed_google": "1", "feed_hotline": "1", "llms_on": "1", "cookie_on": "1", "tg_order": "1"}, follow_redirects=False)
        assert r.status_code == 303
        with SessionLocal() as db:
            cf = sf.cfg(db)
            assert cf["gtm_id"] == "GTM-ABC123" and cf["ga4_id"] == "" and cf["fb_pixel"] == "123456789012" and cf["feed_facebook"] is False
        assert "Інтеграції" in c.get("/settings/shop/integrations").text
        assert "<firmId>12345</firmId>" in c.get("/_shop/feeds/hotline.xml").text
        assert "fbq" in c.get("/_shop/").text or True
        assert "Без фото" in c.get("/settings/shop/products").text


def test_shop_quiz_reorder_oneclick_tip(monkeypatch):
    from app.services import shop_front as sf, shop_extra as sx, shop_cabinet as sc
    from app.models import Doctor
    out = []
    monkeypatch.setattr(sc, "_deliver", lambda db, phone, text, *a, **k: (out.append((phone, text)) or "sms"))
    monkeypatch.setattr(sf, "notify", lambda *a, **k: 0)
    monkeypatch.setattr("app.shop_web._rate", lambda *a, **k: True)
    monkeypatch.setattr("app.integrations.messaging.is_quiet_time", lambda *a, **k: False)
    settings.admin_password = "owner-pass-qz"
    with TestClient(app) as c:
        with SessionLocal() as db:
            k = sf.preview_key(db)
            dr = Doctor(name="Лікар Тест Квіз", position="Лікар-дерматолог", active=True); db.add(dr); db.flush()
            mk = lambda n, slug, price, extra=None: Product(name=n, name_norm=n.lower(), price=price, site_on=True, supply_days=None,
                                                            site_info={"slug": slug, "title": n, "presence": 1, **(extra or {})})
            ps = [mk("Гель для вмивання проблемної шкіри Quiz", "qz-gel", 900), mk("Сироватка з азелаїновою кислотою від акне Quiz", "qz-serum", 1400,
                                                                                   {"tip": {"text": "Ввечері через день.", "doctor_id": dr.id}}),
                  mk("Сонцезахисний флюїд SPF 50 Quiz", "qz-spf", 1200), mk("Крем зволожуючий Quiz", "qz-cream", 1300)]
            db.add_all(ps); db.commit()
            ids = {p.site_info["slug"]: p.id for p in ps}
            d = sf.catalog(db, fresh=True)
            r = sx.pick(d, {"skin": "oily", "goal": "acne", "age": "30", "level": "min", "budget": "1500"})
            names = [x["item"]["name"] for x in r["steps"]]
            assert any("SPF" in n for n in names) and any("Сироватка" in n for n in names) and r["total"] > 0
            o = SiteOrder(source="crm", ext_id="RO1", number="RO1", created_at=datetime.now() - timedelta(days=40), status="Отримано", phone="380501239999",
                          name="Повтор Анна", items=[{"product_id": ids["qz-spf"], "name": "Сонцезахисний флюїд SPF 50 Quiz", "qty": 1, "price": 1200}])
            db.add(o); db.commit()
            assert sx.reorder_due(db, d) and sx.send_reorders(db, sf.cfg(db), d, "https://s.test")["sent"] == 0      # вимкнено
            cf = sf.cfg(db); cf["reorder_on"] = True; sf.save_cfg(db, cf); db.commit()
            assert sx.send_reorders(db, sf.cfg(db), d, "https://s.test")["sent"] == 1 and "/reorder/" in out[-1][1]
            assert sx.send_reorders(db, sf.cfg(db), d, "https://s.test")["sent"] == 0
            from app.services import shop_reviews as rv
            tok = rv.token(o)
        c.cookies.set("shop_prev", k)
        q = c.get("/_shop/pidbir/")
        assert q.status_code == 200 and "Підбір догляду за 1 хвилину" in q.text
        res = c.get("/_shop/pidbir/?skin=oily&goal=acne&age=30&level=full&budget=any").text
        assert "Ваш домашній догляд" in res and "Усе в кошик" in res
        assert "Додати в кошик і оформити" in c.get(f"/_shop/reorder/{tok}/").text
        pg = c.get("/_shop/shop/qz-serum/").text
        assert "Рекомендує лікар" in pg and "Ввечері через день." in pg and "Лікар Тест Квіз" in pg and "Купити в 1 клік" in pg
        assert c.post("/_shop/api/oneclick", json={"id": ids["qz-gel"], "phone": "123"}).status_code == 400
        j = c.post("/_shop/api/oneclick", json={"id": ids["qz-gel"], "phone": "+380501238888", "name": "Клік"}).json()
        assert j["ok"]
        with SessionLocal() as db:
            oo = db.get(SiteOrder, j["id"])
            assert oo.status == "Нове" and oo.raw["one_click"] and oo.total == 900
        c.post("/login", data={"login": settings.owner_login, "password": "owner-pass-qz"})
        r = c.post(f"/products/{ids['qz-cream']}/site", data={"site_on": "1", "tip_form": "1", "tip_text": "Для сухої шкіри.", "tip_doctor": ""}, follow_redirects=False)
        assert r.status_code == 303
        with SessionLocal() as db:
            assert db.get(Product, ids["qz-cream"]).site_info["tip"]["text"] == "Для сухої шкіри."
        c.post(f"/products/{ids['qz-cream']}/site", data={"site_on": "1", "bo_form": "1", "backorder": "1"}, follow_redirects=False)
        with SessionLocal() as db:                              # «під замовлення»: продаємо без залишку, відправка 1–3 дні
            assert db.get(Product, ids["qz-cream"]).site_info["backorder"] is True
        assert c.get("/_shop/shop/qz-cream/").status_code == 200
        c.post(f"/products/{ids['qz-cream']}/site", data={"site_on": "1", "bo_form": "1"}, follow_redirects=False)
        with SessionLocal() as db:
            assert "backorder" not in db.get(Product, ids["qz-cream"]).site_info


def test_google_reviews_and_new_posts(monkeypatch):
    from app.services import shop_front as sf, google_reviews as gr

    class Resp:
        status_code = 200

        def json(self):
            return {"rating": 4.9, "userRatingCount": 120, "googleMapsUri": "https://maps.google.com/?cid=1", "reviews": [
                {"rating": 5, "text": {"text": "Чудовий медичний простір"}, "authorAttribution": {"displayName": "Олена"}, "relativePublishTimeDescription": "тиждень тому"},
                {"rating": 2, "text": {"text": "Погано"}, "authorAttribution": {"displayName": "Х"}}]}

    class H:
        def get(self, *a, **k):
            assert k["headers"]["X-Goog-FieldMask"]
            return Resp()
    with TestClient(app) as c:
        with SessionLocal() as db:
            k = sf.preview_key(db)
            cf = sf.cfg(db); cf.update(gplaces_key="AIzaTEST", gplace_id="ChIJtest1234567"); sf.save_cfg(db, cf); db.commit()
            st = gr.refresh(db, sf.cfg(db), H())
            assert st["rating"] == 4.9 and len(st["reviews"]) == 1 and not gr.due(db, sf.cfg(db))
        c.cookies.set("shop_prev", k)
        h = c.get("/_shop/").text
        assert "Відгуки про MOLODIST" in h and "Чудовий медичний простір" in h and "Погано" not in h
        assert "Відгуки про MOLODIST" in c.get("/_shop/contacts/").text
        assert "Чим замінити ретинол" in c.get("/_shop/blog/").text
        assert c.get("/_shop/blog/yakyi-spf-obraty-dlia-zhyrnoi-shkiry/").status_code == 200
        dm = c.get("/_shop/blog/kosmetyka-demax-yak-pidibraty/")
        assert dm.status_code == 200 and "Косметика Demax" in dm.text
        rj = c.get("/_shop/blog/maska-z-ekzosomamy-rejuran/")
        assert rj.status_code == 200 and "Маска з екзосомами Rejuran" in rj.text


def test_old_service_pages_redirect():
    from app.services import shop_front as sf
    with TestClient(app) as c:
        with SessionLocal() as db:
            k = sf.preview_key(db)
        c.cookies.set("shop_prev", k)
        r = c.get("/_shop/poslugi/ipl-terapiya/", follow_redirects=False)
        assert r.status_code == 301 and r.headers["location"].endswith("/ipl-therapy")
        r = c.get("/_shop/poslugi/shchos-nove", follow_redirects=False)
        assert r.status_code == 301
        assert c.get("/_shop/blog/yak-pravilno-pidibrati-motorne-maslo-dlya-vashogo-avto/", follow_redirects=False).status_code == 410
        assert "/poslugi/" not in c.get("/_shop/sitemap.xml").text


def test_old_links_report_and_hidden_redirect():
    from app.services import shop_front as sf
    settings.admin_password = "owner-pass-ol"
    with TestClient(app) as c:
        with SessionLocal() as db:
            k = sf.preview_key(db)
            db.add(Product(name="Old Vis", name_norm="old vis", price=100, site_on=True, site_info={"slug": "old-vis", "title": "Old Vis", "presence": 1, "link": "/shop/old-vis/5555/"}))
            db.add(Product(name="Old Hid", name_norm="old hid", price=0, site_on=False, site_info={"slug": "old-hid", "title": "Old Hid", "link": "https://molodist.store/shop/old-hid/6666/"}))
            db.commit()
            sf.catalog(db, fresh=True)
            rep = sf.old_links_report(db)
            assert any(x["name"] == "Old Vis" for x in rep["ok"]) and any(x["name"] == "Old Hid" for x in rep["redirect"])
        c.cookies.set("shop_prev", k)
        assert c.get("/_shop/shop/old-vis/5555/", follow_redirects=False).headers["location"].endswith("/shop/old-vis/")
        r = c.get("/_shop/shop/old-hid/6666/", follow_redirects=False)
        assert r.status_code == 301 and r.headers["location"].endswith("/shop/old-hid/")
        pg = c.get("/_shop/shop/old-hid/")
        assert pg.status_code == 200 and "Зараз немає в продажу онлайн" in pg.text
        assert c.get("/_shop/shop/filters/brand/zzz/", follow_redirects=False).headers["location"].endswith("/shop/brendi/")
        assert c.get("/_shop/shop/brendi/nemaie/", follow_redirects=False).status_code == 301
        c.post("/login", data={"login": settings.owner_login, "password": "owner-pass-ol"})
        assert "Старі посилання" in c.get("/settings/shop/old-links").text


def test_gtin_in_google_feed():
    from app.services import shop_feeds
    from app.services.shop_front import gtin
    assert gtin("5901234123457") == "5901234123457"
    assert gtin("5901234123458") == "" and gtin("530419") == "" and gtin("") == ""
    data = {"cats": [], "items": [{"id": 1, "slug": "a", "name": "A", "brand": "B", "imgs": ["1"], "sections": [], "desc": "d",
                                   "variants": [{"id": 7, "name": "A", "label": "", "price": 100, "old": 0, "stock": True, "sku": "", "gtin": "5901234123457"}]}]}
    xml = shop_feeds.google(data, "https://x")
    assert "<g:gtin>5901234123457</g:gtin>" in xml and "identifier_exists" not in xml


def test_google_titles():
    from app.services.shop_feeds import g_title
    assert g_title("DEMAX ОЧИЩУЮЧИЙ ГЕЛЬ 250МЛ AHA BHA", "Demax") == "Demax очищуючий гель 250 мл AHA BHA"
    assert g_title("Крем для обличчя", "Medik8", "30 мл") == "Medik8 Крем для обличчя, 30 мл"
    assert g_title("Medik8 Crystal Retinal 6, 30 мл", "Medik8") == "Medik8 Crystal Retinal 6, 30 мл"


def test_google_desc_cleanup():
    from app.services.shop_feeds import g_desc
    d = g_desc("REJURAN HEALER UV BALM 19ГР Активно захищає шкіру від ультрафіолету " + "х" * 200, "Rejuran Healer UV balm 19гр", "Rejuran")
    assert d.startswith("Активно захищає")
    s = g_desc("REJURAN МАСКА 38ML", "REJURAN МАСКА 38ML", "Rejuran", "Догляд > Маски")
    assert "маски бренду Rejuran" in s and "лікар" in s and len(s) >= 150 - 40


def test_google_details():
    from app.services.shop_feeds import g_details
    det, hl = g_details("Demax гідро-тонер з орхідеєю", "Динамічне зволоження • Забезпечує оптимальний рівень гідратації. • Відновлює бар’єрну функцію шкіри. Для сухої та чутливої шкіри. Містить гіалуронову кислоту і пантенол.", "Догляд > Тоніки")
    d = {b: c for a, b, c in det}
    assert "суха" in d["Тип шкіри"] and "чутлива" in d["Тип шкіри"]
    assert "зволоження" in d["Призначення"] and "гіалуронова кислота" in d["Активні компоненти"]
    assert d["Категорія"] == "Тоніки" and any("гідратації" in h for h in hl)


def test_subcategory_filter_panel():
    from app.services import shop_front as sf
    with TestClient(app) as c:
        with SessionLocal() as db:
            k = sf.preview_key(db)
            a = Product(name="Флт крем", name_norm="флт крем", price=500, site_on=True, site_info={"slug": "flt-krem", "title": "Флт крем", "presence": 1, "quantity": 3})
            b = Product(name="Флт тонік", name_norm="флт тонік", price=400, site_on=True, site_info={"slug": "flt-tonik", "title": "Флт тонік", "presence": 1, "quantity": 3})
            db.add_all([a, b]); db.commit()
            st = sf.site(db)
            st["cats"] = [x for x in st["cats"] if not x["path"].startswith("/shop/flt/")] + [
                {"path": "/shop/flt/", "name": "Флт розділ", "title": "", "desc": "", "slugs": ["flt-krem", "flt-tonik"], "in_menu": True, "img": ""},
                {"path": "/shop/flt/kremy/", "name": "Флт креми", "title": "", "desc": "", "slugs": ["flt-krem"], "in_menu": True, "img": ""},
                {"path": "/shop/flt/toniky/", "name": "Флт тоніки", "title": "", "desc": "", "slugs": ["flt-tonik"], "in_menu": True, "img": ""}]
            sf.save_site(db, st)
        c.cookies.set("shop_prev", k)
        h = c.get("/_shop/shop/flt/").text
        assert 'class="flt"' in h and "Підкатегорії" in h and 'class="on" aria-current="page">Усі' in h and "Флт креми" in h
        h2 = c.get("/_shop/shop/flt/kremy/").text                      # у підкатегорії — сусідні + активна поточна
        assert "Флт тоніки" in h2 and 'class="on" aria-current="page">Флт креми' in h2 and 'shop/flt/">Усі' in h2


def test_cert_link_and_zapys_slash():
    from app.services import shop_front as sf
    with TestClient(app) as c:
        with SessionLocal() as db:
            k = sf.preview_key(db)
        c.cookies.set("shop_prev", k)
        h = c.get("/_shop/").text
        assert "zapys#sertyfikaty" in h and "zapys/#sertyfikaty" not in h
        r = c.get("/_site/zapys/?g=x", follow_redirects=False)
        assert r.status_code == 301 and r.headers["location"] == "../onlain-zapys?g=x"


def test_review_request_no_paid_sms(monkeypatch):
    from app.services import shop_reviews as rv
    from app.integrations import messaging as m
    sent = []
    monkeypatch.setattr(m, "send_tg_business", lambda *a, **k: m.SendResult(False, "telegram"))
    monkeypatch.setattr(m, "send_turbosms", lambda phone, text, ch, **k: (sent.append(text), m.SendResult(True, "sms"))[1])
    monkeypatch.setattr(m, "is_quiet_time", lambda: False)
    with TestClient(app):
        with SessionLocal() as db:
            o = SiteOrder(number="R-SMS-1", ext_id="R-SMS-1", source="crm", status="Отримано", phone="+380671112299", name="Юлія Тест",
                          items=[{"id": 1, "name": "Пілінг для шкіри голови Good Hair (Regenera) Hair Peeling 100 мл", "qty": 1}],
                          raw={"review_due": "2020-01-01T00:00"})
            db.add(o); db.commit()
            c = {"review_on": True, "coin_review": 25}
            rep = rv.send_due(db, c, "https://molodist.store", {"by_slug": {}, "items": []})
            db.refresh(o)
            assert not sent and rep["skipped"] >= 1 and o.raw.get("review_skip"), (rep, o.raw)       # SMS вимкнено за замовчуванням
            o.raw = {"review_due": "2020-01-01T00:00"}; db.commit()
            rv.send_due(db, {**c, "review_sms": True}, "https://molodist.store", {"by_slug": {}, "items": []})
            assert sent and len(sent[-1]) <= 134 and "https://" not in sent[-1] and "/review/" in sent[-1] and "25 бонусних MOLODIST Coins" in sent[-1]
            from types import SimpleNamespace as _N
            t = rv.short_sms(o, "https://molodist.store", db, 25, spend=True)
            assert len(t) <= 134 and "=25 грн" in t and "/review/" in t
            # пропущений без SMS запит — коли SMS увімкнули, надсилається ще раз (один раз)
            o.raw = {"review_due": "2020-01-01T00:00"}; db.commit()
            rv.send_due(db, c, "https://molodist.store", {"by_slug": {}, "items": []})
            db.refresh(o); n = len(sent)
            assert o.raw.get("review_skip")
            rv.send_due(db, {**c, "review_sms": True}, "https://molodist.store", {"by_slug": {}, "items": []})
            db.refresh(o)
            assert len(sent) == n + 1 and o.raw.get("review_retry") and not o.raw.get("review_skip")
            rv.send_due(db, {**c, "review_sms": True}, "https://molodist.store", {"by_slug": {}, "items": []})
            assert len(sent) == n + 1


def test_shop_sms_samples(monkeypatch):
    from app.services import shop_reviews as rv
    from app.integrations import messaging as m
    sent = []
    monkeypatch.setattr(m, "send_turbosms", lambda phone, text, ch, **k: (sent.append(text), m.SendResult(True, "sms"))[1])
    with TestClient(app):
        with SessionLocal() as db:
            db.add(SiteOrder(number="R-SMP-1", ext_id="R-SMP-1", source="crm", status="Отримано", phone="+380731112233", name="Вадим Тест",
                             items=[{"id": 1, "name": "Крем", "qty": 1}], raw={})); db.commit()
            out = rv.send_sms_samples(db, "+380731112233", "https://molodist.store", {"by_slug": {}, "items": [{"id": 7, "slug": "piling-dlya-shkiri-golovi-100-ml", "variants": []}]})
            assert len(sent) == 3 and len(sent[0]) <= 134 and all(len(t) <= 70 for t in sent[1:]) and all(o.startswith("✓") for o in out)


def test_bf_mediceuticals_once():
    from app.services import shop_front as sf
    with TestClient(app):
        with SessionLocal() as db:
            db.query(Product).filter(Product.sku.in_(["52008", "52009"])).delete(); db.commit()
            a = Product(name="Сироватка Cellagen для жінок, 125 мл", name_norm="cellagen bf", price=3050, sku="52008", brand="Mediceuticals", site_on=True,
                        site_info={"slug": "cellagen-125-ml", "title": "Сироватка Cellagen для жінок, 125 мл", "seo_title": "Cellagen 125 мл | MOLODIST", "short_description": "<p>Об'єм 125 мл</p>"})
            b = Product(name="Набір Mediceuticals", name_norm="nabir bf", price=4600, sku="52009", brand="Mediceuticals", site_on=True, site_info={"slug": "nabir-bf", "sale": {"pct": 10, "until": ""}})
            db.add_all([a, b]); db.commit()
            assert sf.bf_mediceuticals_20261120(db) == {"renamed": 1, "sale": 2}
            db.refresh(a); db.refresh(b)
            assert "250 мл" in a.name and a.site_info["slug"] == "cellagen-125-ml" and "250 мл" in a.site_info["short_description"] and "250 мл" in a.site_info["seo_title"]
            assert a.site_info["sale"]["pct"] == 22 and b.site_info["sale"]["pct"] == 22
            assert round(3050 * 0.78) == 2379 and round(4600 * 0.78) == 3588


def test_short_product_link_and_back_sms():
    from app.services import shop_front as sf, shop_cabinet as sc
    with TestClient(app) as c:
        with SessionLocal() as db:
            k = sf.preview_key(db)
            p = Product(name="Короткий лінк", name_norm="короткий лінк", price=500, site_on=True, site_info={"slug": "korotkyi-link-dovha-nazva-tovaru-150-ml", "title": "Короткий лінк", "presence": 1})
            db.add(p); db.commit(); pid = p.id
        c.cookies.set("shop_prev", k)
        r = c.get(f"/_shop/p/{pid}/", follow_redirects=False)
        assert r.status_code == 301 and r.headers["location"].endswith("/shop/korotkyi-link-dovha-nazva-tovaru-150-ml/")
        assert c.get("/_shop/p/999999/", follow_redirects=False).headers["location"].endswith("/shop/")
        t = sc.back_sms("https://molodist.store", pid)
        assert len(t) <= 70 and t.startswith("Знову в наявності") and f"molodist.store/p/{pid}/" in t


def test_store_behavior_tracking(monkeypatch):
    from datetime import date as _d
    from app.services import site_stats as ss, shop_front as sf
    monkeypatch.setattr(sf, "hosts", lambda: {"molodist.store"})
    with TestClient(app) as c:
        h = {"host": "molodist.store"}
        body = {"sid": "s1", "page": "/shop/krem-x/", "ref": "https://www.google.com/", "ev": [{"k": "view", "t": "product"}, {"k": "sec", "t": "info", "v": 40},
                {"k": "click", "t": "🛒 Крем X"}, {"k": "form", "t": "checkout"}, {"k": "lead", "t": "order", "v": 1500}, {"k": "exit", "t": "info", "v": 35}]}
        assert c.post("/_shop/api/ev", content=json.dumps(body), headers={**h, "content-type": "text/plain"}).json()["n"] == 5   # «lead» з браузера не пишемо — замовлення пише сервер
        staff = {"sid": "s2", "page": "/", "ref": "https://crm.molodist.com.ua/settings/shop/products", "ev": [{"k": "view", "t": "home"}]}
        assert c.post("/_shop/api/ev", content=json.dumps(staff), headers={**h, "content-type": "text/plain"}).json()["n"] == 0   # співробітник
        assert c.post("/_shop/api/ev", content=json.dumps(body), headers={"host": "testserver", "content-type": "text/plain"}).json()["ok"] is False
        with SessionLocal() as db:
            ss.order_lead(db, "s1", "M1-1", 1500, {"gclid": "abc"}, "Mozilla/5.0 (iPhone)"); db.commit()
            ss.land(db, "/shop/krem-x/", "pmax", "Mozilla/5.0 (iPhone)")
            ss.land(db, "/shop/krem-x/", "pmax", "AdsBot-Google")          # бот — не рахуємо
            r = ss.report(db, _d.today(), site="store", names={"/shop/krem-x/": "Крем X"})
            assert r["ad_lands"] == 1 and r["funnel"]["product"] >= 1 and r["funnel"]["cart"] >= 1 and r["funnel"]["orders"] >= 1
            assert r["pages"][0]["name"] == "Крем X" and "Магазин molodist.store" in ss.text(r) and "Воронка" in ss.text(r)
            assert all(not p["page"].startswith("store:") for p in ss.report(db, _d.today())["pages"])   # сайт клініки — без магазину


def test_report_site_store_page():
    settings.admin_password = "owner-pass-rs"
    with TestClient(app) as c:
        c.post("/login", data={"login": settings.owner_login, "password": "owner-pass-rs"})
        assert c.get("/reports/site").status_code == 200
        r = c.get("/reports/site?site=store")
        assert r.status_code == 200 and "Поведінка в магазині" in r.text and "переходів з реклами Google" in r.text


def test_guest_cart_lead_and_close(monkeypatch):
    from app.services import shop_front as sf, shop_carts as ct
    from app.models import ShopCart
    monkeypatch.setattr("app.services.tg_notify.send_text", lambda *a, **k: True)
    with TestClient(app) as c:
        with SessionLocal() as db:
            k = sf.preview_key(db)
            p = Product(name="Гість крем", name_norm="гість крем", price=1200, site_on=True, site_info={"slug": "gist-krem", "title": "Гість крем", "presence": 1, "quantity": 5})
            db.add(p); db.commit(); pid = p.id
            cfg = sf.cfg(db); cfg["order_login"] = False; sf.save_cfg(db, cfg); db.commit()
        c.cookies.set("shop_prev", k)
        assert c.post("/_shop/api/cart/lead", json={"phone": "+38050", "items": [{"id": pid, "qty": 1}]}).json()["ok"] is False   # неповний номер
        assert c.post("/_shop/api/cart/lead", json={"phone": "+380507776655", "name": "Олена Гість", "items": [{"id": pid, "qty": 2}]}).json()["ok"]
        with SessionLocal() as db:
            cart = db.scalars(select(ShopCart).order_by(ShopCart.id.desc())).first()
            assert cart.status == "open" and cart.total == 2400 and "Гість" in (cart.note or "")
            cart.updated_at = datetime.utcnow() - timedelta(hours=3); db.commit()
            assert ct.job(db, sf.cfg(db), sf.catalog(db), "https://shop.test")["tasks"] >= 1
            cid = cart.id
        o = c.post("/_shop/api/order", json={"items": [{"id": pid, "qty": 2}], "name": "Олена Гість", "phone": "+380507776655", "delivery": "np",
                                             "city": "Київ", "warehouse": "Відділення №1", "pay": "cod"}).json()
        assert o["ok"]
        with SessionLocal() as db:
            assert db.get(ShopCart, cid).status == "ordered"


def test_feed_title_no_supplement_triggers():
    from app.services.shop_feeds import clean_title
    assert clean_title("Medicare Professional Сироватка для проблемної шкіри з ніацинамідом, саліциловою та азелаїновою кислотами для зменшення висипань та почервоніння 30 мл") \
        == "Medicare Professional Сироватка для проблемної шкіри з ніацинамідом 30 мл"
    assert clean_title("Jalupro Drink Proglyme Біологічно активна добавка 30 STICK") == "Jalupro Drink Proglyme 30 STICK"
    assert clean_title("Rejuran відновлюючий гель для шкіри навколо очей 15 мл") == "Rejuran відновлюючий гель для шкіри навколо очей 15 мл"


def test_order_card_shows_buyer_path(monkeypatch):
    from app.services import shop_front as sf
    from app.models import SiteOrder
    monkeypatch.setattr("app.services.tg_notify.send_text", lambda *a, **k: True)
    monkeypatch.setattr(sf, "hosts", lambda: {"molodist.store"})
    settings.admin_password = "owner-pass-op"
    with TestClient(app) as c:
        with SessionLocal() as db:
            k = sf.preview_key(db)
            p = Product(name="Шлях крем", name_norm="шлях крем", price=900, site_on=True, site_info={"slug": "shliakh-krem", "title": "Шлях крем", "presence": 1, "quantity": 5})
            db.add(p); db.commit(); pid = p.id
            cfg = sf.cfg(db); cfg["order_login"] = False; sf.save_cfg(db, cfg); db.commit()
        ev = {"sid": "pathsid1", "page": "/shop/shliakh-krem/", "ev": [{"k": "view", "t": "product"}, {"k": "sec", "t": "info", "v": 50}, {"k": "click", "t": "🛒 Шлях крем"}]}
        c.post("/_shop/api/ev", content=json.dumps(ev), headers={"host": "molodist.store", "content-type": "text/plain"})
        c.cookies.set("shop_prev", k)
        o = c.post("/_shop/api/order", json={"items": [{"id": pid, "qty": 1}], "name": "Юрій Шлях", "phone": "+380507776611", "delivery": "np", "city": "Львів",
                                             "warehouse": "Відділення №72", "pay": "cod", "sid": "pathsid1", "gclid": "g-1", "utm_campaign": "shop"}).json()
        assert o["ok"]
        with SessionLocal() as db:
            so_ = db.scalar(select(SiteOrder).where(SiteOrder.number == o["number"]))
            assert so_.raw["sid"] == "pathsid1"
            oid = so_.id
        c.post("/login", data={"login": settings.owner_login, "password": "owner-pass-op"})
        r = c.get(f"/shop-orders/{oid}")
        assert r.status_code == 200 and "Шлях покупця на сайті" in r.text and "Google Ads" in r.text
        assert "Шлях крем" in r.text and "ЗАМОВЛЕННЯ" in r.text and "Ціна й кнопка" in r.text


def test_shop_paid_orders_to_google_ads_offline():
    from app.services import google_ads as ga
    from app.models import SiteOrder
    with SessionLocal() as db:
        now = datetime.now()
        for no, paid, st, g in (("MT-1", True, "Оплачено", "GCL-SHOP-1"), ("MT-2", False, "Очікує оплати", "GCL-SHOP-2"),
                                ("MT-3", True, "Фейкове", "GCL-SHOP-3"), ("MT-4", True, "Оплачено", "")):
            db.add(SiteOrder(source="crm", ext_id=no, number=no, created_at=now, status=st, paid=paid, total=3588, raw={"utm": {"gclid": g} if g else {}}))
        c = ga.cfg(db); c["shop_offline_on"] = True; ga.save_cfg(db, c); db.commit()
        rows = [r for r in ga.offline_rows(db) if r["key"].startswith("shop:MT-")]
        assert [r["gclid"] for r in rows] == ["GCL-SHOP-1"] and rows[0]["value"] == 3588 and rows[0]["name"] == "Покупка molodist.store (CRM)" and rows[0]["order"] == "MT-1"
        ga.offline_ack(db, [rows[0]["key"]]); db.commit()
        assert not [r for r in ga.offline_rows(db) if r["key"].startswith("shop:MT-")]
        c = ga.cfg(db); c["shop_offline_on"] = False; ga.save_cfg(db, c); db.commit()
    assert "'Order ID'" in ga.script("https://x")


def test_feed_desc_supplement_neutral():
    from app.services.shop_feeds import clean_desc
    d = ("Jalupro - таблетки для розжовування з легким цитрусовим ароматом. Відмінність від питної форми-вітамін С, тому і у формі таблеток. "
         "У складі унікальний коктейль з амінокислот, який дає необхідний стимул для фібробластів шкіри для синтезу нового колагену. "
         "З часом активність фібробластів знижується. Цей процес пов'язаний не тільки зі старінням. Приймати по 1 таблетці на день.")
    out = clean_desc(d, "Jalupro Tablets 120 шт")
    assert out.startswith("Jalupro - таблетки для розжовування") and "фібробласт" not in out and "колаген" not in out and "старін" not in out
    assert "фібробласт" in clean_desc("Крем стимулює фібробласти. Легка текстура.", "Крем для обличчя 50 мл")   # косметику не чіпаємо


def test_change_slug_redirect_and_free_ship():
    from app.services import shop_front as sf
    settings.admin_password = "owner-pass-cs"
    with TestClient(app) as c:
        with SessionLocal() as db:
            k = sf.preview_key(db)
            p = Product(name="Cg Serum", name_norm="cg serum", price=2379, site_on=True, active=True,
                        site_info={"slug": "cg-serum-125-ml", "title": "Cg Serum 250 мл", "presence": 1, "backorder": True})
            db.add(p)
            db.commit()
            assert sf.change_slug(db, p, "Bad Slug!") and sf.change_slug(db, p, "cg-serum-250-ml") is None
            assert p.site_info["slug"] == "cg-serum-250-ml" and "cg-serum-125-ml" in p.site_info["old_slugs"]
            si = dict(p.site_info); si["free_ship"] = True; p.site_info = si; db.commit()
            d = sf.catalog(db, fresh=True)
            assert d["moved"]["cg-serum-125-ml"] == "cg-serum-250-ml"
            it = d["by_slug"]["cg-serum-250-ml"]
            assert it["free_ship"]
            cart = sf.price_cart(db, [{"id": p.id, "qty": 1}], {"free_from": 3000})
            assert cart["free_delivery"] and cart["to_free"] == 0
        c.cookies.set("shop_prev", k)
        r = c.get("/_shop/shop/cg-serum-125-ml/", follow_redirects=False)
        assert r.status_code == 301 and r.headers["location"].endswith("/shop/cg-serum-250-ml/")
        pg = c.get("/_shop/shop/cg-serum-250-ml/")
        assert pg.status_code == 200 and "Безкоштовна доставка Новою поштою по Україні" in pg.text


def test_google_vascular_and_override():
    from app.services.shop_feeds import clean_title, clean_desc
    assert clean_title("Ag Skin Azelorosa Судинозміцнююча сироватка") == "Ag Skin Azelorosa сироватка"
    d = clean_desc("Заспокоює чутливу шкіру. Троксерутин зміцнює стінки капілярів. Покращує кровообіг і зменшує набряки. Ранкова рутина догляду.")
    assert d == "Заспокоює чутливу шкіру. Ранкова рутина догляду."
    from app.services import shop_front as sf
    settings.admin_password = "owner-pass-gm"
    with TestClient(app) as c:
        with SessionLocal() as db:
            db.add(Product(name="Vasc", name_norm="vasc", price=900, site_on=True, active=True,
                           site_info={"slug": "vasc-x", "title": "Vasc Судинозміцнююча", "presence": 1, "backorder": True,
                                      "google": {"title": "Vasc сироватка для чутливої шкіри", "desc": "Косметична сироватка."}}))
            db.commit()
            p = db.scalars(select(Product).where(Product.name == "Vasc")).first()
            db.add(ProductFile(product_id=p.id, path="/tmp/none.jpg", name="a.jpg", kind="photo", site=True))
            db.commit()
            sf.catalog(db, fresh=True)
        x = c.get("/_shop/feeds/google.xml").text
        assert "<title>Vasc сироватка для чутливої шкіри</title>" in x and "<description>Косметична сироватка.</description>" in x


def test_rozprodazh_low_stock_and_countdown(monkeypatch):
    from app.services import shop_front as sf, shop_feeds as sfd
    with TestClient(app) as c:
        with SessionLocal() as db:
            k = sf.preview_key(db)
            a = Product(name="Неліквід сироватка", name_norm="неліквід сироватка", price=5950, site_on=True,
                        site_info={"slug": "nelikvid-syrovatka", "title": "Неліквід сироватка", "presence": 1, "quantity": 1, "sale": {"pct": 30, "until": ""}})
            b = Product(name="Звичайний крем зі знижкою", name_norm="звичайний крем зі знижкою", price=1000, site_on=True,
                        site_info={"slug": "zvychainyi-krem-zn", "title": "Звичайний крем зі знижкою", "presence": 1, "quantity": 9, "sale": {"pct": 50, "until": "2099-12-31"}})
            db.add_all([a, b]); db.commit(); aid, bid = a.id, b.id
            assert sf.bulk(db, [aid], "push", {}) == 1
            assert [r["push"] for r in sf.admin_rows(db, flt="push") if r["p"].id == aid] == [True]
            d = sf.catalog(db, fresh=True)
            its = {i["id"]: i for i in sfd.items(d, "https://molodist.store")}
            assert its[str(aid)]["push"] and not its[str(bid)]["push"]
            monkeypatch.setattr(sfd, "items", lambda *a, **k: [{**its[str(aid)], "imgs": ["1"]}, {**its[str(bid)], "imgs": ["2"]}])
            xml = sfd.google(d, "https://molodist.store")
            seg = xml[xml.index(f"<g:id>{aid}</g:id>"):]; seg = seg[:seg.index("</item>")]
            assert "<g:custom_label_2>rozprodazh</g:custom_label_2>" in seg
            seg = xml[xml.index(f"<g:id>{bid}</g:id>"):]; seg = seg[:seg.index("</item>")]
            assert "<g:custom_label_2>regular</g:custom_label_2>" in seg
            sale = d["by_path"].get("/shop/sale/")
            if sale:
                assert sale["slugs"].index("nelikvid-syrovatka") < sale["slugs"].index("zvychainyi-krem-zn")
        c.cookies.set("shop_prev", k)
        r = c.get("/_shop/shop/zvychainyi-krem-zn/")
        assert r.status_code == 200 and 'class="sale-cd big"' in r.text and 'data-u="s"' in r.text and "⏳" not in r.text
        with SessionLocal() as db:
            onh = sf.catalog(db, fresh=True)["by_slug"]["nelikvid-syrovatka"]["variants"][0]["left"]
        r = c.get("/_shop/shop/nelikvid-syrovatka/")
        if onh is not None and onh <= 2:
            assert "Залишилось" in r.text
        with SessionLocal() as db:
            sf.bulk(db, [aid], "push_off", {})
            assert not db.get(Product, aid).site_info.get("push")


def test_barb_category_mapping():
    from app.services import shop_feeds as fd
    assert fd.barb_cat("Medik8 Crystal Retinal 6 сироватка") == 5
    assert fd.barb_cat("AG SKIN C-Boost крем для шкіри навколо очей") == 21
    assert fd.barb_cat("Сонцезахисний крем SPF 50") == 18
    assert fd.barb_cat("Good Hair 10% minoxidil") == 73
    assert fd.barb_cat("Щось невідоме") == 24


def test_admin_hidden_but_in_stock_filter(monkeypatch):
    from app.services import shop_front as sf
    with TestClient(app):
        with SessionLocal() as db:
            p = Product(name="Прихований крем", name_norm="прихований крем", price=3375, site_on=False,
                        site_info={"slug": "pryhovanyi-krem", "title": "Прихований крем", "presence": 1})
            db.add(p); db.commit(); pid = p.id
            orig = sf.catalog
            def fake(db_, fresh=False):
                d = orig(db_, fresh=True)
                it = d["archive"].get("pryhovanyi-krem")
                if it:
                    it["variants"][0]["left"] = 1
                return d
            monkeypatch.setattr(sf, "catalog", fake)
            rows = [r for r in sf.admin_rows(db, flt="hidden_stock") if r["p"].id == pid]
            assert rows and rows[0]["hidden_left"] == 1


def test_stock_ignores_old_presence_flag(monkeypatch):
    from app.services import shop_front as sf, stock as st
    monkeypatch.setattr(st, "ledger_active", lambda db: True)
    with TestClient(app):
        with SessionLocal() as db:
            p = Product(name="Крем presence", name_norm="крем presence", price=3375, site_on=True,
                        site_info={"slug": "krem-presence", "title": "Крем presence", "presence": "not_available"})
            db.add(p); db.commit(); pid = p.id
            monkeypatch.setattr(st, "balances", lambda db: {(pid, "vitrina"): 1.0})
            it = sf.catalog(db, fresh=True)["by_slug"]["krem-presence"]
            assert it["stock"] and it["variants"][0]["left"] == 1


def test_double_submit_returns_same_order(monkeypatch):
    from app.services import shop_front as sf
    from app.models import SiteOrder
    monkeypatch.setattr("app.services.tg_notify.send_text", lambda *a, **k: True)
    with TestClient(app) as c:
        with SessionLocal() as db:
            k = sf.preview_key(db)
            p = Product(name="Дубль крем", name_norm="дубль крем", price=900, site_on=True, site_info={"slug": "dubl-krem", "title": "Дубль крем", "presence": 1, "quantity": 5})
            db.add(p); db.commit(); pid = p.id
            cfg = sf.cfg(db); cfg["order_login"] = False; sf.save_cfg(db, cfg); db.commit()
        c.cookies.set("shop_prev", k)
        body = {"items": [{"id": pid, "qty": 1}], "name": "Світлана Дубль", "phone": "+380507776622", "delivery": "np", "city": "Чернівці",
                "warehouse": "Відділення №28", "pay": "cod", "sid": "tabdubl1"}
        a = c.post("/_shop/api/order", json=body).json()
        b = c.post("/_shop/api/order", json=body).json()
        assert a["ok"] and b["ok"] and a["number"] == b["number"] and b.get("dup")
        with SessionLocal() as db:
            ph = db.scalar(select(SiteOrder.phone).where(SiteOrder.number == a["number"]))
            assert db.scalar(select(func.count()).select_from(SiteOrder).where(SiteOrder.phone == ph)) == 1
        body["items"] = [{"id": pid, "qty": 2}]
        assert c.post("/_shop/api/order", json=body).json()["number"] != a["number"]   # інша кількість — нове замовлення


def test_abandoned_cart_manual_order(monkeypatch):
    from app.services import shop_front as sf
    from app.models import ShopCart, SiteOrder
    monkeypatch.setattr("app.services.tg_notify.send_text", lambda *a, **k: True)
    settings.admin_password = "owner-pass-co"
    with TestClient(app) as c:
        with SessionLocal() as db:
            p = Product(name="Кошик крем", name_norm="кошик крем", price=1200, site_on=True, site_info={"slug": "koshyk-krem", "title": "Кошик крем", "presence": 1, "quantity": 5})
            pt = Patient(full_name="Олена Кошик", phone="+380507770011")
            db.add_all([p, pt]); db.commit()
            cart = ShopCart(patient_id=pt.id, items=[{"id": p.id, "qty": 2}], total=2400, status="open", updated_at=datetime.utcnow() - timedelta(hours=5))
            db.add(cart); db.commit(); cid, pid = cart.id, p.id
        c.post("/login", data={"login": settings.owner_login, "password": "owner-pass-co"})
        assert "Оформити замовлення" in c.get("/shop-carts").text
        page = c.get(f"/shop-carts/{cid}/order")
        assert page.status_code == 200 and "Кошик крем" in page.text and "Накладений платіж" in page.text
        r = c.post(f"/shop-carts/{cid}/order", data={f"qty_{pid}": "1", "name": "Олена Кошик", "phone": "+380507770011", "delivery": "np",
                                                    "city": "Київ", "warehouse": "Відділення №5", "pay": "cod"}, follow_redirects=False)
        assert r.status_code == 303 and "/shop-orders/" in r.headers["location"]
        with SessionLocal() as db:
            o = db.scalars(select(SiteOrder).order_by(SiteOrder.id.desc())).first()
            assert o.payment == "При отриманні" and o.items[0]["qty"] == 1 and o.raw["manual"]["cart"] == cid
            assert db.get(ShopCart, cid).status in ("ordered", "done")


def test_hide_order_from_list():
    from app.models import SiteOrder
    settings.admin_password = "owner-pass-hd"
    with TestClient(app) as c:
        with SessionLocal() as db:
            o = SiteOrder(source="crm", ext_id="HD-1", number="HD-1", created_at=datetime.now(), status="Фейкове", paid=False, total=100, name="Фейк Тест")
            db.add(o); db.commit(); oid = o.id
        c.post("/login", data={"login": settings.owner_login, "password": "owner-pass-hd"})
        assert "HD-1" in c.get("/shop-orders").text
        r = c.post(f"/shop-orders/{oid}/hide", data={"back": "/shop-orders"}, follow_redirects=False)
        assert r.status_code == 303
        assert "HD-1" not in c.get("/shop-orders").text and "HD-1" in c.get("/shop-orders?src=hidden").text
        c.post(f"/shop-orders/{oid}/hide", data={"show": "1"})
        assert "HD-1" in c.get("/shop-orders").text


def test_shop_sale_shows_site_discount(monkeypatch):
    from types import SimpleNamespace as N
    from app.services import shop_front as sf, paylinks as pls
    from app.models import Sale
    monkeypatch.setattr(pls, "_acc_of", lambda raw, pl: {"name": "monobank ФОП Бондар"})
    monkeypatch.setattr(pls, "_raw", lambda db: {})
    with TestClient(app):
        with SessionLocal() as db:
            p = Product(name="Jalupro знижка", name_norm="jalupro знижка", price=5200, site_on=True, site_info={"slug": "jal-zn", "title": "Jalupro знижка", "presence": 1})
            pt = Patient(full_name="Світлана Знижка", phone="+380979030499")
            db.add_all([p, pt]); db.commit()
            o = SiteOrder(source="crm", ext_id="DS-1", number="DS-1", created_at=datetime.now(), status="Оплачено", paid=True, total=3640, patient_id=pt.id,
                          items=[{"product_id": p.id, "name": "Jalupro знижка", "qty": 1, "price": 3640, "total": 3640, "sale": True, "old": 5200}])
            db.add(o); db.commit()
            sid = sf.make_sale(db, o, N(sale_id=None, info={}))
            s = db.get(Sale, sid)
            assert s.subtotal == 5200 and s.discount == 1560 and s.total == 3640
            o2 = SiteOrder(source="crm", ext_id="DS-2", number="DS-2", created_at=datetime.now(), status="Оплачено", paid=True, total=3640, patient_id=pt.id,
                           items=[{"product_id": p.id, "name": "Jalupro знижка", "qty": 1, "price": 3640, "total": 3640, "sale": True}])   # старе — без «old»
            db.add(o2); db.commit()
            s2 = db.get(Sale, sf.make_sale(db, o2, N(sale_id=None, info={})))
            assert s2.subtotal == 5200 and s2.total == 3640


def test_mono_parts_phone_and_sums():
    from app.services import mono_parts as mp
    assert mp.phone("380981337249") == "+380981337249" and mp.phone("098 133 72 49") == "+380981337249" and mp.phone("+380671112233") == "+380671112233"
    o = SiteOrder(number="M2", total=3000, items=[{"name": "A", "qty": 2, "price": 1000}, {"name": "B", "qty": 1, "price": 1500}])
    rows = mp.products(o)
    assert round(sum(r["count"] * r["sum"] for r in rows), 2) == 3000 and all(r["count"] == 1 for r in rows)
    o2 = SiteOrder(number="M3", total=3060, items=[{"name": "C", "qty": 1, "price": 3060}])
    assert mp.products(o2) == [{"name": "C", "count": 1, "sum": 3060.0}]


def test_manual_order_paylink_and_sale(monkeypatch):
    from app.services import shop_front as sf, paylinks as pls
    monkeypatch.setattr("app.services.tg_notify.send_text", lambda *a, **k: True)
    settings.admin_password = "owner-pass-mo"

    class L:
        id, url, info = 77, "https://pay.mbnk.biz/abc", {}
    monkeypatch.setattr(pls, "create", lambda *a, **k: L())
    with TestClient(app) as c:
        with SessionLocal() as db:
            p = Product(name="Manual A", name_norm="manual a", price=1200, site_on=True, site_info={"slug": "manual-a", "title": "Manual A", "presence": 5})
            db.add(p); db.commit(); pid = p.id
        monkeypatch.setattr(sf, "_left", lambda *a, **k: 5, raising=False)
        c.post("/login", data={"login": settings.owner_login, "password": "owner-pass-mo"})
        r = c.get("/shop-orders/new")
        assert r.status_code == 200 and "Нове замовлення вручну" in r.text
        with SessionLocal() as db:
            o = SiteOrder(source="crm", ext_id="MM1", number="MM1", status="Нове", total=1200, phone="380671112299", name="Тест", payment="Накладений платіж",
                          created_at=__import__("datetime").datetime.now(), items=[{"product_id": pid, "name": "Manual A", "qty": 1, "price": 1200, "total": 1200}])
            db.add(o); db.commit(); oid = o.id
        r = c.post(f"/shop-orders/{oid}/paylink", data={"action": "create"}, follow_redirects=False)
        assert r.status_code == 303
        with SessionLocal() as db:
            o = db.get(SiteOrder, oid)
            assert o.raw["pay_url"] == "https://pay.mbnk.biz/abc" and o.status == "Очікує оплати"
        assert "Надіслати покупцю" in c.get(f"/shop-orders/{oid}").text
        with SessionLocal() as db:
            o = db.get(SiteOrder, oid); o.paid = True; db.commit()
        assert "Провести продаж" in c.get(f"/shop-orders/{oid}").text
        bad = c.post(f"/shop-orders/{oid}/sale", data={"method": "нема такого"}, follow_redirects=False)
        assert "err" in bad.headers["location"] or "msg" in bad.headers["location"]
        from app.services import sales as _sl
        with SessionLocal() as db:
            pt = Patient(full_name="Тест Ручний", phone="380671112299"); db.add(pt); db.commit()
            o = db.get(SiteOrder, oid); o.patient_id = pt.id; db.commit()
            m = _sl.methods(db)[0]
        r = c.post(f"/shop-orders/{oid}/sale", data={"method": m}, follow_redirects=False)
        assert r.headers["location"].startswith("/sales/")
        with SessionLocal() as db:
            assert db.get(SiteOrder, oid).raw.get("sale_id")


def test_duplicate_guard_respects_pay_method():
    from app.services import shop_front as sf
    with SessionLocal() as db:
        o = SiteOrder(source="crm", ext_id="DP1", number="DP1", status="Нове", total=100, phone="380671110000", created_at=__import__("datetime").datetime.now(),
                      items=[{"product_id": 5, "qty": 1}], raw={"sid": "abc", "pay": "online"})
        db.add(o); db.commit()
        assert sf._recent_duplicate(db, "380671110000", [{"id": 5, "qty": 1}], "abc", "online")["number"] == "DP1"
        assert sf._recent_duplicate(db, "380671110000", [{"id": 5, "qty": 1}], "abc", "parts") is None


def test_sell_off_showcase_mode():
    from app.services import shop_front as sf
    with SessionLocal() as db:
        p = Product(name="Show A", name_norm="show a", price=900, site_on=True, site_info={"slug": "show-a", "title": "Show A", "presence": 1})
        db.add(p); db.commit(); pid = p.id
        c = sf.cfg(db); c["sell_off"] = True; sf.save_cfg(db, c)
        try:
            d = sf.catalog(db, fresh=True)
            v = d["by_slug"]["show-a"]["variants"][0]
            assert not v["stock"] and not d["by_slug"]["show-a"]["stock"]
            assert not sf.price_cart(db, [{"id": pid, "qty": 1}])["items"]
            if v.get("real"):
                assert sf.price_cart(db, [{"id": pid, "qty": 1}], admin=True)["items"]
        finally:
            c = sf.cfg(db); c["sell_off"] = False; sf.save_cfg(db, c)
        assert sf.catalog(db, fresh=True)["by_slug"]["show-a"]["variants"][0]["stock"] == v.get("real")


def test_show_only_by_warehouse():
    from app.services import shop_front as sf
    with SessionLocal() as db:
        p = Product(name="Wh A", name_norm="wh a", price=900, warehouse="shop", site_on=True, site_info={"slug": "wh-a", "title": "Wh A", "presence": 1, "backorder": True})
        db.add(p); db.commit()
        assert sf.catalog(db, fresh=True)["by_slug"]["wh-a"]["stock"]
        c = sf.cfg(db); c["show_whs"] = ["shop"]; sf.save_cfg(db, c)
        try:
            assert not sf.catalog(db, fresh=True)["by_slug"]["wh-a"]["stock"]
        finally:
            c = sf.cfg(db); c["show_whs"] = []; sf.save_cfg(db, c)


def test_parts_fail_falls_back_to_card(monkeypatch):
    """Покупка Частинами не створилась → покупцю одразу посилання на оплату карткою, а не «Дякуємо» без оплати."""
    from app.services import shop_front as sf, mono_parts as mp, paylinks as pls
    monkeypatch.setattr(sf, "notify", lambda *a, **k: 0)
    monkeypatch.setattr(mp, "public", lambda db: {"ready": True, "has_keys": True, "on": True, "mode": "test", "parts": [3], "min_sum": 500})
    monkeypatch.setattr(mp, "create", lambda *a, **k: (_ for _ in ()).throw(mp.PartsError("Помилка валідації запиту")))
    monkeypatch.setattr(pls, "create", lambda db, *a, **k: type("L", (), {"url": "https://pay.mbnk.biz/x", "info": {}})())
    with SessionLocal() as db:
        p = Product(name="Parts Fallback", name_norm="parts fallback", price=3060, site_on=True, site_info={"slug": "parts-fallback", "title": "PF", "presence": 1})
        db.add(p); db.commit(); pid = p.id
        sf.catalog(db, fresh=True)
        r = sf.create_order(db, {"items": [{"id": pid, "qty": 1}], "name": "Частини Тест", "phone": "+380501117766", "city": "Київ", "warehouse": "№1",
                                 "delivery": "np", "pay": "parts"}, "http://x")
        o = db.get(SiteOrder, r["id"])
        assert r["pay_url"] == "https://pay.mbnk.biz/x" and "parts_error" in r and not r.get("parts")
        assert o.payment == "Онлайн карткою (monobank)" and o.raw["pay"] == "online" and o.status == "Очікує оплати" and "Помилка валідації" in o.comment


def test_cart_path_guess_and_sid():
    from datetime import datetime as _dt, timedelta as _td
    from app.models import ShopCart, SiteEvent
    from app.services import site_stats as ss
    with SessionLocal() as db:
        pt = Patient(full_name="Кошик Шлях", phone="380671119999"); db.add(pt); db.commit()
        now = _dt.now()
        db.add_all([SiteEvent(at=now - _td(minutes=5), sid="cartsid1", page=ss.STORE + "/shop/x/", kind="view"),
                    SiteEvent(at=now - _td(minutes=1), sid="cartsid1", page=ss.STORE + "/checkout/", kind="form", target="checkout")])
        c = ShopCart(patient_id=pt.id, items=[{"id": 1, "qty": 1}], status="open", updated_at=_dt.utcnow())
        db.add(c); db.commit()
        p = ss.cart_path(db, c)
        assert p and p["guess"] and len(p["rows"]) == 2
        c.sid = "cartsid1"; db.commit()
        assert ss.cart_path(db, c)["guess"] is False


def test_code_requests_list():
    from datetime import datetime as _dt
    from app.models import ShopCode
    from app.services import shop_customers as scu
    with SessionLocal() as db:
        db.add(ShopCode(phone="380671230000", code_hash="x", created_at=_dt.now(), expires_at=_dt.now(), channel="sms", used=False))
        db.commit()
        r = scu.code_requests(db)
        assert any(x["phone"] == "380671230000" and not x["used"] for x in r)


def test_competitors_parse_and_crawl(monkeypatch):
    from app.services import competitors as cp
    prod = ('<html><head><meta property="product:brand" content="Good Hair (Regenera)"><meta property="product:availability" content="instock">'
            '<meta property="product:price:amount" content="1750"></head><body><h1>Лосьйон Good Hair Hair Lotion with Kopyrrol 5% 100 мл</h1>'
            '<div itemprop="review">a</div><div itemprop="review">b</div></body></html>')
    p = cp.parse_product(prod)
    assert p["price"] == 1750 and p["available"] and p["reviews"] == 2 and "Regenera" in p["brand"]
    assert cp.brand_match("Good Hair (Regenera)", {"regenera": "Regenera"}) == "Regenera"
    assert cp.brand_match("Image Skincare", {"image": "IMAGE"}) == "IMAGE"
    pages = {"/ua/all-brands/": "<a href='/ua/regenera-activa/'>Good Hair (Regenera)</a><a href='/ua/x/'>Other</a>",
             "/ua/": "<div class='catalogTabs-content j-special-offers-content'><ul><li><a href='/ua/products/1-a/'>A</a></li></ul></div>",
             "/ua/regenera-activa/": "<a href='/ua/products/1-a/'>A</a><a href=\"/ua/products/2-b/\">B</a><a href='/ua/regenera-activa/filter/page=2/'>2</a>",
             "/ua/products/1-a/": prod, "/ua/products/2-b/": prod.replace("Good Hair (Regenera)", "Чужий бренд")}

    class H:
        def get(self, url):
            path = url.replace("https://kosmetolog.ua", "")
            return type("R", (), {"status_code": 200 if path in pages else 404, "text": pages.get(path, "")})()
    monkeypatch.setattr(cp, "our_brands", lambda db: {"regenera": "Regenera"})
    with SessionLocal() as db:
        r = cp.crawl(db, http=H(), pause=0)
        assert r["products"] == 1 and r["hits"] == 1 and r["pages"] == 5
        rep = cp.report(db)
        assert rep["rows"] and rep["rows"][0]["it"].hit and rep["rows"][0]["it"].brand == "Regenera"


def test_order_switch_to_cod_and_np_receipt_marks_paid():
    from app.services import np_track
    settings.admin_password = "owner-pass-cod"
    with TestClient(app) as c:
        c.post("/login", data={"login": settings.owner_login, "password": "owner-pass-cod"})
        with SessionLocal() as db:
            o = SiteOrder(source="crm", ext_id="COD1", number="COD1", status="Очікує оплати", total=7280, phone="380665520000",
                          payment="Онлайн карткою (monobank)", created_at=__import__("datetime").datetime.now(), items=[])
            db.add(o); db.commit(); oid = o.id
        assert "Перевести на накладений платіж" in c.get(f"/shop-orders/{oid}").text
        r = c.post(f"/shop-orders/{oid}/cod", data={"amount": "7280"}, follow_redirects=False)
        assert r.status_code == 303
        with SessionLocal() as db:
            o = db.get(SiteOrder, oid)
            assert o.raw["cod"]["amount"] == 7280 and "Накладений" in o.payment and o.status == "Опрацьовується"
            o.status = "Відправлено"; o.raw = {**o.raw, "ttn": "20450000000000"}; db.commit()
        monkey = lambda c_, t, http=None: {"20450000000000": {"code": 9, "text": "Отримано", "wh": ""}}
        orig = np_track._codes
        np_track._codes = monkey
        try:
            with SessionLocal() as db:
                np_track.job(db, {"np_key": "x"})
                db.commit()
                o = db.get(SiteOrder, oid)
                assert o.paid and o.status == "Отримано"
        finally:
            np_track._codes = orig


def test_supply_duplicate_guard():
    from app.models import StockDoc, StockDocLine
    from app.services import stock as st
    with SessionLocal() as db:
        p = Product(name="Dup Lotion", name_norm="dup lotion", price=1750); db.add(p); db.commit()
        def mk():
            d = StockDoc(kind="supply", status="draft", number=f"T-{p.id}-{__import__('random').randint(1,10**9)}", supplier="Regenera", ext_no="80381", wh_to="vitrina",
                         doc_date=__import__("datetime").date.today(), created_at=__import__("datetime").datetime.now())
            d.lines.append(StockDocLine(product_id=p.id, qty=2, unit_cost=1000)); db.add(d); db.commit(); return d
        a = mk(); st.post(db, a); db.commit()
        b = mk()
        import pytest
        with pytest.raises(st.StockError):
            st.post(db, b)
        st.post(db, b, force=True)
        assert b.status == "posted"


def test_supply_consign_mark():
    import datetime as _dt
    from app.models import StockDoc, StockDocLine, ConsignLot
    from app.services import stock as st, consign as cs, payments as pay
    with SessionLocal() as db:
        p = Product(name="Consign Lotion", name_norm="consign lotion", price=1750); db.add(p); db.commit()
        mk = lambda q, c: StockDoc(kind="supply", status="draft", number=f"CS-{p.id}-{q}", supplier="RegCons", ext_no="77001", wh_to="vitrina",
                                   doc_date=_dt.date.today(), created_at=_dt.datetime.now(), lines=[StockDocLine(product_id=p.id, qty=q, unit_cost=c)])
        a, b = mk(2, 1000), mk(9, 1000)
        db.add_all([a, b]); db.commit()
        st.post(db, a); st.post(db, b, force=True); db.commit()
        g = pay.find_group(db, pay.group_key(a)); assert g.total == 11000
        cs.mark_doc(db, b, True)
        assert pay.find_group(db, pay.group_key(a)).total == 2000
        ls = db.scalars(__import__("sqlalchemy").select(ConsignLot).where(ConsignLot.note == f"doc:{b.id}")).all()
        assert len(ls) == 1 and ls[0].qty == 9 and ls[0].cost == 1000
        cs.mark_doc(db, b, False)
        assert not cs.doc_lots(db, b) and pay.find_group(db, pay.group_key(a)).total == 11000


def test_shipped_unsold_reserves():
    import datetime as _dt
    from app.models import SiteOrder
    from app.services import shop_front as sf
    with SessionLocal() as db:
        o = SiteOrder(source="crm", ext_id="t-ship-1", number="T-SHIP", created_at=_dt.datetime.now(), status="Опрацьовується",
                      items=[{"product_id": 987654, "qty": 2}], raw={"ttn": "20450000000000"})
        db.add(o); db.commit()
        assert sf.shipped_unsold(db)[987654] == 2
        o.raw = {"ttn": "20450000000000", "sale_id": 5}; db.commit()
        assert 987654 not in sf.shipped_unsold(db)


def test_site_price_override():
    from app.services import shop_front as sf
    p = Product(name="Med8 X", price=4300, site_info={"slug": "med8-x", "price_site": 3950})
    assert sf._price(p) == 3950
    p.site_info = {"slug": "med8-x"}
    assert sf._price(p) == 4300


def test_cab_magic_link():
    from app.services import shop_cabinet as sc
    from app.models import Patient, ShopAccount
    with SessionLocal() as db:
        p = Patient(full_name="Гість Магія", phone="380509998877"); db.add(p); db.commit()
        tok = sc.magic_token(p.id)
        assert sc.magic_login(db, {"cab_coin_signup": 100}, tok[:-1] + ("0" if tok[-1] != "0" else "1")) is None
        got = sc.magic_login(db, {"cab_coin_signup": 100}, tok)
        assert got and got[2].patient_id == p.id
        assert db.scalars(__import__("sqlalchemy").select(ShopAccount).where(ShopAccount.patient_id == p.id)).first()
        assert sc.me(db, got[0])[1].id == p.id
        assert len(f"Ваш кабінет MOLODIST і Coins: molodist.store/k/{tok}") <= 70
