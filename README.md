# Farrier watch

Free, self-updating dashboard for Farrier / Corsair listings from F22 to F32 (F22, F24, F25, F27, F28, F31, F32), with a chart of asking prices in euros over time. Every link is checked before it is listed: sold or dead ads are hidden, and ads on sites that block automated checks (YachtWorld, Boat24, Leboncoin, Apollo Duck...) are tagged "unverified".

1. Create a GitHub repo and push these files.
2. Settings > Pages > Deploy from branch > `main`, folder `/docs`.
3. Actions tab > "Hunt for Farriers" > Run workflow, to test it by hand. For automatic runs, see "Scheduling" below.
4. Get a Brave Search API key (https://brave.com/search/api/, monthly free credit, card required) and add it as repo secret `BRAVE_API_KEY`.
5. Optional phone alerts: install ntfy, pick a private topic name, add it as repo secret `NTFY_TOPIC`.

Dashboard: https://YOUR-USER.github.io/YOUR-REPO/
Cost: free (public repo). Edit `QUERIES` in `f24_hunter.py` to add sites or languages.

## Scheduling

GitHub's own `schedule` trigger can start hours late, so runs are triggered by [cron-job.org](https://cron-job.org) through the GitHub API.

1. Create a [fine-grained token](https://github.com/settings/personal-access-tokens/new) limited to this repo, with the repository permission Actions: Read and write.
2. On cron-job.org, create a job with your schedule and these advanced settings:
   - URL: `https://api.github.com/repos/YOUR-USER/YOUR-REPO/actions/workflows/hunt.yml/dispatches`
   - Method: `POST`
   - Headers: `Authorization: Bearer YOUR-TOKEN`, `Accept: application/vnd.github+json`, `Content-Type: application/json`
   - Body: `{"ref":"main"}`
3. Renew the token before it expires, otherwise the runs stop.
