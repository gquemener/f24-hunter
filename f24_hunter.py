#!/usr/bin/env python3
"""Crawl the web and boat sites for Farrier/Corsair F24 trimarans; write docs/results.json."""
import json, os, re, sys, time
from datetime import datetime, timezone
from urllib.parse import urlparse

import requests

NTFY_TOPIC = os.environ.get("NTFY_TOPIC", "")
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "docs", "results.json")
HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
           "Accept-Language": "en,fr;q=0.8,de;q=0.6"}
DELAY = 1.5

MODEL = re.compile(r"\b(corsair|farrier)\s*(f[\s\-]?)?24\b|\bf[\s\-]?24\b", re.I)
CONTEXT = re.compile(r"corsair|farrier|trimaran|multihull|dragonfly", re.I)
NOISE = re.compile(r"\b(f-?24[a-z]|fiat|ferrari|f-?24\s*(gb|ram|hz))\b", re.I)
PRICE = re.compile(r"(?:€|EUR|\$|£|USD|GBP)\s?[\d.,\s]{3,9}|[\d.,\s]{3,9}\s?(?:€|EUR|\$|£)")
is_match = lambda t: bool(MODEL.search(t) and CONTEXT.search(t) and not NOISE.search(t))

# Brave Search API (get a key at https://brave.com/search/api/). One request per query.
# 11 queries x 2 runs/day is about 660 requests/month.
BRAVE_KEY = os.environ.get("BRAVE_API_KEY", "")
QUERIES = [
    "Farrier Corsair F24 trimaran for sale",
    "Corsair F24 trimaran à vendre",
    "Corsair F24 Trimaran zu verkaufen",
    # site: queries reach marketplaces that block our crawler, Leboncoin included
    "corsair f24 trimaran site:leboncoin.fr",
    "corsair f24 site:boat24.com",
    "corsair f24 site:yachtworld.com",
    "corsair f24 site:apolloduck.com",
    "corsair f24 site:boatshop24.com",
    "corsair f24 trimaran site:ebay.com",
    "corsair f24 trimaran site:ebay.fr",
    "corsair f24 trimaran site:ebay.co.uk",
]

# --- Version (MK1 / MK2) and country detection -----------------------------
MK1 = re.compile(r"\bmk\.?\s*(?:i|1)\b|\bmark\s*(?:i|1)\b", re.I)
MK2 = re.compile(r"\bmk\.?\s*(?:ii|2)\b|\bmark\s*(?:ii|2)\b", re.I)

def detect_mk(text):
    a, b = bool(MK1.search(text)), bool(MK2.search(text))
    return "MK1" if a and not b else "MK2" if b and not a else ""  # blank unless clear

COUNTRIES = {
    "France": "france|frankreich|francia|frankrijk",
    "United Kingdom": "united kingdom|uk|england|scotland|wales|northern ireland|great britain|royaume-uni|angleterre|ecosse|écosse|grossbritannien|großbritannien|vereinigtes königreich|regno unito|verenigd koninkrijk",
    "Ireland": "ireland|irlande|irland|irlanda|ierland",
    "Germany": "germany|allemagne|deutschland|germania|duitsland",
    "Netherlands": "netherlands|pays-bas|niederlande|olanda|nederland|holland",
    "Belgium": "belgium|belgique|belgien|belgio|belgië|belgie",
    "Switzerland": "switzerland|suisse|schweiz|svizzera|zwitserland",
    "Austria": "austria|autriche|österreich|oesterreich|oostenrijk",
    "Italy": "italy|italie|italien|italia|italië",
    "Spain": "spain|espagne|spanien|españa|espana|spagna|spanje",
    "Portugal": "portugal",
    "Denmark": "denmark|danemark|dänemark|danimarca|denemarken|danmark",
    "Sweden": "sweden|suède|schweden|svezia|zweden|sverige",
    "Norway": "norway|norvège|norwegen|norvegia|noorwegen|norge",
    "Finland": "finland|finlande|finnland|finlandia|suomi",
    "Poland": "poland|pologne|polen|polonia|polska",
    "Greece": "greece|grèce|griechenland|grecia|griekenland",
    "Croatia": "croatia|croatie|kroatien|croazia|kroatië|hrvatska",
    "Turkey": "turkey|turquie|türkei|turchia|turkije|türkiye",
    "Malta": "malta|malte",
    "United States": "united states|usa|états-unis|vereinigte staaten|stati uniti|verenigde staten",
    "Canada": "canada|kanada",
    "Australia": "australia|australie|australien|australië",
    "New Zealand": "new zealand|nouvelle-zélande|neuseeland|nuova zelanda|nieuw-zeeland",
}
_CRE = {n: re.compile(r"\b(?:%s)\b" % p, re.I) for n, p in COUNTRIES.items()}
ISO = {"FR": "France", "GB": "United Kingdom", "UK": "United Kingdom", "IE": "Ireland", "DE": "Germany",
       "NL": "Netherlands", "BE": "Belgium", "CH": "Switzerland", "AT": "Austria", "IT": "Italy", "ES": "Spain",
       "PT": "Portugal", "DK": "Denmark", "SE": "Sweden", "NO": "Norway", "FI": "Finland", "PL": "Poland",
       "GR": "Greece", "HR": "Croatia", "TR": "Turkey", "MT": "Malta", "US": "United States", "CA": "Canada",
       "AU": "Australia", "NZ": "New Zealand"}
