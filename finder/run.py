"""The daily job: read every lane, sort the finds, remember them, write the site's data.

Run with:  python -m finder.run
Switch lanes off with SOURCES_OFF=craigslist,chairish (comma-separated lane names).
"""
import datetime
import json
import os
import pathlib

from . import geo, notify, scrub, twins
from .briefing import briefing
from .classify import classify
from .fetch import Fetcher
from .sources import Context, alerts, chairish, craigslist, dealers, ebay, events, floridahighwaymen
from .store import merge
from .size import read_size
from .value import all_values, live_bid, sized, value_of

DATA = pathlib.Path(__file__).resolve().parent.parent / "site" / "data"
# richest first: when two lanes report the same listing, the first one's details win
LANES = [ebay, floridahighwaymen, dealers, craigslist, chairish, events, alerts]
PUBLIC_FIELDS = ("id", "source", "url", "title", "artist", "group", "flags", "price", "price_history", "town",
                 "region", "image_url", "snippet", "seller", "first_seen", "last_seen", "status", "gone_on",
                 "auction_ends", "current_bid", "estimate_low", "estimate_high", "state", "lat", "lon", "geo",
                 "posted", "updated", "event_date",
                 "lanes", "photos", "postal_code", "pin_accuracy",
                 "value", "deal", "size", "same_as", "bids", "original_price", "relist_of", "buying")
HISTORY_DAYS = 14
QUIET_AFTER = 3  # a lane that usually finds this many items and finds none today is "quiet"
# deal rules (finder/value.py says where the typical price comes from)
UNDER_MARKET = 0.75     # price at or under 75% of what the artist usually sells for
BARGAIN = 0.5           # at or under half
UNDERBID = 0.5          # an auction ending within UNDERBID_HOURS whose current bid is at or under half
UNDERBID_HOURS = 24
LONG_LISTED_DAYS = 30   # a fixed-price or best-offer listing up this long: the seller may take an offer
LONG_LISTED_MAX_DEAL = 1.0  # ...but only worth saying when it asks no more than the artist usually sells for,
                            # or takes offers: a stale, overpriced listing is just overpriced
# flags this job works out afresh every day (the store keeps flags from earlier days, so stale ones must go)
DEAL_FLAGS = {"under_market", "bargain", "underbid", "long_listed"}


def _load(name, default):
    path = DATA / name
    return json.loads(path.read_text()) if path.exists() else default


def sort_finds(items, muted_sellers=()):
    """Classify raw items. Returns (kept listings, number tossed). Each kept listing's published fields
    (title, snippet, seller, town, postal code, link) are scrubbed (finder/scrub.py) before anything can
    publish them."""
    kept, tossed = [], 0
    for item in items:
        verdict = classify(item["title"], item.get("body", ""), item.get("query_kind", "direct"))
        if verdict["group"] == "junk" or (item.get("seller") and item["seller"] in muted_sellers):
            tossed += 1
            continue
        flags = sorted(set(item.get("flags", [])) | set(verdict["flags"]))
        listing = {key: value for key, value in item.items() if key not in ("body", "query_kind")}
        # the body is scrubbed before it is cut short: a number cut in half is no longer found
        snippet = item["snippet"] if "snippet" in item else scrub.snippet_of(item.get("body"))
        listing.update(group=verdict["group"], artist=verdict["artist"], flags=flags, snippet=snippet)
        kept.append(scrub.scrub_listing(listing))
    return kept, tossed


