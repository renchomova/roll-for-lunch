#!/usr/bin/env python3
"""Obedy Košice – scraper denných menu z moje-obedy.sk a menucia.sk."""
from __future__ import annotations

import difflib
import json
import re
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import requests
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
DATA.mkdir(exist_ok=True)

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"
    ),
    "Accept-Language": "sk-SK,sk;q=0.9,en;q=0.8",
}
SESSION = requests.Session()
SESSION.headers.update(HEADERS)

MO_BASE = "https://moje-obedy.sk"
MENUCIA_BASE = "https://menucia.sk"

# mestá: key (slug v moje-obedy / menu.pravda), názov, stred mesta, viewbox pre geokódovanie
CITIES = [
    {"key": "kosice", "name": "Košice", "center": (48.72027, 21.25822), "bbox": "21.10,48.65,21.40,48.80"},
    {"key": "presov", "name": "Prešov", "center": (48.99840, 21.23900), "bbox": "20.95,48.90,21.45,49.10"},
    {"key": "zilina", "name": "Žilina", "center": (49.22320, 18.73940), "bbox": "18.55,49.15,18.95,49.35"},
    {"key": "bratislava", "name": "Bratislava", "center": (48.14410, 17.10800), "bbox": "16.90,48.05,17.30,48.25"},
]
CITY_BY_KEY = {c["key"]: c for c in CITIES}
# vlastné zdroje / špeciálne parsery máme len pre Košice
KOSICE_ONLY = {"kosice"}


def _deaccent(s: str) -> str:
    import unicodedata
    s = unicodedata.normalize("NFD", s or "")
    return "".join(c for c in s if not unicodedata.combining(c)).lower()

# adresy pre reštaurácie z menucia.sk (na ich podstránkach sa nedajú spoľahlivo vyparsovať)
MENUCIA_ADDRESSES = {
    "pizzacafenapoli": "Hlavná 82, 040 01 Košice",
    "ikarus": "Myslavská cesta 2/B, 040 16 Košice",
    "bistromimi": "Cínova 3, 040 17 Košice",
}

# Ručne vybraný "top výber" – kvalitné miesta (dá sa ľubovoľne pridať/uberať)
TOP_IDS = {
    "mo:blue-bell-bistro-kosice",
    "mo:pivaren-bluebell-kosice",
    "menucia:pizzacafenapoli",
    "mo:kozlovna-kosice",
    "mo:slavia-kosice",
    "mo:villa-regia-kosice",
    "mo:rosto",
    "mo:vicolo-optima",
    "mo:platz-bct",
    "mo:bistro-vas-kosice",
    "menucia:bistromimi",
    "menucia:ikarus",
    "mo:frank-kosice",
    "mo:pod-lipou-kosice",
    "mo:restike",
    "mo:stanicna-pivaren",
}

SK_DAYS = {
    "pondelok": 0, "utorok": 1, "streda": 2, "štvrtok": 3, "piatok": 4,
    "sobota": 5, "nedeľa": 6,
    "monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3, "friday": 4,
    "saturday": 5, "sunday": 6,
}
SK_DAY_LABELS = ["Pondelok", "Utorok", "Streda", "Štvrtok", "Piatok", "Sobota", "Nedeľa"]


def get(url: str) -> requests.Response | None:
    try:
        r = SESSION.get(url, timeout=25)
        if r.status_code == 200:
            if not r.encoding or r.encoding.lower() in ("iso-8859-1", "latin-1"):
                r.encoding = "utf-8"  # stránky sú v UTF-8, hlavička často chýba
            return r
        print(f"  ! HTTP {r.status_code} {url}", file=sys.stderr)
    except requests.RequestException as e:
        print(f"  ! chyba {url}: {e}", file=sys.stderr)
    return None


def clean(s: str | None) -> str:
    return re.sub(r"\s+", " ", (s or "")).strip()


def parse_sk_date(s: str) -> str | None:
    """'21. 12. 2026' -> '2026-12-21'"""
    m = re.search(r"(\d{1,2})\.\s*(\d{1,2})\.\s*(\d{4})", s)
    if not m:
        return None
    d, mo, y = map(int, m.groups())
    try:
        return date(y, mo, d).isoformat()
    except ValueError:
        return None


def ld_restaurant(soup: BeautifulSoup) -> tuple[str, str]:
    """Vytiahne názov a adresu z JSON-LD (schema.org Restaurant)."""
    for sc in soup.select('script[type="application/ld+json"]'):
        try:
            data = json.loads(sc.string or "")
        except Exception:
            continue
        nodes = data.get("@graph", [data]) if isinstance(data, dict) else []
        for n in nodes:
            if isinstance(n, dict) and n.get("@type") == "Restaurant":
                name = clean(n.get("name", ""))
                a = n.get("address") or {}
                if isinstance(a, dict):
                    parts = [a.get("streetAddress", ""), (a.get("postalCode", "") + " " + a.get("addressLocality", "")).strip()]
                    addr = ", ".join(p for p in parts if p)
                else:
                    addr = str(a)
                return name, clean(addr)
    return "", ""


# --------------------------------------------------------------------------
# moje-obedy.sk
# --------------------------------------------------------------------------

def moje_obedy_slugs(city_key: str = "kosice") -> list[str]:
    r = get(f"{MO_BASE}/{city_key}/")
    if not r:
        return []
    soup = BeautifulSoup(r.text, "html.parser")
    slugs: list[str] = []
    for a in soup.select('a[href*="menus/"]'):
        m = re.search(r"/menus/([^/#?]+)\.html", a.get("href", ""))
        if m and m.group(1) not in slugs:
            slugs.append(m.group(1))
    return slugs


def _parse_moje_days(soup: BeautifulSoup) -> dict[str, dict]:
    """Šablóna A: section.day (denné menu po dňoch)."""
    days: dict[str, dict] = {}
    for sec in soup.select("section.day"):
        dn = clean(sec.select_one(".day-name").get_text()) if sec.select_one(".day-name") else ""
        dd = clean(sec.select_one(".day-date").get_text()) if sec.select_one(".day-date") else ""
        iso = parse_sk_date(dd)
        if not iso:
            continue
        groups = []
        for grp in sec.select(".group"):
            gtitle = clean(grp.find("h3").get_text()) if grp.find("h3") else ""
            dishes = []
            for li in grp.select("li.dish"):
                nm = li.select_one(".dish-name")
                pr = li.select_one(".dish-price")
                de = li.select_one(".dish-desc")
                me = li.select_one(".dish-meta")
                if not nm:
                    continue
                dishes.append({
                    "name": clean(nm.get_text()),
                    "price": clean(pr.get_text()) if pr else "",
                    "desc": clean(de.get_text()) if de else "",
                    "meta": clean(me.get_text(" ")) if me else "",
                })
            if dishes:
                groups.append({"title": gtitle, "dishes": dishes})
        note = ""
        if not groups:
            note = clean(sec.select_one(".day-menu").get_text(" ")) if sec.select_one(".day-menu") else ""
        if not groups and not note:
            continue
        days[iso] = {"label": dn or SK_DAY_LABELS[date.fromisoformat(iso).weekday()], "groups": groups, "note": note}
    return days


def _parse_moje_dishmain(soup: BeautifulSoup) -> dict[str, dict]:
    """Šablóna J: section.day > .day-head; li.dish > .dish-main (.dish-course + .dish-name so span.dish-allergens) + .dish-price (Slávia a pod.)."""
    days: dict[str, dict] = {}
    for sec in soup.select("section.day"):
        hd = sec.select_one(".day-head")
        if not hd:
            continue
        h2 = hd.find("h2")
        dd = hd.select_one(".day-date") or hd.select_one(".day-name")
        iso = parse_sk_date(clean(dd.get_text())) if dd else None
        if not iso:
            continue
        buckets: dict[str, list] = {}
        for li in sec.select("li.dish"):
            dn = li.select_one(".dish-name")
            if not dn:
                continue
            dc = li.select_one(".dish-course")
            label = clean(dc.get_text()) if dc else ""
            al = dn.select_one(".dish-allergens")
            name = clean(dn.get_text())
            if al:
                name = clean(name.replace(clean(al.get_text()), ""))
            price = ""
            pr = li.select_one(".dish-price")
            if pr:
                price = clean(pr.get_text())
            is_soup = label.lower().startswith("polievka")
            meta_parts = []
            if label:
                meta_parts.append(label)
            if al:
                meta_parts.append(clean(al.get_text()))
            buckets.setdefault("Polievky" if is_soup else "Hlavné jedlá", []).append({
                "name": name,
                "price": price,
                "desc": "",
                "meta": " ".join(meta_parts),
            })
        groups = [{"title": t, "dishes": ds} for t, ds in buckets.items() if ds]
        if groups:
            days[iso] = {"label": clean(h2.get_text()) if h2 else "", "groups": groups, "note": ""}
    return days


def _parse_moje_course(soup: BeautifulSoup) -> dict[str, dict]:
    """Šablóna I: section.day > .day-head (h2 + .day-date), li s .course-label/.course-name/.course-desc/.course-meta/.course-price (Pilsner Urquell Pub)."""
    days: dict[str, dict] = {}
    for sec in soup.select("section.day"):
        hd = sec.select_one(".day-head")
        if not hd:
            continue
        h2 = hd.find("h2")
        dd = hd.select_one(".day-date") or hd.select_one(".day-name")
        iso = parse_sk_date(clean(dd.get_text())) if dd else None
        if not iso:
            continue
        buckets: dict[str, list] = {}
        for li in sec.select("ul > li"):
            nm = li.select_one(".course-name")
            if not nm:
                continue
            lab_el = li.select_one(".course-label")
            label = clean(lab_el.get_text()) if lab_el else ""
            desc = li.select_one(".course-desc")
            met = li.select_one(".course-meta")
            pr = li.select_one(".course-price")
            is_soup = label.lower().startswith("polievka")
            meta_parts = []
            if label and not is_soup:
                meta_parts.append(label)
            if met:
                meta_parts.append(clean(met.get_text()))
            buckets.setdefault("Polievky" if is_soup else "Hlavné jedlá", []).append({
                "name": clean(nm.get_text()),
                "price": clean(pr.get_text()) if pr else "",
                "desc": clean(desc.get_text()) if desc else "",
                "meta": " ".join(meta_parts),
            })
        groups = [{"title": t, "dishes": ds} for t, ds in buckets.items() if ds]
        if groups:
            days[iso] = {"label": clean(h2.get_text()) if h2 else "", "groups": groups, "note": ""}
    return days


def _parse_moje_vicolo(soup: BeautifulSoup) -> dict[str, dict]:
    """Šablóna C: section.day s h2 + p.day-meta, .group/.cat, .dish (.name/.desc/.meta)."""
    days: dict[str, dict] = {}
    for sec in soup.select("section.day"):
        meta = sec.select_one(".day-meta")
        if not meta:
            continue
        iso = parse_sk_date(meta.get_text(" "))  # prvý dátum v texte
        if not iso:
            continue
        groups = []
        for grp in sec.select(".group"):
            cat = grp.select_one(".cat")
            gtitle = clean(cat.get_text()) if cat else ""
            dishes = []
            for d in grp.select(".dish"):
                nm = d.select_one(".name")
                if not nm:
                    continue
                name = re.sub(r"^\d+\.\s*", "", clean(nm.get_text()))
                desc = d.select_one(".desc")
                me = d.select_one(".meta")
                portion = d.select_one(".portion")
                allergens = d.select_one(".allergens")
                price = d.select_one(".price")
                dishes.append({
                    "name": name,
                    "price": clean(price.get_text()) if price else "",
                    "desc": clean(desc.get_text()) if desc else "",
                    "meta": " ".join(x for x in [clean(portion.get_text()) if portion else "",
                                                  clean(allergens.get_text()) if allergens else ""] if x),
                })
            if dishes:
                groups.append({"title": gtitle, "dishes": dishes})
        if groups:
            days[iso] = {"label": SK_DAY_LABELS[date.fromisoformat(iso).weekday()], "groups": groups, "note": ""}
    return days


def _parse_moje_rptext(soup: BeautifulSoup) -> dict[str, dict]:
    """Šablóna D: rp-text (menu ako text) – jeden deň, figcaption time dátum."""
    sec = soup.select_one("section.rp-text")
    if not sec:
        return {}
    iso = None
    fig = soup.select_one(".rp-menu figcaption time[datetime]")
    if fig and fig.get("datetime"):
        iso = (fig.get("datetime") or "")[:10]
    if not iso:
        cap = soup.select_one(".rp-menu figcaption")
        iso = parse_sk_date(cap.get_text()) if cap else None
    if not iso:
        return {}
    dishes = []
    for li in sec.select("ul li"):
        d = li.select_one(".rp-dish")
        if not d:
            continue
        al = d.select_one(".rp-al")
        name = clean(d.get_text())
        if al:
            name = clean(name.replace(clean(al.get_text()), ""))
        pr = li.select_one(".rp-price")
        dishes.append({
            "name": name,
            "price": clean(pr.get_text()) if pr else "",
            "desc": "",
            "meta": clean(al.get_text()) if al else "",
        })
    if not dishes:
        return {}
    return {iso: {"label": SK_DAY_LABELS[date.fromisoformat(iso).weekday()],
                  "groups": [{"title": "Denné menu", "dishes": dishes}], "note": ""}}


