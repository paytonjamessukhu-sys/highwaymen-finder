"""The daily job: read the sources, sort the finds, remember them, write the site's data.

Run with:  python -m finder.run
"""
import datetime
import json
import os
import pathlib
import urllib.request

from . import geo, notify
from .briefing import briefing
from .classify import classify
from .sources import craigslist, ebay
from .store import merge
from .value import estimate

DATA = pathlib.Path(__file__).resolve().parent.parent / "site" / "data"
USER_AGENT = "highwaymen-finder/1.0 (personal art search, one visit a day)"
PUBLIC_FIELDS = ("id", "source", "url", "title", "artist", "group", "flags", "price", "price_history", "town",
                 "region", "image_url", "snippet", "seller", "first_seen", "last_seen", "status", "gone_on",
                 "auction_ends", "current_bid", "state", "lat", "lon", "geo")


def fetch(url):
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read().decode("utf-8", errors="replace")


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
        listing.update(group=verdict["group"], artist=verdict["artist"], flags=flags,
                       snippet=(item.get("body") or "")[:220])
        kept.append(listing)
    return kept, tossed


def run(today=None, env=os.environ, fetch=fetch, pause=1.5):
    today = today or datetime.date.today().isoformat()
    DATA.mkdir(parents=True, exist_ok=True)
    old = {item["id"]: item for item in _load("listings.json", {"listings": []})["listings"]}
    old_status = _load("status.json", {})
    marks = _load("seller_marks.json", {"trusted": [], "muted": []})

    sources, raw = {}, []
    cl_items, sources["craigslist"] = craigslist.sweep(fetch, set(old), pause=pause)
    # a listing we already know keeps its stored wording, so it is judged the same way every day
    for item in cl_items:
        if "body" not in item and item["id"] in old:
            item["body"] = old[item["id"]].get("snippet", "")
            item["image_url"] = old[item["id"]].get("image_url")
    collapsed = craigslist.collapse(cl_items)
    dupes = len(cl_items) - len(collapsed)  # the same ad posted in several regions
    raw += collapsed
    eb_items, sources["ebay"] = ebay.sweep(env)
    raw += eb_items

    kept, tossed = sort_finds(raw, set(marks.get("muted", [])))
    ok = {name for name, info in sources.items() if info["state"] == "online"}
    merged = merge(old, kept, today, ok)
    for listing in merged.values():
        place(listing)
    listings = sorted(merged.values(), key=lambda item: (item["status"] != "live", item.get("group") != "confirmed",
                                                         item.get("first_seen", "") != today, -(item.get("price") or 0)))
    values = {}
    for artist in {item.get("artist") for item in listings if item.get("artist")}:
        value = estimate(artist, listings)
        if value:
            values[artist] = value

    live = [item for item in listings if item["status"] == "live"]
    confirmed = [item for item in live if item["group"] == "confirmed"]
    new_today = [item for item in confirmed if item["first_seen"] == today]
    daily = [day for day in old_status.get("daily", []) if day["date"] != today][-13:]
    daily.append({"date": today, "new": len(new_today)})
    status = {
        "swept_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="minutes"),
        "today": today, "sources": sources,
        # read = tossed + kept + dupes, for this sweep alone
        "counts": {"read": sum(info.get("read", 0) for info in sources.values()), "tossed": tossed,
                   "kept": len(kept), "dupes": dupes,
                   "confirmed": len(confirmed), "named": sum(1 for item in confirmed if item.get("artist")),
                   "maybe": len(live) - len(confirmed), "new_today": len(new_today)},
        "daily": daily, "values": values, "briefing": briefing(listings, sources, today),
        "sellers": seller_records(listings, marks),
    }
    public = [{key: item[key] for key in PUBLIC_FIELDS if key in item} for item in listings]
    (DATA / "listings.json").write_text(json.dumps({"updated": today, "listings": public}, indent=1) + "\n")
    (DATA / "status.json").write_text(json.dumps(status, indent=1) + "\n")
    status["emailed"] = notify.send_if_new(new_today, status["briefing"], env)
    return status


def place(listing):
    """Give a listing map coordinates if it has none yet (see finder/geo.py for the order of preference)."""
    if listing.get("geo") in geo.PRECISION:
        return
    home = craigslist.REGION_HOME.get(listing.get("region") or "")
    spot = geo.locate(listing, state=listing.get("state") or "fl", home=home)
    for key in ("lat", "lon", "geo"):
        listing.pop(key, None)
    if spot:
        listing.update(spot)
        if not listing.get("town") and spot["geo"] == "pin":
            listing["town"] = geo.nearest_town(spot["lat"], spot["lon"], listing.get("state") or "fl") or ""


def seller_records(listings, marks):
    """Per-seller counts for sources that name their sellers (eBay)."""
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
                      "emailed": result["emailed"]}, indent=1))
