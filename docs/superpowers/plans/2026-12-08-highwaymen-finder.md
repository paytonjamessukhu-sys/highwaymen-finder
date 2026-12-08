# Highwaymen Finder Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A daily job that finds Florida Highwaymen paintings for sale and a static site (direction E) that shows them.

**Architecture:** A Python package (`finder/`) reads each source into one listing shape, classifies and merges with yesterday's data, and writes JSON into `site/data/`. The site is one static page that reads that JSON. A GitHub Actions schedule runs the job and commits the data.

**Tech Stack:** Python 3.11+ standard library only (urllib, json, re, smtplib), pytest; plain HTML/CSS/JS.

**Spec:** `docs/superpowers/specs/2026-12-08-highwaymen-finder-design.md`

## Global Constraints

- Never read any page more than once a day; each listing page is opened once, ever.
- Never work around bot protection. A refused source is reported as failed.
- "Style of", buying and wanted listings are dropped and only counted.
- Prints are kept and flagged.
- No invented listings in `site/data/`.
- Secrets only from environment variables: `EBAY_APP_ID`, `EBAY_CERT_ID`, `GMAIL_USER`, `GMAIL_APP_PASSWORD`, `DAD_EMAIL`.
- Standard library only at runtime.

## Review Focus

- A source returns an error or a bot wall: the run continues, the source shows failed, and none of its listings are marked gone.
- A listing with no price or price "$0"/"$1": stored with price null, never used in value estimates.
- A title naming a surname shared by several artists ("Newton") without a first name: artist is "Newton (which one unknown)", never a guess.
- A listing photo that fails to load on the site: dotted placeholder, layout intact.
- First ever run (no previous data): everything is new, nothing is "gone", no value estimates.

## Files

| File | Responsibility |
|---|---|
| `finder/artists.py` | the 26 artists; `match_artist(text) -> str | None` |
| `finder/classify.py` | `classify(title, body, query_kind) -> dict(group, artist, flags, reason)` |
| `finder/sources/craigslist.py` | `parse_search(html, region)`, `parse_listing(html)`, `sweep(fetch, known_ids)` |
| `finder/sources/ebay.py` | `sweep(env, fetch)`; reports `needs_key` without credentials |
| `finder/store.py` | `merge(old, found, today, ok_sources)` with first/last seen, price history, gone |
| `finder/value.py` | `estimate(artist, listings) -> dict | None` (needs 5 priced, non-print listings) |
| `finder/briefing.py` | `briefing(listings, status, today) -> list[str]` |
| `finder/notify.py` | morning email, skipped without credentials |
| `finder/run.py` | the daily job; writes `site/data/listings.json`, `status.json` |
| `site/index.html`, `site/style.css`, `site/app.js`, `site/towns.js` | direction E page |
| `.github/workflows/sweep.yml` | daily schedule, tests, commit data |

## Tasks

- [ ] 1. Artists and classification, with tests on real titles from the 2026-12-08 test sweep.
- [ ] 2. Craigslist parsing against saved real pages; sweep with injected fetch.
- [ ] 3. Store merge: new, seen again, price change, gone, failed-source protection.
- [ ] 4. Value estimate and briefing.
- [ ] 5. eBay lane (token, search, Florida check), tested with canned responses; live test waits for the key.
- [ ] 6. Daily job and first real sweep.
- [ ] 7. Site, checked in a browser against real data.
- [ ] 8. Schedule, email step, README with the owner's setup steps.

Second phase (not in this plan): photo reading, auction calendar via email alerts, EstateSales.net.
