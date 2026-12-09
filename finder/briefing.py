"""The morning briefing: plain sentences built from the data. No model, so nothing can be invented."""
import datetime

from .store import price_drop
from .value import live_bid

try:
    from zoneinfo import ZoneInfo
    FLORIDA_TIME = ZoneInfo("America/New_York")
except Exception:  # no time zone database on this machine: Eastern Standard Time is near enough
    FLORIDA_TIME = datetime.timezone(datetime.timedelta(hours=-5))
DEALS_SHOWN = 3

SOURCE_NAMES = {"craigslist": "Craigslist", "ebay": "eBay", "floridahighwaymen": "floridahighwaymenpaintings.com",
                "chairish": "Chairish", "alerts": "Email alerts", "bonanza": "Bonanza", "shopgoodwill": "ShopGoodwill", "events": "The Highwaymen events calendar",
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


def _share(deal):
    """How a price compares with what the artist usually sells for, in words."""
    if deal <= 0.3:
        return "under a third of what they usually sell for"
    if deal <= 0.4:
        return "about a third of what they usually sell for"
    if deal <= 0.6:
        return "about half what they usually sell for"
    return f"about {int((1 - deal) * 20 + 0.5) * 5}% under what they usually sell for"


def _ends(stamp, today):
    """'tomorrow 2pm', 'today 9:30pm' or 'Friday noon', in Florida time, or "" when unreadable."""
    try:
        moment = datetime.datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=datetime.timezone.utc)
        moment = moment.astimezone(FLORIDA_TIME)
        days = (moment.date() - datetime.date.fromisoformat(today)).days
    except (TypeError, ValueError):
        return ""
    day = {0: "today", 1: "tomorrow"}.get(days, moment.strftime("%A"))
    hour = moment.hour % 12 or 12
    clock = "noon" if (moment.hour, moment.minute) == (12, 0) else "midnight" if (moment.hour, moment.minute) == (0, 0) \
        else f"{hour}{f':{moment.minute:02d}' if moment.minute else ''}{'am' if moment.hour < 12 else 'pm'}"
    return f"{day} {clock}"


def _sentence(text):
    return f"{text[0].upper()}{text[1:]}"


def deal_lines(live, today, changed=None):
    """The lead: listings well under what the artist usually sells for, auctions ending soon with low
    bids, and (when they happened today) markdowns and relists. Only confirmed, named originals carry
    these flags (finder/run.py)."""
    def news(item, flag):
        if changed is None:
            return item.get("first_seen") == today
        return flag in changed.get(item["id"], ())

    lines = []
    cheap = sorted((item for item in live if "under_market" in (item.get("flags") or []) and item.get("deal")
                    and item.get("price")), key=lambda item: item["deal"])
    for item in cheap[:DEALS_SHOWN]:
        sized = " at this size" if item["value"].get("size") else ""
        lines.append(f"{_sentence(_what(item))} at {_money(item['price'])} — {_share(item['deal'])}{sized} "
                     f"({_money(item['value']['typical'])}).")
    if len(cheap) > DEALS_SHOWN:
        extra = len(cheap) - DEALS_SHOWN
        lines.append(f"{extra} more {'is' if extra == 1 else 'are'} priced well under what they usually sell for.")
    bids = sorted((item for item in live if "underbid" in (item.get("flags") or []) and item.get("value")),
                  key=lambda item: str(item.get("auction_ends")))
    for item in bids:
        name = item.get("artist") or "Highwaymen"
        when = _ends(item.get("auction_ends"), today)
        bid = live_bid(item)
        if item.get("bids") == 0:
            at = f"with no bids yet (it opens {'under $2' if item.get('current_bid') is None else f'at {_money(bid)}'})"
        else:
            at = f"at {_money(bid)}"
        lines.append(f"{name} auction {f'ends {when} ' if when else 'ends soon '}{at}; "
                     f"{'one this size usually brings' if item['value'].get('size') else 'they usually bring'} "
                     f"{_money(item['value']['typical'])}.")
    for item in live:
        flags = item.get("flags") or []
        if "markdown" in flags and news(item, "markdown") and item.get("original_price") and item.get("price"):
            lines.append(f"{_sentence(_what(item))} was marked down from {_money(item['original_price'])} "
                         f"to {_money(item['price'])}.")
    for item in live:
        if not (item.get("artist") and "print" not in (item.get("flags") or [])):
            continue
        back = item.get("relist_of") and item.get("first_seen") == today if changed is None \
            else "relisted" in changed.get(item["id"], ())
        if back:
            price = f" at {_money(item['price'])}" if item.get("price") else ""
            lines.append(f"The {_what(item)} that came down earlier is back up for sale{price}.")
    return lines


def briefing(listings, sources, today, first_day=(), changed=None):
    """listings: all stored listings. sources: {name: {"state": ...}}. first_day: lanes read for the
    first time today. changed: {id: flags that appeared on it today} (with "relisted" for a listing
    back from gone); without it, a markdown or relist counts as news on the day the listing was first
    seen. Returns a list of sentences."""
    live = [item for item in listings if item.get("status") == "live" and item.get("group") == "confirmed"]
    new = [item for item in live if item.get("first_seen") == today and "backlog" not in (item.get("flags") or [])]
    lines = deal_lines(live, today, changed)
    if new:
        new.sort(key=lambda item: (item.get("artist") is None, -(item.get("price") or 0)))
        shown = [f"{_what(item)}" + (f" at {_money(item['price'])}" if item.get("price") else "") for item in new[:3]]
        more = f", and {len(new) - 3} more" if len(new) > 3 else ""
        lines.append(f"{len(new)} new today: {'; '.join(shown)}{more}.")
    else:
        lines.append("No new listings today." if lines else "Nothing new today.")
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
