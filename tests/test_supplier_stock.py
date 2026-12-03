import httpx

from app.models import Product, SessionLocal
from app.services import supplier_stock as ss

PAGES = {
    "/a/": '<link itemprop="availability" href="https://schema.org/InStock"><meta itemprop="price" content="1495.00">',
    "/b/": '<link itemprop="availability" href="http://schema.org/OutOfStock">',
    "/c/": "<html><script>bot check</script></html>",
}


def _client():
    return httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, text=PAGES.get(r.url.path, ""))))


def test_supplier_stock_sets_and_clears_backorder():
    with SessionLocal() as db:
        a = Product(name="Vivid", name_norm="vivid", brand="Mediceuticals", site_info={"slug": "a"})
        b = Product(name="Folligen", name_norm="folligen", brand="Mediceuticals", site_info={"slug": "b", "backorder": True})
        c = Product(name="Numinox", name_norm="numinox", brand="Mediceuticals", site_info={"slug": "c", "backorder": True})
        db.add_all([a, b, c]); db.commit()
        ss.save(db, {"on": True, "items": {str(a.id): "https://x.ua/a/", str(b.id): "https://x.ua/b/", str(c.id): "https://x.ua/c/"}})
        rep = ss.run(db, http=_client(), pause=0)
        db.expire_all()
        assert db.get(Product, a.id).site_info.get("backorder") is True
        assert "backorder" not in db.get(Product, b.id).site_info
        assert db.get(Product, c.id).site_info.get("backorder") is True       # не прочитали — не чіпаємо
        assert rep["on"] == ["Vivid"] and rep["off"] == ["Folligen"] and rep["failed"] == ["Numinox"]
        assert rep["status"][str(a.id)]["price"] == 1495.0
        t = ss.text(rep)
        assert "Vivid" in t and "Folligen" in t and "Numinox" in t
        assert ss.text(ss.run(db, http=httpx.Client(transport=httpx.MockTransport(
            lambda r: httpx.Response(200, text=PAGES["/a/"] if r.url.path != "/c/" else PAGES["/b/"]))), pause=0)) is not None


def test_supplier_stock_default_mapping():
    with SessionLocal() as db:
        c = ss.cfg(db)
        assert len(c["items"]) == 22 and all(u.startswith("https://mediceuticals.com.ua/") for u in c["items"].values())


def test_supplier_url_from_product_card():
    with SessionLocal() as db:
        p = Product(name="Define", name_norm="define", brand="Mediceuticals", site_info={"slug": "d", "supplier_url": "https://x.ua/a/"})
        db.add(p); db.commit()
        ss.save(db, {"on": True, "items": {}})
        rep = ss.run(db, http=_client(), pause=0)
        db.expire_all()
        assert db.get(Product, p.id).site_info.get("backorder") is True and rep["on"] == ["Define"]


def test_apply_from_browser_and_stale():
    with SessionLocal() as db:
        a = Product(name="Hydroclenz", name_norm="hydroclenz", site_info={"slug": "h", "supplier_url": "https://x.ua/h/"})
        b = Product(name="Saturate", name_norm="saturate", site_info={"slug": "s", "supplier_url": "https://x.ua/s/", "backorder": True})
        db.add_all([a, b]); db.commit()
        ss.save(db, {"on": True, "items": {}})
        assert ss.stale(db)
        rep = ss.apply(db, {"https://x.ua/h": "InStock", "https://x.ua/s/": "OutOfStock", "https://x.ua/zzz/": "InStock"})
        db.expire_all()
        assert db.get(Product, a.id).site_info["backorder"] is True and "backorder" not in db.get(Product, b.id).site_info
        assert rep["ok"] == 2 and rep["on"] == ["Hydroclenz"] and rep["off"] == ["Saturate"]
        assert not ss.stale(db)


def test_supplier_stock_endpoints_require_login():
    from fastapi.testclient import TestClient
    from app.main import app
    c = TestClient(app)
    assert c.get("/products/supplier-stock", follow_redirects=False).status_code in (302, 303, 401, 403)
