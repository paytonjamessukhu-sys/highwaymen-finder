"""Craigslist: one statewide search per query, once a day (3 to 4 requests in all).

A radius search from Ocala (340 miles) covers all 20 Florida Craigslist sites, Pensacola to Key West,
plus a few Georgia and Alabama ones, which are dropped. Each promising new listing's own page is
opened once, ever, for its full wording, photos, posting date and exact spot.

Note for the owner: Craigslist's terms of use forbid automated reading. robots.txt allows these
pages, and this lane is gentle, but if you would rather stay strictly inside the terms, set
SOURCES_OFF=craigslist and use Craigslist's own saved-search email alerts instead (see alerts.py).
"""
import html as htmllib
import json
import re
from collections import defaultdict, deque
from urllib.parse import quote_plus

from ..artists import match_artist, mentions_highwaymen
from ..classify import tells, worth_opening
from ..fetch import Blocked

NAME = "craigslist"
LABEL = "Craigslist"
CONFIRMS_ABSENCE = True
SEARCH = "https://www.craigslist.org/search/city/ocala-fl?cat=sss&postal=34470&radius=340&query="
MAX_QUERY = 300  # encoded characters; a 640-character query came back 404
# (search words, kind). Craigslist reads | as OR and "..." as a phrase. "vague" hits are only maybes
# unless something confirms them.
QUERIES = [
    ('highwaymen|highwayman|"highway men"|"highway man"|hiwaymen|hiwayman', "direct"),
    ('"al black"|"harold newton"|"sam newton"|"alfred hair"|"mary ann carroll"|"james gibson"|mclendon|"livingston roberts"',
     "direct"),
    ('"willie daniels"|"johnny daniels"|"rodney demps"|"curtis arnett"|"lemuel newton"|"george buckner"|'
     '"ellis buckner"|"isaac knight"|"john maynor"|"hezekiah baker"|"charles wheeler"|"sylvester wells"', "direct"),
    ("old florida painting signed", "vague"),
]
REGIONS = ["miami", "treasure", "orlando", "tampa", "jacksonville", "daytona", "spacecoast", "fortmyers",
           "sarasota", "gainesville", "ocala", "tallahassee", "pensacola", "lakeland", "keys", "staugustine",
           "panamacity", "okaloosa", "lakecity", "cfl"]
# the town each region's listings fall back to on the map when they name no town we know
REGION_HOME = {"miami": "miami", "treasure": "fort pierce", "orlando": "orlando", "tampa": "tampa",
               "jacksonville": "jacksonville", "daytona": "daytona beach", "spacecoast": "melbourne",
               "fortmyers": "fort myers", "sarasota": "sarasota", "gainesville": "gainesville", "ocala": "ocala",
               "tallahassee": "tallahassee", "pensacola": "pensacola", "lakeland": "lakeland", "keys": "key west",
               "staugustine": "saint augustine", "panamacity": "panama city", "okaloosa": "fort walton beach",
               "lakecity": "lake city", "cfl": "sebring"}

SERIES_MIN = 3  # this many no-price, no-photo ads with one title template are one cross-posted series
# words a series' titles swap around ("Florida Landscape and Wildlife Scenic Paintings", "... Oil Art",
# "... Nature Paintings"); what is left, as a set, is the template
_FILLER = {"and", "art", "arts", "artwork", "artworks", "artistic", "original", "originals", "painting", "paintings",
           "painted", "scene", "scenes", "scenic", "nature", "oil", "oils", "work", "works", "inspired", "themed",
           "the", "of", "with"}

_LIST = '<ol class="cl-static-search-results">'
_RESULT = re.compile(r'<li class="cl-static-search-result"[^>]*>(.*?)</li>', re.S)
_SEARCH_LD = re.compile(r'<script type="application/ld\+json" id="ld_searchpage_results"\s*>\s*(\{.*?\})\s*</script>', re.S)
_POSTING_LD = re.compile(r'<script type="application/ld\+json" id="ld_posting_data"\s*>\s*(\{.*?\})\s*</script>', re.S)


def search_url(words):
    url = SEARCH + quote_plus(words)
    if len(url) - len(SEARCH) > MAX_QUERY:
        raise ValueError(f"query too long for Craigslist: {words!r}")
    return url


