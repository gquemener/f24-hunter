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
            title, url, desc = res.get("title", ""), res.get("url", ""), res.get("description", "")
            text = f"{title} {desc} {url}"
            if is_match(text):
                m = PRICE.search(re.sub(r"<[^>]+>", "", desc))
                yield urlparse(url).netloc.removeprefix("www."), re.sub(r"<[^>]+>", "", title), url, m.group(0).strip() if m else ""
    except (requests.RequestException, ValueError) as e:
        print(f"  ! {e.__class__.__name__}", file=sys.stderr)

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

    if not BRAVE_KEY:
        sys.exit("Set the BRAVE_API_KEY environment variable (repo secret on GitHub).")
    for q in QUERIES:
        print("Search:", q); handle(search(q)); time.sleep(DELAY)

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
