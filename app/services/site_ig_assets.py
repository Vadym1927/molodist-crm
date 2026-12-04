"""Матеріали для сторінок болей з власного Instagram MOLODIST (той самий доступ, що й стрічка на сайті).

Опубліковане в Instagram уже має згоду пацієнтів, тож беремо звідти:
- рілс (відео + обкладинка) за словами в підписі — напр. «чотири фактори» для сторінки акне;
- фото «до / після» з публікацій про акне (каруселі розбираємо на окремі слайди).
Файли зберігаються на сервері (посилання Instagram живуть кілька годин), список — у SyncState «site_ig_assets»."""
from __future__ import annotations

import json
import re
from datetime import datetime
from io import BytesIO
from pathlib import Path

import httpx
from sqlalchemy.orm import Session

from ..config import settings
from ..models import SyncState

KEY = "site_ig_assets"
FIELDS = "id,media_type,media_url,thumbnail_url,permalink,caption,timestamp,children{media_type,media_url,thumbnail_url}"
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{2,60}\.(mp4|jpg)$")
TOPICS = {"akne": {"reel": r"чотири фактор|4 фактор", "reel2": r"постійно повертається|3 місяці спільної", "posts": r"акне|постакне|висипан",
                   "ba": r"до\s*/?\s*(і\s*)?після|результат|кейс|динамік"},
          # сторінка «Пігментація й судини»: знайдене спершу приховане — власник вмикає рілс і фото сам (opt_in)
          "pigment": {"reel": r"\bipl\b|фотоомолодж|пігмент|судин|купероз|розаце", "posts": r"\bipl\b|пігмент|судин|купероз|розаце|фотоомолодж",
                      "ba": r"до\s*/?\s*(і\s*)?після|результат|кейс|динамік", "opt_in": True},
          # головна, блок BEAUTY PLAN: рілс про консультацію (не «Anti Acne»); фото не беремо; вмикає власник
          # сторінка «Зморшки й вікові зміни»: конкретні публікації (кейси контурної пластики) — за кодом з посилання
          "zmorshky": {"reel": r"(?!x)x", "posts": r"(?!x)x", "ba": r"(?!x)x", "codes": ["Dbpt1PsiFuY", "DTyZqaBDEbQ"], "opt_in": True},
          # сторінка «Апаратний масаж STRATOSPHERE»: «до / після» з публікацій про стратосферу
          # рілс — конкретний, за кодом з посилання (власник 03.12); його обкладинка — головне фото сторінки
          "strat": {"reel": r"(?!x)x", "reel_code": "DUl0NEpiHFh", "reel_owner": "dr.darya_kolgan", "posts": r"stratosphere|стратосфер", "ba": r".", "limit": 100},   # усі фото про STRATOSPHERE; невдалі власник ховає
          "bp": {"reel": r"beauty\s*plan(?!\s*anti)|бюті[\s-]?план", "posts": r"(?!x)x", "ba": r"(?!x)x", "opt_in": True},
          # сторінка BEAUTY PLAN (/beauty-plan): рілс Дарʼї про власний план (власник 03.12), замість рілса з головної
          # сторінка «Видалення родимок»: відео за кодом (власник 03.12)
          "moles": {"reel": r"(?!x)x", "reel_code": "C6Ou4lItzvm", "reel_owner": "dr.darya_kolgan", "posts": r"(?!x)x", "ba": r"(?!x)x"},
          # сторінка «Контурна пластика губ»: два відео за кодами (власник 04.12)
          "lips": {"reel": r"(?!x)x", "reel_code": "Dd_hBCLQYEx", "posts": r"(?!x)x", "ba": r"(?!x)x"},
          "lips2": {"reel": r"(?!x)x", "reel_code": "DTyZqaBDEbQ", "posts": r"(?!x)x", "ba": r"(?!x)x"},
          # сторінка «Мезотерапія волосся»: рілс і фото з Instagram про волосся (невдалі власник ховає)
          "hair": {"reel": r"(?s)^(?!.*(епіляц|лазер))(?=.*(волосс|випадін|алопец)).*", "posts": r"(?s)^(?!.*(епіляц|лазер))(?=.*(волосс|випадін|алопец|плазмотерап)).*",
                   "ba": r".", "limit": 300},
          "bpl": {"reel": r"(?!x)x", "reel_code": "DgcwsS-T5UK", "reel_owner": "dr.darya_kolgan", "posts": r"(?!x)x", "ba": r"(?!x)x"}}


