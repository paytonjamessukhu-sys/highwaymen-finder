"""Chairish (vintage and art marketplace): the newest product sitemaps, then each new match's own page.

Chairish's search is disallowed by robots.txt, so it is never used. Instead, once a day:
  1. the sitemap index (robots.txt names it),
  2. the 3 newest product sitemap pages (product ids ascend, so the last pages hold the newest
     listings; 3 pages so a listing approved a few days after it was made is not missed),
  3. at most 10 product pages: new listings whose web address (slug) names the Highwaymen or a
     Highwaymen artist. Listings already stored are not reopened. A page opened and turned down (not
     for sale, sold, removed, unreadable, or junk once its description is read) is remembered in
     ctx.notes("chairish") and not opened again for 21 days, longer than it stays in the newest pages.
     A page that could not be fetched for any other reason (a network error) is tried again the next
     day, as is a match that did not fit in today's 10.
That is 14 requests at most (plus robots.txt, which fetch.py reads once a run). If the site turns us
away at any point, nothing more is asked for that day.

This lane only sees new listings, so a stored listing missing from today's pages has not
necessarily sold (CONFIRMS_ABSENCE = False); run.py expires listings nothing reports for 30 days.
A stored listing that shows up in the newest pages again is returned from the sitemap alone.

Matching relies on the seller putting the name in the title. Older stock (before this lane started)
is not seen; Chairish's own saved-search emails for "highwaymen" are the backstop.

Note for the owner: Chairish's terms of service could not be read from here (support.chairish.com
showed a Cloudflare check). Please skim them for anything about automated reading; you can switch
this lane off with SOURCES_OFF=chairish.

Checked against pages saved 2026-12-08. Not yet verified live: a run of the full lane end to end, and
what a product page that is still up but no longer for sale looks like (we skip anything not "InStock").
"""
import datetime
import html as htmllib
import json
import re

from ..classify import classify
from ..fetch import Blocked, NotAllowed

NAME = "chairish"
LABEL = "Chairish"
CONFIRMS_ABSENCE = False
INDEX = "https://www.chairish.com/sitemap.xml"
NEWEST_PAGES = 3
MAX_PRODUCTS = 10
REMEMBER_DAYS = 21  # how long a turned-down product id is skipped (status.json, which is public: ids only)

# Highwaymen words and the 26 artists' full names as they appear in a slug. Hyphen-anchored on both
# sides: "al-black" alone would hit "charcoal-black-...-rug" and "crystal-black-...-clutch-bag".
_WORDS = ["highwaym[ae]n", "highway-m[ae]n", "hiwaym[ae]n", "florida-highway"]
_NAMES = ["curtis-arnett", "hezekiah-baker", "al-black", "ellis-buckner", "george-buckner", "robert-butler",
          "mary-ann-carroll", "maryann-carroll", "johnny-daniels", "willie-daniels", "rodney-demps",
          "james-gibson", "alfred-hair", "isaac-knight", "robert-lewis", "john-maynor", "roy-mc-?c?lendon",
          "alfonso-moran", "harold-newton", "lemuel-newton", "sam-newton", "willie-reagan",
          "livingston-roberts", "cornell-smith", "carnell-smith", "charles-walker", "sylvester-wells",
          "charles-wheeler"]
_HIGHWAYMEN_SLUG = re.compile(rf"(?:^|-)(?:{'|'.join(_WORDS)})(?:-|$)")
_ARTIST_SLUG = re.compile(rf"(?:^|-)(?:{'|'.join(_NAMES)})(?:-|$)")

