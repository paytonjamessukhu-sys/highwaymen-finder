"""The daily job: read every lane, sort the finds, remember them, write the site's data.

Run with:  python -m finder.run
Switch lanes off with SOURCES_OFF=craigslist,chairish (comma-separated lane names).
"""
import datetime
import json
import os
import pathlib

from . import geo, notify
from .briefing import briefing
from .classify import classify
from .fetch import Fetcher
from .sources import Context, chairish, craigslist, dealers, ebay, events, floridahighwaymen
from .store import merge
from .value import estimate

DATA = pathlib.Path(__file__).resolve().parent.parent / "site" / "data"
# richest first: when two lanes report the same listing, the first one's details win
LANES = [ebay, floridahighwaymen, dealers, craigslist, chairish, events]
PUBLIC_FIELDS = ("id", "source", "url", "title", "artist", "group", "flags", "price", "price_history", "town",
                 "region", "image_url", "snippet", "seller", "first_seen", "last_seen", "status", "gone_on",
                 "auction_ends", "current_bid", "estimate_low", "estimate_high", "state", "lat", "lon", "geo",
                 "posted", "updated", "event_date",
                 "lanes", "photos", "postal_code", "pin_accuracy")
HISTORY_DAYS = 14
QUIET_AFTER = 3  # a lane that usually finds this many items and finds none today is "quiet"


def _load(name, default):
    path = DATA / name
    return json.loads(path.read_text()) if path.exists() else default


def sort_finds(items, muted_sellers=()):
    """Classify raw items. Returns (kept listings, number tossed)."""
    kept, tossed = [], 0
    for item in items:
        verdict = classify(item["title"], item.get("body", ""), item.get("query_kind", "direct"))
        if verdict["group"] == "junk" or (item.get("seller") and item["seller"] in muted_sellers):
            tossed += 1
            continue
        flags = sorted(set(item.get("flags", [])) | set(verdict["flags"]))
        listing = {key: value for key, value in item.items() if key not in ("body", "query_kind")}
        snippet = item["snippet"] if "snippet" in item else (item.get("body") or "")[:220]
        listing.update(group=verdict["group"], artist=verdict["artist"], flags=flags, snippet=snippet)
        kept.append(listing)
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
    spot = geo.locate(listing, state=listing.get("state") or "??", home=home)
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


def run(today=None, env=os.environ, fetch=None, lanes=None):
    today = today or datetime.date.today().isoformat()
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
    for listing in merged.values():
        place(listing)
    # live first, confirmed first, today's news first, Florida first, then dearest first
    listings = sorted(merged.values(), key=lambda item: (
        item["status"] != "live", item.get("group") != "confirmed",
        item.get("first_seen", "") != today or "backlog" in item.get("flags", []),
        item.get("state") != "fl", -(item.get("price") or item.get("estimate_low") or 0)))
    values = {}
    for artist in {item.get("artist") for item in listings if item.get("artist")}:
        value = estimate(artist, listings)
        if value:
            values[artist] = value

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
        "daily": daily, "values": values, "briefing": briefing(listings, sources, today, first_day),
        "sellers": seller_records(listings, marks),
    }
    public = [{key: item[key] for key in PUBLIC_FIELDS if key in item} for item in listings]
    (DATA / "listings.json").write_text(json.dumps({"updated": today, "listings": public}, indent=1) + "\n")
    (DATA / "status.json").write_text(json.dumps(status, indent=1) + "\n")
    status["emailed"] = notify.send_if_new(new_today, status["briefing"], env)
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
