# F24 watch

Free, self-updating dashboard for Farrier / Corsair F24 and F27 listings. Every link is checked before it is listed: sold or dead ads are hidden, and ads on sites that block automated checks (YachtWorld, Boat24, Leboncoin, Apollo Duck...) are tagged "unverified".

1. Create a GitHub repo and push these files.
2. Settings > Pages > Deploy from branch > `main`, folder `/docs`.
3. Actions tab > "Hunt for F24s" > Run workflow (then it runs twice a day).
4. Get a Brave Search API key (https://brave.com/search/api/, monthly free credit, card required) and add it as repo secret `BRAVE_API_KEY`.
5. Optional phone alerts: install ntfy, pick a private topic name, add it as repo secret `NTFY_TOPIC`.

Dashboard: https://YOUR-USER.github.io/YOUR-REPO/
Cost: free (public repo). Edit `QUERIES` in `f24_hunter.py` to add sites or languages.