_INDEX_PAGE = re.compile(r"<loc>\s*(https://www\.chairish\.com/sitemap_products\.xml(?:\?p=(\d+))?)\s*</loc>")
_URL = re.compile(r"<url>(.*?)</url>", re.S)
_LOC = re.compile(r"<loc>\s*(https://www\.chairish\.com/product/(\d+)/([a-z0-9-]+))\s*</loc>")
_LASTMOD = re.compile(r"<lastmod>(\d{4}-\d\d-\d\d)")
_IMAGE = re.compile(r"<image:loc>([^<]+)</image:loc>")
_IMAGE_TITLE = re.compile(r"<image:title>([^<]*)</image:title>")
_GEO = re.compile(r"<image:geo_location>([^<]*)</image:geo_location>")
_LD = re.compile(r'<script[^>]*type="application/ld\+json"[^>]*>(.*?)</script>', re.S)
_CANONICAL = re.compile(r'<link rel="canonical" href="([^"]+)"')

US_STATES = set("al ak az ar ca co ct de dc fl ga hi id il in ia ks ky la me md ma mi mn ms mo mt ne nv nh nj nm "
                "ny nc nd oh ok or pa ri sc sd tn tx ut vt va wa wv wi wy pr".split())


def slug_match(slug):
    """0 if the slug names Highwaymen, 1 if it names an artist, None if neither (lower is opened first)."""
    if _HIGHWAYMEN_SLUG.search(slug or ""):
        return 0
    if _ARTIST_SLUG.search(slug or ""):
        return 1
    return None


def _state(code):
    """A real two-letter US state code, lowercased, or "". Chairish's addressRegion is often junk ("LFP")."""
    code = (code or "").strip().lower()
    return code if code in US_STATES else ""


def newest_pages(index, count=NEWEST_PAGES):
    """The product sitemap URLs from the index, newest (highest page number) first."""
    pages = {int(number or 1): htmllib.unescape(url) for url, number in _INDEX_PAGE.findall(index)}
    return [pages[n] for n in sorted(pages, reverse=True)[:count]]


def parse_sitemap(xml):
    """Every product on one product sitemap page: id, url, slug, title, lastmod, image, town, state.

    Title comes from <image:title>; town and state from <image:geo_location> ("Miami, FL").
    """
    found = []
    for block in _URL.findall(xml):
        loc = _LOC.search(block)
        if not loc:
            continue
        url, product_id, slug = loc.groups()
        title, image, geo, lastmod = (_IMAGE_TITLE.search(block), _IMAGE.search(block), _GEO.search(block),
                                      _LASTMOD.search(block))
        town, state = "", ""
        if geo:
            place = htmllib.unescape(geo.group(1))
            town, _, region = place.rpartition(",")
            state = _state(region)
            town = town.strip() if state else ""  # foreign places ("Roma, None") are left out
        found.append({
            "product_id": product_id, "url": url, "slug": slug,
            "title": htmllib.unescape(title.group(1)).strip() if title else slug.replace("-", " "),
            "lastmod": lastmod.group(1) if lastmod else "",
            "image_url": htmllib.unescape(image.group(1)) if image else None,
            "town": town, "state": state,
        })
    return found


def _price(value):
    """'325' or '325.00' -> 325. Missing, $0 and $1 placeholders, and nonsense (inf, lists) -> None."""
    if not isinstance(value, (str, int, float)) or isinstance(value, bool):
        return None
    try:
        price = int(float(str(value).replace(",", "")))
    except (TypeError, ValueError, OverflowError):
        return None
    return price if price > 1 else None


def _dict(value):
    """value if it is a JSON object, else {} (schema.org allows text or lists almost anywhere)."""
    return value if isinstance(value, dict) else {}


def _text(value):
    """A string field from JSON-LD, unescaped and stripped; anything that is not a string -> ""."""
    return htmllib.unescape(value).strip() if isinstance(value, str) else ""


