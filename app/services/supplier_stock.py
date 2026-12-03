"""Наявність у постачальника → «під замовлення» в інтернет-магазині.

Раз на добу CRM відкриває сторінки товарів на сайті постачальника (зараз — офіційний магазин Mediceuticals
mediceuticals.com.ua), читає наявність із розмітки schema.org і:
  • «в наявності» у постачальника → товар у нас «під замовлення» (продається й іде в рекламу навіть без залишку на вітрині);
  • «немає в наявності» → позначку «під замовлення» знімаємо (якщо на вітрині є залишок — товар і далі продається).
Якщо сторінку не вдалося прочитати (сайт недоступний, перевірка на бота тощо) — нічого не змінюємо, власнику приходить звіт.
Звичайний GET-запит, без обходу захисту сайту.
"""
from __future__ import annotations

import json
import re
import time
from datetime import datetime

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Product, SyncState

KEY = "supplier_stock"
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
MEDI = "https://mediceuticals.com.ua"
# товар CRM → сторінка на сайті постачальника (звірено 03.12.2026)
DEFAULT_ITEMS = {
    245: "/dohliad-shcho-ne-zmyvaietsia-dlia-zakhystu-i-rozghladzhennia-volossia-defend/",
    244: "/zvolozhuiuchyi-kondytsioner-dlia-sukhoho-i-neslukhnianoho-volossia-moist-cyte/",
    282: "/zaspokiilyvyi-kondytsioner-dlia-volossia-ta-shkiry-holovy-therapeutic/",
    542: "/vidnovliuiucha-ta-antyvikova-maska-dlia-volossia-i-shkiry-holovy-mx-dual-therapy/",
    248: "/nabir-vid-lupy/",
    536: "/nabir-dlia-zhyrnoi-shkiry-holovy/",
    537: "/nabir-dlia-rekonstruktsii-volossia/",
    242: "/nabir-dlia-stymuliuvannia-rostu-volossia-dlia-zhinok-normalne-tonke-volossia/",
    535: "/nabir-dlia-sukhoi-shkiry-holovy/",
    533: "/nabir-proty-vypadinnia-ta-stonshennia-volossia-u-cholovikiv-dlia-sukhoho-volossia/",
    532: "/nabir-proty-vypadinnia-ta-stonshennia-volossia-u-cholovikiv-dlia-normalnoho-zhyrnoho-volossia/",
    534: "/nabir-dlia-stymuliuvannia-rostu-volossia-dlia-zhinok-sukhe-volossia/",
    246: "/ochyshchuiuchyi-protyzapalnyi-dohliad-therarx/",
    249: "/pozhyvnyi-kondytsioner-dlia-poshkodzhenoho-abo-tonkoho-volossia-final-finish/",
    538: "/cyrovatka-dlia-shkiry-holovy-ta-koreniv-volossia-trichogenix-scalp-serum-15-ml/",
    241: "/stymuliuiucha-syrovatka-cellagen-dlia-rostu-volossia-ta-zdorovia-shkiry-holovy-u-zhinok/",
    247: "/shampun-dlia-zhyrnoi-shkiry-holovy-solv-x/",
    243: "/shampun-dlia-ochyshchennia-i-detoksyfikatsii-vivid/",
    539: "/shampun-dlia-zhinok-folligen-proty-vypadinnia-volossia-dlia-normalnoho-volossia-shkiry-holovy/",
    540: "/shampun-bioclenz-proty-vypadinnia-volossia-u-cholovikiv-dlia-normalnoho-volossia-shkiry-holovy/",
    541: "/shampun-proty-lupy-seboreinoho-dermatytu-ta-riznykh-problem-shkiry-holovy-x-folate/",
    543: "/idealna-shchitka-dlia-shkiry-holovy-ta-volossia-scalpro-hairbrush/",
}
_AV = re.compile(r"schema\.org/(InStock|OutOfStock|PreOrder|BackOrder|Discontinued|SoldOut|LimitedAvailability)")
_PRICE = re.compile(r'itemprop="price"[^>]*content="([\d.]+)"|"price"\s*:\s*"?([\d.]+)')
IN = {"InStock", "LimitedAvailability", "PreOrder", "BackOrder"}


def cfg(db: Session) -> dict:
    st = db.get(SyncState, KEY)
    c: dict = {}
    if st and st.value:
        try:
            c = json.loads(st.value)
        except ValueError:
            c = {}
    c.setdefault("on", True)
    c.setdefault("items", {str(k): MEDI + v for k, v in DEFAULT_ITEMS.items()})
    return c


def items(db: Session, c: dict) -> dict[str, str]:
    """Звірені вручну + усі товари, у картці яких указано сторінку постачальника (картка має пріоритет)."""
    out = dict(c.get("items") or {})
    for p in db.scalars(select(Product).where(Product.site_info.is_not(None))):
        u = (p.site_info or {}).get("supplier_url")
        if u:
            out[str(p.id)] = u
    return out


