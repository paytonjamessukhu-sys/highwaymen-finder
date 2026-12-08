# Highwaymen Finder: design

Date: 2026-12-08. Status: awaiting approval.

## Intent

A personal website, a gift for the owner's dad, who loves Florida Highwaymen paintings and wants to **buy** them. Every morning it finds Highwaymen paintings for sale in Florida and shows them on one page, so he sees new ones before other buyers do. Florida first; national later.

## Goals

- Find as many publicly listed Highwaymen paintings for sale in Florida as can be reached reliably.
- Show them on a site that feels alive and looks like direction E (below), on a phone and on a computer.
- Make new finds obvious: what appeared since yesterday.
- Keep junk out: "buying"/"wanted" ads and "Highwaymen style" look-alikes never appear as finds; prints are shown but labelled as prints.
- Run by itself every day at no cost.

## Non-goals (first version)

- Fair-value pricing ("is this a deal?") and "is it real?" scoring. Both are second-phase ideas; the first version only labels prints and look-alikes from the listing's own words.
- Auction-house sites that block automated reading (LiveAuctioneers, HiBid, Invaluable). Second phase, through their saved-search email alerts landing in the owner's Gmail.
- Facebook Marketplace. Not reachable.
- Anything outside Florida.
- Accounts, logins, or a database server.

## Anti-goals

- Never get around a site's bot protection, and never read any page more than once a day. (My call: after the search pages, the finder may open each surviving listing's own page once, to get town, photo and full wording. It never re-opens a listing it has already read.)
- Never show a "style of" or unattributed painting as a named artist's work.
- Never show example or invented listings on the real site. An empty state is honest; fake data is not.

## What we learned from testing (2026-12-08, from a cloud machine)

| Source | Result |
|---|---|
| Craigslist, 17 Florida regions, search "highwaymen" | Works with a plain page request. 49 unique listings; 16 were buying/wanted/style-of; 4 were real named-artist listings (Al Black $2,500 Jensen Beach, Sam Newton $5,000 Jensen Beach, James Gibson $4,500 Melbourne, Robert Butler lithograph $320 Port St. Lucie). One dealer's generic ad repeats in every region. |
| eBay search pages | Blocked (403). Not pursued. |
| eBay official Browse API | Reachable; needs a free developer key (App ID + Cert ID), which the owner is getting. |
| EstateSales.net Florida page | Loads; keyword search not yet confirmed. |
| LiveAuctioneers, HiBid, Etsy | Bot walls. |

## Approaches considered

1. **Scrape every site directly.** Fastest updates, but the big auction sites block it and it breaks often.
2. **Alerts inbox only.** Saved searches on each site email one inbox; a program reads the inbox. Robust, but slow and limited to what alerts send.
3. **Hybrid (chosen).** Official API for eBay, plain page reads for sites that allow them (Craigslist, estate sales), email alerts later for the sites that block. The owner chose this by saying "crack eBay first" and offering their Gmail for alerts.

## How it works

```
every morning (GitHub Actions, ~6am Eastern)
  -> read each source (Craigslist regions, eBay API, EstateSales.net if feasible)
  -> normalise into one listing shape
  -> filter and label (artist match, junk rules, print flag, Florida only)
  -> merge with yesterday's data (first seen, last seen, gone)
  -> write data/listings.json and data/status.json, commit
  -> site redeploys and shows the new data
  -> if anything is new, email Dad
```

### Sources (first version)

- **Craigslist:** every Florida region, search "highwaymen", one request per region, a pause between requests, once a day.
- **eBay Browse API:** both auctions and fixed-price listings (my call). Search "highwaymen painting" plus each artist name with "highwaymen", item location Florida. Key stored as a repository secret, never in code. Until the key exists this lane reports "needs key" and the rest still runs.
- **EstateSales.net:** include only if the builder confirms keyword search over Florida sales works with plain requests; otherwise it moves to second phase.

Each source is its own small module with the same output shape, so adding one later touches nothing else. A source that fails is reported in status and does not stop the run.

### A listing