SK_MONTHS = {
    "január": 1, "januara": 1, "február": 2, "februára": 2, "marec": 3, "marca": 3,
    "apríl": 4, "apríla": 4, "máj": 5, "mája": 5, "jún": 6, "júna": 6, "júl": 7, "júla": 7,
    "august": 8, "augusta": 8, "september": 9, "septembra": 9, "október": 10, "októbra": 10,
    "november": 11, "novembra": 11, "december": 12, "decembra": 12,
}


def parse_short_date(text: str) -> str | None:
    """'Pondelok 21.12.' / 'Pondelok 21. decembra' -> ISO dátum (rok sa dopočíta)."""
    today = date.today()
    m = re.search(r"(\d{1,2})\.\s*(\d{1,2})\.", text)
    d = mo = None
    if m:
        d, mo = int(m.group(1)), int(m.group(2))
    else:
        m = re.search(r"(\d{1,2})\.\s+([A-Za-zÁ-Žá-ž]+)", text)
        if m and m.group(2).lower() in SK_MONTHS:
            d, mo = int(m.group(1)), SK_MONTHS[m.group(2).lower()]
    if not d or not mo:
        return None
    y = today.year
    try:
        cand = date(y, mo, d)
        if (today - cand).days > 60:
            cand = date(y + 1, mo, d)
        return cand.isoformat()
    except ValueError:
        return None


def _strip_children_text(el, sel: str) -> str:
    """Text elementu bez texte vnorených elementov zodpovedajúcich selektoru."""
    from bs4 import BeautifulSoup as BS
    c = BS(str(el), "html.parser")
    for x in c.select(sel):
        x.decompose()
    return clean(c.get_text(" "))


def _parse_moje_frank(soup: BeautifulSoup) -> dict[str, dict]:
    """Šablóna E: section.day s h2 'Pondelok 21.12.', p.soups, li .dish/.price (Frank a spol.)."""
    days: dict[str, dict] = {}
    for sec in soup.select("section.day"):
        h2 = sec.find("h2")
        iso = parse_short_date(clean(h2.get_text())) if h2 else None
        if not iso:
            continue
        groups = []
        sp = sec.select_one("p.soups")
        if sp:
            soups = [clean(b.get_text()) for b in sp.select("b") if clean(b.get_text())]
            if not soups:
                soups = [clean(sp.get_text())]
            groups.append({"title": "Polievky", "dishes": [
                {"name": s, "price": "", "desc": "", "meta": ""} for s in soups]})
        dishes = []
        for li in sec.select("ul li"):
            d = li.select_one(".dish")
            pr = li.select_one(".price")
            if not d:
                continue
            name = _strip_children_text(d, ".w, .al")
            dishes.append({
                "name": name,
                "price": clean(pr.get_text()).replace(" ", " ") if pr else "",
                "desc": "",
                "meta": " ".join(x for x in [
                    clean(d.select_one(".w").get_text()) if d.select_one(".w") else "",
                    clean(d.select_one(".al").get_text()) if d.select_one(".al") else ""] if x),
            })
        if dishes:
            groups.append({"title": "Hlavné jedlá", "dishes": dishes})
        if groups:
            days[iso] = {"label": SK_DAY_LABELS[date.fromisoformat(iso).weekday()], "groups": groups, "note": ""}
    return days


def _parse_moje_restike(soup: BeautifulSoup) -> dict[str, dict]:
    """Šablóna F: article.day, li.item s .item-code/.item-desc/.item-price (ReštiKE)."""
    days: dict[str, dict] = {}
    for art in soup.select("article.day"):
        h2 = art.select_one(".day-name")
        if not h2:
            continue
        dd = h2.select_one(".day-date")
        iso = parse_sk_date(clean(dd.get_text())) if dd else None
        if not iso:
            continue
        soups, mains = [], []
        for it in art.select("li.item"):
            desc = it.select_one(".item-desc")
            if not desc:
                continue
            tag = it.select_one(".item-tag")
            code = it.select_one(".item-code")
            qty = it.select_one(".item-qty")
            al = it.select_one(".item-allergens")
            pr = it.select_one(".item-price")
            name = _strip_children_text(desc, ".item-tag, .item-qty, .item-allergens")
            dish = {
                "name": name,
                "price": clean(pr.get_text()) if pr else "",
                "desc": "",
                "meta": " ".join(x for x in [
                    (clean(code.get_text()) if code else ""),
                    (clean(qty.get_text()) if qty else ""),
                    (clean(al.get_text()) if al else "")] if x),
            }
            if ("item--soup" in (it.get("class") or [])) or (tag and "polievk" in clean(tag.get_text()).lower()):
                soups.append(dish)
            else:
                mains.append(dish)
        groups = []
        if soups:
            groups.append({"title": "Polievky", "dishes": soups})
        if mains:
            groups.append({"title": "Hlavné jedlá", "dishes": mains})
        if groups:
            days[iso] = {"label": SK_DAY_LABELS[date.fromisoformat(iso).weekday()], "groups": groups, "note": ""}
    return days


def _parse_moje_podlipou(soup: BeautifulSoup) -> dict[str, dict]:
    """Šablóna G: section.den, .soup p.soups, ol.dishes li.dish (.name/.price/.meta)."""
    days: dict[str, dict] = {}
    for sec in soup.select("section.den"):
        h3 = sec.select_one("header.head h3")
        iso = parse_short_date(clean(h3.get_text())) if h3 else None
        if not iso:
            continue
        groups = []
        sp = sec.select_one(".soup p.soups")
        if sp and clean(sp.get_text()):
            groups.append({"title": "Polievky", "dishes": [
                {"name": clean(sp.get_text()), "price": "", "desc": "", "meta": ""}]})
        dishes = []
        for li in sec.select("ol.dishes li.dish"):
            nm = li.select_one(".name")
            if not nm:
                continue
            pr = li.select_one(".price")
            me = li.select_one(".meta")
            dishes.append({
                "name": clean(nm.get_text()),
                "price": clean(pr.get_text()) if pr else "",
                "desc": "",
                "meta": clean(me.get_text()) if me else "",
            })
        if dishes:
            groups.append({"title": "Hlavné jedlá", "dishes": dishes})
        if groups:
            days[iso] = {"label": SK_DAY_LABELS[date.fromisoformat(iso).weekday()], "groups": groups, "note": ""}
    return days


def _parse_moje_bistrov(soup: BeautifulSoup) -> dict[str, dict]:
    """Šablóna H: section.day h2 bez triedy, p.soup, li p.name/p.price (Bistro Váš)."""
    days: dict[str, dict] = {}
    for sec in soup.select("section.day"):
        h2 = sec.find("h2")
        iso = parse_short_date(clean(h2.get_text())) if h2 else None
        if not iso:
            continue
        groups = []
        sp = sec.select_one("p.soup")
        if sp:
            parts = [clean(x) for x in sp.get_text(" ").split("|")]
            nm = re.sub(r"^Polievka:\s*", "", parts[0]) if parts else ""
            if nm:
                groups.append({"title": "Polievky", "dishes": [
                    {"name": nm, "price": "", "desc": "", "meta": ""}]})
        dishes = []
        for li in sec.select("ul li"):
            nm = li.select_one("p.name")
            if not nm:
                continue
            pr = li.select_one("p.price")
            dishes.append({
                "name": re.sub(r"^\d+\.\s*", "", clean(nm.get_text())),
                "price": clean(pr.get_text()).replace("\xa0", " ") if pr else "",
                "desc": "",
                "meta": "",
            })
        if dishes:
            groups.append({"title": "Hlavné jedlá", "dishes": dishes})
        if groups:
            days[iso] = {"label": SK_DAY_LABELS[date.fromisoformat(iso).weekday()], "groups": groups, "note": ""}
    return days


def _parse_moje_weekly(soup: BeautifulSoup) -> dict[str, dict]:
    """Šablóna B: article.card – týždenná ponuka (jeden zoznam jedál s dátumom)."""
    days: dict[str, dict] = {}
    for art in soup.select("article.card"):
        wk = art.select_one(".week") or art.select_one(".day-date")
        iso = parse_sk_date(clean(wk.get_text())) if wk else None
        if not iso:
            continue
        groups = []
        for cat in art.select("section.cat"):
            h2 = cat.find("h2")
            note = cat.select_one(".cat-note")
            gtitle = clean(h2.get_text()) if h2 else ""
            if note:
                gtitle = (gtitle + " – " + clean(note.get_text())).strip(" –")
            dishes = []
            for li in cat.select("li"):
                nm = li.select_one(".item-name")
                if not nm:
                    continue
                al = li.select_one(".item-allergens")
                wt = li.select_one(".item-weight")
                pr = li.select_one(".item-price")
                desc = li.select_one(".item-desc")
                dishes.append({
                    "name": clean(nm.get_text()),
                    "price": clean(pr.get_text()) if pr else "",
                    "desc": clean(desc.get_text()) if desc else "",
                    "meta": " ".join(x for x in [clean(wt.get_text()) if wt else "", clean(al.get_text()) if al else ""] if x),
                })
            if dishes:
                groups.append({"title": gtitle, "dishes": dishes})
        if groups:
            days[iso] = {
                "label": SK_DAY_LABELS[date.fromisoformat(iso).weekday()],
                "groups": groups,
                "note": "",
            }
    # týždenná ponuka platí pre celý pracovný týždeň (Po–Pi)
    out: dict[str, dict] = {}
    for iso, d in days.items():
        dt = date.fromisoformat(iso)
        monday = dt - timedelta(days=dt.weekday())
        for i in range(5):
            d2 = monday + timedelta(days=i)
            out[d2.isoformat()] = {"label": SK_DAY_LABELS[i], "groups": d["groups"], "note": "Týždenná ponuka"}
    return out


def _mo_contacts(soup: BeautifulSoup) -> tuple[str, str]:
    """Telefón a web z JSON-LD (schema.org Restaurant) na moje-obedy stránke."""
    for sc in soup.select('script[type="application/ld+json"]'):
        try:
            data = json.loads(sc.string or "")
        except Exception:
            continue
        nodes = data.get("@graph", [data]) if isinstance(data, dict) else []
        for n in nodes or []:
            if isinstance(n, dict) and n.get("@type") == "Restaurant":
                return clean(n.get("telephone", "")), (n.get("url") or "").strip()
    return "", ""


def _money_werk(text: str) -> str:
    s = clean(text)
    m = re.search(r"(\d+(?:[.,]\s?\d+)?)\s*€", s)
    if not m:
        return s
    val = re.sub(r"\s+", "", m.group(1)).replace(".", ",")
    return val + " €"


def _parse_moje_werk(soup: BeautifulSoup) -> dict[str, dict]:
    """Šablóna K (Werk Bratislava): section.weekly (polievky) + section.day (.row.head .date, .row.item .dish/.al/.w/.p)."""

    def row_item(row):
        dish = row.select_one(".dish")
        if not dish:
            return None
        b = dish.find("b")
        name = clean(b.get_text()) if b else clean(dish.get_text())
        desc_el = dish.select_one(".desc")
        desc = clean(desc_el.get_text()) if desc_el else ""
        al_el = row.select_one(".al")
        al = re.sub(r"^[^\d]*", "", clean(al_el.get_text())).strip(" )(") if al_el else ""
        w_el = row.select_one(".w")
        w = clean(w_el.get_text()) if w_el else ""
        p_el = row.select_one(".p")
        price = _money_werk(p_el.get_text("")) if p_el else ""
        if not name:
            return None
        return {"name": name, "price": price, "desc": desc,
                "meta": " ".join(x for x in [w, ("A:" + al) if al else ""] if x)}

    weekly = [d for row in soup.select("section.weekly .row.item") if (d := row_item(row))]
    days: dict[str, dict] = {}
    for sec in soup.select("section.day"):
        head = sec.select_one(".row.head")
        dd = head.select_one(".date") if head else None
        iso = parse_sk_date(clean(dd.get_text())) if dd else None
        if not iso:
            continue
        h2 = head.find("h2")
        groups = []
        if weekly:
            groups.append({"title": "Polievky", "dishes": weekly})
        mains = [d for row in sec.select(".row.item") if (d := row_item(row))]
        if mains:
            groups.append({"title": "Hlavné jedlá", "dishes": mains})
        if groups:
            days[iso] = {"label": clean(h2.get_text()) if h2 else SK_DAY_LABELS[date.fromisoformat(iso).weekday()],
                         "groups": groups, "note": ""}
    return days


