"""Фото «до / після» з карток у архіві Tilda: вирізаємо окремо «до» й «після» (без фіолетової рамки картки) і ставимо
легкий водяний знак MOLODIST. Оригінали лежать у архіві сайту на сервері; готові файли кешуються в files/site_crops."""
from __future__ import annotations

import re
from pathlib import Path

from ..config import settings

# рамка фото в картці 1024×1280 (частки ширини / висоти): ліва половина — «до», права — «після»; верх обрізано нижче кола з апаратом
B1, B2 = (0.145, 0.45, 0.495, 0.84), (0.505, 0.45, 0.855, 0.84)
_T = "images/tild{}__photo_2025-04-04_150.jpeg"
CARDS = {"pg1": _T.format("3738-3038-4733-a339-653439343832"),     # пігментація
         "pg2": _T.format("3133-3063-4637-b039-633235373963"),     # пігментація
         "pg3": _T.format("3231-3538-4561-a661-383731373739"),     # пігментація
         "sd1": _T.format("6333-3264-4339-b537-363539633161"),     # судини
         "ak8": _T.format("3839-3763-4135-a437-666532316461"),     # акне, IPL
         "ak9": _T.format("3238-3432-4361-b932-363061613261")}     # акне, IPL
_H = "images/tild{}__photo_2025-04-03_213.jpeg"      # картки «гігієна обличчя»
CARDS.update({"sk1": _H.format("3235-3230-4962-a431-653865333633"), "sk2": _H.format("6161-3638-4563-b437-623566376261"),
              "sk3": _H.format("3563-6133-4539-a163-663935613436"),
              "sk4": _H.format("3238-3063-4464-b664-623564613737"), "sk5": _H.format("3366-6162-4530-b138-663462326131")})
CROPS = {f"{k}-{n}.webp": (f, b) for k, f in CARDS.items() for n, b in ((1, B1), (2, B2))}
_S = "images/tild{}.png"                          # сторіз «IPL-терапія · одна процедура»: «до» вгорі, «після» внизу
for _k, _f in (("rz1", "3463-6364-4235-a631-306462386366__img_0546"), ("rz2", "6138-3765-4530-b036-383037356636__img_0549"),
               ("dk1", "3034-3731-4534-a332-393637663635__img_0547")):
    CROPS[f"{_k}-1.webp"] = (_S.format(_f), (0.0, 0.162, 1.0, 0.438))
    CROPS[f"{_k}-2.webp"] = (_S.format(_f), (0.0, 0.446, 1.0, 0.722))
NO_WM = {"ipl-hero.webp", "ipl-hero2.webp", "rz1-1.webp", "rz1-2.webp", "rz2-1.webp", "rz2-2.webp", "dk1-1.webp", "dk1-2.webp", "laser-cab.webp"}   # на цих уже є знак або він не потрібен
PAD: set = set()                                     # предметні фото: вписати в квадрат, не обрізаючи
CROPS["ipl-hero2.webp"] = ("images/tild6439-6134-4335-b739-626562646263__photo_2024-02-15_110.jpeg", (0.0, 0.0, 1.0, 1.0))
CROPS["laser-cab.webp"] = ("media:laser-2.webp", (0.0, 0.47, 0.355, 0.87))      # кабінет: апарат і столик, без людей
for _k, _f, _b in (("sk-gig", "3136-6333-4937-a139-393630666666____2023-09-08__141149.png", (0.0, 0.30, 1.0, 0.86)),      # методи на сторінці «якість шкіри»
                   ("sk-pil", "6535-3730-4461-b535-646337663265__photo_2024-01-05_180.jpeg", (0.27, 0.0, 0.73, 1.0)),
                   ("sk-care", "3433-6430-4633-a265-616430343330__photo_2024-03-25_134.jpeg", (0.0, 0.12, 1.0, 0.87))):
    CROPS[f"{_k}.webp"] = ("images/tild" + _f, _b)
    NO_WM.add(f"{_k}.webp")