def read_lanes(ctx, lanes, off=()):
    """Run each lane; one lane failing never stops the others. Returns (items by id, stats by lane, dupes)."""
    by_id, sources, dupes = {}, {}, 0
    for lane in lanes:
        if lane.NAME in off:
            sources[lane.NAME] = {"state": "off", "read": 0}
            continue
        try:
            items, stats = lane.sweep(ctx)
        except Exception as error:  # a bug in one lane must not cost the day's other finds
            items, stats = [], {"state": "failed", "read": 0, "note": f"{type(error).__name__}: {error}"[:200]}
        sources[lane.NAME] = stats
        dupes += stats.get("dupes", 0)
        for item in items:
            first = by_id.get(item["id"])
            if first is None:
                by_id[item["id"]] = dict(item, lanes=[lane.NAME])
                continue
            dupes += 1  # the same listing through a second lane: fill in what the first lacked
            for key, value in item.items():
                if value not in (None, "", []) and first.get(key) in (None, "", []):
                    first[key] = value
            if "snippet" in item:  # a lane that says what may be published wins: never publish less carefully
                first["snippet"] = item["snippet"] if "snippet" not in first else min(first["snippet"], item["snippet"], key=len)
            first["lanes"] = sorted(set(first["lanes"]) | {lane.NAME})
    return by_id, sources, dupes


def check_health(sources, history, today):
    """Mark a lane "quiet" when it read fine but found nothing on a day it usually finds things, and
    keep the last HISTORY_DAYS days of each lane's state and count. Returns the new history."""
    new_history = {}
    for name, stats in sources.items():
        days = [day for day in history.get(name, []) if day.get("date") != today][-(HISTORY_DAYS - 1):]
        usual = sorted(day["read"] for day in days if day.get("state") == "online")[-5:]
        if stats.get("state") == "online" and stats.get("read", 0) == 0 and usual and usual[len(usual) // 2] >= QUIET_AFTER:
            stats["state"] = "quiet"
            stats["note"] = "found nothing today, which is unusual: its page may have changed"
        days.append({"date": today, "state": stats.get("state"), "read": stats.get("read", 0)})
        new_history[name] = days
    return new_history


def place(listing):
    """Give a listing map coordinates if it has none yet (see finder/geo.py for the order of preference)."""
    if listing.get("geo") in geo.PRECISION:
        return
    home = craigslist.REGION_HOME.get(listing.get("region") or "")
    # no default state: a listing from an unknown state is placed by its zip, never by a same-named
    # Florida town
    # a postal code that is not published (scrub.scrub_listing keeps it as _postal_code) still places it
    where = dict(listing, postal_code=listing.get("postal_code") or listing.get("_postal_code"))
    spot = geo.locate(where, state=listing.get("state") or "??", home=home)
    for key in ("lat", "lon", "geo"):
        listing.pop(key, None)
    if spot:
        listing.update(spot)
        if not listing.get("town") and spot["geo"] == "pin":
            listing["town"] = geo.nearest_town(spot["lat"], spot["lon"], listing.get("state") or "fl") or ""


def started_on(old, old_status):
    """The first day each lane was read normally. Listings a lane finds on its first good day were
    already for sale before we looked, so they are marked "backlog", not new."""
    started = dict(old_status.get("lanes_started") or {})
    for item in old.values():  # data from before this was recorded
        for lane in item.get("lanes") or [item.get("source")]:
            if lane and item.get("first_seen") and (lane not in started or item["first_seen"] < started[lane]):
                started[lane] = item["first_seen"]
    return started


def _when(stamp):
    """An ISO time ('2026-12-12T20:00:00.000Z') as an aware UTC datetime, or None."""
    try:
        moment = datetime.datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=datetime.timezone.utc)


def is_auction(listing):
    buying = listing.get("buying")
    return "auction" in buying if buying else bool(listing.get("auction_ends"))


def eligible(listing):
    """Only confirmed, named originals are ever valued or flagged as deals."""
    artist, flags = listing.get("artist"), listing.get("flags") or []
    return (listing.get("group") == "confirmed" and bool(artist) and "unknown" not in artist
            and "print" not in flags and "event" not in flags)


