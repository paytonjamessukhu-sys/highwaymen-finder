# Highwaymen Finder

Every morning it looks for Florida Highwaymen paintings for sale, Florida first, and shows them on one page:
a live map with a pin for each painting, upcoming auctions and shows, and the listings below.

- `finder/` reads the sources ("lanes"), tosses junk, remembers prices, and writes `site/data/`.
- `site/` is the page itself (plain HTML, CSS and JavaScript). Serve that folder as a static site.
- `.github/workflows/sweep.yml` runs the sweep every morning and commits the new data.
- `.github/workflows/fast.yml` checks eBay every hour, 7am to 11pm Eastern, and pushes a hot find to Dad's phone (it writes nothing back).

## Run it

```
python -m pytest -q        # tests
python -m finder.run       # one sweep (a few minutes; it waits between requests to each site)
python -m http.server -d site 8000   # then open http://localhost:8000
```

Run the sweep at most once a day.

## What it reads

| Lane | How | Requests a day | Needs |
|---|---|---|---|
| `craigslist` | one statewide search per query (all 20 Florida sites), then each new promising ad's page once, ever | 4 + new ads | nothing (see the note below) |
| `ebay` | eBay's official Browse API, five kinds of search (below): auctions too, every US listing kept and labelled | about 8 API calls, 12 at most | `EBAY_APP_ID`, `EBAY_CERT_ID` |
| `floridahighwaymen` | floridahighwaymenpaintings.com's list of current eBay Highwaymen listings (about 166) | 1 | nothing |
| `dealers` | the for-sale pages of four Highwaymen galleries (Highwaymen Art Specialists, Antiques & Art Highwaymen Gallery, Highwaymen.com, Florida Highwaymen Artwork); sold pieces skipped | 5 | nothing |
| `chairish` | Chairish's newest product sitemaps, then each new Highwaymen product page once | 4 + new matches (at most 10) | nothing (see the note below) |
| `events` | the Highwaymen events calendar (auctions, shows, sales) and the Fort Pierce Heritage Trail festival page | 1, plus 1 on Mondays | nothing |
| `alerts` | alert emails in the finder's own Gmail: the honest way into sites that forbid or block automated reading | IMAP only | `GMAIL_USER`, `GMAIL_APP_PASSWORD` |

The eBay searches go past what a person typing "highwaymen" into eBay sees:

| Kind | What it catches |
|---|---|
| `newest` | new listings for the Highwaymen words and each artist's name, newest first, up to 400 per search |
| `ending` | auctions ending in the next 48 hours, so a cheap one can be bid on before it closes |
| `description` | listings that say "Highwaymen" only in the description, not the title |
| `charity` | paintings listed by eight Florida Goodwills (by their charity ids, no keyword): sellers who often don't know what they have. Kept only with enough Highwaymen tells |
| `pickup` | Florida landscape paintings for local pickup within 75 miles of Fort Pierce: cheap, not shipped, and easy to miss |

Switch any lane off with the repository variable `SOURCES_OFF` (comma-separated lane names, e.g. `craigslist,chairish`).

The map uses OpenFreeMap's vector tiles (OpenStreetMap data, free, no key) drawn by MapLibre (vendored in `site/vendor/`).
Places come from the US Census town and zip lists bundled in `finder/data/`, so placing a listing makes no requests.

### How the finder behaves on other people's sites (`finder/fetch.py`)

- It says who it is on every request: `highwaymen-finder/1.0 (personal art search, one visit a day)`.
- It reads robots.txt first and never asks for a path it disallows. It honours Crawl-delay and waits at least 2.5 s between requests to one site.
- The moment a site answers 401, 403 or 429, or shows a bot check, it stops asking that site for the day. It never retries around a block, never changes its name, and never uses a headless browser or proxy.
- Sites whose terms or robots.txt forbid automated reading, or that wall honest clients (Facebook, Nextdoor, OfferUp, Mercari, 1stDibs, Artsy, LiveAuctioneers, Invaluable, HiBid, AuctionZip, Proxibid, EstateSales.NET), are only ever read through their own alert emails.

**Craigslist note.** Craigslist's robots.txt allows these pages, but its terms of use forbid automated reading. The lane is gentle (4 searches a day), but if you would rather stay strictly inside the terms, set `SOURCES_OFF=craigslist` and use Craigslist's saved-search alerts instead. Craigslist alert emails carry the same ids, so nothing is lost but the exact map pin.

**Chairish note.** Chairish's terms could not be read from a script (its help site is behind a bot check). Skim them once; switch the lane off if they forbid it.

## What a painting usually sells for

`finder/value.py` puts a typical price on each listing from real sale results, not asking prices
(`finder/data/realized_prices.json`: The Highwaymen Collector's 2025 auction averages and Revere Auctions'
medians, checked by hand on 2026-12-08; see its `_about` and `_caveats`). Where an artist has no sale
results, the page says so and falls back to what other listings ask.

Each listing is then marked:

- **under market**: asking at most 75% of the typical price; **bargain**: at most 50%
- **underbid**: an auction ending within 24 hours whose current bid is at most half the typical price
- **marked down**, **relisted** (the same painting back under a new listing), **listed a long time** (30 days or more: worth an offer)

The page has a BEST DEALS view (underbid auctions first, then the biggest gap), and the morning email leads with them.

**This is not a valuation of the painting.** The typical price is one figure per artist. Size, subject, surface,
condition and whether the painting is genuine are not counted, and they can move a painting's worth several times
over. A deal flag means "cheap for this artist, worth a close look". The page says so under the deals strip, in each
painting's details and in "About this sweep", and the morning email says so whenever it lists a deal.
A deal is a reason to look, not proof: size, condition and whether it's genuine still decide the price.

## The hourly check

