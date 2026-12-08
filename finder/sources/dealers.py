"""Florida's Highwaymen specialist dealers: their own online inventories, read once a day.

Four dealers, each its own sub-source (at most 6 requests a day in all):
  artspecialists     Highwaymen Art Specialists (Roger Lightle), Vero Beach. One WordPress page with the
                     whole for-sale grid; every card is a priced original. 1 request.
  highwaymengallery  Antiques & Art Highwaymen Gallery, 427 Canal St, New Smyrna Beach. A Wix store: the
                     server-rendered page carries its products as JSON (script#wix-warmup-data), and
                     /?page=N returns the first N*24 of them. Read with ?page=8; if the store says it holds
                     more than 8*24, ONE more request with N = ceil(total/24). Products with the ribbon "Sold"
                     are skipped. The real asking price is in the ribbon ("$6500", "$9000 set"); the price
                     field is mostly a $2,000 placeholder, used only when it is something else. 1-2 requests.
  highwaymencom      highwaymen.com "Paintings For Sale", Fort Pierce area. One WordPress page of numbered
                     paintings, no prices (buyers call). The WP REST API gives the page's "modified" time
                     first; when it equals the one remembered on the stored items (kept in their "updated"
                     field, which the store keeps), the page is not read and the stored paintings are
                     reported again. 1-2 requests.
  flhwartwork        Florida Highwaymen Artwork, Lakeland. A Wix store like the gallery's (its price field
                     is real). 1 request.
flhighwaymenart.com is left out on purpose: its catalog has not changed since December 2024.

A dealer that cannot be read today (blocked, refused by robots.txt, an HTTP error, a changed page) has its
stored live paintings reported again unchanged, so they are not taken as sold; stats["dealers"] says how
each dealer went. A page that comes back with no paintings when 3 or more were stored is taken as a changed
page, not as everything sold. That carrying is limited in time: ctx.notes("dealers")["last_ok"] keeps the day
each dealer's whole stock was last read (or its page confirmed unchanged), and a dealer not read in full for
more than CARRY_DAYS has its stored paintings let go (so a good day of the lane marks them gone), with a note.
The same limit applies to the paintings a Wix store leaves out of a partial list.

Dealer names are often initials ("H.Newton", "R A Mclendon", "S M Wells", "W.Daniels"). artists.match_artist
only trusts an initial beside the word "highwaymen", and does not know every initial, so the lane works out
the full name itself and writes "Florida Highwaymen original by <full name>" at the start of the body (the
start, because the store keeps only the first 220 characters as the snippet that is classified again on
later days). Only names that resolve to one of the 26 get that phrase: the dealers also stock A.E. Backus,
Mark Stanford and others, which are left for classify() to judge (it tosses them).

Each dealer is one fixed place: its town (the map pin is the town centre, so "approximate"), state "fl".
robots.txt allows every page used here (checked 2026-12-08). Parsed against pages saved that day; the lane
has not yet been run live through finder/fetch.py.
"""
import datetime
import html as htmllib
import json
import math
import re

from ..artists import ARTISTS, _norm, match_artist
from ..fetch import Blocked, NotAllowed

NAME = "dealers"
LABEL = "Highwaymen dealers"
CONFIRMS_ABSENCE = True

ART_SPECIALISTS_URL = "https://highwaymenartspecialists.com/highwaymen-art-for-sale/"
GALLERY_BASE = "https://www.highwaymengallery.com"
GALLERY_FIRST_PAGE = 8
WIX_PAGE_SIZE = 24
HWCOM_PAGE = "https://highwaymen.com/florida-highwaymen-paintings-sale/"
HWCOM_META = "https://highwaymen.com/wp-json/wp/v2/pages?slug=florida-highwaymen-paintings-sale&_fields=modified"
LAKELAND_BASE = "https://www.floridahighwaymenartwork.com"
LAKELAND_SHOP = LAKELAND_BASE + "/shop"
WIX_MEDIA = "https://static.wixstatic.com/media/"
LAYOUT_GUARD = 3  # a page with no paintings when at least this many were stored is a changed page
CARRY_DAYS = 14  # a dealer not read in full for longer than this no longer has its stored paintings kept

