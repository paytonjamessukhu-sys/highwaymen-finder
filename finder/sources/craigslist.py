"""Craigslist: one search page per Florida region per query, once a day.

Each promising new listing's own page is opened once, ever, for its photo, town and full wording.
"""
import html as htmllib
import re
import time
from urllib.parse import quote_plus

from ..classify import classify

NAME = "craigslist"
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
# (search words, kind). "vague" hits land in the "maybe" group unless something confirms them.
QUERIES = [("highwaymen", "direct"), ("highwayman painting", "direct"), ("old florida painting signed", "vague")]

_RESULT = re.compile(r'<li class="cl-static-search-result"[^>]*>(.*?)</li>', re.S)


def _text(fragment):
    return re.sub(r"\s+", " ", htmllib.unescape(re.sub(r"<[^>]+>", " ", fragment or ""))).strip()


def parse_price(text):
    """'$2,500' -> 2500. Missing, $0 and $1 placeholder prices -> None."""
    m = re.search(r"\$\s*([\d,]+)", text or "")
    if not m:
        return None
    value = int(m.group(1).replace(",", "") or 0)
    return value if value > 1 else None


def parse_search(page, region, query_kind="direct"):
    """Return the listings on one search results page."""
    found = []
    for block in _RESULT.findall(page):
        link = re.search(r'href="([^"]+)"', block)
        title = re.search(r'<div class="title">(.*?)</div>', block, re.S)
        if not (link and title):
            continue
        url = htmllib.unescape(link.group(1))
        price = re.search(r'<div class="price">(.*?)</div>', block, re.S)
        town = re.search(r'<div class="location">(.*?)</div>', block, re.S)
        found.append({
            "id": f"{NAME}:{url.rstrip('/').rsplit('/', 1)[-1].removesuffix('.html')}",
            "source": NAME, "url": url, "title": _text(title.group(1)),
            "price": parse_price(_text(price.group(1))) if price else None,
            "town": _text(town.group(1)).title() if town else "", "region": region, "state": "fl",
            "query_kind": query_kind,
        })
    return found


def _map_spot(page):
    """The seller's map spot: (lat, lon, accuracy in metres) from <div id="map" data-latitude=...>, or Nones."""
    tag = re.search(r'<div[^>]*\bid="map"[^>]*>', page)
    if not tag:
        return None, None, None
    attrs = dict(re.findall(r'data-(latitude|longitude|accuracy)="([-\d.]+)"', tag.group(0)))
    try:
        lat, lon = float(attrs["latitude"]), float(attrs["longitude"])
    except (KeyError, ValueError):
        return None, None, None
    if not (-90 <= lat <= 90 and -180 <= lon <= 180) or (lat == 0 and lon == 0):
        return None, None, None
    accuracy = attrs.get("accuracy")
    return lat, lon, int(float(accuracy)) if accuracy else None


def parse_listing(page):
    """Return {"image_url", "body", "town", "price", "lat", "lon", "accuracy"} from a listing's own page.

    Missing parts are None or ''.
    """
    image = re.search(r'<meta property="og:image" content="([^"]+)"', page)
    body = re.search(r'<section id="postingbody">(.*?)</section>', page, re.S)
    town = re.search(r'"addressLocality":"([^"]+)"', page)
    price = re.search(r'<span class="price">([^<]*)', page)
    text = _text(body.group(1)) if body else ""
    lat, lon, accuracy = _map_spot(page)
    return {
        "lat": lat, "lon": lon, "accuracy": accuracy,
        "image_url": htmllib.unescape(image.group(1)) if image else None,
        "body": re.sub(r"^QR Code Link to This Post\s*", "", text),
        "town": htmllib.unescape(town.group(1)) if town else "",
        "price": parse_price(price.group(1)) if price else None,
    }


def sweep(fetch, known_ids, pause=1.5, regions=REGIONS, queries=QUERIES):
    """Read every region. fetch(url) -> page text, raising on failure.

    known_ids: ids already stored, whose pages are not opened again.
    Returns (items, stats). Items carry "body" only when their page was opened this run.
    """
    by_id, ok, failed = {}, 0, 0
    for region in regions:
        for words, kind in queries:
            url = f"https://{region}.craigslist.org/search/sss?query={quote_plus(words)}"
            try:
                for item in parse_search(fetch(url), region, kind):
                    seen = by_id.get(item["id"])
                    if seen is None or (seen["query_kind"] == "vague" and kind == "direct"):
                        by_id[item["id"]] = item
                ok += 1
            except Exception:
                failed += 1
            time.sleep(pause)
    for item in by_id.values():
        if item["id"] in known_ids or classify(item["title"], "", item["query_kind"])["group"] == "junk":
            continue
        try:
            detail = parse_listing(fetch(item["url"]))
        except Exception:
            continue
        item["body"] = detail["body"]
        item["image_url"] = detail["image_url"]
        item["town"] = detail["town"] or item["town"]
        item["price"] = detail["price"] if detail["price"] is not None else item["price"]
        if detail["lat"] is not None:
            item["lat"], item["lon"] = detail["lat"], detail["lon"]
        time.sleep(pause)
    state = "online" if ok and failed <= ok else "failed"
    return list(by_id.values()), {"state": state, "pages_ok": ok, "pages_failed": failed,
                                  "regions": len(regions), "read": len(by_id)}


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