def _text(fragment):
    return re.sub(r"\s+", " ", htmllib.unescape(re.sub(r"<[^>]+>", " ", fragment or ""))).strip()


def parse_price(text):
    """'$2,500' -> 2500. Missing, $0 and $1 placeholder prices -> None."""
    m = re.search(r"\$\s*([\d,]+)", text or "")
    if not m:
        return None
    value = int(m.group(1).replace(",", "") or 0)
    return value if value > 1 else None


def _number(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number else None  # not NaN


def _place(ld):
    """(town, state code, lat, lon, postal code) from a schema.org Offer's availableAtOrFrom."""
    spot = ((ld or {}).get("offers") or {}).get("availableAtOrFrom") or {}
    address, geo = spot.get("address") or {}, spot.get("geo") or {}
    lat, lon = _number(geo.get("latitude")), _number(geo.get("longitude"))
    if lat is None or lon is None or not (-90 <= lat <= 90 and -180 <= lon <= 180) or (lat == 0 and lon == 0):
        lat = lon = None
    return (htmllib.unescape(address.get("addressLocality") or "").strip(), (address.get("addressRegion") or "").strip().lower(),
            lat, lon, (address.get("postalCode") or "").strip())


def _images(ld):
    images = (ld or {}).get("image") or []
    return [htmllib.unescape(url) for url in (images if isinstance(images, list) else [images]) if isinstance(url, str)][:8]


def is_results_page(page):
    return _LIST in page


def parse_search(page, query_kind="direct"):
    """Return the listings on one search results page.

    The plain list has every result (title, price, place words, link). The page's JSON-LD adds, for
    priced results only, the town, state, map spot and photos; it has no links, so the two are joined
    by title in page order.
    """
    queue = defaultdict(deque)
    found_ld = _SEARCH_LD.search(page)
    if found_ld:
        try:
            for entry in json.loads(found_ld.group(1)).get("itemListElement") or []:
                item = entry.get("item") or {}
                queue[_text(item.get("name"))].append(item)
        except (ValueError, AttributeError):
            pass
    found = []
    for block in _RESULT.findall(page):
        link = re.search(r'href="([^"]+)"', block)
        title = re.search(r'<div class="title">(.*?)</div>', block, re.S)
        if not (link and title):
            continue
        url, title = htmllib.unescape(link.group(1)), _text(title.group(1))
        price = re.search(r'<div class="price">(.*?)</div>', block, re.S)
        words = re.search(r'<div class="location">(.*?)</div>', block, re.S)
        item = {
            "id": f"{NAME}:{url.rstrip('/').rsplit('/', 1)[-1].removesuffix('.html')}",
            "source": NAME, "url": url, "title": title,
            "price": parse_price(_text(price.group(1))) if price else None,
            "town": _text(words.group(1)).title() if words else "", "query_kind": query_kind,
        }
        ld = queue[title].popleft() if queue[title] else None
        if ld:
            town, state, lat, lon, _ = _place(ld)
            item["town"] = town or item["town"]
            if state:
                item["state"] = state
            if lat is not None:
                item["lat"], item["lon"] = lat, lon
            photos = _images(ld)
            if photos:
                item["image_url"], item["photos"] = photos[0], photos
        found.append(item)
    return found


def _map_spot(page):
    """The seller's map spot: (lat, lon, accuracy) from <div id="map" data-latitude=...>, or Nones."""
    tag = re.search(r'<div[^>]*\bid="map"[^>]*>', page)
    if not tag:
        return None, None, None
    attrs = dict(re.findall(r'data-(latitude|longitude|accuracy)="([-\d.]+)"', tag.group(0)))
    lat, lon = _number(attrs.get("latitude")), _number(attrs.get("longitude"))
    if lat is None or lon is None or not (-90 <= lat <= 90 and -180 <= lon <= 180) or (lat == 0 and lon == 0):
        return None, None, None
    accuracy = _number(attrs.get("accuracy"))
    return lat, lon, int(accuracy) if accuracy is not None else None


def _date(page, label):
    m = re.search(rf'<p class="postinginfo reveal">\s*{label}:?\s*<time[^>]*datetime="(\d{{4}}-\d\d-\d\d)', page, re.I)
    return m.group(1) if m else ""


def parse_listing(page):
    """Return what a listing's own page adds. Missing parts are None or ''.

    Keys: image_url, photos, body, town, state, postal_code, price, lat, lon, accuracy, region,
    category, posted, updated.
    """
    ld = None
    found_ld = _POSTING_LD.search(page)
    if found_ld:
        try:
            ld = json.loads(found_ld.group(1))
        except ValueError:
            ld = None
    image = re.search(r'<meta property="og:image" content="([^"]+)"', page)
    body = re.search(r'<section id="postingbody">(.*?)</section>', page, re.S)
    price = re.search(r'<span class="price">([^<]*)', page)
    region = re.search(r'<li class="crumb area">.*?href="(?:https://[a-z]+\.craigslist\.org)?/area/([a-z]+)"', page, re.S)
    category = re.search(r'<li class="crumb category">.*?[?&]cat=([a-z]+)', page, re.S)
    town, state, ld_lat, ld_lon, postal = _place(ld)
    if not town:
        found_town = re.search(r'"addressLocality":"([^"]+)"', page)
        town = htmllib.unescape(found_town.group(1)) if found_town else ""
    lat, lon, accuracy = _map_spot(page)
    if lat is None and ld_lat is not None:
        lat, lon = ld_lat, ld_lon
    text = _text(body.group(1)) if body else ""
    photos = _images(ld)
    return {
        "lat": lat, "lon": lon, "accuracy": accuracy,
        "image_url": htmllib.unescape(image.group(1)) if image else (photos[0] if photos else None),
        "photos": photos,
        "body": re.sub(r"^QR Code Link to This Post\s*", "", text),
        "town": town, "state": state, "postal_code": postal,
        "price": parse_price(price.group(1)) if price else None,
        "region": region.group(1) if region else "", "category": category.group(1) if category else "",
        "posted": _date(page, "posted"), "updated": _date(page, "updated"),
    }


def _apply(item, detail):
    item["body"] = detail["body"]
    for key in ("image_url", "town", "state", "postal_code", "region", "category", "posted", "updated"):
        if detail.get(key):
            item[key] = detail[key]
    if detail.get("photos"):
        item["photos"] = detail["photos"]
    if detail["price"] is not None:
        item["price"] = detail["price"]
    if detail["lat"] is not None:
        item["lat"], item["lon"] = detail["lat"], detail["lon"]
        if detail["accuracy"] is not None:
            item["pin_accuracy"] = detail["accuracy"]


def _in_florida(item):
    return item.get("state", "fl") in ("fl", "florida")


def sweep(ctx, queries=QUERIES):
    """Search once per query, then open each new promising listing once. Returns (items, stats).

    ctx.fetch(url) -> page text. ctx.known: ids already stored, whose pages are not opened again.
    ctx.old: stored listings, whose stored wording is reused so they are judged the same way daily.
    Items carry "body" for classification; it is not published.
    """
    by_id, ok, failed, opened, elsewhere, layout, blocked = {}, 0, 0, 0, 0, False, None
    # the tells an opened page had, kept by id: a stored listing is judged again from its 220-character
    # snippet, which can miss the tells that made it a maybe (words from the ad, nothing private)
    noted = ctx.notes(NAME).setdefault("tells", {})
    for words, kind in queries:
        try:
            page = ctx.fetch(search_url(words))
        except Blocked as error:
            blocked = str(error)
            break
        except Exception:
            failed += 1
            continue
        if not is_results_page(page):
            layout = True
            failed += 1
            continue
        ok += 1
        for item in parse_search(page, kind):
            seen = by_id.get(item["id"])
            if seen is None or (seen["query_kind"] == "vague" and kind == "direct"):
                by_id[item["id"]] = item
    for item in list(by_id.values()):
        if not _in_florida(item):
            del by_id[item["id"]]
            elsewhere += 1
            continue
        stored = ctx.old.get(item["id"])
        if stored is not None:
            item["body"] = " ".join(part for part in (stored.get("snippet", ""), noted.get(item["id"], "")) if part)
            for key in ("image_url", "photos"):  # the search list has no photos for unpriced ads
                if stored.get(key) and not item.get(key):
                    item[key] = stored[key]
            continue
        if blocked or not worth_opening(item["title"], item["query_kind"]):
            continue
        try:
            detail = parse_listing(ctx.fetch(item["url"]))
        except Blocked as error:
            blocked = str(error)
            continue
        except Exception:
            continue
        opened += 1
        _apply(item, detail)
        found_tells = tells(item["body"])
        if found_tells:
            noted[item["id"]] = ", ".join(found_tells)
        if not _in_florida(item):
            del by_id[item["id"]]
            elsewhere += 1
    items = list(by_id.values())
    for item in items:
        item.setdefault("state", "fl")  # a Florida search; places with no state are taken as Florida
    if ok == len(queries) and not blocked:
        # keep the notes to ads still up, judged only on a day every search was read: a blocked or
        # failed search says nothing about which ads came down
        for key in [key for key in noted if key not in by_id]:
            del noted[key]
    collapsed = collapse(items)
    folded = fold_series(collapsed, keep=set(ctx.old))
    stats = {"read": len(items), "dupes": len(items) - len(folded), "pages_ok": ok, "pages_failed": failed,
             "opened": opened, "elsewhere": elsewhere, "series_folded": len(collapsed) - len(folded)}
    if blocked and not ok:
        stats.update(state="blocked", note=blocked)
    elif layout and not ok:
        stats.update(state="layout_changed", note="the search page no longer has its results list")
    elif ok and failed <= ok:
        stats["state"] = "online"
    else:
        stats["state"] = "failed"
    return folded, stats


def collapse(items):
    """Fold the same ad posted in several regions into one item flagged "multi-region"."""
    kept = {}
    for item in items:
        words = re.sub(r"[^a-z0-9]+", " ", (item.get("body") or "").lower()).strip()[:300]
        key = words or f"{re.sub(r'[^a-z0-9]+', ' ', item['title'].lower()).strip()}|{item.get('price')}"
        if key in kept:
            first = kept[key]
            if "multi-region" not in first.setdefault("flags", []):
                first["flags"].append("multi-region")
        else:
            kept[key] = item
    return list(kept.values())


def _template(title):
    """A title's template: its words less the filler a series swaps around, as a set."""
    words = set(re.sub(r"[^a-z0-9]+", " ", (title or "").lower()).split())
    return frozenset(words - _FILLER)


def fold_series(items, keep=()):
    """Fold a cross-posted series into its first ad, flagged "multi-region".

    A series is SERIES_MIN or more ads with no price and no photo whose titles share one template
    ("Florida Landscape and Wildlife Scene Art", "Florida Wildlife and Landscape Themed Paintings", ...).
    A bare ad whose template is part of a series' ("Original Florida Paintings") joins it too: in the
    2026-12-08 sweep that folds 26 of the 27 ads of one series. Ads with a price or a photo, and ads whose
    title names an artist or the Highwaymen, are never folded. Ids in keep (listings already stored) are
    never folded either, so the store does not mark them gone; the first of them stands for its series.
    Returns the items left, in their order.
    """
    bare = []
    for item in items:
        title = item.get("title") or ""
        key = _template(title)
        if (key and not item.get("price") and not item.get("image_url") and not item.get("photos")
                and not (mentions_highwaymen(title) or match_artist(title))):
            bare.append((item, key))
    counts = {}
    for _, key in bare:
        counts[key] = counts.get(key, 0) + 1
    anchors = sorted((key for key, count in counts.items() if count >= SERIES_MIN), key=len, reverse=True)
    series = {}
    for item, key in bare:
        home = next((anchor for anchor in anchors if key <= anchor), None)
        if home is not None:
            series.setdefault(home, []).append(item)
    gone = set()
    for members in series.values():
        first = next((member for member in members if member.get("id") in keep), members[0])
        if len(members) > 1:
            first["flags"] = sorted(set(first.get("flags") or []) | {"multi-region"})
        gone.update(id(member) for member in members if member is not first and member.get("id") not in keep)
    return [item for item in items if id(item) not in gone]
