#!/usr/bin/env python3
"""Crawl the web and boat sites for folding trimarans: Farrier/Corsair, Dragonfly, Astus and Tricat.

Writes docs/results.json (listings) and docs/history.json (daily asking prices per model, in euros).
"""
import html as htmllib, json, os, re, statistics, sys, time
from datetime import datetime, timezone
from urllib.parse import urljoin, urlparse

import requests

NTFY_TOPIC = os.environ.get("NTFY_TOPIC", "")
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "docs", "results.json")
HISTORY = os.path.join(os.path.dirname(OUT), "history.json")
HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
           "Accept-Language": "en,fr;q=0.8,de;q=0.6"}
DELAY = 1.5

# Corsair sold the same boats without the F ("Corsair 28"). Suffixes are variants: F-25C, F-31R, F-32SR...
_SUF = r"(?:[\s\-]?(?:SR|RX|AX|CC|UC|1D|R|C|A)|ft)?\b"
_F = "22|24|25|27|28|31|32"
_END = r"(?![.,]?\d)\b"  # "Astus 22" must not match "Astus 22.1"
MODEL = re.compile("|".join([
    rf"\b(?:corsair|farrier)[\s\-_]*(?:marine[\s\-_]*)?(?:f[\s\-]?)?(?P<f1>{_F}){_SUF}",
    rf"\bf[\s\-]?(?P<f2>{_F}){_SUF}",
    # Corsair's later boats: Sprint 750, Dash 750, C760, Cruze 970...
    rf"\b(?:corsair[\s\-_]*(?:marine[\s\-_]*)?(?:(?:sprint|dash|cruze)[\s\-_]*|c[\s\-]?)?|(?:sprint|dash|cruze)[\s\-_]*)(?P<corsair>750|760|880|970)(?:XL)?{_END}",
    rf"\b(?:dragonfly|quorning)[\s\-_]*(?:boats[\s\-_]*)?(?:df[\s\-_]*)?(?P<dragonfly>25|28|32|800|920|1000)(?:SW)?{_END}",
    # Half sizes are written 22.5, 22,5, 22-5 (in URLs) or 225
    rf"\bastus[\s\-_/]*(?:boats?[\s\-_/]*)?(?P<astus>20[.,\-]?5|22[.,\-]?5|22|24){_END}",
    rf"\btricat[\s\-_/]*(?P<tricat>23[.,\-]?5|20|22|25|30){_END}",
]), re.I)
CONTEXT = re.compile(r"corsair|farrier|trimaran|multihull|dragonfly|quorning|astus|tricat", re.I)
# Fighter jets, cars, Chris-Craft Corsair motorboats and Corsair computer parts share these names.
NOISE = re.compile(r"\b(fiat|ferrari|fokker|bmw|raptor|lockheed|chris[\s\-]?craft|ddr\d?|monitor|keyboard|cables?|trampolines?|alimentation|power supply|psu|netzteil|"
                   r"\d+\s*(?:gb|hz|inch))\b", re.I)

def model_of(text):
    """"F24", "Corsair 750", "Dragonfly 28", "Astus 22.5"... or "". docs/index.html lists the same names."""
    m = MODEL.search(text)
    if not m:
        return ""
    kind, num = m.lastgroup, m.group(m.lastgroup)
    if kind in ("f1", "f2"):
        return "F" + num
    if kind in ("astus", "tricat"):
        num = re.sub(r"^(\d\d)[.,\-]?5$", r"\1.5", num)
    return f"{kind.capitalize()} {num}"

# --- Prices -----------------------------------------------------------------
# No space in A$ or CA$: "F-25A $25,000" and "Ventura CA $54,900" are US dollars.
_CUR = r"(?:US\s?\$|(?<![\w\-])(?:AU?|CA?|NZ)\$|€|\$|£|\b(?:EUR|USD|GBP|AUD|CAD|NZD|CHF|SEK|NOK|DKK)\b)"
_AMOUNT = r"(?<![\d.,])(?:\d{1,3}(?:[ .,'\u00a0\u202f]\d{3})+|\d{4,6})(?:[.,]\d{2})?(?!\d)"
PRICE = re.compile(rf"(?P<c1>{_CUR})\s?(?P<a1>{_AMOUNT})|(?P<a2>{_AMOUNT})\s?(?P<c2>{_CUR})(?!\s?\d)", re.I)
PRICE_RANGE = (5_000, 400_000)  # anything else is a year, a deposit, a spare part or another boat
# Both are 1980s-2000s boats asking about 15,000 to 45,000 euros. Above this, the search snippet most likely
# quoted another boat, and with so few ads one such price ruins the chart. The ad itself stays listed.
CHART_MAX_EUR = {"F24": 60_000, "F27": 80_000}
DOLLAR = {"Australia": "AUD", "Canada": "CAD", "New Zealand": "NZD"}