`id` (source + source's own id), `source`, `url`, `title`, `artist` (matched name or none), `price`, `town`, `region`, `image_url` (linked from the source, not copied), `first_seen`, `last_seen`, `status` (live or gone), `flags` (print, multi-region ad). For eBay auctions also `auction_ends` and `current_bid`; `price` is then the current bid.

### Filter rules

- Keep a listing only if it says "highwaymen" or names one of the 26 Highwaymen artists (list kept in one data file).
- Drop entirely, never shown: buying/wanted ads; "style of", "in the style", "after". Checked on the title first, then on the listing's full text once its page is read. (My call.) Dropped listings are only counted, for the junk-filter tile.
- Flag as print, but keep: lithograph, giclee, print, poster, reproduction.
- Collapse the same ad posted in several regions into one.
- A listing with a named artist ranks above one without.

These rules are plain code with tests, built from the real pages saved during testing.

### The site (direction E)

Chosen from five mockups: https://claude.ai/artifact/2LhAAEXNSwCbTmBBQZuWun#artboard-Matrix. The mockup's source file is copied into the repository at `docs/mockups/direction-e.html` and is the reference for the look.

Warm tan-to-black backdrop, dark matte numbered tiles, dot-matrix type, white dots with one red accent, tiles that rise in on load, moving waveform and dotted ring. Tiles:

- Finder status (regions swept, listings read, named artists found, time of last sweep)
- New today (count, and a real week of daily counts once a week of data exists)
- Sources (each lane: online, failed, or needs key)
- Where they are (dotted Florida map with a dot per find)
- One tile per live listing: real photo, artist, title, price, town, link to the original listing, "new" mark, "print" label where flagged
- Asking prices (low to high of what's live)
- Junk filter (how many were tossed today)

Controls: filter by artist and by price; "Dad's list" to save favourites, remembered in his browser. Works at phone width. One plain web page with no framework, reading the two data files.

Listing photos come from the source sites. If a photo fails to load, the tile shows a dotted placeholder.

### The morning email

Part of the first version, built last. Sent only when a new listing with a named artist appears that is not flagged as a print (my call, to keep Dad's inbox quiet); everything else is on the site. It contains each new painting's photo, artist, price, town and link, plus a link to the site. Sent from the owner's Gmail using a Gmail app password stored as a repository secret.

## Constraints

- Free to run: GitHub Actions for the schedule, free static hosting for the site.
- New private GitHub repository `highwaymen-finder` in the owner's account (not the `nfl-gm` repo).
- Secrets (eBay key, Gmail app password) live only in repository secrets.
- Python for the finder, plain HTML/CSS/JS for the site (my calls; the owner left the how to me).

## Calls I made that the owner should check

- The site lives at a public but unlisted web address: anyone with the link can see it, nobody will stumble on it, Dad needs no login.
- "Style of" listings are dropped, not shown with a label.
- The email goes out only for new named-artist originals.
- eBay auctions are included alongside fixed-price listings.
- The finder may open each promising listing's page once.
- Python for the finder; one plain web page for the site.

## Left to the builder

- Hosting choice between Cloudflare Pages and GitHub Pages, whichever serves a private repo's site for free with least setup.
- Whether Craigslist answers GitHub's machines the way it answered the test machine. If it refuses them, say so rather than work around it; fallback is running the sweep from a scheduled cloud session.
- EstateSales.net feasibility.
- The exact list of the 26 artists, from a reliable source.
- Exact eBay query set and how to stay well under the daily call limit.

## Needed from the owner

- Yes to creating the `highwaymen-finder` repository.
- eBay developer keys (through the secure form, not chat).
- Dad's email address, and a Gmail app password, when the email step is built.

## Additions chosen by the owner (2026-12-08)

The owner picked six improvements. Where each lands:

**In the first version**

- **Wider search (idea 2).** Besides "highwaymen", search misspellings and vague phrasings ("highway men", "hiwaymen", initials such as "H. Newton" and "A. Hair", "Florida landscape Upson board", "old Florida painting signed"). Listings found only by a vague phrase are shown in a separate "maybe" group until something confirms them, so they never dilute the confirmed finds.
- **Price memory and market value (idea 4).** From day one, record every listing's asking price, each price change, and the day it disappears. Once an artist has enough history, show an estimated market value beside the asking price, with how many past listings it rests on. Until then the tile says "not enough history yet". A disappeared listing is treated as "probably sold near the last asking price", and the site says the estimate is built from asking prices, not confirmed sale prices.
- **Seller memory (idea 8), as far as sources allow.** eBay names its sellers, so each eBay seller gets a record: how many listings, how many were tossed as look-alikes, and a mark the owner can set (trusted or muted). Craigslist hides sellers, so there the finder only recognises the same ad text repeated.
- **Morning briefing (idea 10).** A short written summary at the top of the site and the email ("Two new today. The Sam Newton in Jensen Beach dropped $500."). Built from the data by fixed sentence patterns, with no AI model, so it costs nothing and cannot invent anything.

**Second phase**

- **Reading the photos (idea 1).** Check each new listing's photos for a signature, the board and the frame, to catch real paintings listed under vague titles and to feed the "maybe" group. This needs a vision model; the model choice is open (see below).
- **Auction calendar (idea 5).** Upcoming Florida auctions with Highwaymen lots. Depends on the auction sites that block automated reading, so it arrives with the email-alerts lane.

**Open: which model reads the photos.** Training our own is not practical yet: it needs hundreds of labelled examples of real and fake, which we do not have. The price memory, the junk filter's decisions and Dad's saves will slowly become that training set. Until then the choices are a small paid model called only on new listings, or a free open model run inside the daily job, which is slower and noticeably worse at reading painted signatures.
