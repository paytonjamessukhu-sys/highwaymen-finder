"""Merge today's finds into what we already know: first seen, last seen, price history, gone."""

KEEP_FROM_OLD = ("image_url", "snippet", "seller", "first_seen", "price_history")


def merge(old, found, today, ok_sources):
    """old: {id: listing}. found: today's classified listings. today: 'YYYY-MM-DD'.

    ok_sources: names of sources that were read successfully today. A listing that is missing today
    is marked gone only if its source is in ok_sources, so a failed source never wipes its listings.
    Returns the new {id: listing}.
    """
    merged = {key: dict(value) for key, value in old.items()}
    seen = set()
    for item in found:
        seen.add(item["id"])
        before = merged.get(item["id"])
        if before is None:
            listing = dict(item, first_seen=today, last_seen=today, status="live",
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
                           first_seen=before.get("first_seen", today))
        merged[item["id"]] = listing
    for key, listing in merged.items():
        if key not in seen and listing.get("status") == "live" and listing.get("source") in ok_sources:
            listing["status"] = "gone"
            listing["gone_on"] = today
    return merged


def price_drop(listing, today):
    """Dollars the price fell today, or 0."""
    history = listing.get("price_history", [])
    if len(history) >= 2 and history[-1]["date"] == today and history[-1]["price"] < history[-2]["price"]:
        return history[-2]["price"] - history[-1]["price"]
    return 0