# key -> where the dealer is. The key is also the middle part of its items' ids.
DEALERS = {
    "artspecialists": {"seller": "Highwaymen Art Specialists", "town": "Vero Beach", "pin_accuracy": "approximate"},
    "highwaymengallery": {"seller": "Antiques & Art Highwaymen Gallery", "town": "New Smyrna Beach",
                          "postal_code": "32168"},
    "highwaymencom": {"seller": "Highwaymen.com", "town": "Fort Pierce", "pin_accuracy": "approximate"},
    "flhwartwork": {"seller": "Florida Highwaymen Artwork", "town": "Lakeland", "pin_accuracy": "approximate"},
}
LABELS = {"artspecialists": "Highwaymen Art Specialists", "highwaymengallery": "Highwaymen Gallery",
          "highwaymencom": "highwaymen.com", "flhwartwork": "Florida Highwaymen Artwork"}
PHRASE = "Florida Highwaymen original"

_WIX_DATA = re.compile(r'<script[^>]*\bid="wix-warmup-data"[^>]*>(.*?)</script>', re.S)
_AS_CARD = re.compile(r"<div class='[^']*masonry-grid-item[^']*' data-id='(\d+)'>(.*?)(?=<div class='[^']*masonry-grid-item|\Z)",
                      re.S)
_AS_IMG = re.compile(r'<img [^>]*?src="([^"]+)"[^>]*class="pfp-feature-img"|<img [^>]*class="pfp-feature-img"[^>]*?src="([^"]+)"')
_AS_CATEGORY = re.compile(r'<p class="pfp-categories">(.*?)</p>', re.S)
_AS_LINK = re.compile(r'<a class="tlp-item-details[^"]*"[^>]*href="([^"]+)"')
_AS_INFO = re.compile(r'<div class="tlp-info">\s*<h3>(.*?)</h3>\s*<h5>(.*?)</h5>\s*<h6>(.*?)</h6>', re.S)
_HWCOM_HEADING = '<span class="fl-heading-text">'
_HWCOM_NUMBER = re.compile(r"^#\s*(\d+)\s*-?\s*(.*)$", re.S)
_IMG_SRC = re.compile(r'<img [^>]*?\bsrc="([^"]+)"')
_SIZE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:\"|”|“|″|''|in\b\.?)?\s*[xX×]\s*(\d+(?:\.\d+)?)(?:\s*(?:\"|”|“|″|''|in\b\.?))?")
_PRICE = re.compile(r"^\$\s*([\d,]+)")
# dealer misspellings of the artists' names
_FIXES = {"gipson": "gibson", "robrts": "roberts", "levingston": "livingston"}
_FULL_NAMES = {name for name, _, _ in ARTISTS}


class LayoutChanged(Exception):
    """The page came back but no longer looks the way this lane reads it."""


# -- names and text --------------------------------------------------------------------------------
def _text(fragment):
    return re.sub(r"\s+", " ", htmllib.unescape(re.sub(r"<[^>]+>", " ", fragment or ""))).strip()


def clean(text):
    """Straighten quotes and write sizes as 24x36: 'H Newton 24”x36”' -> 'H Newton 24x36'."""
    text = _SIZE.sub(r"\1x\2", htmllib.unescape(text or ""))
    text = text.replace("“", '"').replace("”", '"').replace("’", "'").replace("‘", "'")
    return re.sub(r"\s+", " ", text).strip(" -,")