def parse_price(text, country=""):
    """Return (text, amount, currency) for the first plausible boat price, or None."""
    for m in PRICE.finditer(text or ""):
        raw = m.group("a1") or m.group("a2")
        amount = int(re.sub(r"\D", "", re.sub(r"[.,]\d{2}$", "", raw)))
        if not PRICE_RANGE[0] <= amount <= PRICE_RANGE[1]:
            continue
        c = re.sub(r"\s", "", m.group("c1") or m.group("c2")).upper()
        cur = {"€": "EUR", "£": "GBP", "$": DOLLAR.get(country, "USD"), "US$": "USD", "A$": "AUD", "AU$": "AUD",
               "C$": "CAD", "CA$": "CAD", "NZ$": "NZD"}.get(c, c)
        return m.group(0).strip(), amount, cur
    return None

def page_price(html):
    """Price from the page's structured data, only if the page is about a single price."""
    amounts = set(re.findall(r'"price"\s*:\s*"?(\d[\d.,]*)', html)) \
        | set(re.findall(r'<meta[^>]+(?:product|og):price:amount"[^>]+content="(\d[\d.,]*)"', html, re.I))
    curs = set(re.findall(r'"priceCurrency"\s*:\s*"([A-Z]{3})"', html)) \
        | set(re.findall(r'<meta[^>]+(?:product|og):price:currency"[^>]+content="([A-Z]{3})"', html, re.I))
    found = {p[1:] for a in amounts for c in curs if (p := parse_price(f"{c} {a}"))}
    if len(curs) != 1 or len(found) != 1:
        return ""
    amount, cur = found.pop()
    return f"{cur} {amount:,}"

def is_single_ad(url):
    """False for search, category, product and blog pages: we only want the page of one boat."""
    u = urlparse(url)
    if re.search(r"/(?:make|type|class|model)-|/(?:b|prod|products?|review|sold-boat)/|/20\d\d/\d\d/", u.path) \
            or re.search(r"\b(?:make|model|keyword|websearch|view_records|boatclasscode)=", u.query):
        return False
    if re.search(r"/(?:ck|catalog|technical-specifications)/", u.path) \
            or (u.netloc.endswith("leboncoin.fr") and not re.search(r"/(?:nautisme|bateaux?)/", u.path)):
        return False
    # Ads carry an id or a year, other than the model number: /corsair-880/ is a category. Small dealers use a bare name instead: /corsair-f24-mk1/
    return bool(re.search(r"\d{3}", MODEL.sub("", u.path)) or re.search(r"\bid=\d{2,}", u.query, re.I)
                or ("/" not in u.path.strip("/") and MODEL.search(u.path)))

def fetch_rates(fallback):
    """Units of each currency per euro (European Central Bank rates, no key needed)."""
    try:
        r = requests.get("https://api.frankfurter.dev/v1/latest", params={"base": "EUR"}, timeout=15)
        r.raise_for_status()
        return {**r.json()["rates"], "EUR": 1.0}
    except (requests.RequestException, ValueError, KeyError) as e:
        print(f"  ! exchange rates: {e.__class__.__name__}, using the last known ones", file=sys.stderr)
        return {**fallback, "EUR": 1.0}

def to_eur(item, rates):
    p = parse_price(item.get("price"), item.get("country", ""))
    return round(p[1] / rates[p[2]]) if p and rates.get(p[2]) else None

def daily_prices(items, day):
    """One row per model: median, lowest and highest asking price of the ads live that day."""
    by_model = {}
    for i in items:
        eur = i.get("price_eur")
        if eur and i.get("model") and eur <= CHART_MAX_EUR.get(i["model"], eur):
            # the same boat is often advertised on several sites at the same price
            by_model.setdefault(i["model"], set()).add(eur)
    return [{"date": day, "model": m, "n": len(v), "median": round(statistics.median(v)), "min": min(v), "max": max(v)}
            for m, v in sorted(by_model.items())]