_BT = "images/tild{}.png"                         # картки «ботулінотерапія» (архів Tilda): фото без кола з препаратом угорі ліворуч
for _k, _f, _b1, _b2 in (("bt11", "6537-6633-4531-a162-356331373339____2025-05-11__184459", (0.127, 0.41, 0.49, 0.905), (0.497, 0.41, 0.86, 0.905)),
                         ("bt17", "6130-3933-4433-a636-376134656561____2025-05-11__184831", (0.127, 0.41, 0.49, 0.905), (0.497, 0.41, 0.86, 0.905)),
                         ("bt15", "3737-6134-4533-b534-396238373166____2025-05-11__184736", (0.33, 0.18, 0.85, 0.535), (0.33, 0.545, 0.85, 0.89))):
    CROPS[f"{_k}-1.webp"] = (_BT.format(_f), _b1)
    CROPS[f"{_k}-2.webp"] = (_BT.format(_f), _b2)
for _k, _f in (("sy-clean", "3938-3766-4366-b338-346166396165__img_1688_1.jpg"),        # сторінка лікаря Сирової: процедури без облич
               ("sy-rf", "3134-3234-4630-a562-393865353138__img_2769_1.png")):
    CROPS[f"{_k}.webp"] = ("images/tild" + _f, (0.0, 0.0, 1.0, 1.0))
    NO_WM.add(f"{_k}.webp")
CROPS["syrova-og2.webp"] = ("media:doc-syrova.webp", (0.0, 0.28, 1.0, 0.725))     # картка для Telegram: портрет лікаря, смуга з обличчям
NO_WM.add("syrova-og2.webp")
CROPS["ipl-hero.webp"] = ("images/tild6161-3430-4038-a233-396134326666__photo_2024-02-15_110.jpeg", (0.0, 0.02, 1.0, 0.98))
_ST = "images/tild{}__photo_2025-04-12_214.jpeg"   # картки «моделювання тіла STRATOSPHERE» (архів Tilda): «до» й «після» без кола з апаратом
_SS, _SV = ((0.128, 0.44, 0.50, 0.82), (0.505, 0.44, 0.875, 0.82)), ((0.33, 0.33, 0.67, 0.61), (0.33, 0.613, 0.67, 0.893))
for _k, _f, _bb in (("st1", "6632-3133-4264-b962-663733663231", _SV), ("st2", "3431-6565-4838-b932-366366363566", _SS),
                    ("st3", "3236-6562-4165-a536-656130336130", _SS), ("st4", "3131-6233-4339-b030-663933353566", _SS)):
    CROPS[f"{_k}-1.webp"] = (_ST.format(_f), _bb[0])
    CROPS[f"{_k}-2.webp"] = (_ST.format(_f), _bb[1])
_TI = "images/tild{}"          # ілюстрації зон зі старої сторінки STRATOSPHERE (Tilda)
for _n, _f, _bb in (("st-z-glute", "6161-3764-4438-b862-353434373631____-3.jpg", (0.15, 0.0, 0.85, 1.0)),
                    ("st-z-belly", "3065-3437-4437-b634-386263343863____.png", (0.0, 0.0, 1.0, 1.0)),
                    ("st-z-cell", "3965-3861-4739-b166-326630326634____-5.jpg", (0.1, 0.0, 0.9, 1.0)),
                    ("st-z-legs", "6434-3737-4235-a539-613930663663____-4.jpg", (0.15, 0.0, 0.85, 1.0)),
                    ("st-z-body2", "3334-6131-4230-b866-363834376261__young-beautiful-woma.png", (0.0, 0.0, 1.0, 1.0)),
                    ("st-f-waist", "3436-6136-4838-a539-343238393134__1662619171_j-45-2.jpg", (0.1, 0.0, 0.9, 1.0)),
                    ("st-f-skin", "3065-3437-4437-b634-386263343863____.png", (0.2, 0.25, 0.8, 0.85)),
                    ("st-f-dev", "6565-3932-4739-b837-303932623838__photo_2025-12-18_133.jpeg", (0.45, 0.0, 1.0, 0.75))):
    CROPS[f"{_n}.webp"] = (_TI.format(_f), _bb)
    NO_WM.add(f"{_n}.webp")