def highwaymen_artist(name):
    """One of the 26 a dealer's name text means, or None.

    'H.Newton' -> 'Harold Newton', 'W. Daniels' -> 'Willie Daniels', 'RA McLendon' -> 'Roy McLendon',
    'S M Wells' -> 'Sylvester Wells', 'L.Roberts' -> 'Livingston Roberts', 'Chico Wheeler' -> 'Charles Wheeler'.
    Initials count when the first one is the first letter of exactly one Highwayman with that surname.
    Otherwise artists.match_artist decides, as if the text said "highwaymen" (so a lone distinctive surname
    gives e.g. 'Newton (which one unknown)'). 'A E Backus', 'Mark Stanford' -> None.
    """
    raw = re.sub(r"\b([A-Z])([A-Z])\b(?=\s+[A-Z])", r"\1 \2", name or "")  # "RA McLendon" -> "R A McLendon"
    words = [_FIXES.get(word, word) for word in _norm(raw).split()]
    for i, word in enumerate(words):
        lead = []
        for before in reversed(words[:i]):
            if len(before) != 1 or not before.isalpha():
                break
            lead.insert(0, before)
        if not lead:
            continue
        hits = [full for full, _, surname in ARTISTS if surname == word and full[0].lower() == lead[0]]
        if len(hits) == 1:
            return hits[0]
    return match_artist(" ".join(words) + " highwaymen")


def _dotted(title):
    """'H Newton 24x36' -> 'H. Newton 24x36'; 'H.Newton' -> 'H. Newton' (initials at the start only)."""
    match = re.match(r"^((?:[A-Z]\.?\s*){1,3})(?=[A-Z][a-z])", title)
    if not match:
        return title
    initials = re.findall(r"[A-Z]", match.group(1))
    return " ".join(f"{letter}." for letter in initials) + " " + title[match.end():]


def describe(title, details=""):
    """(clean title, body) for a painting. The body starts with the Highwaymen phrase and the artist's full
    name when the title names one of the 26; otherwise it is just the title and details."""
    artist = highwaymen_artist(title)
    details = clean(details)
    if artist is None:
        return title, " ".join(part.rstrip(".") + "." for part in (title, details) if part)
    if artist in _FULL_NAMES:
        title = _dotted(title)
        lead = f"{PHRASE} by {artist}"
        # the title too, when it says more than the name (a size, a subject)
        extra = title if re.search(r"\d", title) or len(title.split()) > 3 else ""
    else:
        lead, extra = f"{PHRASE}: {title}", ""
    return title, " ".join(part.rstrip(".") + "." for part in (lead, extra, details) if part)


def _item(key, product_id, url, title, details, price=None, image_url=None, photos=None):
    title, body = describe(title, details)
    item = {"id": f"dealer:{key}:{product_id}", "source": NAME, "url": url, "title": title, "price": price,
            "image_url": image_url, "state": "fl", "query_kind": "direct", "body": body}
    item.update(DEALERS[key])
    if photos:
        item["photos"] = photos
    return item


def parse_price(text):
    """'$5,500 ' -> 5500, '$9000 set' -> 9000. Anything else -> None."""
    match = _PRICE.match((text or "").strip())
    if not match:
        return None
    price = int(match.group(1).replace(",", "") or 0)
    return price if price > 1 else None


# -- Highwaymen Art Specialists --------------------------------------------------------------------
def parse_art_specialists(page):
    """The for-sale grid -> (items, sold). Raises LayoutChanged when the grid is gone."""
    cards = _AS_CARD.findall(page or "")
    if not cards:
        raise LayoutChanged("the for-sale page no longer has its grid of painting cards")
    items, seen, sold = [], set(), 0
    for post_id, card in cards:
        info, link = _AS_INFO.search(card), _AS_LINK.search(card)
        if post_id in seen or not info or not link:
            continue
        seen.add(post_id)
        heading, medium, price_text = (_text(part) for part in info.groups())
        if re.search(r"\bsold\b", f"{heading} {price_text}", re.I):
            sold += 1
            continue
        category = _AS_CATEGORY.search(card)
        artist = _text(category.group(1)) if category else ""
        name = artist or re.sub(r"\(.*", "", heading).strip()
        number = re.search(r"\((?:NO\.?\s*)?(\d+)\)", heading, re.I)
        medium = clean(medium)
        title = f"{name} {medium}".strip() + (f" (No. {number.group(1)})" if number else "")
        details = f"{medium}. Stock No. {number.group(1)}" if number else medium
        image = _AS_IMG.search(card)
        image = htmllib.unescape(image.group(1) or image.group(2)) if image else None
        item = _item("artspecialists", post_id, htmllib.unescape(link.group(1)), name, details,
                     price=parse_price(price_text), image_url=image)
        item["title"] = _dotted(clean(title)) if highwaymen_artist(name) in _FULL_NAMES else clean(title)
        items.append(item)
    if not items and not sold:
        raise LayoutChanged("the painting cards no longer have a title, size and price")
    return items, sold