def parse_product(page, product_id):
    """Read a product page. Returns {"gone": True} when the page is not this product (sold items
    redirect to the paintings collection, which fetch follows), a dict of fields when it is, or None
    when the page has neither shape (layout changed).

    Fields: title, price, available, seller, town, state, image_url, body.
    """
    canonical = _CANONICAL.search(page)
    if canonical and f"/product/{product_id}/" not in canonical.group(1):
        return {"gone": True}
    product = None
    for block in _LD.findall(page):
        try:
            data = json.loads(block)
        except ValueError:
            continue
        # the collection page has a list of other products; only a single Product object is this one
        if isinstance(data, dict) and data.get("@type") == "Product":
            if f"/product/{product_id}/" in str(data.get("url") or f"/product/{product_id}/"):
                product = data
                break
    if product is None:
        return None
    offers = product.get("offers")
    if isinstance(offers, list):
        offers = offers[0] if offers else {}
    offers = _dict(offers)
    seller = offers.get("seller")
    seller = seller if isinstance(seller, (dict, str)) else {}
    address = _dict(seller.get("address")) if isinstance(seller, dict) else {}
    price = _price(offers.get("price"))
    if price is None:
        meta = re.search(r'<meta property="product:price:amount" content="([\d.,]+)"', page)
        price = _price(meta.group(1)) if meta else None
    images = product.get("image") or []
    first = (images[0] if isinstance(images, list) and images else images) or {}
    # the 600 px thumbnail is plenty for the site; the "master" image can be very large
    image = (first.get("thumbnailUrl") or first.get("contentUrl")) if isinstance(first, dict) else first
    region = address.get("addressRegion")
    return {
        "gone": False,
        "title": _text(product.get("name")),
        "price": price,
        "available": "instock" in str(offers.get("availability") or "").lower(),
        "seller": _text(seller.get("name") if isinstance(seller, dict) else seller),
        "town": _text(address.get("addressLocality")),
        "state": _state(region if isinstance(region, str) else ""),
        "image_url": image if isinstance(image, str) else None,
        "body": _text(product.get("description")),
    }


def _item(entry):
    item = {"id": f"{NAME}:{entry['product_id']}", "source": NAME, "url": entry["url"], "title": entry["title"],
            "price": None, "town": entry["town"], "state": entry["state"], "image_url": entry["image_url"],
            "query_kind": "direct"}
    if entry["lastmod"]:
        item["updated"] = entry["lastmod"]
    return item


def _from_store(entry, stored):
    """A stored listing seen in today's sitemap: keep it live without opening its page again."""
    item = _item(entry)
    for key in ("title", "price", "town", "state", "seller", "image_url"):
        if stored.get(key) not in (None, ""):
            item[key] = stored[key]
    item["body"] = stored.get("snippet", "")
    return item


def _turned_down(ctx):
    """The ids opened and turned down in the last REMEMBER_DAYS days ({id: date}), pruned in place in
    the lane's notes. Entries that are not a date, or a damaged note, are dropped."""
    notes = ctx.notes(NAME)
    today = _date(ctx.today) or datetime.date.today()
    kept = {}
    old = notes.get("turned_down")
    for product_id, day in (old.items() if isinstance(old, dict) else ()):
        seen = _date(day)
        if seen and (today - seen).days <= REMEMBER_DAYS:
            kept[str(product_id)] = day
    notes["turned_down"] = kept
    return kept, today.isoformat()


def _date(text):
    try:
        return datetime.date.fromisoformat(text)
    except (TypeError, ValueError):
        return None


