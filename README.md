# F24 watch

Free, self-updating dashboard for Farrier / Corsair F24 listings.

1. Create a GitHub repo and push these files.
2. Settings > Pages > Deploy from branch > `main`, folder `/docs`.
3. Actions tab > "Hunt for F24s" > Run workflow (then it runs every 4 hours).
4. Optional phone alerts: install ntfy, pick a private topic name, add it as repo secret `NTFY_TOPIC`.

Dashboard: https://YOUR-USER.github.io/YOUR-REPO/
Cost: free (public repo). If a site returns nothing, fix its URL in `SITES` in `f24_hunter.py`.