def _parse_moje_kantina(soup: BeautifulSoup) -> dict[str, dict]:
    """Šablóna L (Kantína Poštová Žilina): header .week '21.12.2026 – 23.12.2026' + .days section.day (h2 deň, li .name/.al/.price, .label)."""
    week = soup.select_one(".week")
    iso_start = parse_sk_date(clean(week.get_text())) if week else None
    if not iso_start:
        return {}
    days: dict[str, dict] = {}
    start = date.fromisoformat(iso_start)
    secs = soup.select(".days section.day")
    for i, sec in enumerate(secs):
        h2 = sec.find("h2")
        d = start + timedelta(days=i)
        buckets: dict[str, list] = {}
        for li in sec.select("li"):
            nm = li.select_one(".name")
            if not nm:
                continue
            al_el = nm.select_one(".al")
            al = clean(al_el.get_text()) if al_el else ""
            name = clean(nm.get_text())
            if al:
                name = clean(name.replace(al, ""))
            no = ""
            m = re.match(r"^(\d+)[\.,:]\s*", name)
            if m:
                no = "M" + m.group(1)
                name = name[m.end():]
            name = clean(name)
            if not name:
                continue
            price_el = li.select_one(".price")
            price = clean(price_el.get_text()) if price_el else ""
            lab_el = li.select_one(".label")
            lab = clean(lab_el.get_text()) if lab_el else ""
            title = "Polievky" if ("poliev" in lab.lower() or (not price and lab)) else "Hlavné jedlá"
            buckets.setdefault(title, []).append({
                "name": name, "price": price, "desc": "",
                "meta": " ".join(x for x in [no, ("A:" + al) if al else ""] if x),
            })
        groups = [{"title": t, "dishes": ds} for t, ds in buckets.items() if ds]
        if groups:
            days[d.isoformat()] = {
                "label": clean(h2.get_text()) if h2 else SK_DAY_LABELS[d.weekday()],
                "groups": groups, "note": "",
            }
    return days


def _parse_moje_brejk(soup: BeautifulSoup) -> dict[str, dict]:
    """Šablóna M (Brejk Bistro Prešov): .grid article.day (h2.day-name 'Pondelok 21.12.'), .section-label, li.item (.item-name/.item-allergens, .item-qty, .item-price)."""
    days: dict[str, dict] = {}
    for art in soup.select("article.day"):
        h2 = art.select_one(".day-name")
        if not h2:
            continue
        h2txt = clean(h2.get_text(" "))
        iso = parse_short_date(h2txt)
        if not iso:
            continue
        label = re.sub(r"\s*[×x]?\s*\d{1,2}\.\s*\d{1,2}\.?\s*$", "", h2txt).strip() or SK_DAY_LABELS[date.fromisoformat(iso).weekday()]
        buckets: dict[str, list] = {}
        cur_title = "Hlavné jedlá"
        for el in art.find_all(["div", "ul"]):
            cls = el.get("class") or []
            if el.name == "div" and "section-label" in cls:
                cur_title = "Polievky" if "polievk" in clean(el.get_text()).lower() else "Hlavné jedlá"
            elif el.name == "ul" and "items" in cls:
                for li in el.select("li.item"):
                    nm = li.select_one(".item-name")
                    if not nm:
                        continue
                    al_el = nm.select_one(".item-allergens")
                    al = clean(al_el.get_text()) if al_el else ""
                    name = clean(nm.get_text())
                    if al:
                        name = clean(name.replace(al, ""))
                    if not name:
                        continue
                    price_el = li.select_one(".item-price")
                    q_el = li.select_one(".item-qty")
                    buckets.setdefault(cur_title, []).append({
                        "name": name,
                        "price": clean(price_el.get_text()) if price_el else "",
                        "desc": "",
                        "meta": " ".join(x for x in [clean(q_el.get_text()) if q_el else "",
                                                     ("A:" + al) if al else ""] if x),
                    })
        groups = [{"title": t, "dishes": ds} for t, ds in buckets.items() if ds]
        if groups:
            days[iso] = {"label": label, "groups": groups, "note": ""}
    return days


def scrape_moje_obedy_menu(slug: str) -> dict | None:
    url = f"{MO_BASE}/menus/{slug}.html"
    r = get(url)
    if not r:
        return None
    soup = BeautifulSoup(r.text, "html.parser")

    name, addr = ld_restaurant(soup)
    eyebrow = soup.select_one(".eyebrow")
    head = clean(eyebrow.get_text(" ", strip=True)) if eyebrow else ""
    if not name:
        if " · " in head:
            name, addr = [x.strip() for x in head.split(" · ", 1)]
        elif head:
            name = head
        else:
            t = clean(soup.title.get_text()) if soup.title else slug
            name = t.split(" — ")[0]

    days: dict[str, dict] = {}
    chosen = None
    for parser in (
        _parse_moje_days, _parse_moje_course, _parse_moje_dishmain, _parse_moje_vicolo,
        _parse_moje_weekly, _parse_moje_rptext, _parse_moje_frank, _parse_moje_restike,
        _parse_moje_podlipou, _parse_moje_bistrov,
        _parse_moje_werk, _parse_moje_kantina, _parse_moje_brejk,
    ):
        cand = parser(soup)
        if any(g["dishes"] for day in cand.values() for g in day.get("groups", [])):
            days = cand
            chosen = parser
            break

    if not name:
        h1 = soup.select_one(".rp-head h1")
        if h1:
            name = clean(h1.get_text())
    if not addr:
        loc = soup.select_one(".rp-loc")
        if loc:
            addr = clean(loc.get_text())

    ph, web = _mo_contacts(soup)
    return {
        "id": f"mo:{slug}",
        "source": "moje-obedy.sk",
        "name": name or slug,
        "address": addr,
        "url": url,
        "days": days,
        "weekly": chosen is _parse_moje_weekly,
        "phone": ph,
        "website": web,
    }


# --------------------------------------------------------------------------
# menucia.sk
# --------------------------------------------------------------------------

def scrape_menucia_menu(slug: str) -> dict | None:
    url = f"{MENUCIA_BASE}/{slug}/denne-menu"
    r = get(url)
    if not r:
        return None
    soup = BeautifulSoup(r.text, "html.parser")

    # názov z JSON-LD provider
    name = ""
    address = ""
    for sc in soup.select('script[type="application/ld+json"]'):
        try:
            data = json.loads(sc.string or "")
        except Exception:
            continue
        prov = data.get("provider") if isinstance(data, dict) else None
        if isinstance(prov, dict) and prov.get("name"):
            name = clean(prov["name"])
    if not name:
        title = clean(soup.title.get_text()) if soup.title else ""
        name = re.sub(r"^Denné menu\s*", "", title)
        name = re.sub(r"\s*Košice\s*[–-]\s*dnešná ponuka$", "", name).strip()

    addr_el = soup.find(string=re.compile(r"Košice\s*-\s*"))
    if addr_el:
        address = clean(addr_el)
    if not address:
        address = MENUCIA_ADDRESSES.get(slug, "")

    body_text = clean(soup.get_text(" "))
    m = re.search(r"(\d{1,2})\.\s*(\d{1,2})\.\s*[–-]\s*(\d{1,2})\.\s*(\d{1,2})\.\s*(\d{4})", body_text)
    week_start = week_end = None
    if m:
        d1, m1_, d2, m2_, y = map(int, m.groups())
        try:
            week_start = date(y, m1_, d1)
            week_end = date(y, m2_, d2)
        except ValueError:
            pass
    mh = re.search(r"(\d{1,2}:\d{2})\s*[–-]\s*(\d{1,2}:\d{2})", body_text)
    hours = f"{mh.group(1)} – {mh.group(2)}" if mh else ""

    days: dict[str, dict] = {}
    for sec in soup.select('section[id^="menu-"]'):
        h2 = sec.find("h2")
        label = clean(h2.get_text()) if h2 else ""
        wd = SK_DAYS.get(label.lower())
        if wd is None:
            continue
        iso = None
        if week_start:
            for delta in range(0, 8):
                cand = week_start + timedelta(days=delta)
                if cand.weekday() == wd and (week_end is None or cand <= week_end):
                    iso = cand.isoformat()
                    break
        if not iso:
            continue
        groups = []
        cur = None
        for el in sec.descendants:
            if getattr(el, "name", None) == "p" and el.has_attr("data-menu-section"):
                cur = {"title": clean(el.get_text()), "dishes": []}
                groups.append(cur)
            elif (getattr(el, "name", None) == "div"
                  and "items-baseline" in (el.get("class") or [])
                  and "justify-between" in (el.get("class") or [])):
                h3 = el.find("h3")
                if not h3:
                    continue
                if cur is None:
                    cur = {"title": "", "dishes": []}
                    groups.append(cur)
                w = el.select_one("[data-menu-weight]")
                sup = el.find("sup")
                price = ""
                for sp in el.find_all("span", recursive=False):
                    t = clean(sp.get_text())
                    if "€" in t:
                        price = t
                        break
                cur["dishes"].append({
                    "name": clean(h3.get_text()),
                    "price": price,
                    "desc": "",
                    "meta": " ".join(x for x in [clean(w.get_text()) if w else "", clean(sup.get_text()) if sup else ""] if x),
                })
        groups = [g for g in groups if g["dishes"]]
        days[iso] = {"label": SK_DAY_LABELS[wd], "groups": groups, "note": "", "hours": hours}

    return {
        "id": f"menucia:{slug}",
        "source": "menucia.sk",
        "name": name or slug,
        "address": address,
        "url": url,
        "days": days,
    }


# --------------------------------------------------------------------------
# vlastné weby reštaurácií – Slávia (týždenné „Chef's special menu")
# --------------------------------------------------------------------------

def scrape_slavia_web() -> dict | None:
    url = "https://www.kaviarenslavia.sk/chefs-special-menu/"
    r = get(url)
    if not r:
        return None
    soup = BeautifulSoup(r.text, "html.parser")
    days: dict[str, dict] = {}
    cur: dict | None = None

    def add_dish(title: str, dish: dict) -> None:
        for g in cur["groups"]:
            if g["title"] == title:
                g["dishes"].append(dish)
                return
        cur["groups"].append({"title": title, "dishes": [dish]})

    for cell in soup.select(".page-content div.siteorigin-widget-tinymce"):
        h3, h5 = cell.find("h3"), cell.find("h5")
        if h3 and h5:
            iso = parse_sk_date(clean(h5.get_text()))
            if iso:
                cur = days.setdefault(iso, {"label": clean(h3.get_text()), "groups": [], "note": ""})
            continue
        if cur is None:
            continue
        ps = cell.find_all("p")
        if not ps:
            continue
        strong = ps[0].find("strong")
        if not strong:
            continue
        label = clean(strong.get_text()).strip("/ ").strip()
        parts = [clean(x) for x in ps[0].get_text("\n").split("\n") if clean(x)]
        name_all = parts[-1] if parts else ""
        m = re.search(r"\(([\d,\s]+)\)\s*$", name_all)
        allergens = ("(" + clean(m.group(1)) + ")") if m else ""
        name = clean(re.sub(r"\s*\([\d,\s]+\)\s*$", "", name_all))
        mw = re.search(r"/\s*([0-9][0-9,./]*\s?(?:g|kg|ml|l))\b", " ".join(parts[:-1]))
        weight = mw.group(1) if mw else ""
        price = ""
        if len(ps) > 1:
            price = clean(ps[1].get_text())
        title = "Polievky" if label.lower().startswith("polievka") else "Hlavné jedlá"
        code = "" if label.lower().startswith("polievka") else label
        add_dish(title, {
            "name": name,
            "price": price,
            "desc": "",
            "meta": " ".join(x for x in [code, weight, allergens] if x),
        })

    if not days:
        return None
    days = {k: v for k, v in days.items() if v["groups"]}
    if not days:
        return None
    return {
        "id": "web:slavia",
        "source": "kaviarenslavia.sk",
        "name": "Slávia",
        "address": "Hlavná 63, 040 01 Košice",
        "url": url,
        "days": days,
    }


# --------------------------------------------------------------------------
# Menučka (cez zrkadlo menu.pravda.sk) – kompletný týždeň vrátane nasledujúceho
# --------------------------------------------------------------------------

