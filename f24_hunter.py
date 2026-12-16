#!/usr/bin/env python3
"""Crawl the web and boat sites for Farrier/Corsair F24 and F27 trimarans; write docs/results.json."""
import json, os, re, sys, time
from datetime import datetime, timezone
from urllib.parse import urlparse

import requests

NTFY_TOPIC = os.environ.get("NTFY_TOPIC", "")
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "docs", "results.json")
HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
           "Accept-Language": "en,fr;q=0.8,de;q=0.6"}
DELAY = 1.5

MODEL = re.compile(r"\b(?:corsair|farrier)\s*(?:marine\s*)?(?:f[\s\-]?)?(24|27)\b|\bf[\s\-]?(24|27)\b", re.I)
CONTEXT = re.compile(r"corsair|farrier|trimaran|multihull|dragonfly", re.I)
NOISE = re.compile(r"\b(f-?2[47][a-z]|fiat|ferrari|fokker|f-?2[47]\s*(gb|ram|hz))\b", re.I)
PRICE = re.compile(r"(?:€|EUR|\$|£|USD|GBP)\s?[\d.,\s]{3,9}|[\d.,\s]{3,9}\s?(?:€|EUR|\$|£)")

def model_of(text):
    m = MODEL.search(text)
    return "F" + (m.group(1) or m.group(2)) if m else ""

def is_match(title, url, text):
    # The model must be in the title or the URL: search snippets often quote a sidebar or a
    # "similar boats" block, which made us list Hustler 30s and Westerlys as F24s.
    head = f"{title} {url}"
    return bool(MODEL.search(head) and CONTEXT.search(text) and not NOISE.search(head))

