"""Новий товар зі сторінки постачальника (офіційний сайт бренду): назва, ціна, артикул, фото й опис →
картка CRM на вітрині, «під замовлення», на сайті, з відстеженням наявності (supplier_url).
Звичайний GET-запит без обходу захисту сайту: якщо сторінку не віддали — помилка, нічого не створюємо."""
from __future__ import annotations

import re

import httpx
from bs4 import BeautifulSoup
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Product, ProductFile
from .catalog import norm
from .supplier_stock import UA, parse


class ImportError_(Exception):
    pass


def read(html: str, url: str) -> dict:
    s = BeautifulSoup(html or "", "html.parser")
    h1 = s.find("h1")
    av, price = parse(html)
    if not h1 or not price:
        raise ImportError_("на сторінці немає назви або ціни (сайт не віддав сторінку товару?)")
    sku = ""
    m = re.search(r"Артикул\s*</span>\s*([^<\s]+)", html or "")
    if m:
        sku = m.group(1).strip()
    og = s.find("meta", attrs={"property": "og:image"})
    img = og.get("content") if og else ""
    if img and img.startswith("/"):
        img = re.match(r"https?://[^/]+", url).group(0) + img
    d = s.find(attrs={"itemprop": "description"})
    desc = ""
    if d:
        for t in d.find_all(True):
            for a in list(t.attrs):
                if a not in ("href",):
                    del t.attrs[a]
        desc = d.decode_contents().strip()
    return {"title": re.sub(r"\s+", " ", h1.get_text()).strip()[:300], "price": price, "sku": sku[:100], "img": img,
            "desc": desc[:30000], "available": av}


def create(db: Session, url: str, *, brand: str, cats: set[str], sale_pct: float = 0, sale_until: str = "", push: bool = False, supplier: str = "",
           user_id: int | None = None, http: httpx.Client | None = None, page: dict | None = None) -> Product:
    from . import ingest
    from . import shop_front as sf
    from .product_files import photo_link
    from .shop_migrate import clean_html
    for p0 in db.scalars(select(Product).where(Product.site_info.is_not(None))):
        if (p0.site_info or {}).get("supplier_url") == url:
            raise ImportError_(f"товар з цієї сторінки вже є: #{p0.id}")
    http = http or httpx.Client(timeout=30, follow_redirects=True, headers={"User-Agent": UA, "Accept-Language": "uk"})
    if page:                                  # дані сторінки зібрав браузер власника (сервер сайт постачальника не пускає)
        d = {"title": str(page.get("title") or "").strip()[:300], "price": float(page.get("price") or 0), "sku": str(page.get("sku") or "")[:100],
             "img": "", "desc": str(page.get("desc") or "")[:30000]}
        if not d["title"] or not d["price"]:
            raise ImportError_("немає назви або ціни")
    else:
        r = http.get(url)
        if r.status_code != 200:
            raise ImportError_(f"сторінка відповіла {r.status_code}")
        d = read(r.text, url)
    p = Product(name=d["title"], name_norm=norm(d["title"]), warehouse="vitrina", active=True, for_sale=True, brand=brand or None,
                sku=d["sku"] or None, price_manual=d["price"], unit="шт.", supplier=supplier or None)
    db.add(p)
    db.flush()
    si = {"title": d["title"], "short_description": clean_html(d["desc"]), "price_site": d["price"], "backorder": True,
          "supplier_url": url, "brand_name": brand or None}
    if sale_pct and 1 <= sale_pct <= 90:
        si["sale"] = {"pct": sale_pct, "until": sale_until[:10]}
    if push:                                                   # група «Розпродаж» у Google Shopping + наліпка
        si["push"], si["sticker"] = True, "розпродаж"
    si["slug"] = sf.new_product_slug(db, p, d["title"])   # до першого запису site_info: інакше зміну JSON не помітить
    p.site_info = si
    p.site_on = True
    if d["img"]:
        try:
            ir = http.get(d["img"])
            ct = (ir.headers.get("content-type") or "").split(";")[0].strip().lower()
            if ir.status_code == 200 and ct.startswith("image/") and 1000 < len(ir.content) < 15 * 1024 * 1024:
                nm = (d["img"].split("?")[0].rsplit("/", 1)[-1] or "photo")[-120:]
                f = ProductFile(product_id=p.id, path=ingest.store(ir.content, f"product_{nm}"), name=nm, kind="photo",
                                mime=ct[:100], uploaded_by=user_id, site=True)
                db.add(f)
                db.flush()
                p.photo_url = photo_link(f)
        except httpx.HTTPError:
            pass
    db.commit()
    if cats:
        sf.set_product_cats(db, si["slug"], set(cats))
    return p
