"""floridahighwaymenpaintings.com: a Highwaymen-only site that lists current eBay Highwaymen
listings, already sorted by artist, on one page. One request a day.

Every card is an eBay listing, so items carry source "ebay" and the same "ebay:<item id>" id the
eBay lane uses: one painting found both ways is one listing. The page says nothing about where an
item is, so items carry no town or state at all (the eBay lane fills them in, and an empty value
would never wipe what it stored anyway). Seller names on the page are left out on purpose (eBay's
data rules).

The lane confirms absence, so a day counts as a good read ("online") only when every eBay card on
the page was read: a card that cannot be read is still for sale, and an "online" day would mark its
stored listing gone. Repeated cards and cards from another marketplace do not count against that.

robots.txt allows everything (checked 2026-12-08). Parsed against the page saved that day; the
lane has not yet been run live through finder/fetch.py.
"""
import datetime
import html as htmllib
import re

from ..ebay_shared import id_from_url, item_url, listing_id
from ..fetch import Blocked, NotAllowed

NAME = "floridahighwaymen"
LABEL = "floridahighwaymenpaintings.com"
CONFIRMS_ABSENCE = True
PAGE = "https://www.floridahighwaymenpaintings.com/highwaymen-paintings-for-sale/"

_COUNT = re.compile(r"Showing all ([\d,]+) paintings?")
_CARD = re.compile(r'<article class="listing"([^>]*)>(.*?)</article>', re.S)
_ATTR = re.compile(r'data-([a-z-]+)="([^"]*)"')
_TITLE = re.compile(r'<h2 class="listing-title">\s*<a ([^>]*)>(.*?)</a>', re.S)
_ARTIST = re.compile(r'<p class="listing-artist">(.*?)</p>', re.S)
_IMAGE = re.compile(r'<img [^>]*src="([^"]+)"')


def _text(fragment):
    return re.sub(r"\s+", " ", htmllib.unescape(re.sub(r"<[^>]+>", " ", fragment or ""))).strip()


def parse_price(value):
    """data-price ('1995', '3999.99') -> whole dollars, cut down like the eBay lane does.
    Missing, $0 and $1 placeholders -> None."""
    try:
        price = int(float(value))
    except (TypeError, ValueError, OverflowError):  # 'inf' and '1e309' overflow; 'nan' is a ValueError
        return None
    return price if price > 1 else None


def listed_day(value):
    """data-listed epoch milliseconds -> 'YYYY-MM-DD' (UTC), or '' if unreadable."""
    try:
        moment = datetime.datetime.fromtimestamp(int(value) / 1000, datetime.timezone.utc)
    except (TypeError, ValueError, OverflowError, OSError):
        return ""
    return moment.date().isoformat() if moment.year >= 1995 else ""


def page_count(page):
    """N from 'Showing all N paintings', or None when the page no longer says it."""
    m = _COUNT.search(page or "")
    return int(m.group(1).replace(",", "")) if m else None


def _artist_words(attrs, body):
    """The site's artist label as words: the card's own label ('R.L. Lewis'), else the slug
    ('al-black' -> 'Al Black')."""
    shown = _ARTIST.search(body)
    if shown and _text(shown.group(1)):
        return _text(shown.group(1))
    return " ".join(word.capitalize() for word in (attrs.get("artist") or "").split("-") if word)


def _attrs(attrs_text):
    return dict(_ATTR.findall(attrs_text))


def is_ebay_card(attrs_text):
    """True unless the card says it is from another marketplace (none seen so far)."""
    return (_attrs(attrs_text).get("source") or "ebay") == "ebay"


def parse_card(attrs_text, body):
    """One <article class="listing"> -> item dict, or None if it lacks an eBay id or a title.
    Cards from a marketplace other than eBay are returned as None too (none seen so far)."""
    attrs = _attrs(attrs_text)
    if not is_ebay_card(attrs_text):
        return None
    title_tag = _TITLE.search(body)
    if not title_tag:
        return None
    link = dict(_ATTR.findall(title_tag.group(1)))
    title = _text(title_tag.group(2))
    if (link.get("item") or "").isdigit():
        lid = listing_id(link["item"])
    else:
        href = re.search(r'href="([^"]+)"', title_tag.group(1))
        lid = id_from_url(htmllib.unescape(href.group(1))) if href else None
    if not (lid and title):
        return None
    image = _IMAGE.search(body)
    image_url = htmllib.unescape(image.group(1)).replace("/s-l225.", "/s-l500.") if image else None
    artist = _artist_words(attrs, body)
    item = {
        "id": lid, "source": "ebay", "url": item_url(lid), "title": title,
        "price": parse_price(attrs.get("price") or link.get("price")),
        "image_url": image_url, "query_kind": "direct",
        "body": f"Highwaymen artist: {artist}" if artist else "",
    }
    posted = listed_day(attrs.get("listed"))
    if posted:
        item["posted"] = posted
    return item


def parse_page(page):
    """Return (items, counts). Items are unique by id, in page order. counts: "cards" seen,
    "duplicate_cards" (an id already read), "other_marketplace_cards" (skipped on purpose) and
    "unreadable_cards" (eBay cards that could not be read, or whose reading raised)."""
    items, seen = [], set()
    counts = {"cards": 0, "duplicate_cards": 0, "other_marketplace_cards": 0, "unreadable_cards": 0}
    for attrs_text, body in _CARD.findall(page or ""):
        counts["cards"] += 1
        if not is_ebay_card(attrs_text):
            counts["other_marketplace_cards"] += 1
            continue
        try:
            item = parse_card(attrs_text, body)
        except Exception:  # one odd card must not cost the page
            item = None
        if not item:
            counts["unreadable_cards"] += 1
        elif item["id"] in seen:
            counts["duplicate_cards"] += 1
        else:
            seen.add(item["id"])
            items.append(item)
    return items, counts


def sweep(ctx):
    """Read the one page. Returns (items, stats); never raises."""
    try:
        page = ctx.fetch(PAGE)
    except Blocked as error:
        return [], {"state": "blocked", "read": 0, "note": str(error)[:200]}
    except NotAllowed:
        return [], {"state": "blocked", "read": 0, "note": "robots.txt no longer allows the for-sale page"}
    except Exception as error:
        return [], {"state": "failed", "read": 0, "note": f"{type(error).__name__}: {error}"[:200]}
    try:
        expected = page_count(page)
        items, counts = parse_page(page)
    except Exception as error:  # a parser bug must not cost the other lanes
        return [], {"state": "failed", "read": 0, "note": f"could not parse: {type(error).__name__}: {error}"[:200]}
    stats = {"read": len(items), "page_says": expected, **counts}
    unreadable = counts["unreadable_cards"]
    if expected is None:
        stats.update(state="layout_changed", note='the page no longer says "Showing all N paintings"')
    elif not items:
        # an honest empty page is unlikely; treat it as a change so stored listings are not marked gone
        stats.update(state="layout_changed", note=f"no listing cards could be read (the page says {expected})")
    elif len(items) * 2 < expected:
        stats.update(state="layout_changed",
                     note=f"read only {len(items)} of the {expected} paintings the page says it shows")
    elif unreadable:
        # those listings are still for sale: an "online" day would mark them gone
        stats.update(state="layout_changed",
                     note=f"{unreadable} of the {counts['cards']} listing cards could not be read")
    else:
        stats["state"] = "online"
    return items, stats