TLD = {k.lower(): v for k, v in ISO.items() if k not in ("GB", "UK")} | {"uk": "United Kingdom"}
LOC = re.compile(r"\b(?:item location|located in|standort|localisation|ubicazione|ubicación|locatie|country|pays|land|paese|lieu)\b\s*[:\-–]?\s*(.{0,80})"
                 r"|\blocation\s*:\s*(.{0,80})", re.I | re.S)
MAX_FETCH = 8  # listing pages opened per run to look for a location

def country_in(text):
    best = None
    for name, rx in _CRE.items():
        ms = list(rx.finditer(text))
        if ms and (best is None or (-len(ms), ms[0].start()) < best[0]):
            best = ((-len(ms), ms[0].start()), name)
    return best[1] if best else ""

def tld_country(url):
    return TLD.get(urlparse(url).netloc.rsplit(".", 1)[-1].lower(), "")

def page_country(url):
    """Best effort: many sites block this, in which case we return nothing."""
    try:
        r = requests.get(url, headers=HEADERS, timeout=12)
        if r.status_code != 200 or "html" not in r.headers.get("content-type", ""):
            return ""
    except requests.RequestException:
        return ""
    html = r.text[:400000]
    m = re.search(r'"addressCountry"\s*:\s*(?:\{[^}]*"name"\s*:\s*)?"([^"]{2,40})"', html)
    if m:
        v = m.group(1).strip()
        c = ISO.get(v.upper()) or country_in(v)
        if c:
            return c
    text = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", html, flags=re.S | re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    for m in LOC.finditer(text):
        c = country_in(m.group(1) or m.group(2) or "")
        if c:
            return c
    return ""

def search(q):
    try:
        r = requests.get("https://api.search.brave.com/res/v1/web/search",
                         params={"q": q, "count": 20},
                         headers={"Accept": "application/json", "X-Subscription-Token": BRAVE_KEY},
                         timeout=20)
        if r.status_code != 200:
            print(f"  ! {r.status_code} {r.text[:150]}", file=sys.stderr)
            return
        for res in r.json().get("web", {}).get("results", []):
            title = re.sub(r"<[^>]+>", "", res.get("title", ""))
            desc = re.sub(r"<[^>]+>", "", res.get("description", ""))
            url = res.get("url", "")
            if is_match(f"{title} {desc} {url}"):
                m = PRICE.search(desc)
                yield (urlparse(url).netloc.removeprefix("www."), title, url,
                       m.group(0).strip() if m else "", f"{title}. {desc}")
    except (requests.RequestException, ValueError) as e:
        print(f"  ! {e.__class__.__name__}", file=sys.stderr)

def main():
    try:
        data = json.load(open(OUT, encoding="utf-8"))
    except (OSError, ValueError):
        data = {"items": []}
    items = {i["url"]: i for i in data["items"]}
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    new, fetched = [], [0]

    def handle(results):
        for source, title, link, price, text in results:
            link = link.split("#")[0]
            it = items.get(link)
            if it is None:
                it = items[link] = dict(url=link, title=title, source=source, price=price, first_seen=now, last_seen=now)
                new.append(it)
            it["last_seen"] = now
            if price:
                it["price"] = price
            mk = detect_mk(text)
            if mk:
                it["mk"] = mk
            country = country_in(text)
            if country:
                it["country"], it["country_basis"] = country, "text"
            elif not it.get("country") or it.get("country_basis") == "domain":
                if fetched[0] < MAX_FETCH and not it.get("page_checked"):
                    fetched[0] += 1; it["page_checked"] = True; time.sleep(1)
                    pc = page_country(link)
                    if pc:
                        it["country"], it["country_basis"] = pc, "page"
                if not it.get("country") and tld_country(link):
                    it["country"], it["country_basis"] = tld_country(link), "domain"

    if not BRAVE_KEY:
        sys.exit("Set the BRAVE_API_KEY environment variable (repo secret on GitHub).")
    for q in QUERIES:
        print("Search:", q); handle(search(q)); time.sleep(DELAY)

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump({"updated": now, "items": sorted(items.values(), key=lambda i: i["first_seen"], reverse=True)},
              open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"{len(new)} new, {len(items)} total")
    if new and NTFY_TOPIC:
        body = "\n".join(f"[{i['source']}] {i['title']} {i.get('mk', '')} {i.get('country', '')} {i['price']}\n{i['url']}" for i in new)
        try:
            requests.post(f"https://ntfy.sh/{NTFY_TOPIC}", data=body.encode(), headers={"Title": f"{len(new)} new F24 listing(s)"}, timeout=15)
        except requests.RequestException:
            pass

if __name__ == "__main__":
    main()
