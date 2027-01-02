# Folding trimaran watch

Free, self-updating dashboard for folding trimaran listings, with a chart of asking prices in euros over time for every model (choose a brand to zoom in):

- Farrier / Corsair F22, F24, F25, F27, F28, F31, F32
- Corsair 750, 760, 880, 970
- Dragonfly 25, 28, 32, 800, 920, 1000
- Astus 20.5, 22, 22.5, 24
- Tricat 20, 22, 23.5, 25, 30

Listings come from Brave searches and from sites read directly: Scanboat, Yachting Address, HISWA and Jongh Nautic. Every link is checked before it is listed: sold or dead ads are hidden, and ads on sites that block automated checks (YachtWorld, Boat24, Leboncoin, Apollo Duck...) are tagged "unverified".

1. Create a GitHub repo and push these files.
2. Settings > Pages > Deploy from branch > `main`, folder `/docs`.
3. Actions tab > "Hunt for foldable trimarans" > Run workflow, to test it by hand. For automatic runs, see "Scheduling" below.
4. Get a Brave Search API key (https://brave.com/search/api/, monthly free credit, card required) and add it as repo secret `BRAVE_API_KEY`.
5. Optional phone alerts: install ntfy, pick a private topic name, add it as repo secret `NTFY_TOPIC`. For a high priority alert on the models in `DREAM_MODELS`, also add your highest prices as repo secrets, in whole numbers: `MAX_EU_EUR` (euros, boats in the EU) and `MAX_IMPORT_GBP` (pounds, UK and other non-EU countries).
6. Optional failure alerts: create a check on [healthchecks.io](https://healthchecks.io) and add its ping URL as repo secret `HEALTHCHECK_URL`. Each run reports success or failure, and a run that never starts is noticed too. Set the check's period to the longest gap between two runs, with an hour of grace.

Dashboard: https://YOUR-USER.github.io/YOUR-REPO/
Cost: free (public repo). Edit `ROTATING` (Brave searches) or `PAGES` (sites read directly) in `f24_hunter.py` to add sites or languages. Each run makes 15 Brave searches: the Farrier ones every time, the others in turn. The first time a search or page is read, its ads are listed without a phone alert.

## Scheduling

GitHub's own `schedule` trigger can start hours late, so runs are triggered by [cron-job.org](https://cron-job.org) through the GitHub API.

1. Create a [fine-grained token](https://github.com/settings/personal-access-tokens/new) limited to this repo, with the repository permission Actions: Read and write.
2. On cron-job.org, create a job with your schedule and these advanced settings:
   - URL: `https://api.github.com/repos/YOUR-USER/YOUR-REPO/actions/workflows/hunt.yml/dispatches`
   - Method: `POST`
   - Headers: `Authorization: Bearer YOUR-TOKEN`, `Accept: application/vnd.github+json`, `Content-Type: application/json`
   - Body: `{"ref":"main"}`
3. Renew the token before it expires, otherwise the runs stop.
