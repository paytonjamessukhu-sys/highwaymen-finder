"""eBay, through its official Browse API (item_summary/search). Needs EBAY_APP_ID and EBAY_CERT_ID.

NOT YET RUN AGAINST THE LIVE API: written from eBay's published OpenAPI spec (Browse v1.20.4, saved
as research/classifieds/ebay/buy_browse_v1_oas3.yaml) and the "Buy API Field Filters" page (saved as
research/classifieds/ebay/docs_filters.txt), and tested with synthetic responses shaped like the
spec's SearchPagedCollection / ItemSummary (tests/fixtures/ebay/). Check field names against a real
response when the key arrives.

Rules from the spec that matter here:
- Without a buyingOptions filter, only Buy It Now listings come back, so auctions would be missed.
- The buyingOptions filter needs a leaf category: 551 is Paintings. A second, category-free query
  catches paintings filed elsewhere.
- shortDescription and itemLocation.city are only returned with fieldgroups=EXTENDED.
- q is at most 100 characters; (a, b) means a OR b.
- Filter values are written {A|B} and must be URL-encoded ("Query parameter values need to be URL
  encoded"): braces, pipes, colons, commas and spaces are all percent-encoded here.
Seller names are never stored (ItemSummary.seller is ignored), so the app can honestly claim eBay's
"I do not persist eBay data" exemption from the account-deletion notices.

Query kinds, each its own call(s), run in this order. The per-sweep budget is MAX_CALLS = 12 calls,
counting the OAuth token call; the default plan uses all 12 at most and usually about 8 (a query's
second page is only asked for when eBay says there is one):

  kind         calls  what
  newest       3 x 2  title searches (highwaymen words; artist names; category-free), newlyListed
  ending       2      the same keyword sets, auctions only, sort=endingSoonest, kept if ending <48h
  description  1      filter searchInDescription:true, q = highwaymen words (catches plain titles)
  charity      1      charity_ids = 8 Florida Goodwill EINs, no keyword, category 551, newlyListed
  pickup       1      local pickup within 75 mi of Fort Pierce (34950), Florida-landscape words

A fast hourly run asks for FAST_KINDS with pages=1: 1 token + 3 + 2 = 6 calls.
newest reads at most 2 pages (offsets 0 and 200, so the first 400 results of each title search): a
third page would take the default plan to 15 calls. The other kinds read their first page only.

When a listing missing today counts as gone (CONFIRMS_ABSENCE). run.py marks a stored listing gone
when every lane that reported it has CONFIRMS_ABSENCE and read normally. Most searches here are read
only in part (charity, a no-keyword search across eight Goodwills, has far more than 200 paintings,
so yesterday's items slip off its first page within days), so a constant True would call listings
gone that are still for sale and flag them "relisted" when they turn up again. So each sweep sets
CONFIRMS_ABSENCE itself, before run.py reads it: True only when every stored eBay listing missing
today was found, the last time it was found, by a search this sweep read to its end (eBay gave no
next page). A listing stored before these records were kept counts as found by the newest searches,
the only kind the lane used to run, and needs all of them read to their end. One unconfirmable
listing holds all of today's eBay absences back (run.py takes one answer per lane); they are taken up
on a later day, and run.py ends anything unreported for 30 days anyway. Which searches found each
kept listing is remembered in ctx.memory["ebay"]["found_in"] ({id: ["newest0", "charity0", ...]},
the kind plus the search's place in it), only for listings classify keeps, pruned to stored live
ones. stats["absence"] = {"missing": n, "unconfirmed": n} says what happened.
"""
import base64
import datetime
import json
import math
import re
import urllib.error
import urllib.parse
import urllib.request

from ..artists import match_artist, mentions_highwaymen
from ..classify import classify
from ..ebay_shared import FLORIDA_ZIP3, buying_from_options, listing_id

NAME = "ebay"
LABEL = "eBay"
CONFIRMS_ABSENCE = False  # set by every sweep(); see "When a listing missing today counts as gone" above
TOKEN_URL = "https://api.ebay.com/identity/v1/oauth2/token"
SEARCH_URL = "https://api.ebay.com/buy/browse/v1/item_summary/search"
CATEGORY = "551"  # Paintings, a leaf category (buyingOptions needs one)
MAX_CALLS = 12  # per sweep, the OAuth token call included
LIMIT = 200  # spec: limit Max 200; offset must be a multiple of it
COUNTRY = "itemLocationCountry:US"
ALL_BUYING = "buyingOptions:{FIXED_PRICE|AUCTION|BEST_OFFER}"
BUYING = ALL_BUYING  # kept for older callers
HIGHWAYMEN_Q = "(highwaymen, highwayman)"
ARTISTS_Q = "(harold newton, alfred hair, al black, mary ann carroll, james gibson, sam newton)"
# (q, category or None, query_kind) for the "newest" kind
QUERIES = [(HIGHWAYMEN_Q, CATEGORY, "direct"),
           ("highwaymen painting", None, "direct"),
           (ARTISTS_Q, CATEGORY, "direct")]