# -- Wix stores ------------------------------------------------------------------------------------
def _walk(node, key):
    if isinstance(node, dict):
        for name, value in node.items():
            if name == key:
                return value
            found = _walk(value, key)
            if found is not None:
                return found
    elif isinstance(node, list):
        for value in node:
            found = _walk(value, key)
            if found is not None:
                return found
    return None


def wix_products(page):
    """A Wix store page -> (products, totalCount). Raises LayoutChanged when the product JSON is gone."""
    match = _WIX_DATA.search(page or "")
    if not match:
        raise LayoutChanged("the store page no longer carries its product data (wix-warmup-data)")
    try:
        data = json.loads(match.group(1))
    except ValueError:
        raise LayoutChanged("the store's product data is no longer readable JSON") from None
    found = _walk(data, "productsWithMetaData")
    if not isinstance(found, dict) or not isinstance(found.get("list"), list):
        raise LayoutChanged("the store's product data no longer has a product list")
    products = [product for product in found["list"] if isinstance(product, dict) and product.get("id")]
    total = found.get("totalCount")
    return products, total if isinstance(total, int) else len(products)


def parse_wix(products, key, base, placeholder_price=None):
    """Wix products -> (items, sold). A product with the ribbon "Sold" is skipped."""
    items, sold = [], 0
    for product in products:
        ribbon = clean(str(product.get("ribbon") or ""))
        if ribbon.lower().startswith("sold") or product.get("isInStock") is False:
            sold += 1
            continue
        name = clean(str(product.get("name") or ""))
        url_part = str(product.get("urlPart") or "").strip()
        if not name or not url_part:
            continue
        price = parse_price(ribbon)
        if price is None and not ribbon.startswith("$"):
            field = product.get("price")
            if isinstance(field, (int, float)) and field > 1 and field != placeholder_price:
                price = int(field)
        photos = []
        for media in product.get("media") or []:
            path = str((media or {}).get("url") or "") if isinstance(media, dict) else ""
            if path:
                photos.append(path if path.startswith("http") else WIX_MEDIA + path)
        details = ""
        if ribbon and ribbon.startswith("$") and re.search(r"\bset\b", ribbon, re.I):
            name += " (set)"
            details = f"Sold as a set, {ribbon}"
        elif ribbon and not ribbon.startswith("$"):
            details = ribbon
        items.append(_item(key, product["id"], f"{base}/product-page/{url_part}", name, details, price=price,
                           image_url=photos[0] if photos else None, photos=photos if len(photos) > 1 else None))
    return items, sold


# -- highwaymen.com --------------------------------------------------------------------------------
def page_modified(text):
    """The WP REST answer -> the page's 'modified' time, or None."""
    try:
        data = json.loads(text)
    except (TypeError, ValueError):
        return None
    if isinstance(data, list) and data and isinstance(data[0], dict):
        value = data[0].get("modified")
        return value if isinstance(value, str) and value else None
    return None