def folder() -> Path:
    d = Path(settings.files_dir) / "site_ig"
    d.mkdir(parents=True, exist_ok=True)
    return d


def state(db: Session) -> dict:
    st = db.get(SyncState, KEY)
    try:
        return json.loads(st.value) if st and st.value else {}
    except ValueError:
        return {}


def state_ro(topic: str) -> dict:
    """Стан теми без сесії (для генерації обрізок)."""
    from ..models import SessionLocal
    with SessionLocal() as db:
        return state(db).get(topic) or {}


def _save(db: Session, st: dict) -> None:
    db.merge(SyncState(key=KEY, value=json.dumps(st, ensure_ascii=False), updated_at=datetime.utcnow()))
    db.commit()


def _list(db: Session, http, limit: int = 60) -> list[dict]:
    from . import meta_inbox as mi
    tok = mi._ig_token(db)
    if tok:
        js = http.get(f"{mi.IGRAPH}/me/media", params={"access_token": tok, "fields": FIELDS, "limit": limit}).json()
        if js.get("data"):
            return js["data"]
    tok = mi._page_token(db)
    if tok:
        me = http.get(f"{mi.GRAPH}/me", params={"access_token": tok, "fields": "instagram_business_account"}).json()
        ig = (me.get("instagram_business_account") or {}).get("id")
        if ig:
            js = http.get(f"{mi.GRAPH}/{ig}/media", params={"access_token": tok, "fields": FIELDS, "limit": limit}).json()
            if js.get("data"):
                return js["data"]
            raise RuntimeError((js.get("error") or {}).get("message") or "порожня відповідь Instagram")
    raise RuntimeError("немає доступу до Instagram (Канали → Instagram та Facebook)")


def _find(db: Session, http, codes: list[str], pages: int = 8) -> list[dict]:
    """Публікації за кодами з посилань (instagram.com/p/<код>/): гортаємо стрічку сторінками по 100."""
    from . import meta_inbox as mi
    tok = mi._ig_token(db)
    want, got = set(codes), []
    if not tok:
        return [m for m in _list(db, http, 100) if any(c in (m.get("permalink") or "") for c in want)]
    url, params = f"{mi.IGRAPH}/me/media", {"access_token": tok, "fields": FIELDS, "limit": 100}
    for _ in range(pages):
        js = http.get(url, params=params).json()
        for m in js.get("data") or []:
            if any(c in (m.get("permalink") or "") for c in want):
                got.append(m)
        nxt = (js.get("paging") or {}).get("next")
        if not nxt or len(got) >= len(want):
            break
        url, params = nxt, None
    return got


DISCOVER_ERR = ""


def _discover(db: Session, http, username: str, code: str, pages: int = 4) -> list[dict]:
    """Публікація з іншого бізнес-акаунта (напр. спільний рілс лікаря) — Graph API business_discovery (токен сторінки)."""
    from . import meta_inbox as mi
    global DISCOVER_ERR
    DISCOVER_ERR = ""
    tok = mi._page_token(db)
    if not tok or not re.fullmatch(r"[A-Za-z0-9._]{1,30}", username or ""):
        DISCOVER_ERR = "немає токена сторінки Facebook"
        return []
    me = http.get(f"{mi.GRAPH}/me", params={"access_token": tok, "fields": "instagram_business_account"}).json()
    ig = (me.get("instagram_business_account") or {}).get("id")
    if not ig:
        DISCOVER_ERR = "сторінка без привʼязаного Instagram: " + str((me.get("error") or {}).get("message") or "")[:120]
        return []
    f = "id,media_type,media_url,thumbnail_url,permalink,caption,timestamp"
    after = ""
    for _ in range(pages):
        q = f"business_discovery.username({username}){{media.limit(50){after}{{{f}}}}}"
        js = http.get(f"{mi.GRAPH}/{ig}", params={"access_token": tok, "fields": q}).json()
        if js.get("error"):
            DISCOVER_ERR = "business_discovery: " + str(js["error"].get("message") or "")[:160]
            return []
        media = ((js.get("business_discovery") or {}).get("media") or {})
        hit = [m for m in media.get("data") or [] if code in (m.get("permalink") or "")]
        if hit:
            return hit
        cur = ((media.get("paging") or {}).get("cursors") or {}).get("after")
        if not cur:
            break
        after = f".after({cur})"
    return []