def is_match(title, url, text):
    # The model must be in the title or the URL: search snippets often quote a sidebar or a
    # "similar boats" block, which made us list Hustler 30s and Westerlys as F24s.
    head = f"{title} {url}"
    return bool(is_single_ad(url) and MODEL.search(head) and CONTEXT.search(text) and not NOISE.search(head)
                and not GONE_TEXT.search(title))

# Brave Search API (get a key at https://brave.com/search/api/). One request per query.
# 15 queries x 2 runs/day is about 930 requests/month: more may exceed the free credit. So EVERY_RUN queries
# always run, and ROTATING ones share the remaining slots: with 23 of them, each runs every 3 runs or less.
BRAVE_KEY = os.environ.get("BRAVE_API_KEY", "")
QUERIES_PER_RUN = 15
MODELS = ["F22", "F24", "F25", "F27", "F28", "F31", "F32"]
_ANY = "(" + " OR ".join(MODELS) + ")"
_OTHERS = '(Dragonfly OR Astus OR Tricat OR "Corsair 750" OR "Corsair 760" OR "Corsair 880" OR "Corsair 970")'
_ALL = "(Corsair OR Farrier OR Dragonfly OR Astus OR Tricat)"
EVERY_RUN = [f"Farrier Corsair {m} trimaran for sale" for m in MODELS]
FARRIER_ROTATING = [
    f"trimaran Corsair Farrier {_ANY} à vendre",
    f"Corsair Farrier {_ANY} Trimaran zu verkaufen",
    # site: queries reach marketplaces that block our crawler, Leboncoin included
    f"corsair {_ANY} trimaran site:leboncoin.fr",
    f"corsair {_ANY} site:boat24.com",
    f"corsair {_ANY} site:yachtworld.com",
    f"corsair {_ANY} site:apolloduck.com",
    f"corsair {_ANY} site:boatshop24.com",
    f"corsair {_ANY} trimaran (site:ebay.com OR site:ebay.fr OR site:ebay.co.uk)",
]
ROTATING = FARRIER_ROTATING + [
    "Corsair (750 OR 760 OR 880 OR 970) trimaran for sale",
    "Quorning Dragonfly (25 OR 28 OR 32 OR 800 OR 920 OR 1000) trimaran for sale",
    "Astus (20.5 OR 22 OR 22.5 OR 24) trimaran occasion à vendre",
    "Tricat (20 OR 22 OR 23.5 OR 25 OR 30) trimaran occasion à vendre",
    f"{_OTHERS} trimaran site:leboncoin.fr",
    f"{_OTHERS} trimaran site:boat24.com",
    f"{_OTHERS} trimaran site:yachtworld.com",
    f"{_OTHERS} trimaran site:apolloduck.com",
    f"{_ALL} trimaran site:boats.com",
    # its own search only works through an API that robots.txt forbids
    f"{_ALL} trimaran site:yacht.de",
    f"{_ALL} trimaran site:theyachtmarket.com",
    f"{_ALL} trimaran site:yachtall.com",
    f"{_ALL} trimaran (site:boatshed.com OR site:rightboat.com)",
    f"{_ALL} trimaran (site:youboat.com OR site:annoncesbateau.com OR site:inautia.com)",
    f"{_ALL} trimaran site:multihulls-4sale.com",
]

def pick_queries(offset):
    """Queries for this run, and the offset to start from next time."""
    n = min(QUERIES_PER_RUN - len(EVERY_RUN), len(ROTATING))
    return (EVERY_RUN + [ROTATING[(offset + i) % len(ROTATING)] for i in range(n)], (offset + n) % len(ROTATING))

# Sites we read directly, which costs no Brave credit. Their robots.txt allows these pages (checked 2027-01-01).
_BRANDS = ["corsair", "farrier", "dragonfly", "astus", "tricat"]
PAGES = [f"https://www.scanboat.com/en/boats?SearchCriteria.BoatModelText={b}" for b in _BRANDS] \
    + [f"https://www.yachtingaddress.com/vente-bateaux?boat_name={b}" for b in _BRANDS] \
    + [f"https://www.hiswa.nl/kopen/tweedehands-boten/{t}-kopen?query={b}" for t in ("zeilboot", "catamaran") for b in _BRANDS] \
    + ["https://www.jongh-nautic.fr/p8-acheter.html"]  # the dealer's whole stock on one page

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