ENDING_QUERIES = [HIGHWAYMEN_Q, ARTISTS_Q]  # "ending" kind, both in category 551
ENDING_WITHIN = datetime.timedelta(hours=48)
# "pickup" kind: Fort Pierce, the Highwaymen's home town. Filter field filters doc: deliveryOptions
# "must be used with the pickupCountry, pickupPostalCode, pickupRadius, and pickupRadiusUnit filters"
# (spec error 12010: "There are four filters required for local pickup"); pickupRadiusUnit Valid Values: mi.
PICKUP_POSTAL, PICKUP_RADIUS_MI = "34950", 75
PICKUP_Q = "(landscape, seascape, florida, highwaymen, highwayman)"
# "charity" kind. Spec, charity_ids: "In the US, this is the Employer Identification Number (EIN)";
# "Up to 20 comma-separated charity_ids may be specified in each query", and they "may be combined
# with category_ids and/or q". EINs from the ProPublica Nonprofit API (research/edge/thrift-estate-
# verify/samples/propublica_goodwill_fl.json). That eBay's charity id equals the EIN for these eight
# is the spec's rule but unverified for them until the key arrives. Foundations and service arms
# that run no stores are left out.
FLORIDA_GOODWILL_EINS = {
    "590866126": "Goodwill Industries of South Florida (Miami)",
    "591197040": "Gulfstream Goodwill Industries (Mangonia Park; Treasure Coast stores)",
    "590908166": "Goodwill Industries of Central Florida (Orlando)",
    "590718492": "Goodwill Industries-Suncoast (St Petersburg)",
    "592074391": "Goodwill Industries Manasota (Bradenton)",
    "596196141": "Goodwill Industries of Southwest Florida (Fort Myers)",
    "590637858": "Goodwill Industries of North Florida (Jacksonville)",
    "591279499": "Goodwill Industries Big Bend (Tallahassee)",
}
EXCLUDE = (" -style -inspired -reproduction -repro -tribute")  # words that mark an item as not an original

KINDS = ("newest", "ending", "description", "charity", "pickup")
FAST_KINDS = ("newest", "ending")  # for an hourly run: sweep(ctx, kinds=FAST_KINDS, pages=1)
PAGED_KINDS = {"newest"}  # the only kind read past its first page
# Every painting a charity search returns goes to classify ("vague": it needs MIN_TELLS Highwaymen tells
# in title + shortDescription). The lane filters no words of its own: an untitled Goodwill painting
# whose shortDescription says "Upson board, 1960s, crown molding" is exactly the find wanted.


def _http(method, url, headers, data=None):
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))


def in_florida(location):
    """True when an item's location is in Florida. eBay masks zip codes ('329**'); the prefix is enough."""
    location = location or {}
    state = (location.get("stateOrProvince") or "").strip().lower()
    if state in ("fl", "florida"):
        return True
    return (location.get("country") or "US") == "US" and str(location.get("postalCode") or "")[:3] in FLORIDA_ZIP3


def _dollars(amount):
    """A ConvertedAmount ({"value": "6400.00", "currency": "USD"}) -> 6400, or None."""
    try:
        return int(float((amount or {}).get("value")))
    except (TypeError, ValueError):
        return None


def _dollars_up(amount):
    """A ConvertedAmount -> whole dollars rounded up ("0.99" -> 1, "1.50" -> 2), or None. For bids: a
    99-cent bid is a bid, and must not read as no bid at all."""
    try:
        return math.ceil(float((amount or {}).get("value")))
    except (TypeError, ValueError, OverflowError):
        return None


def _when(stamp):
    """eBay's UTC stamp ('2026-12-09T20:00:00.000Z') -> aware datetime, or None."""
    try:
        return datetime.datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None


