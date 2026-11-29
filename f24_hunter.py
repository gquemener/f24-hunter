#!/usr/bin/env python3
"""Crawl the web and boat sites for Farrier/Corsair F24 trimarans; write docs/results.json."""
import json, os, re, sys, time
from datetime import datetime, timezone
from urllib.parse import quote_plus, urljoin, urlparse, parse_qs, unquote

import requests
from bs4 import BeautifulSoup

NTFY_TOPIC = os.environ.get("NTFY_TOPIC", "")
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "docs", "results.json")
HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
           "Accept-Language": "en,fr;q=0.8,de;q=0.6"}
DELAY = 3

MODEL = re.compile(r"\b(corsair|farrier)\s*(f[\s\-]?)?24\b|\bf[\s\-]?24\b", re.I)
CONTEXT = re.compile(r"corsair|farrier|trimaran|multihull|dragonfly", re.I)
NOISE = re.compile(r"\b(f-?24[a-z]|fiat|ferrari|f-?24\s*(gb|ram|hz))\b", re.I)
PRICE = re.compile(r"(?:€|EUR|\$|£|USD|GBP)\s?[\d.,\s]{3,9}|[\d.,\s]{3,9}\s?(?:€|EUR|\$|£)")
is_match = lambda t: bool(MODEL.search(t) and CONTEXT.search(t) and not NOISE.search(t))

WEB_QUERIES = ["Farrier Corsair F24 for sale", "Corsair F-24 trimaran for sale",
    "Farrier F24 trimaran à vendre", "trimaran Corsair F24 occasion",
    "Corsair F24 Trimaran zu verkaufen", "Corsair F24 trimarano in vendita",
    "Corsair F24 trimaran te koop"]
# If a site returns nothing, run a search by hand and copy its URL pattern here.
SITES = {
    "Boat24": "https://www.boat24.com/en/sailboats/?q={q}",
    "ApolloDuck": "https://www.apolloduck.com/boats.phtml?keywords={q}",
    "YachtWorld": "https://www.yachtworld.com/boats-for-sale/?keyword={q}",
    "Boatshop24": "https://www.boatshop24.com/boats-for-sale/?q={q}",
    "eBay.fr": "https://www.ebay.fr/sch/i.html?_nkw={q}",
    "eBay.com": "https://www.ebay.com/sch/i.html?_nkw={q}",
    "eBay.co.uk": "https://www.ebay.co.uk/sch/i.html?_nkw={q}",
    "Annonces-Bateau": "https://www.annonces-bateau.com/recherche/?q={q}",
}
SITE_QUERY = "corsair f24"

def fetch(url):
    try:
        r = requests.get(url, headers=HEADERS, timeout=20)
        if r.status_code == 200:
            return r.text
        print(f"  ! {r.status_code} {url}", file=sys.stderr)
    except requests.RequestException as e:
        print(f"  ! {e.__class__.__name__} {url}", file=sys.stderr)

def search_web(q):
    html = fetch("https://html.duckduckgo.com/html/?q=" + quote_plus(q))
    for res in BeautifulSoup(html or "", "html.parser").select(".result"):
        a = res.select_one("a.result__a")
        if not a:
            continue
        href = a.get("href", "")
        if "uddg=" in href:
            href = unquote(parse_qs(urlparse(href).query).get("uddg", [href])[0])
        text = res.get_text(" ", strip=True)
        if is_match(text):
            m = PRICE.search(text)
            yield "Web", a.get_text(strip=True), href, m.group(0).strip() if m else ""

def search_site(name, tpl):
    url = tpl.format(q=quote_plus(SITE_QUERY))
    seen = set()
    for a in BeautifulSoup(fetch(url) or "", "html.parser").find_all("a", href=True):
        card = a.find_parent(["li", "article", "div"]) or a
        text = (a.get_text(" ", strip=True) + " " + card.get_text(" ", strip=True))[:600]
        link = urljoin(url, a["href"])
        if link not in seen and is_match(text):
            seen.add(link)
            m = PRICE.search(text)
            yield name, a.get_text(" ", strip=True)[:120] or "(no title)", link, m.group(0).strip() if m else ""

def main():
    try:
        data = json.load(open(OUT, encoding="utf-8"))
    except (OSError, ValueError):
        data = {"items": []}
    items = {i["url"]: i for i in data["items"]}
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    new = []

    def handle(results):
        for source, title, link, price in results:
            link = link.split("#")[0]
            if link in items:
                items[link]["last_seen"] = now
                items[link]["price"] = price or items[link].get("price", "")
            else:
                items[link] = dict(url=link, title=title, source=source, price=price, first_seen=now, last_seen=now)
                new.append(items[link])

    for q in WEB_QUERIES:
        print("Web:", q); handle(search_web(q)); time.sleep(DELAY)
    for name, tpl in SITES.items():
        print("Site:", name); handle(search_site(name, tpl)); time.sleep(DELAY)

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump({"updated": now, "items": sorted(items.values(), key=lambda i: i["first_seen"], reverse=True)},
              open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"{len(new)} new, {len(items)} total")
    if new and NTFY_TOPIC:
        body = "\n".join(f"[{i['source']}] {i['title']} {i['price']}\n{i['url']}" for i in new)
        try:
            requests.post(f"https://ntfy.sh/{NTFY_TOPIC}", data=body.encode(), headers={"Title": f"{len(new)} new F24 listing(s)"}, timeout=15)
        except requests.RequestException:
            pass

if __name__ == "__main__":
    main()
