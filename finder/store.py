"""Merge today's finds into what we already know: first seen, last seen, price history, gone."""
import datetime

# an empty value from a lane that does not know these never wipes what another lane told us
KEEP_FROM_OLD = ("image_url", "snippet", "seller", "first_seen", "price_history", "photos", "posted",
                 "town", "state", "postal_code", "region")
STALE_DAYS = 30  # a listing nothing has reported for this long is taken as gone


def _lanes(listing):
    return set(listing.get("lanes") or [listing.get("source")])


def _days(since, today):
    try:
        return (datetime.date.fromisoformat(today) - datetime.date.fromisoformat(since)).days
    except (TypeError, ValueError):
        return 0


def merge(old, found, today, ok_lanes):
    """old: {id: listing}. found: today's classified listings. today: 'YYYY-MM-DD'.

    Each found item lists in "lanes" the lanes that reported it today (default: its source).
    ok_lanes: lanes that were read normally today and can tell when a listing has come down.
    A listing missing today is marked gone only if every lane that has ever reported it is in
    ok_lanes, so a failed lane never wipes its listings, or if nothing has reported it for
    STALE_DAYS (listings heard of once, from an alert email, end that way).
    Returns the new {id: listing}.
    """
    merged = {key: dict(value) for key, value in old.items()}
    seen = set()
    for item in found:
        seen.add(item["id"])
        before = merged.get(item["id"])
        lanes = sorted(_lanes(item))
        if before is None:
            listing = dict(item, lanes=lanes, first_seen=today, last_seen=today, status="live",
                           price_history=[{"date": today, "price": item["price"]}] if item.get("price") else [])
        else:
            listing = dict(before)
            for key, value in item.items():
                if key in KEEP_FROM_OLD and not value:
                    continue
                listing[key] = value
            flags = set(before.get("flags", [])) | set(item.get("flags", []))
            if before.get("status") == "gone":
                flags.add("relisted")
                listing.pop("gone_on", None)
            listing["flags"] = sorted(flags)
            history = list(before.get("price_history", []))
            price = item.get("price")
            if price and (not history or history[-1]["price"] != price):
                history.append({"date": today, "price": price})
            if not price:
                listing["price"] = before.get("price")
            listing.update(price_history=history, last_seen=today, status="live",
                           first_seen=before.get("first_seen", today), lanes=sorted(_lanes(before) | set(lanes)))
        merged[item["id"]] = listing
    for key, listing in merged.items():
        if key in seen or listing.get("status") != "live":
            continue
        if _lanes(listing) <= set(ok_lanes) or _days(listing.get("last_seen"), today) > STALE_DAYS:
            listing["status"] = "gone"
            listing["gone_on"] = today
    return merged


def price_drop(listing, today):
    """Dollars the price fell today, or 0."""
    history = listing.get("price_history", [])
    if len(history) >= 2 and history[-1]["date"] == today and history[-1]["price"] < history[-2]["price"]:
        return history[-2]["price"] - history[-1]["price"]
    return 0
