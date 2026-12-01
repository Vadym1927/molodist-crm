"""Моніторинг конкурентів (публічні дані їхніх сайтів): що з наших брендів продають, по чому, чи є в наявності,
скільки відгуків (приріст відгуків за тиждень/місяць — непрямий сигнал продажів) і що в блоці «Хіти продажу».

Хід (раз на тиждень + кнопка «Оновити зараз»):
1) сторінка всіх брендів → посилання на бренди, які є в нашому магазині;
2) сторінки цих брендів (з пагінацією) → посилання на товари;
3) сторінка товару → назва, бренд, ціна, наявність, кількість відгуків (JSON-LD schema.org Product, запасні — мікророзмітка/текст);
4) головна → товари з блоку «Хіти продажу».
Запити рідко (пауза ≥ Crawl-delay з robots.txt), чесний User-Agent; сторінки, закриті robots.txt чи перевіркою від ботів, не чіпаємо; знімки — CompetitorItem / CompetitorSnap."""
from __future__ import annotations

import json
import re
import time
from datetime import date, datetime, timedelta
from html import unescape
from urllib.parse import urljoin, urlparse

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import CompetitorItem, CompetitorSnap

SITES = {"kosmetolog": {"name": "kosmetolog.ua", "base": "https://kosmetolog.ua", "brands": "/ua/all-brands/", "home": "/ua/",
                        "product": "/products/"}}          # лише перша сторінка бренду: сторінки фільтрів закриті robots.txt / перевіркою від ботів
UA = "Mozilla/5.0 (compatible; MOLODIST-price-check/1.0; +https://molodist.store)"
PAUSE = 2.5                      # robots.txt kosmetolog.ua: Crawl-delay 2
MAX_PAGES = 700

_A = re.compile(r"""<a\b[^>]*?href=["']([^"'#]+)["'][^>]*>(.*?)</a>""", re.S | re.I)
_TAG = re.compile(r"<[^>]+>")
_LD = re.compile(r'<script[^>]+application/ld\+json[^>]*>(.*?)</script>', re.S | re.I)


def norm(s: str) -> str:
    s = unescape(_TAG.sub(" ", s or "")).lower().replace("’", "'").replace("ʼ", "'")
    return " ".join(re.sub(r"[^\w%,.' ]+", " ", s).split())


def links(html: str, base: str) -> list[tuple[str, str]]:
    host = urlparse(base).netloc
    out = []
    for href, txt in _A.findall(html or ""):
        u = urljoin(base, unescape(href))
        if urlparse(u).netloc == host and not re.search(r"\.(jpg|jpeg|png|webp|svg|pdf)$", u, re.I):
            out.append((u.split("?")[0] if "page" not in u else u, norm(txt)))
    return out


def _ld_products(html: str) -> list[dict]:
    out = []
    for raw in _LD.findall(html or ""):
        try:
            j = json.loads(raw.strip())
        except ValueError:
            continue
        stack = j if isinstance(j, list) else [j]
        while stack:
            x = stack.pop()
            if isinstance(x, dict):
                t = x.get("@type")
                if t == "Product" or (isinstance(t, list) and "Product" in t):
                    out.append(x)
                stack.extend(v for v in x.values() if isinstance(v, (dict, list)))
            elif isinstance(x, list):
                stack.extend(x)
    return out