_IGS = "ig:strat-ig-18059758424339451-1.jpg"     # публікація MOLODIST в Instagram: «до / після» курсу Stratosphere
CROPS["st-hero-ba.webp"] = (_IGS, (0.0, 0.0, 1.0, 0.745))
CROPS["st-f-after.webp"] = (_IGS, (0.5, 0.05, 1.0, 0.6))
CROPS["st-f-card5.webp"] = ("images/tild6562-3539-4530-b036-663363316132__photo_2025-04-12_214.jpeg", (0.163, 0.604, 0.765, 0.886))
CROPS["st-f-proc.webp"] = ("images/tild6565-3932-4739-b837-303932623838__photo_2025-12-18_133.jpeg", (0.0, 0.0, 1.0, 1.0))
for _n in ("st-hero-ba.webp", "st-f-after.webp", "st-f-card5.webp", "st-f-proc.webp"):
    NO_WM.add(_n)
BRIGHT = {"st-hero-room.webp": 1.35}
CROPS["st-hero-room.webp"] = ("images/tild6565-3932-4739-b837-303932623838__photo_2025-12-18_133.jpeg", (0.0, 0.0, 1.0, 1.0))
NO_WM.add("st-hero-room.webp")
# сторінка «Видалення родимок»: фото зі старих сторінок Tilda (лише руки лікаря, без облич)
for _n, _f, _b in (("ml-anest.webp", "tild3265-6366-4433-b733-393266366239__photo_2023-12-13_183.jpeg", (0.0, 0.0, 1.0, 1.0)),
                   ("ml-remove.webp", "tild3666-3238-4661-b931-346230303564__photo_2023-12-13_182.jpeg", (0.0, 0.0, 1.0, 1.0)),
                   ("ml-remove2.webp", "tild6538-6362-4434-b534-373734636135__photo_2023-12-13_182.jpeg", (0.0, 0.0, 1.0, 1.0)),
                   ("ml-care.webp", "tild6631-3763-4831-a563-643666633239__photo_2023-12-13_182.jpeg", (0.0, 0.0, 1.0, 1.0)),
                   ("ml-dscope.webp", "tild6539-3562-4833-b061-323535633061__san_4983.jpg", (0.0, 0.0, 1.0, 1.0)),
                   ("ml-dscope2.webp", "tild6339-3365-4966-a339-373234623461____2023-12-13__153743.png", (0.0, 0.0, 1.0, 1.0))):
    CROPS[_n] = ("images/" + _f, _b)
# сторінка «Губи»: картки «до / після» зі старої сторінки Tilda (кадр — права частина, без кола з упаковкою препарату)
_LP = ["6664-3766-4730-a536-353437623130", "6564-3830-4838-b939-646661623237", "3430-6630-4437-a538-303464356565",
       "3831-3563-4162-b532-396435653861", "3639-3764-4238-b962-373239383265", "3362-3937-4039-b736-366131653737",
       "6161-3334-4566-b561-626538613133", "3964-6533-4334-a463-613262303362", "3739-6136-4336-a365-643761303237",
       "6637-3864-4233-b031-613364633866", "6136-6364-4835-b562-343434313139", "3332-3137-4235-a135-633161366439"]