def appraise(listings, today, now, seed=None, size_rows=None):
    """Give each confirmed, named original its "value" and (against real sales only) its "deal", and
    work out the flags under_market, bargain, underbid, long_listed and markdown. Changes listings in place."""
    known, values = list(listings), {}
    for listing in known:
        listing.pop("value", None)
        listing.pop("deal", None)
        listing.pop("size", None)
        flags = set(listing.get("flags") or []) - DEAL_FLAGS
        listing["flags"] = sorted(flags)
        size = read_size(listing.get("title"), listing.get("snippet"))
        if size and "event" not in flags:
            listing["size"] = size
        if not eligible(listing):
            continue
        if listing["artist"] not in values:
            values[listing["artist"]] = value_of(listing["artist"], known, seed)
        value = sized(values[listing["artist"]], listing["artist"], size, size_rows)
        if value:
            listing["value"] = {key: value[key] for key in ("typical", "basis", "n", "source", "artist_typical",
                                                            "size", "bucket", "size_basis") if key in value}
        live, auction, price = listing.get("status") == "live", is_auction(listing), listing.get("price")
        sales = value and value["basis"] == "sales" and value["typical"] > 0
        if sales and price and not auction:  # a live auction's bid is not its price yet: see underbid
            listing["deal"] = round(price / value["typical"], 2)
            if live and listing["deal"] <= UNDER_MARKET:
                flags.add("under_market")
            if live and listing["deal"] <= BARGAIN:
                flags.add("bargain")
        ends, bid = _when(listing.get("auction_ends")), live_bid(listing)
        if (sales and live and auction and ends and bid is not None
                and datetime.timedelta(0) < ends - now <= datetime.timedelta(hours=UNDERBID_HOURS)
                and bid <= UNDERBID * value["typical"]):
            flags.add("underbid")
        if listing.get("original_price") is not None:
            if price and listing["original_price"] > price:
                flags.add("markdown")
            else:
                flags.discard("markdown")
        buying = listing.get("buying") or []
        fixed = ("fixed" in buying or "best_offer" in buying) if buying else not auction
        try:
            age = (datetime.date.fromisoformat(today) - datetime.date.fromisoformat(listing.get("posted") or "")).days
        except ValueError:
            age = -1
        worth_an_offer = "best_offer" in buying or (listing.get("deal") is not None
                                                    and listing["deal"] <= LONG_LISTED_MAX_DEAL)
        if live and fixed and not auction and age >= LONG_LISTED_DAYS and worth_an_offer:
            flags.add("long_listed")
        listing["flags"] = sorted(flags)


def _hot(listing):
    return bool({"bargain", "underbid"} & set(listing.get("flags") or []))


