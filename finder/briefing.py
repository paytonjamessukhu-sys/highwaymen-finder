"""The morning briefing: plain sentences built from the data. No model, so nothing can be invented."""
from .store import price_drop

SOURCE_NAMES = {"craigslist": "Craigslist", "ebay": "eBay", "floridahighwaymen": "floridahighwaymenpaintings.com",
                "chairish": "Chairish", "alerts": "Email alerts", "bonanza": "Bonanza", "events": "The Highwaymen events calendar",
                "dealers": "The Highwaymen dealers"}


def _money(amount):
    return f"${amount:,}"


def _what(listing):
    if "event" in (listing.get("flags") or []):
        name = "Highwaymen auction or sale"
    else:
        name = listing.get("artist") or "unnamed Highwaymen painting"
    town = f" in {listing['town']}" if listing.get("town") else ""
    return f"{name}{town}"


def _join(names):
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def briefing(listings, sources, today, first_day=()):
    """listings: all stored listings. sources: {name: {"state": ...}}. first_day: lanes read for the
    first time today. Returns a list of sentences."""
    live = [item for item in listings if item.get("status") == "live" and item.get("group") == "confirmed"]
    new = [item for item in live if item.get("first_seen") == today and "backlog" not in (item.get("flags") or [])]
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
    for name in sorted(first_day):
        count = sum(1 for item in live if name in (item.get("lanes") or [item.get("source")]))
        label = SOURCE_NAMES.get(name, name)
        if not count:
            lines.append(f"Started reading {label}: nothing there yet.")
        elif name == "events":
            lines.append(f"Started reading {label}: {count} coming up.")
        else:
            lines.append(f"Started reading {label}: {count} already for sale there.")
    waiting = []
    for name, info in sources.items():
        label, state = SOURCE_NAMES.get(name, name), info.get("state")
        if state == "needs_key":
            waiting.append(label)
        elif state == "failed":
            lines.append(f"{label} could not be reached today.")
        elif state == "blocked":
            lines.append(f"{label} turned the finder away today.")
        elif state == "layout_changed":
            lines.append(f"{label} has changed how its pages look; the finder needs a fix to read it.")
        elif state == "quiet":
            lines.append(f"{label} found nothing today, which is unusual.")
    if waiting:
        lines.append(f"{_join(waiting)} {'is' if len(waiting) == 1 else 'are'} waiting to be set up.")
    return lines