def to_listing(summary, query_kind="direct"):
    """Map one eBay ItemSummary to our listing shape. ItemSummary.seller is never read."""
    location = summary.get("itemLocation") or {}
    options = summary.get("buyingOptions") or []
    auction = "AUCTION" in options
    # currentBidPrice: "the current highest bid for an auction item ... only returned for auction items"
    bid = _dollars(summary.get("currentBidPrice")) if auction else None
    price = bid if bid else _dollars(summary.get("price"))
    key = listing_id(summary.get("legacyItemId") or summary.get("itemId"))
    listing = {
        "id": key, "source": NAME, "url": summary.get("itemWebUrl") or "",
        "title": summary.get("title") or "", "price": price if price and price > 1 else None,
        "town": (location.get("city") or "").title(), "query_kind": query_kind,
        "state": (location.get("stateOrProvince") or "").lower(), "postal_code": location.get("postalCode") or "",
        "image_url": (summary.get("image") or {}).get("imageUrl"),
        # itemOriginDate: "first made available. This date will be retained if an item is relisted"
        "posted": (summary.get("itemOriginDate") or summary.get("itemCreationDate") or "")[:10],
        "buying": buying_from_options(options),
    }
    # shortDescription (fieldgroups=EXTENDED): condition and item aspects. Classify reads title + body.
    short = re.sub(r"\s+", " ", summary.get("shortDescription") or "").strip()
    if short:
        listing["body"] = short
    # marketingPrice.originalPrice: "the monetary amount of the item without the discount"
    original = _dollars((summary.get("marketingPrice") or {}).get("originalPrice"))
    if original and original > 1:
        listing["original_price"] = original
    if listing["state"] == "florida" or in_florida(location):
        listing["state"] = "fl"
    elif len(listing["state"]) != 2:
        listing["state"] = ""  # somewhere else in the US; the masked zip places it
    if auction:
        listing["auction_ends"] = summary.get("itemEndDate")  # UTC, yyyy-MM-ddThh:mm:ss.sssZ
        # currentBidPrice, rounded up and without price's > $1 rule: a Newton sitting at $0.99 hours
        # before the end is the most underbid auction there is. Only if eBay leaves currentBidPrice
        # out ("only returned for auction items", so it should not) does the price stand in.
        listing["current_bid"] = _dollars_up(summary.get("currentBidPrice") or summary.get("price"))
        if summary.get("bidCount") is not None:  # "only returned for auction items"
            try:
                listing["bids"] = int(summary["bidCount"])
            except (TypeError, ValueError):
                pass
    return listing


def search_url(q, category, offset=0, filters=None, sort="newlyListed", charity_ids=None, limit=LIMIT):
    """One item_summary/search URL. filters: the field filters, joined with commas into one filter
    parameter (spec example: filter=price:[10..50],sellers:{rpseller|bigSal}). Every value is
    percent-encoded, spaces as %20 (the spec's example: q=%28iphone%2c%20ipad%29)."""
    if filters is None:
        filters = [COUNTRY, ALL_BUYING]
    params = {}
    if q:
        params["q"] = q
    if category:
        params["category_ids"] = category
    if charity_ids:
        params["charity_ids"] = ",".join(charity_ids)
    params.update({"filter": ",".join(filters), "fieldgroups": "EXTENDED", "sort": sort,
                   "limit": limit, "offset": offset})
    return f"{SEARCH_URL}?{urllib.parse.urlencode(params, quote_via=urllib.parse.quote)}"


def _title_q(q):
    return q + EXCLUDE if len(q + EXCLUDE) <= 100 else q


def plan(kinds=KINDS, queries=QUERIES, now=None):
    """The searches a sweep makes: [(kind, query_kind, url_for(offset))], in KINDS order."""
    now = now or datetime.datetime.now(datetime.timezone.utc)
    searches = []
    for kind in [kind for kind in KINDS if kind in kinds]:
        if kind == "newest":
            for q, category, query_kind in queries:
                searches.append((kind, query_kind, lambda offset, q=q, c=category: search_url(_title_q(q), c, offset)))
        elif kind == "ending":
            # itemEndDate:[..<end>] ("If only specifying the end range value, the two dots are required")
            until = (now + ENDING_WITHIN).strftime("%Y-%m-%dT%H:%M:%SZ")
            for q in ENDING_QUERIES:
                filters = [COUNTRY, "buyingOptions:{AUCTION}", f"itemEndDate:[..{until}]"]
                searches.append((kind, "direct", lambda offset, q=q, f=filters: search_url(
                    _title_q(q), CATEGORY, offset, f, sort="endingSoonest")))
        elif kind == "description":
            # searchInDescription:true: "Only items with a title or description matching the specified
            # keyword are returned". No -exclusions: a description saying "not a reproduction" is wanted.
            filters = [COUNTRY, ALL_BUYING, "searchInDescription:true"]
            searches.append((kind, "description", lambda offset, f=filters: search_url(
                HIGHWAYMEN_Q, CATEGORY, offset, f)))
        elif kind == "charity":
            searches.append((kind, "vague", lambda offset: search_url(
                None, CATEGORY, offset, [COUNTRY, ALL_BUYING], charity_ids=list(FLORIDA_GOODWILL_EINS))))
        elif kind == "pickup":
            # itemLocationCountry "is ignored when used with the pickup... filters", so it is left out
            filters = [ALL_BUYING, "deliveryOptions:{SELLER_ARRANGED_LOCAL_PICKUP}", "pickupCountry:US",
                       f"pickupPostalCode:{PICKUP_POSTAL}", f"pickupRadius:{PICKUP_RADIUS_MI}", "pickupRadiusUnit:mi"]
            searches.append((kind, "vague", lambda offset, f=filters: search_url(PICKUP_Q, CATEGORY, offset, f)))
    return searches