def page_ads(html, base):
    """Ads linked from a listing page, in the same shape as search()."""
    texts = {}
    for href, inner in re.findall(r'<a\b[^>]*\bhref="([^"]+)"[^>]*>(.*?)</a>', html, re.S | re.I):
        # Keep the parts apart, or "Dragonfly 28" + "129 000 €" reads as 28,129,000
        parts = [re.sub(r"\s+", " ", p).strip() for p in htmllib.unescape(re.sub(r"<[^>]+>", "\0", inner)).split("\0")]
        texts.setdefault(urljoin(base, htmllib.unescape(href)), []).extend(p for p in parts if p)
    for url, parts in texts.items():
        title = next((p for p in parts if MODEL.search(p)), "")
        text = " | ".join(parts).replace(" | €", " €")  # some sites put "160 000" and "€" in separate tags
        if title and urlparse(url).netloc == urlparse(base).netloc and is_match(title, url, f"{text} {url}"):
            p = parse_price(text, country_in(text))
            yield urlparse(url).netloc.removeprefix("www."), title, url, p[0] if p else "", text

def read_page(url):
    """List of ads, or None if the page could not be read."""
    try:
        r = requests.get(url, headers=HEADERS, timeout=20)
    except requests.RequestException as e:
        print(f"    ! {e.__class__.__name__}")
        return None
    if r.status_code != 200:
        print(f"    ! HTTP {r.status_code}")
        return None
    return list(page_ads(r.text, r.url))

def search(q):
    """List of ads, or None if the search failed."""
    try:
        r = requests.get("https://api.search.brave.com/res/v1/web/search",
                         params={"q": q, "count": 20},
                         headers={"Accept": "application/json", "X-Subscription-Token": BRAVE_KEY},
                         timeout=20)
        if r.status_code != 200:
            print(f"    ! {r.status_code} {r.text[:150]}")
            return None
        found = []
        for res in r.json().get("web", {}).get("results", []):
            title = re.sub(r"<[^>]+>", "", res.get("title", ""))
            desc = re.sub(r"<[^>]+>", "", res.get("description", ""))
            url = res.get("url", "")
            if is_match(title, url, f"{title} {desc} {url}"):
                # the title is about this boat, the description may quote others
                where = country_in(f"{title} {desc}")
                p = parse_price(title, where) or parse_price(desc, where)
                found.append((urlparse(url).netloc.removeprefix("www."), title, url,
                              p[0] if p else "", f"{title}. {desc}"))
        return found
    except (requests.RequestException, ValueError) as e:
        print(f"    ! {e.__class__.__name__}")
        return None

# --- Alerts -----------------------------------------------------------------
# Light enough to tow with a B96 licence, and folding afloat. They get a high priority alert when the price fits.
DREAM_MODELS = {"F24", "Tricat 25", "Dragonfly 800"}
# The budget stays out of this public repo: whole numbers, in repo secrets on GitHub. No budget, no such alert.
MAX_EU_EUR = int(os.environ.get("MAX_EU_EUR") or 0)
MAX_IMPORT_GBP = int(os.environ.get("MAX_IMPORT_GBP") or 0)  # UK and other non-EU countries: VAT and duty come on top
IMPORT = {"United Kingdom", "Switzerland", "Norway", "Turkey"}
TOO_FAR = {"United States", "Canada", "Australia", "New Zealand"}
CURRENCY_COUNTRY = {"GBP": "United Kingdom", "CHF": "Switzerland", "NOK": "Norway", "USD": "United States",
                    "CAD": "Canada", "AUD": "Australia", "NZD": "New Zealand", "EUR": "EU", "SEK": "EU", "DKK": "EU"}

def is_dream(it, rates):
    """A boat to call about right away. Without a price it still counts, if we know it is in Europe."""
    if not (MAX_EU_EUR and MAX_IMPORT_GBP):
        return False
    p = parse_price(it.get("price"), it.get("country", ""))
    where = it.get("country") or (CURRENCY_COUNTRY.get(p[2], "") if p else "")
    if it.get("model") not in DREAM_MODELS or not where or where in TOO_FAR:
        return False
    if not it.get("price_eur"):
        return True
    return it["price_eur"] <= (MAX_IMPORT_GBP / rates["GBP"] if where in IMPORT else MAX_EU_EUR)

