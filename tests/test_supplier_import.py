import httpx

from app.models import Product, ProductFile, SessionLocal
from app.services import supplier_import as si

PAGE = """<html><head><meta property="og:image" content="/content/images/1/1800x1800/1.webp"></head><body>
<h1> Шампунь Mediceuticals X-Derma, 250 мл </h1><span>Артикул</span> 54004
<link itemprop="availability" href="https://schema.org/InStock"><meta itemprop="price" content="1495.00">
<div itemprop="description" class="x"><p style="color:red">Для сухої шкіри голови.</p><ul><li>PureZero</li></ul><script>x()</script></div></body></html>"""


def _http():
    def h(r):
        if r.url.path.endswith(".webp"):
            return httpx.Response(200, content=b"\x00" * 5000, headers={"content-type": "image/webp"})
        return httpx.Response(200, text=PAGE)
    return httpx.Client(transport=httpx.MockTransport(h))


def test_import_from_supplier_page():
    with SessionLocal() as db:
        p = si.create(db, "https://mediceuticals.com.ua/x-derma/", brand="Mediceuticals", cats=set(), sale_pct=10,
                      sale_until="2026-12-31", push=True, http=_http())
        pid = p.id
    with SessionLocal() as db:
        p = db.get(Product, pid)
        s = p.site_info
        assert p.name == "Шампунь Mediceuticals X-Derma, 250 мл" and p.sku == "54004" and p.price_manual == 1495.0
        assert p.warehouse == "vitrina" and p.site_on and s["backorder"] and s["push"] and s["sale"]["pct"] == 10
        assert s["supplier_url"] == "https://mediceuticals.com.ua/x-derma/" and s["slug"]
        assert "PureZero" in s["short_description"] and "style" not in s["short_description"] and "<script" not in s["short_description"]
        assert db.query(ProductFile).filter_by(product_id=p.id, kind="photo").count() == 1
        try:
            si.create(db, "https://mediceuticals.com.ua/x-derma/", brand="M", cats=set(), http=_http())
            raise AssertionError("дубль")
        except si.ImportError_:
            pass


def test_import_with_browser_data():
    with SessionLocal() as db:
        p = si.create(db, "https://mediceuticals.com.ua/numinox/", brand="Mediceuticals", cats=set(),
                      page={"title": "Numinox 125 мл", "price": 2005, "sku": "51005", "desc": "<p>Спрей</p>"},
                      http=httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500))))
        assert p.price_manual == 2005 and p.site_info["supplier_url"].endswith("/numinox/") and p.site_info["backorder"]


def test_bulk_no_feed():
    from app.services import shop_front as sf
    with SessionLocal() as db:
        p = Product(name="Rejuran mask", name_norm="rejuran mask", site_info={"slug": "rj-mask"})
        db.add(p); db.commit()
        sf.bulk(db, [p.id], "no_feed", {})
        assert db.get(Product, p.id).site_info.get("no_feed") is True
        sf.bulk(db, [p.id], "feed_on", {})
        assert "no_feed" not in db.get(Product, p.id).site_info