def planned_calls(kinds=KINDS, queries=QUERIES, pages=2):
    """The most calls a sweep can make, the token call included."""
    return 1 + sum(pages if kind in PAGED_KINDS else 1 for kind, _, _ in plan(kinds, queries))


def _says_highwaymen(item):
    text = f"{item['title']} {item.get('body', '')}"
    return mentions_highwaymen(text) or bool(match_artist(text))


def _keep(kind, item, now):
    """Lane-side choices per kind; everything kept still goes through classify, which alone decides
    what a listing is."""
    if kind == "ending":
        ends = _when(item.get("auction_ends"))
        return bool(ends) and now <= ends <= now + ENDING_WITHIN
    return True


def sweep(ctx, http=_http, queries=QUERIES, pages=2, kinds=None, now=None):
    """Return (items, stats). Without credentials: ([], {"state": "needs_key"}).

    kinds: which query kinds to run (default: all of KINDS, or EBAY_KINDS from the environment,
    comma-separated). Never more than MAX_CALLS calls, the token call included.

    Every item in the US is kept: Highwaymen paintings ship, and the site can show Florida alone.
    Its location (masked zip, sometimes city and state) is what places the aggregator lane's
    (floridahighwaymen.py) copies of the same listings on the map.

    stats["complete"] is False when the sweep did not read everything a full sweep reads (some
    kinds not asked for, a kind failed, the budget ran out, or a query had more pages than `pages`).
    Absence from such a sweep, and from the first-page-only kinds (charity, pickup, description,
    ending), does not mean a listing came down. Sets the module's CONFIRMS_ABSENCE for run.py, which
    reads it after the sweep, and reports stats["absence"]: see the module docstring.
    """
    global CONFIRMS_ABSENCE
    CONFIRMS_ABSENCE = False  # until this sweep shows otherwise
    env = ctx.env
    app_id, cert_id = env.get("EBAY_APP_ID"), env.get("EBAY_CERT_ID")
    if not (app_id and cert_id):
        return [], {"state": "needs_key", "read": 0}
    if kinds is None:
        wanted = [k.strip() for k in (env.get("EBAY_KINDS") or "").split(",") if k.strip() in KINDS]
        kinds = tuple(wanted) or KINDS
    now = now or datetime.datetime.now(datetime.timezone.utc)
    try:
        basic = base64.b64encode(f"{app_id}:{cert_id}".encode()).decode()
        token = http("POST", TOKEN_URL,
                     {"Authorization": f"Basic {basic}", "Content-Type": "application/x-www-form-urlencoded"},
                     b"grant_type=client_credentials&scope=https%3A%2F%2Fapi.ebay.com%2Foauth%2Fapi_scope")["access_token"]
    except Exception as error:
        return [], {"state": "failed", "read": 0, "note": type(error).__name__}
    headers = {"Authorization": f"Bearer {token}", "X-EBAY-C-MARKETPLACE-ID": "EBAY_US"}
    by_id, calls, blocked, answered = {}, 1, None, set()
    finished, found_in, dropped, nth = set(), {}, set(), {}
    per_kind = {kind: {"calls": 0, "read": 0, "kept": 0, "state": "ok"} for kind in KINDS if kind in kinds}
    complete = set(per_kind) == set(KINDS)
    for kind, query_kind, url_for in plan(kinds, queries, now):
        record = per_kind[kind]
        search = f"{kind}{nth.setdefault(kind, 0)}"  # "newest0", "newest1", ..., "charity0"
        nth[kind] += 1
        for page_number in range(pages if kind in PAGED_KINDS else 1):
            if blocked or calls >= MAX_CALLS:
                stop = "blocked" if blocked else "budget"
                record["state"] = f"partial: {stop}" if kind in answered else stop
                complete = False
                break
            try:
                page = http("GET", url_for(page_number * LIMIT), headers)
            except urllib.error.HTTPError as error:
                calls += 1
                record["calls"] += 1
                complete = False
                if error.code in (401, 403, 429):  # turned away or over quota: stop for the day
                    blocked = f"HTTP {error.code}"
                record["state"] = f"failed: HTTP {error.code}"
                break
            except Exception as error:
                calls += 1
                record["calls"] += 1
                record["state"] = f"failed: {type(error).__name__}"
                complete = False
                break
            calls += 1
            record["calls"] += 1
            answered.add(kind)
            summaries = page.get("itemSummaries") or []
            for summary in summaries:
                record["read"] += 1
                item = to_listing(summary, query_kind)
                if query_kind == "description":
                    # matched somewhere in the description, which the API does not return: only the
                    # title or shortDescription saying so makes it a direct find
                    item["query_kind"] = "direct" if _says_highwaymen(item) else "vague"
                if not _keep(kind, item, now):
                    dropped.add(item["id"])  # returned but not passed on: its absence proves nothing
                    continue
                record["kept"] += 1
                _add(by_id, item, kind)
                found_in.setdefault(item["id"], [])
                if search not in found_in[item["id"]]:
                    found_in[item["id"]].append(search)
            if not page.get("next") or not summaries:
                finished.add(search)  # read to its end: whatever it did not return, it does not have
                break
            if page_number == (pages if kind in PAGED_KINDS else 1) - 1:
                complete = False  # eBay has more pages than this sweep reads
    good = [kind for kind in per_kind if kind in answered]
    absence = _absence(ctx, by_id, found_in, finished, dropped, len(queries))
    CONFIRMS_ABSENCE = bool(good) and absence["unconfirmed"] == 0
    stats = {"read": len(by_id), "in_florida": sum(1 for item in by_id.values() if item["state"] == "fl"),
             "calls": calls, "kinds": per_kind, "complete": complete, "absence": absence}
    if good:
        stats["state"] = "online"
    elif blocked:
        stats.update(state="blocked", note=blocked)
    else:
        stats.update(state="failed", note="; ".join(f"{k}: {r['state']}" for k, r in per_kind.items())[:200])
    if not complete and good:
        missing = [k for k in KINDS if k not in per_kind]
        trouble = [f"{k} {r['state']}" for k, r in per_kind.items() if r["state"] != "ok"]
        stats["note"] = ("partial read: " + ", ".join(trouble + [f"{k} not asked" for k in missing])
                         if trouble or missing else "partial read: more pages than this sweep reads")[:200]
    return list(by_id.values()), stats


