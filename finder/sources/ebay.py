"""eBay, through its official Browse API. Needs EBAY_APP_ID and EBAY_CERT_ID.

NOT YET RUN AGAINST THE LIVE API: written from eBay's published OpenAPI spec (v1.20.4) and tested
with canned responses only. Check field names against a real response when the key arrives.

Rules from the spec that matter here:
- Without a buyingOptions filter, only Buy It Now listings come back, so auctions would be missed.
- The buyingOptions filter needs a leaf category: 551 is Paintings. A second, category-free query
  catches paintings filed elsewhere.
- city is only returned with fieldgroups=EXTENDED.
- q is at most 100 characters; (a, b) means a OR b.
Seller names are not stored, so the app can honestly claim eBay's "I do not persist eBay data"
exemption from the account-deletion notices.
"""
import base64
import json
import urllib.parse
import urllib.request

from ..ebay_shared import FLORIDA_ZIP3, listing_id

NAME = "ebay"
LABEL = "eBay"
CONFIRMS_ABSENCE = True
TOKEN_URL = "https://api.ebay.com/identity/v1/oauth2/token"
SEARCH_URL = "https://api.ebay.com/buy/browse/v1/item_summary/search"
BUYING = "buyingOptions:{FIXED_PRICE|AUCTION|BEST_OFFER}"
# (q, category or None, kind)
QUERIES = [("(highwaymen, highwayman)", "551", "direct"),
           ("highwaymen painting", None, "direct"),
           ("(harold newton, alfred hair, al black, mary ann carroll, james gibson, sam newton)", "551", "direct")]
EXCLUDE = (" -style -inspired -reproduction -repro -tribute")  # words that mark an item as not an original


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


def to_listing(summary, query_kind="direct"):
    """Map one eBay item summary to our listing shape."""
    location = summary.get("itemLocation") or {}
    auction = "AUCTION" in (summary.get("buyingOptions") or [])
    amount = (summary.get("currentBidPrice") if auction else None) or summary.get("price") or {}
    try:
        price = int(float(amount.get("value")))
    except (TypeError, ValueError):
        price = None
    key = listing_id(summary.get("legacyItemId") or summary.get("itemId"))
    listing = {
        "id": key, "source": NAME, "url": summary.get("itemWebUrl") or "",
        "title": summary.get("title") or "", "price": price if price and price > 1 else None,
        "town": (location.get("city") or "").title(), "query_kind": query_kind,
        "state": (location.get("stateOrProvince") or "").lower(), "postal_code": location.get("postalCode") or "",
        "image_url": (summary.get("image") or {}).get("imageUrl"),
        "posted": (summary.get("itemOriginDate") or summary.get("itemCreationDate") or "")[:10],
    }
    if listing["state"] == "florida" or in_florida(location):
        listing["state"] = "fl"
    elif len(listing["state"]) != 2:
        listing["state"] = ""  # somewhere else in the US; the masked zip places it
    if auction:
        listing["auction_ends"] = summary.get("itemEndDate")
        listing["current_bid"] = listing["price"]
    return listing


def search_url(q, category, offset=0):
    params = {"q": q + EXCLUDE if len(q + EXCLUDE) <= 100 else q, "filter": f"itemLocationCountry:US,{BUYING}",
              "fieldgroups": "EXTENDED", "sort": "newlyListed", "limit": 200, "offset": offset}
    if category:
        params["category_ids"] = category
    return f"{SEARCH_URL}?{urllib.parse.urlencode(params)}"


def sweep(ctx, http=_http, queries=QUERIES, pages=3):
    """Return (items, stats). Without credentials: ([], {"state": "needs_key"}).

    Every item in the US is kept: Highwaymen paintings ship, and the site can show Florida alone.
    Its location (masked zip, sometimes city and state) is what places the aggregator lane's
    (floridahighwaymen.py) copies of the same listings on the map.
    """
    env = ctx.env
    app_id, cert_id = env.get("EBAY_APP_ID"), env.get("EBAY_CERT_ID")
    if not (app_id and cert_id):
        return [], {"state": "needs_key", "read": 0}
    try:
        basic = base64.b64encode(f"{app_id}:{cert_id}".encode()).decode()
        token = http("POST", TOKEN_URL,
                     {"Authorization": f"Basic {basic}", "Content-Type": "application/x-www-form-urlencoded"},
                     b"grant_type=client_credentials&scope=https%3A%2F%2Fapi.ebay.com%2Foauth%2Fapi_scope")["access_token"]
        headers = {"Authorization": f"Bearer {token}", "X-EBAY-C-MARKETPLACE-ID": "EBAY_US"}
        by_id, seen, calls = {}, 0, 0
        for q, category, kind in queries:
            for page_number in range(pages):
                page = http("GET", search_url(q, category, page_number * 200), headers)
                calls += 1
                summaries = page.get("itemSummaries") or []
                for summary in summaries:
                    seen += 1
                    item = to_listing(summary, kind)
                    by_id.setdefault(item["id"], item)
                if not page.get("next") or not summaries:
                    break
        in_fl = sum(1 for item in by_id.values() if item["state"] == "fl")
        return list(by_id.values()), {"state": "online", "read": len(by_id), "in_florida": in_fl, "calls": calls}
    except Exception as error:
        return [], {"state": "failed", "read": 0, "note": type(error).__name__}
