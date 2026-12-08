# Highwaymen Finder

Finds Florida Highwaymen paintings for sale in Florida every morning and shows them on one page.

- `finder/` reads the sources, tosses junk, remembers prices, and writes `site/data/`.
- `site/` is the page itself (plain HTML, CSS and JavaScript). Serve that folder as a static site.
- `.github/workflows/sweep.yml` runs the sweep every morning and commits the new data.

## Run it

```
python -m pytest -q        # tests
python -m finder.run       # one sweep (about 3 minutes; it pauses between pages)
python -m http.server -d site 8000   # then open http://localhost:8000
```

Run the sweep at most once a day. It never re-opens a listing page it has already read.

## Setup still needed (repository Settings > Secrets and variables > Actions)

| Secret | For |
|---|---|
| `EBAY_APP_ID`, `EBAY_CERT_ID` | the eBay lane (free key from developer.ebay.com, Production keyset) |
| `GMAIL_USER`, `GMAIL_APP_PASSWORD`, `DAD_EMAIL` | the morning email |

Variable `SITE_URL`: the site's address, used in the email.

Hosting: point any static host (Cloudflare Pages or similar) at the `site` folder, no build step.

## Not yet proven

- The eBay lane has only been tested with canned responses, never against the live API.
- The email has never been sent for real.
- The scheduled job has never run on GitHub. Craigslist answered a cloud machine during development; whether it answers GitHub's machines is unknown.

## Marking sellers

`site/data/seller_marks.json`: `{"trusted": ["name"], "muted": ["name"]}`. Muted sellers' listings are tossed.

Design: `docs/superpowers/specs/`. Plan: `docs/superpowers/plans/`. Look: `docs/mockups/direction-e.html`.