def parse_product(html: str) -> dict | None:
    """Товар зі сторінки: JSON-LD schema.org Product; якщо його немає — мікророзмітка й текст сторінки."""
    ps = _ld_products(html)
    if ps:
        p = ps[0]
        off = p.get("offers") or {}
        if isinstance(off, list):
            off = off[0] if off else {}
        if isinstance(off, dict) and off.get("@type") == "AggregateOffer":
            price = off.get("lowPrice") or off.get("price")
        else:
            price = (off or {}).get("price")
        br = p.get("brand")
        br = br.get("name") if isinstance(br, dict) else br
        rt = p.get("aggregateRating") or {}
        rev = rt.get("reviewCount") or rt.get("ratingCount")
        av = str((off or {}).get("availability") or "")
        return {"name": unescape(str(p.get("name") or ""))[:300], "brand": unescape(str(br or ""))[:120], "sku": str(p.get("sku") or "")[:80],
                "price": _num(price), "available": None if not av else ("InStock" in av or "PreOrder" in av),
                "reviews": int(_num(rev) or 0) if rev is not None else _reviews_text(html)}
    og = {k: unescape(v) for k, v in re.findall(r'<meta[^>]+property="((?:og|product):[^"]+)"[^>]+content="([^"]*)"', html or "")}
    if og.get("product:price:amount"):
        t = re.search(r"<h1[^>]*>(.*?)</h1>", html or "", re.S)
        av = (og.get("product:availability") or "").lower()
        n_rev = len(re.findall(r'itemprop="review"', html or ""))
        txt = _reviews_text(html)
        return {"name": (norm(t.group(1)) if t else og.get("og:title", ""))[:300], "brand": og.get("product:brand", "")[:120], "sku": "",
                "price": _num(og["product:price:amount"]), "available": None if not av else av in ("instock", "in stock", "preorder"),
                "reviews": max(n_rev, txt or 0)}
    m = re.search(r'itemprop="price"[^>]*content="([\d.,]+)"', html or "")
    if not m:
        return None
    t = re.search(r"<h1[^>]*>(.*?)</h1>", html or "", re.S)
    return {"name": norm(t.group(1))[:300] if t else "", "brand": "", "sku": "", "price": _num(m.group(1)),
            "available": None if "InStock" not in html and "OutOfStock" not in html else "InStock" in html, "reviews": _reviews_text(html)}


def _num(v) -> float | None:
    try:
        return float(str(v).replace(" ", "").replace(",", "."))
    except (TypeError, ValueError):
        return None


def _reviews_text(html: str) -> int | None:
    m = re.search(r"(\d+)\s*відгук", unescape(_TAG.sub(" ", html or "")))
    return int(m.group(1)) if m else None


def hits(home_html: str, base: str) -> list[str]:
    """Посилання з блоку «Хіти продажу» на головній: від заголовка до наступного великого заголовка."""
    txt = home_html or ""
    i = txt.find("j-special-offers-content")
    if i < 0:
        i = txt.find("Хіти продажу")
    if i < 0:
        return []
    rest = txt[i:i + 400000]
    j = rest.find("</ul>")
    return list(dict.fromkeys(u for u, _ in links(rest[:j if j > 0 else 120000], base) if "/products/" in u))


def our_brands(db: Session) -> dict[str, str]:
    from . import shop_front as sf
    out = {}
    for it in sf.catalog(db)["items"] + list((sf.catalog(db).get("archive") or {}).values()):
        b = (it.get("brand") or "").strip()
        if b:
            out[_bkey(b)] = b
    return out


def _bkey(b: str) -> str:
    return re.sub(r"[^a-z0-9а-яіїєґ]", "", (b or "").lower().split("(")[0])


def _bkeys(b: str) -> set[str]:
    """«Good Hair (Regenera)» → {goodhair, regenera}; «Image Skincare» → {imageskincare, image}."""
    b = (b or "").lower()
    parts = [b.split("(")[0]] + re.findall(r"\(([^)]*)\)", b)
    out = {re.sub(r"[^a-z0-9а-яіїєґ]", "", x) for x in parts}
    out |= {re.sub(r"[^a-z0-9а-яіїєґ]", "", x.split()[0]) for x in parts if x.split()}
    return {x for x in out if len(x) >= 3}


def brand_match(their: str, ours: dict[str, str]) -> str | None:
    tk = _bkeys(their)
    for k, name in ours.items():
        ok = _bkeys(name) | {k}
        if tk & ok or any(len(a) >= 5 and len(b) >= 5 and (b in a or a in b) for a in tk for b in ok):
            return name
    return None


class Fetcher:
    def __init__(self, http: httpx.Client | None = None, pause: float = PAUSE):
        self.http = http or httpx.Client(timeout=25, follow_redirects=True, headers={"User-Agent": UA, "Accept-Language": "uk"})
        self.pause, self.n, self.last = pause, 0, 0.0

    def get(self, url: str) -> str:
        if self.n >= MAX_PAGES:
            raise RuntimeError("ліміт сторінок")
        wait = self.pause - (time.time() - self.last)
        if wait > 0:
            time.sleep(wait)
        self.last, self.n = time.time(), self.n + 1
        r = self.http.get(url)
        return r.text if r.status_code == 200 else ""