def ad_key(url):
    """Same key for the several addresses a site gives one ad, thanks to the ad's number."""
    u = urlparse(url)
    ids = re.findall(r"\d{5,}", f"{u.path}?{u.query}")
    return (".".join(u.netloc.split(".")[-2:]), ids[-1]) if ids else url

def alert_line(i):
    facts = [i.get("model", ""), i.get("mk", ""), i.get("country", ""), i["price"] or "price on request"]
    if i["price"] and "€" not in i["price"] and "EUR" not in i["price"] and i.get("price_eur"):
        facts.append(f"(about {i['price_eur']:,} EUR)")
    if i["status"] == "unverified":
        facts.append("(unverified)")
    if i.get("model") == "Dragonfly 800" and not re.search(r"\bsw\b|swing", i["title"], re.I):
        facts.append("(check it is a Swing Wing)")
    return f"[{i['source']}] {i['title']}\n{' '.join(f for f in facts if f)}\n{i['url']}"

def notify(title, ads, priority):
    """Send one phone alert about these ads. True unless it failed."""
    if not ads or not NTFY_TOPIC:
        return True
    lines, size = [], 0
    for line in map(alert_line, ads):
        size += len(line.encode()) + 2
        if size > 3800:  # ntfy turns anything over 4096 bytes into an attachment
            lines.append(f"... and {len(ads) - len(lines)} more on the dashboard")
            break
        lines.append(line)
    headers = {"Title": title, "Priority": priority}
    if len(ads) == 1:
        headers["Click"] = ads[0]["url"]
    try:
        requests.post(f"https://ntfy.sh/{NTFY_TOPIC}", data="\n\n".join(lines).encode(), headers=headers,
                      timeout=15).raise_for_status()
        return True
    except (requests.RequestException, ValueError) as e:
        print(f"    ! alert not sent: {e.__class__.__name__}")  # not the message: it contains the topic
        return False