def sweep(ctx):
    """Read the index, the newest product sitemaps, then new matches' pages. Returns (items, stats)."""
    stats = {"read": 0, "pages_ok": 0, "pages_failed": 0, "matches": 0, "opened": 0, "gone": 0,
             "not_for_sale": 0, "unreadable": 0, "junk": 0, "fetch_errors": 0, "waiting": 0,
             "turned_down_before": 0}
    turned_down, today = _turned_down(ctx)
    try:
        index = ctx.fetch(INDEX)
    except Blocked as error:
        return [], dict(stats, state="blocked", note=str(error))
    except NotAllowed as error:
        return [], dict(stats, state="blocked", note=f"robots.txt now disallows {error}")
    except Exception as error:
        return [], dict(stats, state="failed", note=f"sitemap index: {type(error).__name__}")
    pages = newest_pages(index)
    if not pages:
        return [], dict(stats, state="layout_changed", note="the sitemap index no longer lists product sitemaps")

    entries, blocked, layout, sitemap_blocked = {}, None, False, None
    for number, url in enumerate(pages):
        try:
            xml = ctx.fetch(url)
        except (Blocked, NotAllowed) as error:
            blocked = sitemap_blocked = f"blocked after {number} of {len(pages)} product sitemaps: {error}"
            break
        except Exception:
            stats["pages_failed"] += 1
            continue
        found = parse_sitemap(xml)
        if not found:
            layout = True
            stats["pages_failed"] += 1
            continue
        stats["pages_ok"] += 1
        for entry in found:
            if slug_match(entry["slug"]) is not None:
                entries[entry["product_id"]] = entry
    stats["matches"] = len(entries)

    items, to_open = [], []
    for entry in entries.values():
        stored = ctx.old.get(f"{NAME}:{entry['product_id']}")
        if stored is not None:
            items.append(_from_store(entry, stored))
        elif entry["product_id"] in turned_down:
            stats["turned_down_before"] += 1
        elif classify(entry["title"], "", "direct")["group"] != "junk":  # e.g. "highwaymen style": not worth a visit
            to_open.append(entry)
    # Highwaymen-word slugs first, then artist names; newest first within each.
    to_open.sort(key=lambda e: (slug_match(e["slug"]), -int(e["product_id"])))
    stats["waiting"] = max(0, len(to_open) - MAX_PRODUCTS)  # tried again tomorrow while still in the newest pages
    rejected, unreadable = [], []  # ids turned down today; unreadable ones only if the layout still holds
    for entry in to_open[:MAX_PRODUCTS]:
        if blocked:
            break
        product_id = entry["product_id"]
        try:
            page = ctx.fetch(entry["url"])
        except (Blocked, NotAllowed) as error:
            blocked = str(error)
            break
        except Exception as error:
            stats["fetch_errors"] += 1
            if getattr(error, "code", None) in (404, 410):  # removed: final, unlike a network error
                rejected.append(product_id)
            continue
        stats["opened"] += 1
        try:
            detail = parse_product(page, product_id)
        except Exception:  # a page shape nobody foresaw must not cost the lane's other finds
            detail = None
        if detail is None:
            stats["unreadable"] += 1
            unreadable.append(product_id)
            continue
        if detail["gone"]:
            stats["gone"] += 1
            rejected.append(product_id)
            continue
        if not detail["available"]:
            stats["not_for_sale"] += 1
            rejected.append(product_id)
            continue
        item = _item(entry)
        for key in ("title", "price", "image_url", "seller", "body"):
            if detail[key] not in (None, ""):
                item[key] = detail[key]
        if detail["town"]:
            item["town"] = detail["town"]
            # the sitemap's state goes with the sitemap's town; keep it only if the towns agree
            if item["state"] and entry["town"].lower() != detail["town"].lower():
                item["state"] = ""
        if detail["state"]:
            item["state"] = detail["state"]
        if classify(item["title"], item.get("body", ""), "direct")["group"] == "junk":
            # run.py tosses it (and so never stores it); remember it so it is not opened again tomorrow
            stats["junk"] += 1
            rejected.append(product_id)
        items.append(item)

    layout_gone = stats["opened"] and stats["unreadable"] == stats["opened"]
    for product_id in rejected + ([] if layout_gone else unreadable):
        turned_down[product_id] = today

    stats["read"] = len(items)
    ok, failed = stats["pages_ok"], stats["pages_failed"]
    if sitemap_blocked:
        stats.update(state="blocked", note=sitemap_blocked)
    elif blocked and not ok:
        stats.update(state="blocked", note=blocked)
    elif layout and not ok:
        stats.update(state="layout_changed", note="the product sitemap no longer has <url> entries")
    elif layout_gone:
        stats.update(state="layout_changed", note="product pages no longer carry the Product JSON-LD")
    elif ok and failed <= ok:
        stats["state"] = "online"
        if blocked:
            stats["note"] = f"stopped opening product pages: {blocked}"
    else:
        stats.update(state="failed", note=f"{failed} of {len(pages)} product sitemaps could not be read")
    return items, stats