for _i, _h in enumerate(_LP, 1):
    _f = f"images/tild{_h}__photo_2025-04-04_145.jpeg"
    CROPS[f"lq{_i}-1.webp"] = (_f, (0.30, 0.375, 0.861, 0.571))   # без знаку: на вузьких кадрах він обрізався
    CROPS[f"lq{_i}-2.webp"] = (_f, (0.30, 0.651, 0.861, 0.848))
    NO_WM.update({f"lq{_i}-1.webp", f"lq{_i}-2.webp"})
    CROPS[f"lv{_i}.webp"] = (_f, (0.02, 0.10, 0.98, 0.87))        # картка без зайвого фону: «до» і «після» точно в кадрі
    NO_WM.add(f"lv{_i}.webp")
# головна, картка «Губи»: пара з картки lp5, кадр по губах (ліве коло з упаковкою не потрапляє)
CROPS["hl-lips-1.webp"] = (f"images/tild{_LP[4]}__photo_2025-04-04_145.jpeg", (0.22, 0.395, 0.70, 0.545))
CROPS["hl-lips-2.webp"] = (f"images/tild{_LP[4]}__photo_2025-04-04_145.jpeg", (0.22, 0.62, 0.70, 0.80))
NO_WM.update({"hl-lips-1.webp", "hl-lips-2.webp"})
# сторінка «RF-ліфтинг Endymed»: картки «до / після» зі старих сторінок Tilda (цілі, без зайвого фону)
_RF = ["3336-3034-4238-b132-663165643339", "3039-3838-4262-b166-626333306533", "3330-3535-4665-b063-336161653231",
       "6363-6330-4832-b438-666461383261", "3736-6439-4532-b862-643865353236", "6630-3130-4131-b431-646639356232",
       "3631-6534-4536-b664-666465626437", "6438-3161-4161-b931-353630666461"]
for _i, _h in enumerate(_RF, 1):
    CROPS[f"rf{_i}.webp"] = (f"images/tild{_h}__photo_2025-07-20_154.jpeg", (0.02, 0.10, 0.98, 0.90))
    NO_WM.add(f"rf{_i}.webp")
CROPS["rf-proc.webp"] = ("images/tild3634-3033-4065-a365-643736653363__img_2817_1.png", (0.0, 0.0, 1.0, 1.0))
CROPS["rf-dev.webp"] = ("images/tild6136-3662-4964-a332-346663343337__13_pure_20_hr.png", (0.0, 0.0, 1.0, 1.0))
CROPS["rf-tip.webp"] = ("images/tild3063-3561-4235-b135-643766643333__intensif-png-qkpha4c.png", (0.0, 0.0, 1.0, 1.0))
NO_WM.add("rf-tip.webp")
CROPS["rf-hand.webp"] = ("images/tild6339-3530-4935-a534-616163353033__igcq9va4.png", (0.0, 0.0, 1.0, 1.0))
NO_WM.update({"rf-proc.webp", "rf-dev.webp", "rf-hand.webp", "rf-dev2.webp"})
CROPS["rf-dev2.webp"] = CROPS["rf-dev.webp"]
PAD.add("rf-dev2.webp")
CROPS["lp-preps.webp"] = (f"images/tild{_LP[0]}__photo_2025-04-04_145.jpeg", (0.0, 0.06, 0.34, 0.33))   # коло з упаковками препарату
CROPS["lp-inject.webp"] = ("images/tild3435-3938-4134-b133-643930353461__img_0622.png", (0.0, 0.0, 1.0, 1.0))      # лікар працює в зоні губ
CROPS["lp-inject2.webp"] = ("images/tild3263-3534-4566-b661-646536643463__photo_2024-06-12_125.jpeg", (0.0, 0.0, 1.0, 1.0))
NO_WM.update({"lp-preps.webp"})
CROPS["lp-hero.webp"] = ("images/tild3264-6662-4965-b533-363864363861__san_5380.jpg", (0.38, 0.0, 0.92, 1.0))
NO_WM.add("lp-hero.webp")
CROPS["st-hero-reel.webp"] = ("igreel:strat", (0.0, 0.0, 1.0, 0.62))   # кабінет зі Stratosphere — обкладинка рілса (без субтитрів унизу)
NO_WM.add("st-hero-reel.webp")
CROPS["st-hero.webp"] = ("images/tild6565-3932-4739-b837-303932623838__photo_2025-12-18_133.jpeg", (0.0, 0.0, 1.0, 1.0))   # процедура STRATOSPHERE
NO_WM.add("st-hero.webp")
NAME_RE = re.compile(r"^[a-z0-9-]{2,40}\.webp$")
VER = "2"