def main():
    # Show each line as it happens: output is buffered when it goes to a file or to GitHub Actions.
    sys.stdout.reconfigure(line_buffering=True)
    started = time.monotonic()

    def step(text):
        s = int(time.monotonic() - started)
        print(f"[{s // 60:02}:{s % 60:02}] {text}")

    try:
        data = json.load(open(OUT, encoding="utf-8"))
    except (OSError, ValueError):
        data = {"items": []}
    # Drop anything an older, looser filter let in.
    items = {i["url"]: i for i in data["items"] if is_match(i["title"], i["url"], f"{i['title']} {i['url']} corsair")}
    for i in items.values():
        i.setdefault("notified", True)  # already announced by an earlier run
        i["model"] = model_of(f"{i['title']} {i['url']}")
        p = (i.get("price_basis") != "page" and parse_price(i["title"])) or parse_price(i.get("price"))
        i["price"] = p[0] if p else ""  # earlier versions stored things like "27 $" or "1990 $"
    try:
        history = json.load(open(HISTORY, encoding="utf-8"))
    except (OSError, ValueError):
        history = {"rates": {}, "days": []}
    now_dt = datetime.now(timezone.utc)
    now = now_dt.isoformat(timespec="seconds")

    # The first time a query or page is read, its ads are recorded without an alert: they are not new, we
    # just were not looking there. Before this was tracked, only the Farrier queries existed.
    seeded = set(data.get("seeded", EVERY_RUN + FARRIER_ROTATING))

    def handle(key, results):
        if results is None:
            print("    failed, see the error above")
            return
        before = len(items)
        for source, title, link, price, text in results:
            link = link.split("#")[0]
            it = items.get(link)
            if it is None:
                it = items[link] = dict(url=link, title=title, source=source, price=price, first_seen=now, last_seen=now)
                if key not in seeded:
                    it["notified"] = True
            it["last_seen"] = now
            it["model"] = model_of(f"{title} {link}")
            if price and it.get("price_basis") != "page":
                it["price"] = price
            mk = detect_mk(text)
            if mk:
                it["mk"] = mk
            country = country_in(text)
            if country:
                it["country"], it["country_basis"] = country, "text"

        silent = "" if key in seeded else " (first read, no alert)"
        print(f"    {len(results)} ad(s), {len(items) - before} not seen before{silent}")
        for url in list(items)[before:]:
            print(f"    + {items[url]['model']:<14} {items[url]['price'] or 'no price':<14} {url}")
        seeded.add(key)

    if not BRAVE_KEY:
        sys.exit("Set the BRAVE_API_KEY environment variable (repo secret on GitHub).")
    queries, next_query = pick_queries(data.get("next_query", 0))
    step(f"{len(items)} known listing(s), {len(queries)} searches, {len(PAGES)} pages")
    failed = 0
    for n, q in enumerate(queries, 1):
        step(f"Search {n}/{len(queries)}: {q}")
        results = search(q)
        failed += results is None
        handle(q, results)
        time.sleep(DELAY)
    for n, url in enumerate(PAGES, 1):
        step(f"Page {n}/{len(PAGES)}: {url}"); handle(url, read_page(url)); time.sleep(DELAY)

    # Check links before listing them. Sold and dead listings are final; the rest are re-checked.
    def due(it):
        if it.get("status") in ("sold", "dead"):
            return False
        last = it.get("checked")
        return not last or it.get("status") == "unverified" or \
            (now_dt - datetime.fromisoformat(last)).total_seconds() > CHECK_EVERY
    todo = sorted((i for i in items.values() if due(i)), key=lambda i: i.get("checked", ""))[:MAX_CHECKS]
    step(f"Checking {len(todo)} link(s)")
    for n, it in enumerate(todo, 1):
        it.setdefault("model", model_of(f"{it['title']} {it['url']}"))
        before = it.get("status")
        it["status"], it["status_reason"], html = check(it["url"], it["model"])
        it["checked"] = now
        step(f"Link {n}/{len(todo)}: {it['status']:<10} {it['status_reason']:<35} {it['url']}")
        if it["status"] == "unverified" and before == "ok":
            it["status"] = "ok"  # a block or timeout does not undo an earlier successful check
        pp = page_price(html)
        if pp:
            it["price"], it["price_basis"] = pp, "page"
        if html and (not it.get("country") or it.get("country_basis") == "domain"):
            pc = page_country(html)
            if pc:
                it["country"], it["country_basis"] = pc, "page"
        if not it.get("country") and tld_country(it["url"]):
            it["country"], it["country_basis"] = tld_country(it["url"]), "domain"
        time.sleep(1)

    live = lambda i: i.get("status") in ("ok", "unverified")
    rates = fetch_rates(history["rates"])
    for i in items.values():
        i["price_eur"] = to_eur(i, rates)
    # An ad we cannot open only counts while searches still return it.
    fresh = lambda i: i["status"] == "ok" or (now_dt - datetime.fromisoformat(i["last_seen"])).days < 14
    day = now[:10]
    days = [d for d in history["days"] if d["date"] != day] + daily_prices([i for i in items.values() if live(i) and fresh(i)], day)

    # Dream boats are announced once each, even on a first read, and also when a price drop brings them in budget.
    told = {ad_key(u) for u, i in items.items() if i.get("dream_notified")}
    dreams = {}
    for i in items.values():
        if live(i) and fresh(i) and is_dream(i, rates) and ad_key(i["url"]) not in told:
            dreams.setdefault(ad_key(i["url"]), i)
    dreams = list(dreams.values())
    if not (MAX_EU_EUR and MAX_IMPORT_GBP):
        step("No dream boat alerts: MAX_EU_EUR and MAX_IMPORT_GBP are not set")
    for i in dreams:
        step(f"Dream boat: {i['model']} {i['price'] or 'no price'} {i.get('country', '')} {i['url']}")
    if notify(f"{len(dreams)} boat(s) to call about", dreams, "high"):
        for i in dreams:
            i["dream_notified"] = i["notified"] = True
    new = [i for i in items.values() if live(i) and not i.get("notified") and i not in dreams]
    if notify(f"{len(new)} new trimaran listing(s)", new, "default"):
        for i in new:
            i["notified"] = True

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump({"rates": rates, "days": days}, open(HISTORY, "w", encoding="utf-8"), indent=1)
    json.dump({"updated": now, "next_query": next_query, "seeded": sorted(seeded & {*EVERY_RUN, *ROTATING, *PAGES}),
               "items": sorted(items.values(), key=lambda i: i["first_seen"], reverse=True)},
              open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    counts = {s: sum(i.get("status") == s for i in items.values()) for s in ("ok", "unverified", "sold", "dead")}
    step(f"Done: {len(dreams)} dream boat(s), {len(new)} other new, {len(items)} total, {counts}")
    if failed == len(queries):  # after saving, so that ads found on the pages are kept
        sys.exit("Every Brave search failed: check the API key and its credit.")

if __name__ == "__main__":
    main()
