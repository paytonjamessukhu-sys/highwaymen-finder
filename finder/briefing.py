"""The morning briefing: plain sentences built from the data. No model, so nothing can be invented."""
from .store import price_drop

SOURCE_NAMES = {"craigslist": "Craigslist", "ebay": "eBay"}


def _money(amount):
    return f"${amount:,}"


def _what(listing):
    if "event" in (listing.get("flags") or []):
        name = "Highwaymen auction or sale"
    else:
        name = listing.get("artist") or "unnamed Highwaymen painting"
    town = f" in {listing['town']}" if listing.get("town") else ""
    return f"{name}{town}"


def briefing(listings, sources, today):
    """listings: all stored listings. sources: {name: {"state": ...}}. Returns a list of sentences."""
    live = [item for item in listings if item.get("status") == "live" and item.get("group") == "confirmed"]
    new = [item for item in live if item.get("first_seen") == today]
    lines = []
    if new:
        new.sort(key=lambda item: (item.get("artist") is None, -(item.get("price") or 0)))
        shown = [f"{_what(item)}" + (f" at {_money(item['price'])}" if item.get("price") else "") for item in new[:3]]
        more = f", and {len(new) - 3} more" if len(new) > 3 else ""
        lines.append(f"{len(new)} new today: {'; '.join(shown)}{more}.")
    else:
        lines.append("Nothing new today.")
    for item in live:
        drop = price_drop(item, today)
        if drop:
            what = _what(item)
            lines.append(f"{what[0].upper()}{what[1:]} dropped {_money(drop)} to {_money(item['price'])}.")
    gone = sum(1 for item in listings if item.get("gone_on") == today and item.get("group") == "confirmed")
    if gone:
        lines.append(f"{gone} listing{'s' if gone != 1 else ''} came down today.")
    for name, info in sources.items():
        label = SOURCE_NAMES.get(name, name)
        if info.get("state") == "needs_key":
            lines.append(f"{label} is waiting for its key.")
        elif info.get("state") == "failed":
            lines.append(f"{label} could not be reached today.")
    return lines