def _slugify(s: str) -> str:
    import unicodedata
    s = unicodedata.normalize("NFD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"[^a-zA-Z0-9]+", "-", s).strip("-").lower()
    return s or "restauracia"


def _parse_weekly_dish(text: str, price: str) -> dict | None:
    """Riadok týždenného menu: 'M1: Názov jedla (1,7), 150/250 g –' + cena."""
    s = clean(text)
    if not s:
        return None
    code = ""
    m = re.match(r"^(M\d+)\s*[:–-]\s*", s)
    if m:
        code = m.group(1)
        s = s[m.end():].lstrip()
    if s.lower().startswith("špecialita"):
        code = (code + " špecialita").strip()
        s = s.split(":", 1)[1].strip() if ":" in s else s
    al = ""
    occ = list(re.finditer(r"\(([\d,\s]+)\)", s))
    if occ:
        mm = occ[-1]
        al = "(" + clean(mm.group(1)) + ")"
        s = (s[:mm.start()] + s[mm.end():]).strip()
    s = re.sub(r"\s*[–-]\s*$", "", s).strip().strip(",").strip()
    w = ""
    mw = re.search(r"[\s,]*(\d[\d/]*\s?(?:g|ml|l)(?:\s?/\s?\d+\s?(?:g|ml|l))?)\s*$", s)
    if mw:
        w = clean(mw.group(1))
        s = s[:mw.start()].strip(" ,–-")
    s = clean(s)
    if not s:
        return None
    return {"name": s, "price": price, "desc": "", "meta": " ".join(x for x in [code, w, al] if x)}


def scrape_menucka_kosice(city_key: str = "kosice") -> list[dict]:
    url = f"https://menu.pravda.sk/denne-menu/{city_key}"
    r = get(url)
    if not r:
        return []
    soup = BeautifulSoup(r.text, "html.parser")
    out: list[dict] = []
    for blk in soup.select("div.collapse.in"):
        nm = blk.select_one(".name b") or blk.select_one(".name")
        name = clean(nm.get_text()) if nm else ""
        if not name:
            continue
        ad = blk.select_one(".adress")
        addr = clean(ad.get_text()) if ad else ""
        days: dict[str, dict] = {}
        for row in blk.select("div.row"):
            if not row.select_one(".day-title"):
                continue
            cur = None
            for ch in row.find_all(recursive=False):
                cls = ch.get("class") or []
                if ch.select_one(".day-title"):
                    text = clean(ch.get_text(" "))
                    m = re.search(r"\((\d{1,2})\.\s*(\d{1,2})\.\s*(\d{4})\)", text)
                    if not m:
                        cur = None
                        continue
                    try:
                        iso = date(int(m.group(3)), int(m.group(2)), int(m.group(1))).isoformat()
                    except ValueError:
                        cur = None
                        continue
                    cur = days.setdefault(iso, {"label": text.split("(")[0].strip(), "groups": [], "note": ""})
                elif "col-xs-10" in cls and cur is not None:
                    dish_name = clean(ch.get_text())
                    sib = ch.find_next_sibling("div")
                    price = clean(sib.get_text()) if (sib is not None and "price" in (sib.get("class") or [])) else ""
                    meta = ""
                    m_al = re.search(r"\bA:\s*[\d,\s]+", dish_name)
                    if m_al:
                        meta = clean(m_al.group(0))
                        dish_name = clean(dish_name.replace(m_al.group(0), ""))
                    dish_name = clean(re.sub(r"\s*\((?:SK|EN|HU|CZ)\)\s*$", "", dish_name))
                    num = ""
                    m_num = re.match(r"^(\d+)\.\s*", dish_name)
                    if m_num:
                        num = m_num.group(1) + "."
                        dish_name = dish_name[m_num.end():].lstrip()
                    weight = ""
                    m_w = re.match(r"^([\d,./]+\s?(?:g|kg|ml|l))\s+", dish_name)
                    if m_w:
                        weight = clean(m_w.group(1))
                        dish_name = dish_name[m_w.end():].lstrip()
                    dish_name = clean(dish_name)
                    if not dish_name:
                        continue
                    meta = " ".join(x for x in [num, weight, meta] if x)
                    title = "Polievky" if not price else "Hlavné jedlá"
                    g = next((g for g in cur["groups"] if g["title"] == title), None)
                    if g is None:
                        g = {"title": title, "dishes": []}
                        cur["groups"].append(g)
                    g["dishes"].append({"name": dish_name, "price": price, "desc": "", "meta": meta})
        # textové „Týždenné menu DD.MM.YYYY - DD.MM.YYYY" (napr. Staničná Piváreň)
        weekly_days: dict[str, dict] = {}
        for ob in blk.select(".continuing-offer-block"):
            tt = ob.select_one(".continuing-offer-title")
            le = ob.select_one(".continuing-offer-line")
            if not tt or not le:
                continue
            mt = re.match(
                r"Týždenné\s+menu\s+(\d{1,2}\.\s?\d{1,2}\.\s?\d{4})\s*[-–]\s*(\d{1,2}\.\s?\d{1,2}\.\s?\d{4})",
                clean(tt.get_text()), re.I)
            if not mt:
                continue
            d1, d2 = parse_sk_date(mt.group(1)), parse_sk_date(mt.group(2))
            if not d1 or not d2:
                continue
            for br in le.find_all("br"):
                br.replace_with("\n")
            for cena in le.find_all("div", id="cena"):
                cena.replace_with("||" + clean(cena.get_text()) + "\n")
            wdishes = []
            for row in (clean(x) for x in le.get_text().split("\n")):
                if not row:
                    continue
                left, _, price = row.partition("||")
                dsh = _parse_weekly_dish(left, clean(price))
                if dsh:
                    wdishes.append(dsh)
            if wdishes:
                cur_d, end_d = date.fromisoformat(d1), date.fromisoformat(d2)
                while cur_d <= end_d:
                    weekly_days[cur_d.isoformat()] = {
                        "label": SK_DAY_LABELS[cur_d.weekday()],
                        "groups": [{"title": "Ponuka týždňa", "dishes": wdishes}],
                        "note": "",
                    }
                    cur_d += timedelta(days=1)
        has_weekly = bool(weekly_days)
        for iso, wd in weekly_days.items():
            days.setdefault(iso, wd)
        # kontakt z bloku (tel:, mailto:, web)
        phone = email = website = ""
        for a in blk.select("a[href]"):
            href = a.get("href", "")
            if href.startswith("tel:") and not phone:
                phone = clean(a.get_text())
            elif href.startswith("mailto:") and not email:
                email = clean(a.get_text())
            elif (href.startswith("http") and not website
                  and not any(x in href for x in ("facebook", "instagram", "darcekove", "google", "menucka"))):
                website = href
        days = {k: v for k, v in days.items() if v["groups"]}
        if days:
            out.append({
                "id": "menucka:" + _slugify(name),
                "source": "menu.pravda.sk (Menučka)",
                "name": name,
                "address": addr,
                "url": url,
                "days": days,
                "weekly": has_weekly,
                "phone": phone,
                "email": email,
                "website": website,
            })
    return out


# --------------------------------------------------------------------------
# vlastný web – Reštaurácia pod Lipou
# --------------------------------------------------------------------------

def scrape_podlipou_web() -> dict | None:
    url = "https://podlipou.sk/denne-menu"
    r = get(url)
    if not r:
        return None
    soup = BeautifulSoup(r.text, "html.parser")
    days: dict[str, dict] = {}
    for sec in soup.select("section.den"):
        h3 = sec.select_one(".den__title")
        iso = parse_short_date(clean(h3.get_text(" "))) if h3 else None
        if not iso:
            continue
        groups = []
        sp = sec.select_one(".soup__list")
        if sp and clean(sp.get_text()):
            groups.append({"title": "Polievky", "dishes": [
                {"name": clean(sp.get_text()), "price": "", "desc": "", "meta": ""}]})
        dishes = []
        for li in sec.select("ol.dishes li.dish"):
            nm = li.select_one(".dish__name")
            if not nm:
                continue
            pr = li.select_one(".dish__price")
            me = li.select_one(".dish__meta")
            dishes.append({
                "name": clean(nm.get_text()),
                "price": clean(pr.get_text()) if pr else "",
                "desc": "",
                "meta": clean(me.get_text()) if me else "",
            })
        if dishes:
            groups.append({"title": "Hlavné jedlá", "dishes": dishes})
        if groups:
            days[iso] = {"label": clean(h3.get_text(" ")).split()[0], "groups": groups, "note": ""}
    if not days:
        return None
    return {
        "id": "web:podlipou",
        "source": "podlipou.sk",
        "name": "Reštaurácia pod Lipou",
        "address": "Popradská 56/A, 040 11 Košice",
        "url": url,
        "days": days,
    }


# --------------------------------------------------------------------------
# vlastné weby – Central Pub, Reštaurácia Štadión, Košice Hotel, Aupark
# --------------------------------------------------------------------------

def scrape_centralpub() -> dict | None:
    url = "https://www.centralpubkosice.sk/-denne-menu"
    r = get(url)
    if not r:
        return None
    soup = BeautifulSoup(r.text, "html.parser")
    days: dict[str, dict] = {}
    for pane in soup.select("div.tab-pane[id]"):
        h2, h5 = pane.find("h2"), pane.find("h5")
        iso = parse_sk_date(clean(h5.get_text())) if h5 else None
        if not iso:
            continue
        buckets: dict[str, list] = {}
        cur_title = ""
        for el in pane.find_all(["h3", "table"]):
            if el.name == "h3":
                cur_title = clean(el.get_text()).lower()
                continue
            for tr in el.find_all("tr"):
                h4 = tr.find("h4")
                if not h4:
                    continue
                small = h4.find("small")
                weight = clean(small.get_text()) if small else ""
                name = clean(h4.get_text())
                if weight:
                    name = clean(name.replace(weight, ""))
                price_td = tr.find("td", class_="text-right")
                meta = weight
                nxt = tr.find_next_sibling("tr")
                if nxt:
                    sl = nxt.find("small")
                    if sl and "lerg" in sl.get_text().lower():
                        meta = " ".join(x for x in [meta, clean(sl.get_text())] if x)
                title = "Polievky" if "polievk" in cur_title else "Hlavné jedlá"
                buckets.setdefault(title, []).append({
                    "name": name,
                    "price": clean(price_td.get_text()) if price_td else "",
                    "desc": "",
                    "meta": meta,
                })
        groups = [{"title": t, "dishes": ds} for t, ds in buckets.items() if ds]
        if groups:
            days[iso] = {"label": clean(h2.get_text()) if h2 else "", "groups": groups, "note": ""}
    if not days:
        return None
    return {"id": "web:centralpub", "source": "centralpubkosice.sk", "name": "Central Pub & Restaurant",
            "address": "Hlavná 85, 040 01 Košice", "url": url, "days": days}


def _parse_text_dish(s: str) -> dict | None:
    """Univerzálny parser riadku '120g/100g Názov (alergény 1,7) 8,00€'."""
    s = clean(s)
    if not s:
        return None
    price = ""
    m = re.search(r"([\d,]+\s?€)\s*$", s)
    if m:
        price = m.group(1)
        s = s[:m.start()].strip()
    al = ""
    m = re.search(r"\(?\s*(?:obsahuje\s+)?alerg[eé]ny\s*:?\s*([\d,\s]+)\)?", s, re.I)
    if m:
        al = "A:" + clean(m.group(1))
        s = clean(s.replace(m.group(0), ""))
    else:
        m2 = re.search(r"/\s*alerg[eé]ny\s*([\d,\s]+)", s, re.I)
        if m2:
            al = "A:" + clean(m2.group(1))
            s = clean(s.replace(m2.group(0), ""))
    w = ""
    mw = re.match(r"^([0-9][0-9,./]*(?:g|kg|ml|l)?(?:\s?/\s?[0-9][0-9,./]*(?:g|kg|ml|l)?)*)\s+", s)
    if mw:
        w = clean(mw.group(1))
        s = s[mw.end():].strip()
    s = clean(s.strip(" :–-"))
    if not s:
        return None
    return {"name": s, "price": price, "desc": "", "meta": " ".join(x for x in [w, al] if x)}


def scrape_stadion() -> dict | None:
    url = "https://www.lokomotiva.sk/stravovanie"
    r = get(url)
    if not r:
        return None
    soup = BeautifulSoup(r.text, "html.parser")
    txt = " ".join(clean(p.get_text(" ")) for p in soup.find_all("p"))
    pat = re.compile(r"(\d{1,2}\.\s?\d{1,2}\.\s?\d{4})\s*(Pondelok|Utorok|Streda|Štvrtok|Piatok|Sobota|Nedeľa)")
    ms = list(pat.finditer(txt))
    days: dict[str, dict] = {}
    for i, m in enumerate(ms):
        iso = parse_sk_date(m.group(1))
        if not iso:
            continue
        end = ms[i + 1].start() if i + 1 < len(ms) else len(txt)
        body = txt[m.end():end]
        parts = re.split(r"\bM\s?\d+\s*[-–]\s*", " " + body)
        buckets: dict[str, list] = {}
        for k, part in enumerate(parts):
            d = _parse_text_dish(part)
            if d:
                title = "Polievky" if k == 0 else "Hlavné jedlá"
                buckets.setdefault(title, []).append(d)
        groups = [{"title": t, "dishes": ds} for t, ds in buckets.items() if ds]
        if groups:
            days[iso] = {"label": m.group(2), "groups": groups, "note": ""}
    if not days:
        return None
    return {"id": "web:stadion", "source": "lokomotiva.sk", "name": "Reštaurácia Štadión",
            "address": "Čermeľská 1, 040 01 Košice", "url": url, "days": days}


def scrape_kosicehotel() -> dict | None:
    url = "https://www.kosicehotel.sk/restauracia/denne-menu/"
    r = get(url)
    if not r:
        return None
    soup = BeautifulSoup(r.text, "html.parser")
    cont = soup.select_one(".article-annotation")
    if not cont:
        return None
    days: dict[str, dict] = {}
    cur = None
    for el in cont.find_all(["h3", "p"], recursive=True):
        if el.name == "h3":
            iso = parse_sk_date(clean(el.get_text()))
            cur = days.setdefault(iso, {"label": SK_DAY_LABELS[date.fromisoformat(iso).weekday()], "groups": [], "note": ""}) if iso else None
            continue
        if cur is None:
            continue
        for line in el.get_text("\n").split("\n"):
            line = clean(line)
            if "€" not in line:
                continue
            d = _parse_text_dish(line)
            if not d:
                continue
            title = "Polievky" if re.match(r"^0[,.]\d+\s?l\b", d.get("meta", "")) else "Hlavné jedlá"
            g = next((g for g in cur["groups"] if g["title"] == title), None)
            if g is None:
                g = {"title": title, "dishes": []}
                cur["groups"].append(g)
            g["dishes"].append(d)
    days = {k: v for k, v in days.items() if v["groups"]}
    if not days:
        return None
    return {"id": "web:kosicehotel", "source": "kosicehotel.sk", "name": "Košice Hotel",
            "address": "Moldavská cesta 51, 040 11 Košice", "url": url, "days": days}


def scrape_aupark() -> list[dict]:
    url = "https://www.auparkkosice.sk/obedove-menu"
    r = get(url)
    if not r:
        return []
    soup = BeautifulSoup(r.text, "html.parser")
    h1 = soup.select_one('h1[aria-label="DailyMenu"]')
    if not h1:
        h1 = next((x for x in soup.find_all("h1") if "Obedové menu" in x.get_text(" ")), None)
    iso = None
    if h1:
        m = re.search(r"(\d{1,2})\.\s*(\d{1,2})\.\s*(\d{4})", h1.get_text(" "))
        if m:
            try:
                iso = date(int(m.group(3)), int(m.group(2)), int(m.group(1))).isoformat()
            except ValueError:
                iso = None
    if not iso:
        return []
    blocks: dict[str, list] = {}
    cur = None
    for el in soup.find_all("div"):
        cls = el.get("class") or []
        if ("gap-3" in cls and "flex-col" in cls):
            nm = el.select_one("div.-mb-1")
            if nm:
                cur = clean(nm.get_text())
        elif ("gap-8" in cls and "items-start" in cls) and cur:
            kids = el.find_all("div", recursive=False)
            if len(kids) < 2:
                continue
            raw = clean(kids[0].get_text())
            price = clean(kids[1].get_text())
            m_al = re.search(r"\s*\(([\d,\s]+)\)\s*$", raw)
            al = ""
            if m_al:
                al = "(" + clean(m_al.group(1)) + ")"
                raw = clean(raw[:m_al.start()])
            mw = re.search(r"\s(\d+(?:[,./]\d+)*\s?(?:g|kg|ml|l))\s*$", raw)
            w = ""
            if mw:
                w = mw.group(1)
                raw = clean(raw[:mw.start()])
            if not raw:
                continue
            blocks.setdefault(cur, []).append({"name": raw, "price": price, "desc": "",
                                               "meta": " ".join(x for x in [w, al] if x)})
    out = []
    for nm, dishes in blocks.items():
        name = "Pilsner Urquell Pub Aupark" if nm == "Pilsner Urquell Pub" else nm
        out.append({
            "id": "aupark:" + _slugify(name),
            "source": "auparkkosice.sk",
            "name": name,
            "address": "Námestie osloboditeľov 1, 040 01 Košice (Aupark)",
            "url": url,
            "days": {iso: {"label": SK_DAY_LABELS[date.fromisoformat(iso).weekday()],
                           "groups": [{"title": "Denné menu", "dishes": dishes}], "note": ""}},
        })
    return out


def scrape_villaregia() -> dict | None:
    """Villa Regia – vlastný web (WordPress): 'Denne menu – prava cast' = týždenná ponuka bez dní."""
    url = "https://villaregia.sk/wp-json/wp/v2/posts?slug=denne-menu-prava-cast"
    r = get(url)
    if not r:
        return None
    try:
        js = r.json()
    except ValueError:
        return None
    if not js:
        return None
    p = js[0]
    modified = p.get("modified") or p.get("date") or ""
    try:
        mod = datetime.fromisoformat(modified)
    except ValueError:
        return None
    if (datetime.now() - mod).days > 14:  # staršia než 2 týždne → nehádať
        return None
    content = (p.get("content") or {}).get("rendered", "")
    soup = BeautifulSoup(content, "html.parser")
    lines = [clean(x) for x in soup.get_text("\n").split("\n") if clean(x)]
    soups, mains = [], []
    for ln in lines:
        if "€" not in ln:
            continue
        if "|" in ln:
            parts = [x.strip() for x in ln.split("|")]
            left = parts[0]
            mw = re.search(r"\s(\d+\s?g)\s*$", left)
            weight = mw.group(1) if mw else ""
            nm = clean(left[:mw.start()]) if mw else clean(left)
            al = next((x for x in parts[1:-1] if "Al" in x), "")
            mains.append({"name": nm, "price": clean(parts[-1]), "desc": "",
                          "meta": " ".join(x for x in [weight, al] if x)})
        else:
            m = re.match(r"(.+?)\s*:\s*([\d,]+\s?l)\s*/\s*([\d,]+\s?€)", ln)
            if m:
                soups.append({"name": clean(m.group(1)), "price": clean(m.group(3)), "desc": "",
                              "meta": clean(m.group(2))})
    if not soups and not mains:
        return None
    groups = []
    if soups:
        groups.append({"title": "Polievky", "dishes": soups})
    if mains:
        groups.append({"title": "Hlavné jedlá", "dishes": mains})
    # ponuka plati v pracovných dňoch týždňa, v ktorom bol web naposledy upravený
    monday = mod.date() - timedelta(days=mod.weekday())
    days = {}
    for i in range(5):
        dday = monday + timedelta(days=i)
        days[dday.isoformat()] = {"label": SK_DAY_LABELS[i], "groups": groups, "note": "Týždenná ponuka"}
    return {"id": "web:villaregia", "source": "villaregia.sk", "name": "Villa Regia",
            "address": "Dominikánske námestie 3, 040 01 Košice",
            "url": "https://villaregia.sk/denne-a-sezonne-menu/", "days": days, "weekly": True,
            "hours": "Po–Pi 11:00–15:00", "website": "https://villaregia.sk",
            "phone": "0911 614 914", "email": "penzion@villaregia.sk"}


BOLT_UA = "Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)"


def scrape_bolt_venue(page_url: str, rid: str, name: str, address: str, *, website: str = "",
                       phone: str = "", email: str = "", hours: str = "") -> dict | None:
    """Týždenné menu z Bolt Food stránky podniku (stránka je SSR pre bot UA)."""
    try:
        r = SESSION.get(page_url, headers={"User-Agent": BOLT_UA}, timeout=25)
    except requests.RequestException:
        return None
    if r.status_code != 200:
        return None
    soup = BeautifulSoup(r.text, "html.parser")
    groups = []
    for cat in soup.select(".provider-menu-category"):
        t_el = cat.select_one(".provider-menu-category-title")
        title = clean(t_el.get_text(" ", strip=True)) if t_el else ""
        dishes = []
        for d in cat.select(".provider-menu-dish"):
            n_el = d.select_one(".provider-menu-dish-name")
            p_el = d.select_one(".provider-menu-dish-price")
            ds_el = d.select_one(".provider-menu-dish-description")
            nm = clean(n_el.get_text(" ", strip=True)) if n_el else ""
            if not nm:
                continue
            dishes.append({
                "name": nm,
                "price": clean(p_el.get_text(" ", strip=True)) if p_el else "",
                "desc": clean(ds_el.get_text(" ", strip=True)) if ds_el else "",
                "meta": "",
            })
        if dishes:
            groups.append({"title": title or "Ponuka", "dishes": dishes})
    if not groups:
        return None
    today = date.today()
    # týždenné menu platí od dnes do najbližšieho piatka (cez víkend teda do piatka budúceho týždňa)
    end = today + timedelta(days=(4 - today.weekday()) % 7)
    days = {}
    dd = today
    while dd <= end:
        days[dd.isoformat()] = {"label": SK_DAY_LABELS[dd.weekday()], "groups": groups, "note": "Týždenné menu (Bolt Food)"}
        dd += timedelta(days=1)
    return {"id": rid, "source": "food.bolt.eu", "name": name, "address": address, "url": page_url,
            "days": days, "weekly": True, "hours": hours, "website": website,
            "phone": phone, "email": email}


def scrape_villasandy_emoti() -> dict | None:
    """EMOTI Sharefood Tavern (Villa Sandy) – týždenné obedové menu z PDF na villasandyresort.com."""
    try:
        from pypdf import PdfReader
    except ImportError:
        return None
    page = get("https://www.villasandyresort.com/sk/obedove-menu/")
    if page is None:
        return None
    pdf_url = ""
    for a in BeautifulSoup(page.text, "html.parser").find_all("a", href=True):
        h = a["href"]
        if re.search(r"EMOTI[^\"']*obed[^\"']*\.pdf", h, re.I):
            pdf_url = h
            break
    if not pdf_url:
        return None
    try:
        r = SESSION.get(pdf_url, timeout=30)
    except requests.RequestException:
        return None
    if r.status_code != 200 or not r.content.startswith(b"%PDF"):
        return None
    try:
        import io
        text = PdfReader(io.BytesIO(r.content)).pages[0].extract_text(extraction_mode="layout") or ""
    except Exception:  # noqa: BLE001
        return None

    def sec_of(line: str) -> str | None:
        s = clean(line).upper()
        if s.startswith("POLIEVKA"):
            return "Polievky"
        if s.startswith("PRVÉ JEDLÁ"):
            return "Prvé jedlá"
        if s.startswith("ŠALÁT") and "RIZOTO" in s:
            return "Šalát · Rizoto · Pasta"
        if s.startswith("MÄSO"):
            return "Mäso"
        if s.startswith("DEZERT"):
            return "Dezert"
        return None

    groups: dict[str, list[dict]] = {}
    order: list[str] = []
    cur, pending_al, pending_qp, last_open = None, "", None, False
    for raw in text.splitlines():
        ln = raw.strip()
        if not ln:
            continue
        sec = sec_of(ln)
        if sec:
            cur = sec
            if sec not in groups:
                groups[sec] = []
                order.append(sec)
            pending_al, pending_qp, last_open = "", None, False
            mqp = re.search(r"((?:\d[\d\s|]*)\s*g|\d[\d,]*\s*l)\s*\|\s*(\d[\d,]*)\s*$", raw)
            if mqp:
                pending_qp = (mqp.group(1), mqp.group(2))
            continue
        if re.match(r"^(FIRST COURSE|SALAD\b|SOUP\b|MEAT\b|DESSERT\b|MENU\b|OBED\s*\|)", ln, re.I):
            continue
        if re.fullmatch(r"\d{1,2}(?:[, ]\d{1,2})*", ln):
            pending_al = ln.replace(" ", "")
            continue
        if cur is None:
            continue
        md = re.match(r"^\s{3,}(.+?)\s{2,}((?:\d[\d\s|]*)\s*g|\d[\d,]*\s*l)\s*\|\s*(\d[\d,]*)\s*$", raw)
        if md:
            raw_name = clean(md.group(1))
            qty = re.sub(r"\s+", " ", md.group(2)).replace(" | ", "/").strip()
            dish = {"name": raw_name.rstrip("|").strip(), "price": md.group(3).replace(".", ",") + " €",
                    "desc": "", "meta": qty}
            if pending_al:
                dish["allergens"] = pending_al
            groups[cur].append(dish)
            last_open = raw_name.endswith("|")
            pending_al, pending_qp = "", None
            continue
        if raw.startswith("      ") and not re.match(r"^[a-záäčďéíĺľňóôŕšťúýž]", ln):
            parts = re.split(r"\s{2,}", ln)
            nm, al = parts[0].strip(), ""
            if len(parts) > 1 and re.fullmatch(r"\d{1,2}(?:[, ]\d{1,2})*", parts[1].strip()):
                al = parts[1].replace(" ", "")
            if last_open and groups[cur]:
                last = groups[cur][-1]
                last["name"] = (last["name"].rstrip("|").strip() + " · " + nm).strip()
                if al and not last.get("allergens"):
                    last["allergens"] = al
                last_open = False
                continue
            if pending_qp:
                qty = re.sub(r"\s+", " ", pending_qp[0]).replace(" | ", "/").strip()
                dish = {"name": nm, "price": pending_qp[1].replace(".", ",") + " €", "desc": "", "meta": qty}
                if al or pending_al:
                    dish["allergens"] = al or pending_al
                groups[cur].append(dish)
                pending_al, pending_qp = "", None
    # úprava názvov: ALLCAPS → veta, "|" → " · "
    for dlist in groups.values():
        for dish in dlist:
            nm = dish["name"]
            if nm and nm == nm.upper() and len(nm) > 3:
                nm = nm[0] + nm[1:].lower()
            dish["name"] = re.sub(r"\s*\|\s*", " · ", nm).strip(" ·")
        dlist[:] = [d for d in dlist if d["name"]]
    groups = {k: v for k, v in groups.items() if v}
    if not groups:
        return None

    m = re.search(r"(\d{1,2})\.\s*(\d{1,2})\.\s*[-–]\s*(\d{1,2})\.\s*(\d{1,2})\.\s*(\d{4})", text)
    if not m:
        return None
    d1, mo1, d2, mo2, yr = (int(x) for x in m.groups())
    start = date(yr if mo1 <= mo2 else yr - 1, mo1, d1)
    end = date(yr, mo2, d2)
    days = {}
    dd = start
    while dd <= end:
        if dd.weekday() < 5:  # obedové menu je Po–Pi (víkend neuvádzame)
            days[dd.isoformat()] = {"label": SK_DAY_LABELS[dd.weekday()],
                                    "groups": [{"title": k, "dishes": groups[k]} for k in order if k in groups],
                                    "note": "Týždenné menu"}
        dd += timedelta(days=1)
    return {"id": "web:villasandy-emoti", "source": "villasandyresort.com", "name": "EMOTI – Villa Sandy",
            "address": "Mestský park 7, 040 01 Košice", "url": pdf_url, "days": days, "weekly": True,
            "hours": "Po–Pi 11:00–14:30", "website": "https://www.villasandyresort.com/sk/restauracie/emoti/",
            "phone": "+421 55 2857 700", "email": "villasandyresort@villasandyresort.com"}


def _walk_find(o, key: str):
    """Nájde prvý dict v štruktúre, ktorý má daný kľúč (list)."""
    if isinstance(o, dict):
        if key in o and isinstance(o[key], list):
            return o
        for v in o.values():
            r = _walk_find(v, key)
            if r is not None:
                return r
    elif isinstance(o, list):
        for v in o:
            r = _walk_find(v, key)
            if r is not None:
                return r
    return None


WOLT_WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


def _eur_cents(p) -> str:
    return (f"{p / 100:.2f}".replace(".", ",") + " €") if isinstance(p, (int, float)) else ""


def _wolt_categories_items(url: str):
    """Z Wolt stránky (query-state JSON) vráti (kategórie, položky podľa id)."""
    r = get(url)
    if not r:
        return [], {}
    soup = BeautifulSoup(r.text, "html.parser")
    sc = soup.find("script", class_="query-state")
    if not sc:
        return [], {}
    try:
        data = json.loads(sc.string or "")
    except ValueError:
        return [], {}
    cats, items = [], {}
    for q in data.get("queries", []):
        st = (q.get("state") or {}).get("data")
        if isinstance(st, dict):
            cats.extend(st.get("categories") or [])
            for it in st.get("items") or []:
                items[it.get("id")] = it
    return cats, items


def scrape_little_india() -> dict | None:
    """Little India – vlastný web (Denné menu DD.MM.YYYY: SOUP / CHICKEN MENU / VEGETABLE MENU) + ceny z Wolt 'OBEDOVÉ MENU'."""
    url = "http://www.littleindiakosice.sk/"
    r = get(url)
    if not r:
        return None
    soup = BeautifulSoup(r.text, "html.parser")
    sec = soup.find(id="denneMenu")
    if not sec:
        return None
    h1 = sec.find("h1")
    m = re.search(r"(\d{1,2})\.\s*(\d{1,2})\.\s*(\d{4})", h1.get_text()) if h1 else None
    iso = f"{m.group(3)}-{int(m.group(2)):02d}-{int(m.group(1)):02d}" if m else date.today().isoformat()
    rows = []
    for it in sec.select(".item"):
        h6 = it.find("h6")
        fn = it.select_one(".fName")
        if not h6 or not fn:
            continue
        key = clean(h6.get_text())
        val = clean(fn.get_text())
        if key and val:
            rows.append((key, val))
    if not rows:
        return None
    prices, mix_item = {}, None
    try:
        cats, witems = _wolt_categories_items("https://wolt.com/sk/svk/kosice/restaurant/little-india")
        for c in cats:
            if (c.get("slug") or "") == "obedove-menu-2":
                for iid in c.get("item_ids") or []:
                    wi = witems.get(iid) or {}
                    nm = (wi.get("name") or "").lower()
                    if isinstance(wi.get("price"), (int, float)):
                        if "poliev" in nm:
                            prices["soup"] = wi["price"]
                        elif "kur" in nm or "chicken" in nm:
                            prices["chicken"] = wi["price"]
                        elif "mix" in nm:
                            prices["mix"] = wi["price"]
                            mix_item = wi
                        elif "veg" in nm:
                            prices["veg"] = wi["price"]
    except Exception:
        pass
    polievky, hlavne = [], []
    for key, val in rows:
        kl = key.lower()
        if "soup" in kl or "polievk" in kl:
            polievky.append({"name": val, "price": _eur_cents(prices.get("soup")), "desc": "", "meta": ""})
        else:
            label = key.strip().rstrip(":").title()
            price = prices.get("chicken") if ("chicken" in kl or "kurac" in kl) else prices.get("veg") if "veg" in kl else None
            hlavne.append({"name": f"{label}: {val}", "price": _eur_cents(price), "desc": "", "meta": ""})
    if mix_item and not any(d["name"].startswith("Mix menu:") for d in hlavne):
        hlavne.append({"name": "Mix menu: " + clean(mix_item.get("description") or mix_item.get("name") or ""),
                       "price": _eur_cents(mix_item.get("price")), "desc": "", "meta": ""})
    groups = []
    if polievky:
        groups.append({"title": "Polievky", "dishes": polievky})
    if hlavne:
        groups.append({"title": "Hlavné jedlá", "dishes": hlavne})
    if not groups:
        return None
    return {
        "id": "web:little-india", "source": "littleindiakosice.sk + wolt", "name": "Little India",
        "address": "Kováčska 23, 040 01 Košice", "url": url,
        "website": "http://www.littleindiakosice.sk/", "phone": "+421 919 410 368",
        "days": {iso: {"label": SK_DAY_LABELS[date.fromisoformat(iso).weekday()], "groups": groups, "note": ""}},
    }


def scrape_punjab_wolt() -> dict | None:
    """The Punjab – Wolt: kategórie 'Kuracie menu <day>', 'Vegetarianske menu <day>', 'Mix menu <day>' → menu na daný deň."""
    cats, witems = _wolt_categories_items("https://wolt.com/sk/svk/kosice/restaurant/the-punjab-indian-restaurant")
    if not cats:
        return None
    today = date.today()
    monday = today - timedelta(days=today.weekday())
    days: dict[str, dict] = {}
    for c in cats:
        nm = clean(c.get("name", ""))
        m = re.search(r"\b(" + "|".join(WOLT_WEEKDAYS) + r")\b", nm, re.I)
        if not m:
            continue
        idx = WOLT_WEEKDAYS.index(m.group(1).lower())
        d = monday + timedelta(days=idx)
        if d < today:
            d += timedelta(days=7)
        iso = d.isoformat()
        label = clean(re.sub(r"\b(" + "|".join(WOLT_WEEKDAYS) + r")\b", "", nm, flags=re.I)).strip().capitalize() or "Denné menu"
        grp = days.setdefault(iso, {"label": SK_DAY_LABELS[d.weekday()], "groups": [], "note": ""})
        gtitle = "Polievky" if "poliev" in label.lower() else "Hlavné jedlá"
        g = next((x for x in grp["groups"] if x["title"] == gtitle), None)
        if not g:
            g = {"title": gtitle, "dishes": []}
            grp["groups"].append(g)
        for iid in c.get("item_ids") or []:
            wi = witems.get(iid) or {}
            name = clean(wi.get("name"))
            if not name:
                continue
            desc = clean(wi.get("description"))
            g["dishes"].append({
                "name": f"{label}: {name}" if gtitle == "Hlavné jedlá" else name,
                "price": _eur_cents(wi.get("price")),
                "desc": desc if desc.lower() != name.lower() else "",
                "meta": "",
            })
    days = {iso: v for iso, v in days.items() if any(g["dishes"] for g in v["groups"])}
    if not days:
        return None
    return {
        "id": "wolt:the-punjab", "source": "wolt.com", "name": "The Punjab Indian Restaurant",
        "address": "Hlavná 25, 040 01 Košice",
        "url": "https://wolt.com/sk/svk/kosice/restaurant/the-punjab-indian-restaurant",
        "website": "https://thepunjab.sk", "phone": "+421 950 821 746",
        "hours": "Po–Ne 11:00–21:30", "days": days,
    }


def scrape_soraya_presov() -> dict | None:
    """Reštaurácia Soraya (Prešov) – vlastný web, denné menu podľa dňa (?den=YYYY-MM-DD), tabuľka s skupinami."""
    base = "https://www.restauraciasoraya.sk/menuu/denne-menu/"
    today = date.today()
    days: dict[str, dict] = {}
    for off in range(0, 7):
        d = today + timedelta(days=off)
        r = get(f"{base}?den={d.isoformat()}")
        if not r:
            continue
        soup = BeautifulSoup(r.text, "html.parser")
        h2 = soup.find("h2")
        if not h2:
            continue
        m = re.search(r"(\d{1,2})\.\s*(\d{1,2})\.\s*(\d{4})", h2.get_text(" "))
        if not m:
            continue
        try:
            iso = date(int(m.group(3)), int(m.group(2)), int(m.group(1))).isoformat()
        except ValueError:
            continue
        groups: list[dict] = []
        cur = None
        for tr in soup.select("table.table-list tr"):
            cls = tr.get("class") or []
            if "heading" in cls:
                h = tr.find(["h3", "h6"])
                title = clean(h.get_text()) if h else ""
                title = (title[:1].upper() + title[1:]) if title else ""
                cur = {"title": title or "Denné menu", "dishes": []}
                groups.append(cur)
            elif "body-info" in cls and cur is not None:
                tds = tr.find_all("td")
                if len(tds) < 2:
                    continue
                name = clean(tds[0].get_text())
                if not name:
                    continue
                al_raw = clean(tds[1].get_text())
                al_nums = re.findall(r"\d+", al_raw) if "bez alerg" not in al_raw.lower() else []
                weight = clean(tds[2].get_text()) if len(tds) > 2 else ""
                price = clean(tds[3].get_text()) if len(tds) > 3 else ""
                price = re.sub(r"\s*€$", " €", price) if price else ""
                meta = " ".join(x for x in [weight, ("A:" + ",".join(al_nums)) if al_nums else ""] if x)
                desc = ""
                if len(tds) > 1 and tds[1].find("small") and not al_nums:
                    desc = clean(tds[1].get_text()) if "bez alerg" in al_raw.lower() and len(al_raw) > 14 else ""
                cur["dishes"].append({"name": name, "price": price, "desc": desc, "meta": meta})
        groups = [g for g in groups if g["dishes"]]
        if groups:
            days[iso] = {"label": SK_DAY_LABELS[date.fromisoformat(iso).weekday()], "groups": groups, "note": ""}
    if not days:
        return None
    return {
        "id": "web:soraya-presov", "source": "restauraciasoraya.sk", "name": "Reštaurácia Soraya",
        "address": "Levočská 2, 080 01 Prešov", "url": base,
        "website": "https://www.restauraciasoraya.sk/", "phone": "+421 907 88 57 53",
        "days": days,
    }


def scrape_bakos_bistro() -> dict | None:
    """Bakoš Bistro – vlastný web (bakosbistro.sk/menu/): sekcia #obedove-menu (tabuľka jedál)."""
    url = "https://www.bakosbistro.sk/menu/"
    r = get(url)
    if not r:
        return None
    soup = BeautifulSoup(r.text, "html.parser")
    sec = soup.find(id="obedove-menu")
    if not sec:
        return None
    dishes = []
    for tr in sec.select("table.menu tr"):
        title_el = tr.select_one(".title")
        if not title_el:
            continue
        name = clean(title_el.get_text())
        if not name or name.lower().startswith("alergén"):
            continue
        num_el = tr.select_one(".number")
        num = clean(num_el.get_text()) if num_el else ""
        w_el = tr.select_one(".weight")
        w = clean(w_el.get_text()) if w_el else ""
        p_el = tr.select_one(".price")
        price = re.sub(r"\s*EUR$", " €", clean(p_el.get_text())) if p_el else ""
        sub_el = tr.select_one(".sub-title")
        desc, al = "", ""
        if sub_el:
            full = clean(sub_el.get_text(" "))
            m = re.search(r"A:\s*([\d,\s]+)", full)
            if m:
                al = clean(m.group(1))
                full = full.split("A:")[0]
            desc = clean(re.sub(r"\d+\s?g\s*/\s*\d+,\d+\s*€", "", full))[:220]
        meta = " ".join(x for x in [("M" + num) if num else "", w, ("A:" + al) if al else ""] if x)
        dishes.append({"name": name, "price": price, "desc": desc, "meta": meta})
    if not dishes:
        return None
    today = date.today()
    return {
        "id": "web:bakos-bistro", "source": "bakosbistro.sk", "name": "Bakoš Bistro",
        "address": "Južná trieda 48 (Fabrika), 040 01 Košice", "url": url,
        "website": "https://www.bakosbistro.sk", "phone": "+421 901 733 035",
        "email": "info@bakosbistro.sk",
        "hours": "Po–St 7:30–16:00; Št–Pi 7:30–22:00; So 9:00–22:00; Ne 9:00–17:00",
        "days": {today.isoformat(): {"label": SK_DAY_LABELS[today.weekday()],
                  "groups": [{"title": "Obedové menu", "dishes": dishes}], "note": ""}},
    }


def scrape_bluebell_pivaren() -> dict | None:
    """Piváreň BlueBell – vlastný web (ChoiceQR): sekcia 'Obedové menu' (Po–Pi 11:00–14:00)."""
    url = "https://pivarenbluebell.sk/online-menu"
    r = get(url)
    if not r:
        return None
    soup = BeautifulSoup(r.text, "html.parser")
    sc = soup.find("script", id="__NEXT_DATA__")
    if not sc:
        return None
    try:
        data = json.loads(sc.string or "")
    except ValueError:
        return None
    root = _walk_find(data, "sections")
    if not root:
        return None
    if ((root.get("currentSection") or {}).get("hurl") or "") != "section:obedove-menu":
        return None
    today = date.today()
    sec = next((s for s in root.get("sections", []) if s.get("name") == "Obedové menu"), None)
    if sec and sec.get("schedule"):
        jsd = (today.weekday() + 1) % 7  # JS: 0 = nedeľa
        if not any(d.get("dayOfWeek") == jsd and d.get("active") for d in sec["schedule"]):
            return None
    cats = {c.get("_id"): c.get("name", "") for c in root.get("categories", []) or []}
    buckets: dict[str, list] = {}
    for it in root.get("menu", []) or []:
        name = clean(it.get("name"))
        if not name:
            continue
        cat = cats.get(it.get("category"), "")
        price = it.get("price")
        price_s = (f"{price / 100:.2f} €").replace(".", ",") if isinstance(price, (int, float)) else ""
        code = ""
        m = re.match(r"(Špeciál menu\s*\d+)", cat, re.I)
        if m:
            code = m.group(1)
        title = "Polievky" if "polievk" in cat.lower() else "Hlavné jedlá"
        buckets.setdefault(title, []).append({
            "name": name, "price": price_s, "desc": "",
            "meta": " ".join(x for x in [code, clean(it.get("weight") or "")] if x),
        })
    groups = [{"title": t, "dishes": ds} for t, ds in buckets.items() if ds]
    if not groups:
        return None
    return {"id": "web:pivaren-bluebell", "source": "pivarenbluebell.sk", "name": "Piváreň BlueBell",
            "address": "Hlavná 24, 040 01 Košice", "url": url,
            "days": {today.isoformat(): {"label": SK_DAY_LABELS[today.weekday()], "groups": groups, "note": ""}}}


def scrape_bluebell_bistro_wolt() -> dict | None:
    """Blue Bell Bistro – Wolt stránka, kategória 'TÝŽDENNÉ MENU' (Po–Pi)."""
    url = "https://wolt.com/sk/svk/kosice/restaurant/bluebell-bistro"
    r = get(url)
    if not r:
        return None
    soup = BeautifulSoup(r.text, "html.parser")
    sc = soup.find("script", class_="query-state")
    if not sc:
        return None
    try:
        data = json.loads(sc.string or "")
    except ValueError:
        return None
    # nájdi query s kategóriami a položkami (venue-assortment)
    cat = None
    by_id: dict = {}
    for q in data.get("queries", []):
        st = (q.get("state") or {}).get("data")
        if not (isinstance(st, dict) and isinstance(st.get("categories"), list) and isinstance(st.get("items"), list)):
            continue
        c = next((x for x in st["categories"] if "TÝŽDEN" in (x.get("name") or "").upper()), None)
        if not c or not c.get("item_ids"):
            continue
        idx = {it.get("id"): it for it in st["items"] if isinstance(it, dict)}
        picked = [idx[i] for i in c["item_ids"] if i in idx]
        if picked:
            cat, by_id = c, {it.get("id"): it for it in picked}
            break
    if cat is None:
        return None
    items = []
    for iid in cat["item_ids"]:
        it = by_id.get(iid)
        if not it:
            continue
        name = clean(it.get("name"))
        if not name:
            continue
        price = it.get("price")
        price_s = (f"{price / 100:.2f} €").replace(".", ",") if isinstance(price, (int, float)) else ""
        desc = (it.get("description") or "").split("\n")[0]
        meta = re.sub(r"\s+-\s+", " · ", clean(desc))
        items.append({"name": name, "price": price_s, "desc": "", "meta": meta})
    if not items:
        return None
    today = date.today()
    monday = today - timedelta(days=today.weekday())
    days = {}
    for i in range(5):
        d2 = monday + timedelta(days=i)
        days[d2.isoformat()] = {"label": SK_DAY_LABELS[i],
                                "groups": [{"title": "Týždenné menu", "dishes": items}], "note": ""}
    return {"id": "wolt:bluebell-bistro", "source": "wolt.com", "name": "Blue Bell Bistro",
            "address": "Hlavná 22, 040 01 Košice", "url": url, "days": days, "weekly": True}


# --------------------------------------------------------------------------
# otváracie hodiny + kontakty z OpenStreetMap (Overpass), curated priradenie
# --------------------------------------------------------------------------

OSM_CACHE = DATA / "osm_kosice.json"
# náš názov (_name_key) → názov POI v OSM (len overené zhody, prioritne pre Košice)
OSM_MATCH = {
    "vicolo ristorante": "Vicolo",
    "slavia": "Slávia",
    "kozlovna kosice": "Naša Kozlovna",
    "frank restauracia": "Frank",
    "restike": "ReštiKE",
    "tu:jec chytra kantina": "TU:JEC",
    "rosto steak house": "Rosto Steak House",
    "blue bell bistro": "Blue Bell",
    "pilsner urquell pub aupark": "Pilsner Urquell",
    "stara sypka": "Stará sýpka",
    "pivaren bluebell": "Blue Bell",
    "restauracia pod lipou": "Reštaurácia pod Lipou",
    "pizza cafe napoli": "Pizza café Napoli",
    "central pub & restaurant": "Central Pub",
    "restauracia stadion": "Štadión",
    "andiamo express": "Andiamo Express",
    "schnitzel": "Schnitzel",
    "sedliacky dvor a csarda": "Sedliacky dvor",
    "tahiti": "Tahiti",
    "turkish kebap": "Turkish Kebap",
    "andiamo pizza": "Andiamo Pizza",
    "hokejka pub i": "Hokejka pub",
    "stanicna pivaren": "Staničný Pivovar",
}


def _osm_hours_sk(h: str) -> str:
    h = clean(h)
    if not h:
        return ""
    for en, sk in {"Mo": "Po", "Tu": "Ut", "We": "St", "Th": "Št", "Fr": "Pi",
                   "Sa": "So", "Su": "Ne", "off": "zatvorené"}.items():
        h = re.sub(rf"\b{en}\b", sk, h)
    h = re.sub(r"(\d{2}:\d{2})-(\d{2}:\d{2})", r"\1–\2", h)
    h = re.sub(r"\b(Po|Ut|St|Št|Pi|So|Ne)-(?=(?:Po|Ut|St|Št|Pi|So|Ne)\b)", r"\1–", h)
    return h


def _osm_path(city_key: str) -> Path:
    return DATA / f"osm_{city_key}.json"


def _load_osm(city_key: str = "kosice") -> list[dict]:
    """POI z OSM (Overpass) pre dané mesto, cache 7 dní."""
    path = _osm_path(city_key)
    fresh = path.exists() and (time.time() - path.stat().st_mtime) < 7 * 86400
    if not fresh:
        city = CITY_BY_KEY.get(city_key, CITY_BY_KEY["kosice"])
        w, s, e, n = (float(x) for x in city["bbox"].split(","))
        q = ('[out:json][timeout:50];(nwr["amenity"~"restaurant|fast_food|cafe|pub"]'
             f'({s},{w},{n},{e}););out tags center;')
        try:
            r = SESSION.get("https://overpass-api.de/api/interpreter", params={"data": q},
                            headers={"User-Agent": "obedy-kosice/1.0 (lunch menu aggregator)"}, timeout=70)
            if r.status_code == 200 and r.text.lstrip().startswith("{"):
                path.write_text(r.text, encoding="utf-8")
        except requests.RequestException:
            pass
        time.sleep(2)
    if not path.exists():
        return []
    try:
        els = json.loads(path.read_text(encoding="utf-8")).get("elements", [])
    except ValueError:
        return []
    out = []
    for el in els:
        t = el.get("tags") or {}
        if t.get("name"):
            out.append({"name": t["name"], "hours": t.get("opening_hours", ""),
                        "phone": t.get("phone") or t.get("contact:phone") or ""})
    return out


def _osm_name_key(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", _deaccent(str(s or "")).lower())).strip()


def _best_osm_match(r: dict, pois: list[dict]) -> dict | None:
    if not pois:
        return None
    osm_name = OSM_MATCH.get(_name_key(r.get("name", "")))
    if osm_name:
        cands = [p for p in pois if p["name"] == osm_name]
        if cands:
            return next((p for p in cands if p["hours"]), cands[0])
    nk = _osm_name_key(r.get("name", ""))
    if not nk:
        return None
    best, best_score = None, 0.0
    for p in pois:
        pk = _osm_name_key(p["name"])
        if not pk:
            continue
        if nk == pk:
            return p
        score = difflib.SequenceMatcher(None, nk, pk).ratio()
        if (nk in pk or pk in nk) and min(len(nk), len(pk)) >= 5:
            score = max(score, 0.92)
        if score > best_score:
            best, best_score = p, score
    return best if (best is not None and best_score >= 0.86) else None


def add_contacts(rests: list[dict], city_key: str = "kosice") -> None:
    """Doplní hodiny (a chýbajúci telefón) z OSM pre dané mesto; fallback na denné hodiny z menu."""
    pois = _load_osm(city_key)
    for r in rests:
        poi = _best_osm_match(r, pois)
        if poi:
            if not r.get("hours") and poi.get("hours"):
                r["hours"] = _osm_hours_sk(poi["hours"])
            if not r.get("phone") and poi.get("phone") and r.get("source") != "auparkkosice.sk":
                r["phone"] = poi["phone"]
        if not r.get("hours"):
            cnt: dict[str, int] = {}
            for day in r.get("days", {}).values():
                h = (day.get("hours") or "").strip()
                if h:
                    cnt[h] = cnt.get(h, 0) + 1
            if cnt:
                r["hours"] = max(cnt, key=cnt.get)


# --------------------------------------------------------------------------
# geokódovanie adries (Nominatim) → lat/lon + vzdialenosť od centra Košíc
# --------------------------------------------------------------------------

CENTER = (48.72027, 21.25822)  # Dóm sv. Alžbety / Hlavná – centrum Košíc
GEO_CACHE = DATA / "geocode.json"
# adresy, ktoré Nominatim nevie nájsť (ručne dohľadané súradnice)
GEO_SEED = {
    "Myslavská cesta 2/B, 040 16 Košice": [48.7005769, 21.2229588],
    "Južná trieda 48 (Fabrika), 040 01 Košice": [48.7057584, 21.2626505],
    "Kováčska 23, 040 01 Košice": [48.7229253, 21.2589761],
    "Hlavná 25, 040 01 Košice": [48.7196885, 21.259038],
    # Žilina – Hlinská (Photon/Nominatim zlyhávali)
    "zilina|Hlinská 14/2592, 010 01 Žilina": [49.2099959, 18.7351271],
    "Hlinská 14/2592, 010 01 Žilina": [49.2099959, 18.7351271],
}


def _dist_km(a, b) -> float:
    import math
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    dl, dg = la2 - la1, lo2 - lo1
    h = math.sin(dl / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin(dg / 2) ** 2
    return 2 * 6371.0 * math.asin(math.sqrt(h))


def _nominatim(q: str, viewbox: str = "21.10,48.65,21.40,48.80"):
    try:
        r = SESSION.get("https://nominatim.openstreetmap.org/search", params={
            "q": q, "format": "jsonv2", "limit": 1, "countrycodes": "sk",
            "viewbox": viewbox, "bounded": 1,
        }, headers={"User-Agent": "obedy-kosice/1.0 (lunch menu aggregator)"}, timeout=25)
        if r.status_code == 200 and r.json():
            j = r.json()[0]
            return float(j["lat"]), float(j["lon"])
    except (requests.RequestException, ValueError, KeyError, IndexError):
        pass
    return None


def add_geo(rests: list[dict]) -> None:
    cache: dict = {}
    if GEO_CACHE.exists():
        try:
            cache = json.loads(GEO_CACHE.read_text(encoding="utf-8"))
        except ValueError:
            cache = {}
    changed = False
    for r in rests:
        city = CITY_BY_KEY.get(r.get("city") or "kosice", CITY_BY_KEY["kosice"])
        addr = (r.get("address") or "").replace("(Aupark)", "").strip()
        if not addr:
            continue
        key = addr if city["key"] == "kosice" else f"{city['key']}|{addr}"
        if addr in GEO_SEED and key not in cache:
            cache[key] = list(GEO_SEED[addr])
            changed = True
        if key not in cache:
            res = _nominatim(f"{addr}, {city['name']}, Slovensko", city["bbox"])
            if not res:
                alt = re.sub(r",?\s*\d{3}\s?\d{2}", "", addr)
                res = _nominatim(f"{alt}, {city['name']}, Slovensko", city["bbox"])
            if not res:
                alt2 = re.sub(r",?\s*\d{3}\s?\d{2}", "", re.sub(r"\s*\([^)]*\)", "", addr))
                res = _nominatim(f"{alt2}, {city['name']}, Slovensko", city["bbox"])
            time.sleep(1.1)
            if not res:
                print(f"  ! geokód zlyhal: {addr}", file=sys.stderr)
                continue
            cache[key] = [res[0], res[1]]
            changed = True
        lat, lon = cache[key]
        r["lat"], r["lon"] = lat, lon
        r["dist_km"] = round(_dist_km((lat, lon), city["center"]), 2)
    if changed:
        GEO_CACHE.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")


def _name_key(name: str) -> str:
    import unicodedata
    s = unicodedata.normalize("NFD", name or "")
    s = "".join(c for c in s if not unicodedata.combining(c))
    return s.casefold().strip()


def merge_restaurants(rests: list[dict]) -> list[dict]:
    """Zlúči záznamy tej istej reštaurácie z rôznych zdrojov (podľa názvu)."""
    merged: dict[str, dict] = {}
    for r in rests:
        k = _name_key(r.get("name", ""))
        if k not in merged:
            merged[k] = r
            continue
        base = merged[k]
        for iso, day in r["days"].items():
            old = base["days"].get(iso)
            if old is None or sum(len(g["dishes"]) for g in day["groups"]) >= sum(len(g["dishes"]) for g in old["groups"]):
                base["days"][iso] = day
        base["top"] = base.get("top") or r.get("top")
        base["weekly"] = base.get("weekly") or r.get("weekly")
        for k in ("phone", "email", "website", "hours"):
            if not base.get(k) and r.get(k):
                base[k] = r[k]
        if not base.get("address") and r.get("address"):
            base["address"] = r["address"]
    return list(merged.values())


# --------------------------------------------------------------------------

DISH_NUM_RE = re.compile(r"^\s*\d{1,2}\s*[\).\]]\s*")
DISH_WEIGHT_RE = re.compile(r"^\s*(\d{2,4})\s?g\b[\s,]*", re.I)
DISH_ALLERGEN_RE = re.compile(r"\s*[\(\[]\s*(\d{1,2}(?:\s*,\s*\d{1,2})*)\s*[\)\]]\s*$")
DISH_ALLERGEN_DOT_RE = re.compile(r"\s*·\s*(\d{1,2}(?:\s*,\s*\d{1,2})*)\s*$")
DISH_JUNK_RE = re.compile(r"www\.|https?://|prajeme|dobrú chuť|zistiť viac|newsletter|cookies", re.I)


def clean_dish(dish: dict) -> dict | None:
    """Očistí názov jedla: číslo (1)), gramáž (150 g), alergény na konci → samostatné polia."""
    name = clean(dish.get("name"))
    weight = dish.get("weight") or ""
    allergens = dish.get("allergens") or ""
    m = DISH_NUM_RE.match(name)
    if m:
        name = name[m.end():].strip()
    m = DISH_WEIGHT_RE.match(name)
    if m:
        if not weight:
            weight = f"{m.group(1)} g"
        name = name[m.end():].strip()
    m = DISH_ALLERGEN_RE.search(name)
    if m:
        if not allergens:
            allergens = re.sub(r"\s+", "", m.group(1))
        name = name[:m.start()].strip()
    m = DISH_ALLERGEN_DOT_RE.search(name)
    if m:
        if not allergens:
            allergens = re.sub(r"\s+", "", m.group(1))
        name = name[:m.start()].strip()
    name = re.sub(r"\s{2,}", " ", name).strip(" -–—·,;")
    if len(re.sub(r"[\s.·…\-–—,;:()]", "", name)) < 2:
        return None
    if DISH_JUNK_RE.search(name) or len(name) > 160:
        return None
    out = dict(dish)
    out["name"] = name
    if weight:
        out["weight"] = weight
    if allergens:
        out["allergens"] = allergens
    return out


def normalize_dishes(rests: list[dict]) -> None:
    for r in rests:
        for day in (r.get("days") or {}).values():
            groups = []
            for g in day.get("groups") or []:
                dishes = []
                for d in g.get("dishes") or []:
                    nd = clean_dish(d)
                    if nd:
                        dishes.append(nd)
                if dishes:
                    g["dishes"] = dishes
                    groups.append(g)
            day["groups"] = groups


def scrape_city(city: dict) -> list[dict]:
    """Všetky zdroje pre jedno mesto (Košice majú navyše vlastné weby, menucia.sk a Aupark)."""
    key, name = city["key"], city["name"]
    print(f"[{name}] moje-obedy – zoznam reštaurácií…", file=sys.stderr)
    slugs = moje_obedy_slugs(key)
    print(f"  nájdených {len(slugs)} reštaurácií", file=sys.stderr)

    restaurants: list[dict] = []
    for i, slug in enumerate(slugs, 1):
        res = scrape_moje_obedy_menu(slug)
        print(f"  [{i}/{len(slugs)}] {slug}: {'OK, dní: ' + str(len(res['days'])) if res else 'ZLYHALO'}", file=sys.stderr)
        if res and res["days"]:
            restaurants.append(res)
        time.sleep(0.25)

    if key in KOSICE_ONLY:
        for slug in ("pizzacafenapoli", "bistromimi", "ikarus"):
            res = scrape_menucia_menu(slug)
            print(f"  [menucia] {slug}: {'OK, dní: ' + str(len(res['days'])) if res else 'ZLYHALO'}", file=sys.stderr)
            if res and res["days"]:
                restaurants.append(res)
            time.sleep(0.25)

        for fn, label in ((scrape_slavia_web, "slavia"), (scrape_podlipou_web, "podlipou"),
                          (scrape_villaregia, "villaregia"), (scrape_centralpub, "centralpub"),
                          (scrape_stadion, "stadion"), (scrape_kosicehotel, "kosicehotel"),
                          (scrape_bakos_bistro, "bakos bistro"), (scrape_bluebell_pivaren, "pivaren bluebell"),
                          (scrape_little_india, "little india"), (scrape_punjab_wolt, "the punjab wolt")):
            res = fn()
            print(f"  [web] {label}: {'OK, dní: ' + str(len(res['days'])) if res else 'ZLYHALO'}", file=sys.stderr)
            if res and res["days"]:
                restaurants.append(res)

        res = scrape_bluebell_bistro_wolt()
        print(f"  [wolt] bluebell bistro: {'OK, dní: ' + str(len(res['days'])) if res else 'ZLYHALO'}", file=sys.stderr)
        if res and res["days"]:
            restaurants.append(res)

        au = scrape_aupark()
        print(f"  [aupark] {len(au)} prevádzok", file=sys.stderr)
        restaurants.extend(au)

        nava = scrape_bolt_venue(
            "https://food.bolt.eu/sk-sk/433-trnava/history/p/712651-nava-bistro-cafe/",
            "bolt:nava-kosice", "NAVA Bistro & Café",
            "Protifašistických bojovníkov 821/4 (plaváreň), 040 01 Košice",
            website="https://navakosice.sk", phone="+421 914 604 888",
            email="info@navakosice.sk", hours="Po–Pi 07:30–20:00; So–Ne 10:00–20:00",
        )
        print(f"  [bolt] nava: {'OK, dní: ' + str(len(nava['days'])) if nava else 'ZLYHALO'}", file=sys.stderr)
        if nava:
            restaurants.append(nava)

        em = scrape_villasandy_emoti()
        print(f"  [pdf] emoti (Villa Sandy): {'OK, dní: ' + str(len(em['days'])) if em else 'ZLYHALO'}", file=sys.stderr)
        if em and em["days"]:
            restaurants.append(em)
    elif key == "presov":
        for fn, label in ((scrape_soraya_presov, "soraya presov"),):
            res = fn()
            print(f"  [web] {label}: {'OK, dní: ' + str(len(res['days'])) if res else 'ZLYHALO'}", file=sys.stderr)
            if res and res["days"]:
                restaurants.append(res)

    # menu.pravda.sk (menucka) – stránky mesta obsahujú aj podniky z iných miest → berieme len tie s adresou v tomto meste
    mk_all = scrape_menucka_kosice(key)
    cn = _deaccent(name)
    mk = [r for r in mk_all if cn in _deaccent(r.get("address", ""))]
    print(f"  [menucka] {len(mk)} reštaurácií ({name}; z {len(mk_all)} v regióne)", file=sys.stderr)
    restaurants.extend(mk)

    for r in restaurants:
        r["city"] = key
    if key == "kosice":
        for r in restaurants:
            r["top"] = r["id"] in TOP_IDS or _name_key(r.get("name")) in {"slavia", "villa regia"}

    restaurants = merge_restaurants(restaurants)
    add_geo(restaurants)
    add_contacts(restaurants, key)
    normalize_dishes(restaurants)
    return restaurants


def main() -> None:
    (ROOT / "web").mkdir(exist_ok=True)
    for city in CITIES:
        key = city["key"]
        restaurants = scrape_city(city)
        out = {
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "city": key,
            "city_name": city["name"],
            "center": {"lat": city["center"][0], "lon": city["center"][1]},
            "restaurants": restaurants,
        }
        (DATA / f"menus-{key}.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
        target = ROOT / "web" / ("data.js" if key == "kosice" else f"data-{key}.js")
        target.write_text("window.OBEDY = " + json.dumps(out, ensure_ascii=True) + ";\n", encoding="utf-8")
        if key == "kosice":
            (DATA / "menus.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
        days_total = sum(len(r["days"]) for r in restaurants)
        print(f"  Hotovo [{city['name']}]: {len(restaurants)} reštaurácií, {days_total} dní menu → {target.name}", file=sys.stderr)
    print("Všetky mestá hotové ✓", file=sys.stderr)


if __name__ == "__main__":
    main()