def _absence(ctx, by_id, found_in, finished, dropped, newest_searches):
    """Count the stored live eBay listings missing today and those whose absence this sweep cannot
    vouch for, and update the lane's records of which searches found each listing (see the module
    docstring). Returns {"missing": n, "unconfirmed": n}."""
    old = getattr(ctx, "old", None) or {}
    notes = ctx.notes(NAME) if hasattr(ctx, "notes") else {}
    records = notes.get("found_in") or {}
    live = {key for key, listing in old.items() if listing.get("status") == "live"
            and NAME in (listing.get("lanes") or [listing.get("source")])}
    missing = sorted(live - set(by_id))
    unconfirmed = 0
    for key in missing:
        searches = records.get(key)
        if searches:
            confirmed = any(search in finished for search in searches)
        else:  # stored before records were kept: the old lane ran only the newest searches
            confirmed = all(f"newest{n}" in finished for n in range(newest_searches))
        if key in dropped or not confirmed:
            unconfirmed += 1
    kept = {key: value for key, value in records.items() if key in live and key not in by_id}
    for key, searches in found_in.items():
        item = by_id[key]
        if classify(item["title"], item.get("body", ""), item["query_kind"])["group"] != "junk":
            kept[key] = searches
    notes["found_in"] = kept
    return {"missing": len(missing), "unconfirmed": unconfirmed}


def _add(by_id, item, kind):
    """One listing per id; a direct find wins over a vague one, and every kind that found it is kept."""
    first = by_id.get(item["id"])
    if first is None:
        item["found_by"] = [kind]
        by_id[item["id"]] = item
        return
    if kind not in first["found_by"]:
        first["found_by"].append(kind)
    if first["query_kind"] == "vague" and item["query_kind"] == "direct":
        first["query_kind"] = "direct"
    for key, value in item.items():
        if value not in (None, "", []) and first.get(key) in (None, "", []):
            first[key] = value