`python -m finder.fast` asks eBay only for the newest listings and the auctions ending soon (6 API calls),
values them the same way, and pushes only:

- a Buy It Now or Best Offer listing from the last hour at 75% of the typical price or less, or
- an underbid auction ending soon.

Pushes go through ntfy (the free ntfy app on Dad's phone, subscribed to the `NTFY_TOPIC` topic) or, if that
is not set, an email from the finder's Gmail. At most 5 a run. It keeps no state: the windows are tied to the
scheduled times, so each find is pushed about once.

Photo matching (spotting the same painting relisted with a new title) was tried and dropped: on 12 realistic
look-alike pairs it called 5 different paintings the same one.

## What the page never shows

The page is public, so before anything is published (`finder/scrub.py`):

- phone numbers, email addresses, street addresses and ZIP codes are taken out of titles, snippets and sellers
  (the standard ways of writing them; event venues' and galleries' own street addresses stay);
- a seller is shown only as a business, gallery, shop or venue name, never a bare personal name;
- a map pin from a seller's own location is rounded to about a kilometre;
- the alerts lane reads only machine-sent alerts straight from a site that pass Gmail's DMARC check: never a
  forward, a reply, or a person writing from a site's domain.

## Health checks

Each lane reports its state every morning: online, failed, blocked, `layout_changed` (the page came back but no longer looks the way the reader expects), quiet (found nothing on a day it usually finds things), needs setup, or off. The briefing and the ticker on the page say when a lane needs attention; `site/data/status.json` keeps two weeks of history per lane and how many requests went to each site.

A listing seen by two lanes (an eBay painting on the aggregator site and in the eBay API) is one listing. A lane's first day is marked as backlog, not news, so turning on a new lane does not flood the morning email.

## Setup

Repository Settings > Secrets and variables > Actions.

| Secret | For |
|---|---|
| `GMAIL_USER`, `GMAIL_APP_PASSWORD` | the finder's own Gmail: sends the morning email and reads the alert emails. Use a new Gmail account made for the finder, not a personal one. Turn on 2-step verification, then make an app password. |
| `DAD_EMAIL` | where the morning email goes |
| `NTFY_TOPIC` | optional: the hourly check's phone pushes. Pick a long random name (anyone who knows it can read it), install the ntfy app, subscribe to it |
| `EBAY_APP_ID`, `EBAY_CERT_ID` | eBay lane: free Production keyset from developer.ebay.com. The keyset stays disabled until the Marketplace Account Deletion step is done (subscribe an endpoint or apply for the exemption). The finder stores no eBay user names. |

Variables: `SITE_URL` (the site's address, used in the email), `SOURCES_OFF` (optional).

### Alerts to sign up for (all free, all sent to the finder's Gmail)

| Site | What to save |
|---|---|
| LiveAuctioneers | saved search `highwaymen`; follow Manor Auctions (Vero Beach), Florida Highwaymen Auctions (Davie), Auction Wallstreet, A-1 Auction, Burchard Galleries, Andrew Auctions |
| Invaluable | keyword alert `highwaymen`; artist alerts for Harold Newton, Alfred Hair, Al Black, Mary Ann Carroll, James Gibson, Sam Newton |
| HiBid, Proxibid, AuctionZip, Lot-Art | saved search `highwaymen`, daily email |
| EstateSales.NET | Treasure Tracker / saved search `highwaymen` |
| eBay | saved search `highwaymen painting`, email on |
| Craigslist | saved search `highwaymen|highwayman|"highway men"` with alerts ticked (only if the Craigslist lane is off) |
| ShopGoodwill | Personal Shopper (saved search) `highwaymen`, plus `florida landscape oil`, email on: Goodwill's own auction site, where unknowing donations land |
| Google Alerts | `"highwaymen" painting`, `"harold newton" painting`, `"alfred hair"`, as-it-happens, to **Dad's own email**: they point at news stories and blogs, not listings, so the finder does not read them |
| Florida auction houses | follow or join the email list of Manor Auctions, Rennick Auction Company, Florida Highwaymen Auctions, Vero Beach Auction, Circle Auction, Amero Auctions, Abington Auction Gallery, Burchard Galleries |
| Chairish, 1stDibs, Artsy | saved search `highwaymen` / follow the artist pages, email notifications on |

Alerts must go **straight** to the finder's Gmail. Forwarded alerts are never read: a forward mixes a family
member's own words (where they live, when they can pick up, names) with the alert, and the page is public.
To send the finder something you found, set up the site's alert instead. Gmail's own automatic forwarding
(Settings > Forwarding) is fine, because it passes the site's email on unchanged.

The alert formats have not been seen yet. Once real alerts arrive in the finder's inbox, the parsers in
`finder/alert_formats.py` can be pinned to them (several link and photo shapes are still guesses).

Hosting: GitHub Pages, free for a public repository. `.github/workflows/pages.yml` publishes the `site` folder after every morning sweep and on any push that changes it. Turn it on once: Settings → Pages → Source: GitHub Actions. Any other static host (Cloudflare Pages or similar) works too: point it at `site`, no build step.

## Not yet proven

- The eBay lane has only been tested with canned responses, never against the live API.
- The alert parsers have only been tested with made-up emails shaped like the real ones.
- The email has never been sent for real.
- The hourly check and its phone pushes have never run for real.
- The four dealer pages and the events calendar were read live once; their layouts may change.
- The scheduled job has never run on GitHub. The other lanes answered a cloud machine during development; whether they answer GitHub's machines is unknown.

## Marking sellers

`site/data/seller_marks.json`: `{"trusted": ["name"], "muted": ["name"]}`. Muted sellers' listings are tossed.

Design: `docs/superpowers/specs/`. Plan: `docs/superpowers/plans/`. Look: `docs/mockups/direction-e.html`.