def _img(http, url: str, path: Path, max_side: int = 1080) -> bool:
    from PIL import Image
    r = http.get(url)
    if r.status_code != 200 or not (r.headers.get("content-type") or "").startswith("image/") or len(r.content) > 15 * 1024 * 1024:
        return False
    im = Image.open(BytesIO(r.content)).convert("RGB")
    im.thumbnail((max_side, max_side))
    im.save(path, "JPEG", quality=86)
    return True


def _video(http, url: str, path: Path) -> bool:
    with http.stream("GET", url) as r:
        if r.status_code != 200 or not (r.headers.get("content-type") or "").startswith("video/"):
            return False
        size = 0
        with open(path, "wb") as f:
            for chunk in r.iter_bytes():
                size += len(chunk)
                if size > 120 * 1024 * 1024:
                    raise RuntimeError("відео завелике")
                f.write(chunk)
    return path.stat().st_size > 10_000


def _cdn_ok(url: str) -> bool:
    from urllib.parse import urlparse
    u = urlparse(url or "")
    h = (u.hostname or "").lower()
    return u.scheme == "https" and (h.endswith(".cdninstagram.com") or h.endswith(".fbcdn.net"))


def set_reel_url(db: Session, topic: str, video_url: str, poster_url: str = "", permalink: str = "", http=None) -> dict:
    """Рілс, який API не віддає (спільна публікація з акаунта лікаря): власник відкриває рілс в Instagram,
    і ми забираємо відео й обкладинку з CDN Instagram за прямими посиланнями."""
    if topic not in TOPICS or not _cdn_ok(video_url) or (poster_url and not _cdn_ok(poster_url)):
        raise ValueError("посилання не з Instagram")
    code = (re.search(r"/(?:reel|reels|p)/([A-Za-z0-9_-]{5,40})", permalink or "") or [None, ""])[1]
    mid = re.sub(r"[^A-Za-z0-9]", "", code)[:30] or datetime.utcnow().strftime("%Y%m%d%H%M%S")
    http = http or httpx.Client(timeout=120, follow_redirects=True)
    d = folder()
    v, p = d / f"{topic}-reel-{mid.lower()}.mp4", d / f"{topic}-reel-{mid.lower()}.jpg"
    if not _video(http, video_url, v):
        v.unlink(missing_ok=True)
        raise ValueError("не вдалося завантажити відео")
    if poster_url:
        try:
            _img(http, poster_url, p)
        except Exception:  # noqa: BLE001
            pass
    st = state(db)
    cur = st.get(topic) or {}
    cur["reel"] = {"file": v.name, "poster": p.name if p.is_file() else "", "url": f"https://www.instagram.com/reel/{code}/" if code else "",
                   "caption": "", "date": datetime.utcnow().strftime("%Y-%m-%d")}
    cur["error"] = ""
    st[topic] = cur
    _save(db, st)
    return cur