def crawl(db: Session, site: str = "kosmetolog", http: httpx.Client | None = None, pause: float = PAUSE, job=None) -> dict:
    s = SITES[site]
    f = Fetcher(http, pause)
    ours = our_brands(db)
    base = s["base"]
    bpage = f.get(base + s["brands"])
    home = f.get(base + s["home"])
    menu = set() if s.get("product") else {u for u, _ in links(home, base)}
    brand_urls = {}
    for u, t in links(bpage, base):
        nm = brand_match(t, ours) if t and len(t) < 60 else None
        if nm and nm not in brand_urls and u not in brand_urls.values():
            brand_urls[nm] = u
    prod_urls: dict[str, str] = {}
    pat = s.get("product") or "/"
    for brand, bu in brand_urls.items():
        for u, _t in links(f.get(bu), base):
            if pat in u and u not in menu and u != bu and u not in prod_urls:
                prod_urls[u] = brand
        if job:
            job.progress = [f"бренди: {len(brand_urls)}, кандидатів у товари: {len(prod_urls)}"]
    now = datetime.now()
    found = 0
    hit = set(hits(home, base))
    for u in hit:
        prod_urls.setdefault(u, "")
    for u, brand in list(prod_urls.items()):
        try:
            html = f.get(u)
        except RuntimeError:
            break
        p = parse_product(html)
        if not p or not p.get("name") or p.get("price") is None:
            continue
        own = brand_match(p.get("brand") or brand, ours)
        if not own:                                     # чужий бренд (рекомендації на сторінці) — не наш асортимент
            continue
        brand = own
        found += 1
        it = db.scalar(select(CompetitorItem).where(CompetitorItem.site == site, CompetitorItem.url == u)) or CompetitorItem(site=site, url=u, first_seen=now)
        it.name, it.brand, it.sku = p["name"], brand, p["sku"]
        it.price, it.available, it.reviews, it.hit, it.seen_at = p["price"], p["available"], p["reviews"], u in hit, now
        db.add(it)
        db.flush()
        db.add(CompetitorSnap(item_id=it.id, day=date.today(), price=p["price"], available=p["available"], reviews=p["reviews"], hit=u in hit))
        if job:
            job.progress = [f"товарів: {found} з {len(prod_urls)} кандидатів"]
        if found % 20 == 0:
            db.commit()
    db.commit()
    return {"brands": len(brand_urls), "candidates": len(prod_urls), "products": found, "hits": len(hit), "pages": f.n}


def _match(name: str, ours: list[dict]) -> dict | None:
    """Наш товар за назвою: збіг латинських слів і чисел (обʼєм, %) — грубо, але без ручного звʼязування."""
    def toks(s):
        return {t for t in re.findall(r"[a-z]{3,}|\d+(?:[.,]\d+)?", (s or "").lower())}
    a = toks(name)
    best, sc = None, 0.0
    for o in ours:
        b = toks(o["name"])
        if not a or not b:
            continue
        j = len(a & b) / len(a | b)
        if j > sc:
            best, sc = o, j
    return best if sc >= 0.45 else None


def report(db: Session, site: str = "kosmetolog") -> dict:
    from . import shop_front as sf
    cat = sf.catalog(db)
    ours = [{"name": it["name"], "price": it["price"], "slug": it["slug"], "stock": it["stock"]} for it in cat["items"]]
    items = list(db.scalars(select(CompetitorItem).where(CompetitorItem.site == site).order_by(CompetitorItem.brand, CompetitorItem.name)))
    d7, d30 = date.today() - timedelta(days=7), date.today() - timedelta(days=30)
    snaps: dict[int, list[CompetitorSnap]] = {}
    for sn in db.scalars(select(CompetitorSnap).where(CompetitorSnap.item_id.in_([i.id for i in items] or [0])).order_by(CompetitorSnap.day)):
        snaps.setdefault(sn.item_id, []).append(sn)
    rows = []
    for it in items:
        ss = snaps.get(it.id, [])

        def at(d):
            prev = [x for x in ss if x.day <= d and x.reviews is not None]
            return prev[-1].reviews if prev else None
        r7, r30 = at(d7), at(d30)
        m = _match(it.name, ours)
        rows.append({"it": it, "d7": (it.reviews - r7) if it.reviews is not None and r7 is not None else None,
                     "d30": (it.reviews - r30) if it.reviews is not None and r30 is not None else None,
                     "ours": m, "diff": round(m["price"] - it.price) if m and it.price else None, "weeks": len({x.day for x in ss})})
    last = max((i.seen_at for i in items if i.seen_at), default=None)
    return {"rows": sorted(rows, key=lambda r: (-(r["d30"] or 0), -(r["it"].reviews or 0))), "last": last, "site": SITES[site]["name"],
            "hits": [r for r in rows if r["it"].hit], "missing": [r for r in rows if not r["ours"]]}