def folder() -> Path:
    d = Path(settings.files_dir) / "site_crops"
    d.mkdir(parents=True, exist_ok=True)
    return d


def path(name: str) -> Path | None:
    """Готовий файл (створюється при першому запиті). None — якщо немає оригіналу в архіві."""
    if not NAME_RE.match(name or "") or name not in CROPS:
        return None
    out = folder() / f"v{VER}-{name}"
    if out.is_file():
        return out
    from . import tilda_site as ts
    rel, box = CROPS[name]
    if rel.startswith("media:"):                     # джерело — медіатека сайту
        from . import site_pages as _sp
        src = _sp.media_dir() / rel[6:]
    elif rel.startswith("igreel:"):                   # обкладинка поточного рілса теми (files/site_ig)
        from . import site_ig_assets as _ia
        r_ = (_ia.state_ro(rel[7:]) or {}).get("reel") or {}
        if not r_.get("poster"):
            return None
        src = _ia.folder() / r_["poster"]
        out = folder() / f"v{VER}-{r_['poster'][:-4]}-{name}"
        if out.is_file():
            return out
    elif rel.startswith("ig:"):                       # джерело — фото, забрані з Instagram (files/site_ig)
        from . import site_ig_assets as _ia
        src = _ia.folder() / rel[3:]
    else:
        src = ts.root() / rel
    if not src.is_file():
        return None
    from PIL import Image
    im = Image.open(src)
    if im.mode in ("RGBA", "LA", "P"):                       # прозорий PNG — на білий фон, а не чорний
        im = im.convert("RGBA")
        bg = Image.new("RGBA", im.size, (255, 255, 255, 255))
        bg.alpha_composite(im)
        im = bg
    im = im.convert("RGB")
    w, h = im.size
    im = im.crop((int(box[0] * w), int(box[1] * h), int(box[2] * w), int(box[3] * h)))
    if name in PAD:                                          # предмет на білому тлі — у квадрат з полями, щоб не обрізався
        side = int(max(im.size) / 0.82)
        sq = Image.new("RGB", (side, side), (255, 255, 255))
        sq.paste(im, ((side - im.width) // 2, (side - im.height) // 2))
        im = sq
    if name in BRIGHT:                                       # темне фото — трохи світліше й тепліше, щоб читалось
        from PIL import ImageEnhance
        im = ImageEnhance.Contrast(ImageEnhance.Brightness(im).enhance(BRIGHT[name])).enhance(0.95)
    if name not in NO_WM:
        wm_p = Path(__file__).resolve().parent.parent / "static" / "site" / "brand" / "wordmark-white-600.png"
        if wm_p.is_file():                                   # легкий водяний знак унизу праворуч
            wm = Image.open(wm_p).convert("RGBA")
            ww = int(im.width * 0.34)
            wm = wm.resize((ww, max(1, int(wm.height * ww / wm.width))))
            wm.putalpha(wm.getchannel("A").point(lambda a: int(a * 0.45)))
            im = im.convert("RGBA")
            im.alpha_composite(wm, (im.width - ww - int(im.width * 0.04), im.height - wm.height - int(im.height * 0.03)))
            im = im.convert("RGB")
    im.thumbnail((900, 1200))
    im.save(out, "WEBP", quality=82)
    return out


def url(name: str, base: str) -> str:
    return f"{base}/crop/{name}" if path(name) else ""