def refresh(db: Session, topic: str = "akne", http=None) -> dict:
    """Знайти й зберегти рілс і фото «до / після» для сторінки (topic). Повертає новий стан."""
    global DISCOVER_ERR
    DISCOVER_ERR = ""
    t = TOPICS[topic]
    http = http or httpx.Client(timeout=60, follow_redirects=True)
    st = state(db)
    cur = st.get(topic) or {}
    try:
        data = _list(db, http, t.get("limit", 60)) if not t.get("codes") else _find(db, http, t["codes"])
        if t.get("reel_code"):                       # рілс за кодом — першим, навіть якщо його немає серед останніх
            rc = [m for m in data if t["reel_code"] in (m.get("permalink") or "")] or _find(db, http, [t["reel_code"]])
            if not rc and t.get("reel_owner"):       # спільна публікація з акаунта лікаря — через business_discovery
                rc = _discover(db, http, t["reel_owner"], t["reel_code"])
                if not rc:
                    DISCOVER_ERR = DISCOVER_ERR or "рілс не знайдено в акаунті " + t["reel_owner"]
                elif not rc[0].get("media_url"):
                    DISCOVER_ERR = "Instagram не віддає відео цього рілса (media_url порожній)"
            data = rc + [m for m in data if m not in rc]
    except Exception as e:  # noqa: BLE001
        cur["error"] = re.sub(r"access_token=[^&\s]+", "access_token=…", str(e))[:300]
        st[topic] = cur
        _save(db, st)
        return cur
    d = folder()
    reel = None
    reel2 = None
    cases: list[dict] = []
    for m in data:
        cap = " ".join(str(m.get("caption") or "").split())
        mid = re.sub(r"\D", "", str(m.get("id") or ""))
        if not mid:
            continue
        is_rc = bool(t.get("reel_code")) and t["reel_code"] in (m.get("permalink") or "")
        if reel is None and m.get("media_type") == "VIDEO" and (is_rc or re.search(t["reel"], cap, re.I)) and m.get("media_url"):
            v, p = d / f"{topic}-reel-{mid}.mp4", d / f"{topic}-reel-{mid}.jpg"
            try:
                ok = v.is_file() or _video(http, m["media_url"], v)
                if ok and m.get("thumbnail_url") and not p.is_file():
                    _img(http, m["thumbnail_url"], p)
                if ok:
                    reel = {"file": v.name, "poster": p.name if p.is_file() else "", "url": m.get("permalink"), "caption": cap[:300], "date": str(m.get("timestamp") or "")[:10]}
            except Exception:  # noqa: BLE001
                v.unlink(missing_ok=True)
        if reel2 is None and t.get("reel2") and m.get("media_type") == "VIDEO" and re.search(t["reel2"], cap, re.I) and m.get("media_url"):
            v, p = d / f"{topic}-reel-{mid}.mp4", d / f"{topic}-reel-{mid}.jpg"
            try:
                ok = v.is_file() or _video(http, m["media_url"], v)
                if ok and m.get("thumbnail_url") and not p.is_file():
                    _img(http, m["thumbnail_url"], p)
                if ok:
                    reel2 = {"file": v.name, "poster": p.name if p.is_file() else "", "url": m.get("permalink"), "caption": cap[:300], "date": str(m.get("timestamp") or "")[:10]}
            except Exception:  # noqa: BLE001
                v.unlink(missing_ok=True)
        if m.get("media_type") in ("IMAGE", "CAROUSEL_ALBUM") and (t.get("codes") or (re.search(t["posts"], cap, re.I) and re.search(t["ba"], cap, re.I))):
            kids = ((m.get("children") or {}).get("data") or []) if m.get("media_type") == "CAROUSEL_ALBUM" else [m]
            for i, k in enumerate(kids):
                if k.get("media_type") != "IMAGE" or not k.get("media_url"):
                    continue
                f = d / f"{topic}-ig-{mid}-{i + 1}.jpg"
                try:
                    if f.is_file() or _img(http, k["media_url"], f):
                        cases.append({"file": f.name, "url": m.get("permalink"), "post": mid, "n": i + 1, "caption": cap[:200]})
                except Exception:  # noqa: BLE001
                    continue
    hide0 = set(cur.get("hide") or [])
    if t.get("opt_in"):                             # нові фото — приховані, доки власник не ввімкне
        hide0 |= {c["file"] for c in cases} - {c["file"] for c in cur.get("cases") or []}
    cur = {"reel_on": bool(cur.get("reel_on")), "reel": reel or cur.get("reel"), "reel2": reel2 or cur.get("reel2"), "cases": cases or cur.get("cases") or [], "checked_at": datetime.utcnow().isoformat(timespec="seconds"),
           "error": ("" if (reel or cases) else "у останніх публікаціях не знайдено рілс / фото за ключовими словами")
           + (f" · рілс {t['reel_code']}: {DISCOVER_ERR or 'не знайдено'}" if t.get("reel_code") and not reel else ""), "hide": sorted(hide0)}
    st[topic] = cur
    _save(db, st)
    return cur


def assets(db: Session, topic: str, base: str) -> dict:
    """Для шаблону: посилання на рілс і фото, що є на диску (без прихованих)."""
    cur = state(db).get(topic) or {}
    d = folder()
    reel = cur.get("reel") if cur.get("reel") and (d / cur["reel"]["file"]).is_file() else None
    if (TOPICS.get(topic) or {}).get("opt_in") and not cur.get("reel_on"):
        reel = None
    if reel:
        reel = {**reel, "src": f"{base}/ig/{reel['file']}", "poster_src": f"{base}/ig/{reel['poster']}" if reel.get("poster") else ""}
    reel2 = cur.get("reel2") if cur.get("reel2") and (d / cur["reel2"]["file"]).is_file() else None
    if reel2:
        reel2 = {**reel2, "src": f"{base}/ig/{reel2['file']}", "poster_src": f"{base}/ig/{reel2['poster']}" if reel2.get("poster") else ""}
    hide = set(cur.get("hide") or [])
    cases = [{**c, "src": f"{base}/ig/{c['file']}"} for c in cur.get("cases") or [] if c["file"] not in hide and (d / c["file"]).is_file()]
    return {"reel": reel, "reel2": reel2, "ig_cases": cases}
