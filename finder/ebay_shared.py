"""eBay item ids, shared by every lane that sees eBay listings (the API, the Highwaymen aggregator
site, alert emails) so one painting is one listing whichever way it was found."""
import re

_LEGACY = re.compile(r"^v1\|(\d+)\|\d+$")
_FROM_URL = re.compile(r"ebay\.com/itm/(?:[^/?#]+/)?(\d{9,15})")


def listing_id(item_id):
    """'v1|123456789012|0' or '123456789012' -> 'ebay:123456789012'."""
    item_id = str(item_id or "").strip()
    m = _LEGACY.match(item_id)
    return f"ebay:{m.group(1) if m else item_id}"


def id_from_url(url):
    m = _FROM_URL.search(url or "")
    return f"ebay:{m.group(1)}" if m else None


def item_url(listing_id_):
    return f"https://www.ebay.com/itm/{listing_id_.split(':', 1)[1]}"


# zip prefixes in Florida: 320-339 and 341-349 (340 is military mail, "AA")
FLORIDA_ZIP3 = {f"{n:03d}" for n in list(range(320, 340)) + list(range(341, 350))}
