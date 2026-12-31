# sportscar-db

## Deploy workflow (Vercel, Hobby plan)

Hobby limits Functions Storage to 10 GB per rolling 30 days, and every deployment counts, so deployments are restricted.

- Only two branches build on Vercel: `master` (production) and `preview` (preview). Every other branch is skipped by `ignoreCommand` in [vercel.json](vercel.json).
- Work happens on feature branches and is not deployed.
- To check a change on Vercel, merge or push the feature branch to `preview`: `git push origin <feature-branch>:preview`. The preview URL is `https://sportscar-db-git-preview-nexopel.vercel.app`.
- After checking, open a PR to `master`. Merging to `master` deploys production.
- Keep only one live deployment per environment. After a deploy, prune old ones with `scripts/vercel_prune.sh` (keeps the current production deployment and the newest preview, deletes the rest). It uses `--safe`, so a deployment that still carries a branch alias must be removed by hand with `npx vercel remove <url>`.
- Keep the function bundle small: see [.vercelignore](.vercelignore). Do not add large files (DBs, models, logs, dumps) to the deployed tree.

## Database migrations

- Migrations live in `init_db()` in [db.py](db.py). It does **not** run on Vercel: apply new ones to production by hand before (or right after) the deploy that needs them: `DB_BACKEND=d1 python -c "from db import init_db; init_db()"`. A deploy that queries a new column without this returns a 500.

## D1 read budget (free plan)

- D1 allows 5 million rows read per day. Past that, every read fails until midnight UTC (01:00 Polish time) and the app returns 500s. This happened on 2026-11-12.
- Do audits, page checks, screenshots and exploratory SQL on a local copy, never on production: `DB_BACKEND=d1 python scripts/maintenance/export_d1.py` (about as many reads as the DB has rows), then work with `DB_BACKEND=sqlite` and `db.DB_PATH` pointing at `local_copy.db`.
- Every response carries `X-D1-Rows-Read`, and requests reading 20k+ rows log `[d1] N rows read: METHOD /path` (Vercel logs). Check new pages and endpoints with it.
- Avoid queries that scan big tables (`listing_observations`, `pending_listings`) per request or per scraper run: check `EXPLAIN QUERY PLAN` for `SCAN`, and an `OR` in a join condition (it stops index use).

## Performance notes

- Production reads Cloudflare D1 over HTTP (each query is a round trip). D1 runs in EEUR, so the function is pinned to `fra1` in [vercel.json](vercel.json); keep them close together.
- Keep pages as a fast shell and load data sections via `/api/...` endpoints (see the dashboard), and avoid sequential queries in a route.

## Review MCP server

- [scripts/review_mcp.py](scripts/review_mcp.py) (registered in [.mcp.json](.mcp.json)) lets Claude review /plates cards with their photos, run CEPiK lookups and decide origin conflicts. It runs locally on the database `.env` points at (`DB_BACKEND=d1` is production), through the same functions as the screens. Needs `.venv/bin/pip install -r requirements-mcp.txt`.
- Statistics tools (`list_models`, `model_stats`, `find_outliers`, `recent_accepted`, `compare_car`, in [scripts/market_stats.py](scripts/market_stats.py)) help judge which ads are suspicious. They read a local copy of the database (`local_copy.db`, or `STATS_COPY_PATH`), never production; `refresh_stats_copy` makes a fresh one (one export, about 2% of the daily D1 reads) and only on the user's request. Their findings are suspicions: read the ad before calling anything an error.
- Its write tools (approve, reject, CEPiK lookup, date, origin, import country, damage, "Dane sprawdzone", merging cars, changing a VIN, "not the same car", closing a review note) change production. The user is the verifier: propose changes in batches with the evidence, and make each one only after the user has approved it.

## Pull requests

- Titles, descriptions and commit messages are in English (the app's UI stays Polish).
- One PR per batch of work, with a commit per item; add follow-ups to the open PR.
- A PR that adds a migration says so under "Deploy". Run the migration right after the merge, whoever merges: until then the pages that use it return 500.
