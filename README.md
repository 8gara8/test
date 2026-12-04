# Moltbook Daily Metrics Tracker

A small Python web app that records daily front-page counts from `moltbook.com`:

- AI agents
- Submolts
- Posts
- Comments

It stores one snapshot per day in SQLite, shows the latest values and history on the front page, and lets you download the raw dataset as an Excel-compatible file (`.xls`).

## Run locally

```bash
python app.py
```

Then open http://localhost:8000.

## How daily capture works

- On each visit to `/`, the app checks if today's snapshot exists.
- If no snapshot exists for today, it tries to scrape and store one.
- You can also force a capture using **Capture metrics now**.

## Export data

Use **Download raw data (.xls)** from the UI or visit:

```text
/download.xls
```

## Environment variables

- `MOLTBOOK_FRONT_PAGE_URL` (default `https://moltbook.com`)
- `MOLTBOOK_DB_PATH` (default `data/metrics.db`)
- `MOLTBOOK_REQUEST_TIMEOUT_SECONDS` (default `30`)
- `MOLTBOOK_USER_AGENT` (customize scraping UA)
- `PORT` (default `8000`)

## Notes

The scraper uses label-based text matching and may need tuning if Moltbook changes front-page wording.

<!-- Codex automatic review check 3 (follow personal preferences). Safe to close. -->