def parse_highwaymen_com(page, modified=None):
    """The 'Paintings For Sale' page -> (items, sold). Raises LayoutChanged when no numbered heading is left."""
    chunks = (page or "").split(_HWCOM_HEADING)[1:]
    items, sold, numbered = [], 0, 0
    for chunk in chunks:
        heading = _text(chunk[:chunk.find("</span>")] if "</span>" in chunk else "")
        match = _HWCOM_NUMBER.match(heading)
        if not match:
            continue
        numbered += 1
        number, rest = match.group(1), match.group(2).strip(" -")
        if re.search(r"\bSOLD\b", heading, re.I):
            sold += 1
            continue
        name, _, details = rest.partition(",")
        details = clean(details)
        first = re.split(r"(?<=[a-z])\.\s", details, maxsplit=1)[0].rstrip(".")
        # its photo is the first picture after its heading; a placeholder there means no photo yet. Never
        # look further: the last painting's chunk runs on into the page's other pictures.
        image = _IMG_SRC.search(chunk)
        image = image.group(1) if image and not image.group(1).endswith("pixel.png") else None
        item = _item("highwaymencom", number, f"{HWCOM_PAGE}#{number}", clean(name),
                     f"{details.rstrip('.')}. Stock #{number}, price on request" if details else f"Stock #{number}, price on request",
                     image_url=htmllib.unescape(image) if image else None)
        item["title"] = f"{item['title']}, {first} (#{number})" if first else f"{item['title']} (#{number})"
        if modified:
            item["updated"] = item["page_modified"] = modified
        items.append(item)
    if not numbered:
        raise LayoutChanged("the for-sale page no longer has its numbered painting headings")
    return items, sold


# -- stored items ----------------------------------------------------------------------------------
def stored(old, key):
    """This dealer's stored listings that are still live."""
    prefix = f"dealer:{key}:"
    return [item for item in (old or {}).values()
            if isinstance(item, dict) and item.get("source") == NAME and str(item.get("id", "")).startswith(prefix)
            and item.get("status") != "gone"]


def carry(listing):
    """A stored listing reported again as it was (its stored snippet is classified again)."""
    item = {"id": listing["id"], "source": NAME, "url": listing.get("url"), "title": listing.get("title", ""),
            "price": listing.get("price"), "image_url": listing.get("image_url"), "state": listing.get("state") or "fl",
            "query_kind": "direct", "body": listing.get("snippet") or ""}
    for key in ("seller", "town", "postal_code", "pin_accuracy", "photos", "updated"):
        if listing.get(key):
            item[key] = listing[key]
    if listing.get("updated"):
        item["page_modified"] = listing["updated"]
    return item


# -- the sweep -------------------------------------------------------------------------------------
def _fail(error):
    """(status, note) for an exception raised while reading a dealer."""
    if isinstance(error, Blocked):
        return "blocked", str(error)
    if isinstance(error, NotAllowed):
        return "failed", f"robots.txt does not allow {error}"
    if isinstance(error, LayoutChanged):
        return "layout_changed", str(error)
    return "failed", f"{type(error).__name__}: {error}"[:160]


def read_wix(fetch, key, base, first_url, page_url=None, placeholder_price=None):
    """Read a Wix store: first_url, then, when page_url is given and the store holds more than
    GALLERY_FIRST_PAGE pages, ONE more request for all of it. Returns (items, sold, listed): listed is
    None when the store showed every product it says it holds, else the ids of the products it showed
    (sold ones included), so the stored ones it left out can be kept as they were."""
    products, total = wix_products(fetch(first_url))
    if page_url and total > GALLERY_FIRST_PAGE * WIX_PAGE_SIZE:
        try:
            more, total = wix_products(fetch(page_url.format(n=math.ceil(total / WIX_PAGE_SIZE))))
            if len(more) > len(products):
                products = more
        except Exception:
            pass  # keep the first read; what it lacks is carried below
    items, sold = parse_wix(products, key, base, placeholder_price)
    listed = None if len(products) >= total else {f"dealer:{key}:{product['id']}" for product in products}
    return items, sold, listed


def sweep(ctx):
    """Read every dealer. Returns (items, stats). Never raises."""
    try:
        return _sweep(ctx)
    except Exception as error:  # a bug here must not cost the other lanes anything
        return [], {"state": "failed", "read": 0, "note": f"{type(error).__name__}: {error}"[:200]}


def _date(text):
    try:
        return datetime.date.fromisoformat(text)
    except (TypeError, ValueError):
        return None