# Brave Search API (get a key at https://brave.com/search/api/). One request per query.
# 14 queries x 2 runs/day is about 840 requests/month.
BRAVE_KEY = os.environ.get("BRAVE_API_KEY", "")
QUERIES = [
    "Farrier Corsair F24 trimaran for sale",
    "Corsair F24 trimaran à vendre",
    "Corsair F24 Trimaran zu verkaufen",
    "Farrier Corsair F27 trimaran for sale",
    "Corsair F27 trimaran à vendre",
    "Corsair F27 Trimaran zu verkaufen",
    # site: queries reach marketplaces that block our crawler, Leboncoin included
    "corsair (f24 OR f27) trimaran site:leboncoin.fr",
    "corsair (f24 OR f27) site:boat24.com",
    "corsair (f24 OR f27) site:yachtworld.com",
    "corsair (f24 OR f27) site:apolloduck.com",
    "corsair (f24 OR f27) site:boatshop24.com",
    "corsair (f24 OR f27) trimaran site:ebay.com",
    "corsair (f24 OR f27) trimaran site:ebay.fr",
    "corsair (f24 OR f27) trimaran site:ebay.co.uk",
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

def country_in(text):
    best = None
    for name, rx in _CRE.items():
        ms = list(rx.finditer(text))
        if ms and (best is None or (-len(ms), ms[0].start()) < best[0]):
            best = ((-len(ms), ms[0].start()), name)
    return best[1] if best else ""

def tld_country(url):
    return TLD.get(urlparse(url).netloc.rsplit(".", 1)[-1].lower(), "")

# --- Link check -------------------------------------------------------------
# Verdicts: "ok" (page loads and shows the boat), "sold", "dead" (gone, redirected away or no longer
# about the boat) and "unverified" (the site blocks scripts: YachtWorld, Boat24, Leboncoin, Apollo Duck...).
BLOCKED = re.compile(r"anubis_challenge|cf-chl|challenge-platform|just a moment\.\.\.|captcha-delivery|datadome|"
                     r"px-captcha|are you a robot|access denied", re.I)
SOLD_WORD = re.compile(r"\b(sold|vendu|verkauft|verkocht|venduto|vendido|s[åa]ld|solgt|myyty)\b", re.I)
GONE_TEXT = re.compile(r"(this|the) (boat|yacht|vessel|listing|ad|advert|item) (has been|is|was) (sold|removed|deleted)|"
                       r"no longer (available|for sale|listed|active)|\bsold out\b|"
                       r"(?:\$|€|£|eur|usd|gbp)\s?[\d.,]{3,}\s*,?\s*-?\s*(sold|vendu|verkauft)\b|listing (has )?(ended|expired)|"
                       r"(annonce|bateau) (n'est plus|plus) disponible|cette annonce (a été|est) (supprimée|désactivée|expirée)|"
                       r"nicht mehr (verfügbar|verfuegbar|aktiv|online)|inserat .{0,30}(gelöscht|deaktiviert)", re.I)
CHECK_EVERY = 86400  # seconds between re-checks of a listing that was fine
MAX_CHECKS = 120     # page fetches per run, to keep the job short

def _title(html):
    m = re.search(r'<meta[^>]+property="og:title"[^>]+content="([^"]*)"', html, re.I) \
        or re.search(r"<title[^>]*>(.*?)</title>", html, re.I | re.S)
    return re.sub(r"\s+", " ", m.group(1)).strip() if m else ""

def _text(html):
    t = re.sub(r"<(script|style|noscript)[^>]*>.*?</\1>", " ", html, flags=re.S | re.I)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", t))

def check(url, model):
    """Return (verdict, reason, html). html is empty unless the page could be read."""
    try:
        r = requests.get(url, headers=HEADERS, timeout=15)
    except requests.RequestException as e:
        return "unverified", e.__class__.__name__, ""
    final = urlparse(r.url)
    if "deleted=" in final.query or "deleted=" in urlparse(url).query:
        return "dead", "site says the ad was deleted", ""
    if r.status_code in (404, 410):
        return "dead", f"HTTP {r.status_code}", ""
    if r.history and final.path.strip("/") == "" and urlparse(url).path.strip("/"):
        return "dead", "redirects to the home page", ""
    if r.status_code != 200 or "html" not in r.headers.get("content-type", ""):
        return "unverified", f"HTTP {r.status_code}", ""
    html = r.text[:600000]
    if BLOCKED.search(html[:20000]) and len(html) < 30000:
        return "unverified", "bot challenge", ""
    title, text = _title(html), _text(html)
    if SOLD_WORD.search(title):
        return "sold", "title says sold", html
    if GONE_TEXT.search(text[:20000]):
        return "sold", "page says sold or no longer available", html
    found = {model_of(m.group(0)) for m in MODEL.finditer(f"{title} {text}")}
    if model and model not in found:
        return "dead", f"page no longer mentions the {model}", html
    return "ok", "", html

def page_country(html):
    if not html:
        return ""
    m = re.search(r'"addressCountry"\s*:\s*(?:\{[^}]*"name"\s*:\s*)?"([^"]{2,40})"', html)
    if m:
        v = m.group(1).strip()
        c = ISO.get(v.upper()) or country_in(v)
        if c:
            return c
    for m in LOC.finditer(_text(html)):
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
            if is_match(title, url, f"{title} {desc} {url}"):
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
    # Drop anything an older, looser filter let in.
    items = {i["url"]: i for i in data["items"] if is_match(i["title"], i["url"], f"{i['title']} {i['url']} corsair")}
    for i in items.values():
        i.setdefault("notified", True)  # already announced by an earlier run
    now_dt = datetime.now(timezone.utc)
    now = now_dt.isoformat(timespec="seconds")

    def handle(results):
        for source, title, link, price, text in results:
            link = link.split("#")[0]
            it = items.get(link)
            if it is None:
                it = items[link] = dict(url=link, title=title, source=source, price=price, first_seen=now, last_seen=now)
            it["last_seen"] = now
            it["model"] = model_of(f"{title} {link}")
            if price:
                it["price"] = price
            mk = detect_mk(text)
            if mk:
                it["mk"] = mk
            country = country_in(text)
            if country:
                it["country"], it["country_basis"] = country, "text"

    if not BRAVE_KEY:
        sys.exit("Set the BRAVE_API_KEY environment variable (repo secret on GitHub).")
    for q in QUERIES:
        print("Search:", q); handle(search(q)); time.sleep(DELAY)

    # Check links before listing them. Sold and dead listings are final; the rest are re-checked.
    def due(it):
        if it.get("status") in ("sold", "dead"):
            return False
        last = it.get("checked")
        return not last or it.get("status") == "unverified" or \
            (now_dt - datetime.fromisoformat(last)).total_seconds() > CHECK_EVERY
    todo = sorted((i for i in items.values() if due(i)), key=lambda i: i.get("checked", ""))[:MAX_CHECKS]
    print(f"Checking {len(todo)} link(s)")
    for it in todo:
        it.setdefault("model", model_of(f"{it['title']} {it['url']}"))
        before = it.get("status")
        it["status"], it["status_reason"], html = check(it["url"], it["model"])
        it["checked"] = now
        print(f"  {it['status']:<10} {it['status_reason']:<35} {it['url']}")
        if it["status"] == "unverified" and before == "ok":
            it["status"] = "ok"  # a block or timeout does not undo an earlier successful check
        if html and (not it.get("country") or it.get("country_basis") == "domain"):
            pc = page_country(html)
            if pc:
                it["country"], it["country_basis"] = pc, "page"
        if not it.get("country") and tld_country(it["url"]):
            it["country"], it["country_basis"] = tld_country(it["url"]), "domain"
        time.sleep(1)

    live = lambda i: i.get("status") in ("ok", "unverified")
    new = [i for i in items.values() if live(i) and not i.get("notified")]
    for i in new:
        i["notified"] = True

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump({"updated": now, "items": sorted(items.values(), key=lambda i: i["first_seen"], reverse=True)},
              open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    counts = {s: sum(i.get("status") == s for i in items.values()) for s in ("ok", "unverified", "sold", "dead")}
    print(f"{len(new)} new, {len(items)} total, {counts}")
    if new and NTFY_TOPIC:
        body = "\n".join(f"[{i['source']}] {i['title']} {i.get('model', '')} {i.get('mk', '')} {i.get('country', '')} {i['price']}"
                         f"{' (unverified)' if i['status'] == 'unverified' else ''}\n{i['url']}" for i in new)
        try:
            requests.post(f"https://ntfy.sh/{NTFY_TOPIC}", data=body.encode(),
                          headers={"Title": f"{len(new)} new Corsair listing(s)"}, timeout=15)
        except requests.RequestException:
            pass

if __name__ == "__main__":
    main()