def run(today=None, env=os.environ, fetch=None, lanes=None, now=None):
    today = today or datetime.date.today().isoformat()
    now = now or datetime.datetime.now(datetime.timezone.utc)
    DATA.mkdir(parents=True, exist_ok=True)
    old = {item["id"]: item for item in _load("listings.json", {"listings": []})["listings"]}
    old_status = _load("status.json", {})
    marks = _load("seller_marks.json", {"trusted": [], "muted": []})
    fetch = fetch or Fetcher()
    lanes = LANES if lanes is None else lanes
    off = {name.strip() for name in (env.get("SOURCES_OFF") or "").split(",") if name.strip()}

    memory = json.loads(json.dumps(old_status.get("lane_memory") or {}))
    raw, sources, dupes = read_lanes(Context(fetch=fetch, env=env, today=today, old=old, memory=memory), lanes, off)
    history = check_health(sources, old_status.get("history") or {}, today)
    started = started_on(old, old_status)
    first_day = {name for name, info in sources.items() if info["state"] == "online" and name not in started}
    good = {name for name, info in sources.items() if info["state"] == "online"}
    for name in good:
        started.setdefault(name, today)
    confirming = {lane.NAME for lane in lanes if getattr(lane, "CONFIRMS_ABSENCE", True)} & good

    kept, tossed = sort_finds(raw.values(), set(marks.get("muted", [])))
    for item in kept:
        if item["id"] not in old and all(started.get(lane) == today for lane in item["lanes"]):
            item["flags"] = sorted(set(item["flags"]) | {"backlog"})
    merged = merge(old, kept, today, confirming)
    for key, listing in merged.items():
        scrub.scrub_listing(listing)  # stored listings too: one kept from before the scrubber must not slip out
        place(listing)
        # a lane that reports markdowns (it says how the item is sold) and no longer reports one: the
        # seller took the markdown off, so yesterday's original price must not linger
        if key in raw and "buying" in raw[key] and "original_price" not in raw[key]:
            listing.pop("original_price", None)
            if "markdown" not in (raw[key].get("flags") or []):
                listing["flags"] = [flag for flag in listing.get("flags") or [] if flag != "markdown"]
    appraise(merged.values(), today, now)
    twins.link(merged.values())
    # live first, confirmed first, today's news first, bargains and underbid auctions first,
    # Florida first, then dearest first
    listings = sorted(merged.values(), key=lambda item: (
        item["status"] != "live", item.get("group") != "confirmed",
        item.get("first_seen", "") != today or "backlog" in item.get("flags", []),
        not _hot(item), item.get("state") != "fl", -(item.get("price") or item.get("estimate_low") or 0)))
    values = all_values(listings)
    # what changed on each listing today, so the briefing and email speak of news, not of standing facts
    changed = {}
    for item in listings:
        before = old.get(item["id"]) or {}
        fresh = set(item.get("flags") or []) - set(before.get("flags") or [])
        if before.get("status") == "gone" and item["status"] == "live":
            fresh.add("relisted")
        if fresh:
            changed[item["id"]] = fresh

    live = [item for item in listings if item["status"] == "live"]
    confirmed = [item for item in live if item["group"] == "confirmed"]
    new_today = [item for item in confirmed if item["first_seen"] == today and "backlog" not in item.get("flags", [])]
    daily = [day for day in old_status.get("daily", []) if day["date"] != today][-13:]
    daily.append({"date": today, "new": len(new_today)})
    report = fetch.report() if hasattr(fetch, "report") else {}
    status = {
        "swept_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="minutes"),
        "today": today, "sources": sources, "history": history, "lanes_started": started, "hosts": report,
        "lane_memory": memory,
        # read = tossed + kept + dupes, for this sweep alone
        "counts": {"read": sum(info.get("read", 0) for info in sources.values()), "tossed": tossed,
                   "kept": len(kept), "dupes": dupes,
                   "confirmed": len(confirmed), "named": sum(1 for item in confirmed if item.get("artist")),
                   "maybe": len(live) - len(confirmed), "new_today": len(new_today)},
        "daily": daily, "values": values, "briefing": briefing(listings, sources, today, first_day, changed),
        "sellers": seller_records(listings, marks),
    }
    public = [{key: item[key] for key in PUBLIC_FIELDS if key in item} for item in listings]
    (DATA / "listings.json").write_text(json.dumps({"updated": today, "listings": public}, indent=1) + "\n")
    (DATA / "status.json").write_text(json.dumps(status, indent=1) + "\n")
    # deals worth an email even on a day with nothing new: any underbid auction (they end within a day)
    # and a bargain that became one today
    deals = [item for item in confirmed if "underbid" in item.get("flags", [])
             or "bargain" in changed.get(item["id"], ())]
    status["emailed"] = notify.send_if_new(new_today, status["briefing"], env, deals=deals)
    return status


def seller_records(listings, marks):
    """Per-seller counts for sources that name their sellers."""
    records = {}
    for item in listings:
        if item.get("seller"):
            record = records.setdefault(item["seller"], {"listings": 0, "mark": None})
            record["listings"] += 1
    for mark in ("trusted", "muted"):
        for seller in marks.get(mark, []):
            records.setdefault(seller, {"listings": 0, "mark": None})["mark"] = mark
    return records


if __name__ == "__main__":
    result = run()
    print(json.dumps({"counts": result["counts"], "sources": result["sources"], "briefing": result["briefing"],
                      "hosts": result["hosts"], "emailed": result["emailed"]}, indent=1))