def save(db: Session, c: dict) -> None:
    st = db.get(SyncState, KEY) or SyncState(key=KEY)
    st.value = json.dumps(c, ensure_ascii=False)
    st.updated_at = datetime.utcnow()
    db.merge(st)
    db.commit()


def parse(html: str) -> tuple[str | None, float | None]:
    """(наявність schema.org або None, ціна постачальника або None)."""
    m = _AV.search(html or "")
    p = _PRICE.search(html or "")
    price = None
    if p:
        try:
            price = float(p.group(1) or p.group(2))
        except (TypeError, ValueError):
            price = None
    return (m.group(1) if m else None), price


def run(db: Session, http: httpx.Client | None = None, pause: float = 1.5) -> dict:
    c = cfg(db)
    if not c.get("on"):
        return {"skipped": True}
    http = http or httpx.Client(timeout=25, follow_redirects=True, headers={"User-Agent": UA, "Accept-Language": "uk"})
    rep = {"ok": 0, "failed": [], "on": [], "off": [], "at": datetime.now().isoformat(timespec="minutes"), "status": {}}
    for i, (k, url) in enumerate(items(db, c).items()):
        p = db.get(Product, int(k))
        if not p:
            continue
        if pause and i:
            time.sleep(pause)                         # ввічливо: не частіше запиту на 1,5 с
        try:
            r = http.get(url)
            av, price = parse(r.text) if r.status_code == 200 else (None, None)
        except httpx.HTTPError:
            av, price = None, None
        name = ((p.site_info or {}).get("title") or p.name or "")[:80]
        if av is None:
            rep["failed"].append(name)
            continue
        rep["ok"] += 1
        rep["status"][k] = {"av": av, "price": price}
        si = dict(p.site_info or {})
        want = av in IN
        if want and not si.get("backorder"):
            si["backorder"] = True
            rep["on"].append(name)
        elif not want and si.get("backorder"):
            si.pop("backorder", None)
            rep["off"].append(name)
        else:
            continue
        p.site_info = si
        db.commit()
    c["last"] = {k: rep[k] for k in ("at", "ok", "failed", "on", "off", "status")}
    if rep["ok"]:
        c["last_ok"] = rep["at"]
    save(db, c)
    return rep


def apply(db: Session, statuses: dict[str, str], source: str = "browser") -> dict:
    """Наявність, зібрана не сервером (браузер власника проходить перевірку сайту на бота як звичайний відвідувач):
    {сторінка постачальника: InStock|OutOfStock|…} → «під замовлення» так само, як у run()."""
    c = cfg(db)
    rep = {"ok": 0, "failed": [], "on": [], "off": [], "at": datetime.now().isoformat(timespec="minutes"), "status": {}, "source": source}
    by_url: dict[str, list[str]] = {}
    for k, u in items(db, c).items():
        by_url.setdefault(u.rstrip("/"), []).append(k)
    for u, av in (statuses or {}).items():
        for k in by_url.get(str(u).rstrip("/"), []):
            p = db.get(Product, int(k))
            if not p:
                continue
            name = ((p.site_info or {}).get("title") or p.name or "")[:80]
            if av not in IN and av not in ("OutOfStock", "Discontinued", "SoldOut"):
                rep["failed"].append(name)
                continue
            rep["ok"] += 1
            rep["status"][k] = {"av": av}
            si = dict(p.site_info or {})
            want = av in IN
            if want == bool(si.get("backorder")):
                continue
            if want:
                si["backorder"] = True
                rep["on"].append(name)
            else:
                si.pop("backorder", None)
                rep["off"].append(name)
            p.site_info = si
            db.commit()
    c["last"] = {k: rep[k] for k in ("at", "ok", "failed", "on", "off", "status", "source")}
    if rep["ok"]:
        c["last_ok"] = rep["at"]
    save(db, c)
    return rep


def stale(db: Session, hours: int = 36) -> bool:
    """Звірки наявності не було довше за hours (ні з сервера, ні з браузера)."""
    lo = cfg(db).get("last_ok")
    if not lo:
        return True
    try:
        return (datetime.now() - datetime.fromisoformat(lo)).total_seconds() > hours * 3600
    except ValueError:
        return True


def text(rep: dict) -> str | None:
    """Звіт власнику — лише коли щось змінилось або сайт постачальника не відкрився."""
    if rep.get("skipped") or not (rep["on"] or rep["off"] or rep["failed"]):
        return None
    out = ["<b>Наявність товарів у постачальника</b>"]
    if rep["on"]:
        out.append("З'явились → «під замовлення» на сайті: " + "; ".join(rep["on"]))
    if rep["off"]:
        out.append("Закінчились у постачальника → зняли «під замовлення»: " + "; ".join(rep["off"]))
    if rep["failed"]:
        out.append(f"Не вдалося перевірити ({len(rep['failed'])}): " + "; ".join(rep["failed"][:8])
                   + ". Нічого не змінено — перевірте сайт постачальника вручну.")
    return "\n".join(out)