def _sweep(ctx):
    asked = []
    today = _date(getattr(ctx, "today", None)) or datetime.date.today()
    notes = ctx.notes(NAME) if callable(getattr(ctx, "notes", None)) else {}
    if not isinstance(notes, dict):
        notes = {}
    last_ok = notes.get("last_ok") if isinstance(notes.get("last_ok"), dict) else {}
    notes["last_ok"] = last_ok = {key: day for key, day in last_ok.items() if key in DEALERS and _date(day)}

    def fetch(url):
        asked.append(url)
        return ctx.fetch(url)

    old = ctx.old or {}
    statuses, notes_out, by_id = {}, [], {}
    stats = {"sold_skipped": 0, "carried": 0}

    def report(key, items):
        for item in items:
            by_id.setdefault(item["id"], item)

    def carry_all(key, keep=()):
        """Report this dealer's stored live paintings again (all but `keep`), while its last full read is at
        most CARRY_DAYS old. Returns False when they were let go instead."""
        listings = stored(old, key)
        items = [carry(listing) for listing in listings if listing["id"] not in keep]
        if not items:
            return True
        since = _date(last_ok.get(key))
        if since is None:  # stored before the lane kept notes: count from the day they were last reported
            since = max(filter(None, (_date(listing.get("last_seen")) for listing in listings)), default=today)
            last_ok[key] = since.isoformat()
        if (today - since).days > CARRY_DAYS:
            how = "read in full" if keep else "read"
            notes_out.append(f"{LABELS[key]}: not {how} since {since.isoformat()}, so its {len(items)} stored "
                             "paintings are no longer kept")
            return False
        stats["carried"] += len(items)
        report(key, items)
        return True

    for key in DEALERS:
        was = stored(old, key)
        try:
            listed = None
            if key == "artspecialists":
                items, sold = parse_art_specialists(fetch(ART_SPECIALISTS_URL))
            elif key == "highwaymengallery":
                items, sold, listed = read_wix(fetch, key, GALLERY_BASE, f"{GALLERY_BASE}/?page={GALLERY_FIRST_PAGE}",
                                               GALLERY_BASE + "/?page={n}", placeholder_price=2000)
            elif key == "flhwartwork":
                items, sold, listed = read_wix(fetch, key, LAKELAND_BASE, LAKELAND_SHOP)
            else:
                remembered = next((listing.get("updated") for listing in was if listing.get("updated")), None)
                try:
                    modified = page_modified(fetch(HWCOM_META))
                except Blocked:
                    raise
                except Exception:
                    modified = None  # the page itself can still be read
                if modified and was and modified == remembered:
                    statuses[key] = "unchanged"
                    last_ok[key] = today.isoformat()
                    carry_all(key)
                    continue
                items, sold = parse_highwaymen_com(fetch(HWCOM_PAGE), modified)
            if not items and len(was) >= LAYOUT_GUARD and listed is None:
                raise LayoutChanged(f"the page shows no paintings, where {len(was)} were for sale before")
        except Exception as error:
            statuses[key], note = _fail(error)
            notes_out.append(f"{LABELS[key]}: {note}")
            carry_all(key)
            continue
        statuses[key] = "ok"
        stats["sold_skipped"] += sold
        report(key, items)
        if listed is None:
            last_ok[key] = today.isoformat()
        elif carry_all(key, keep=listed):
            notes_out.append(f"{LABELS[key]}: the store showed only part of its products; the rest are kept as they were")

    if any(status in ("ok", "unchanged") for status in statuses.values()):
        state = "online"
    elif all(status == "blocked" for status in statuses.values()):
        state = "blocked"
    elif any(status == "layout_changed" for status in statuses.values()):
        state = "layout_changed"
    else:
        state = "failed"
    items = list(by_id.values())
    stats.update(state=state, read=len(items), dealers=statuses, requests=len(asked))
    if notes_out:
        stats["note"] = "; ".join(notes_out)
    return items, stats

