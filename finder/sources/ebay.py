"""eBay, through its official Browse API. Needs EBAY_APP_ID and EBAY_CERT_ID.

NOT YET RUN AGAINST THE LIVE API: written from eBay's published response shape and tested with
canned responses only. Check field names against a real response when the key arrives.
"""
import base64
import json
import urllib.parse
import urllib.request

NAME = "ebay"
TOKEN_URL = "https://api.ebay.com/identity/v1/oauth2/token"
SEARCH_URL = "https://api.ebay.com/buy/browse/v1/item_summary/search"
QUERIES = [("highwaymen painting", "direct"), ("florida highwaymen", "direct"), ("highwayman painting florida", "direct")]
FLORIDA_ZIP_PREFIXES = ("32", "33", "34")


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
    return location.get("country", "US") == "US" and str(location.get("postalCode") or "").startswith(FLORIDA_ZIP_PREFIXES)


def to_listing(summary, query_kind="direct"):
    """Map one eBay item summary to our listing shape."""
    location = summary.get("itemLocation") or {}
    auction = "AUCTION" in (summary.get("buyingOptions") or [])
    amount = (summary.get("currentBidPrice") if auction else None) or summary.get("price") or {}
    try:
        price = int(float(amount.get("value")))
    except (TypeError, ValueError):
        price = None
    listing = {
        "id": f"{NAME}:{summary.get('itemId')}", "source": NAME, "url": summary.get("itemWebUrl"),
        "title": summary.get("title") or "", "price": price if price and price > 1 else None,
        "town": location.get("city") or "", "region": "", "query_kind": query_kind,
        "state": location.get("stateOrProvince") or "", "postal_code": location.get("postalCode") or "",
        "image_url": (summary.get("image") or {}).get("imageUrl"),
        "seller": (summary.get("seller") or {}).get("username"),
    }
    if auction:
        listing["auction_ends"] = summary.get("itemEndDate")
        listing["current_bid"] = listing["price"]
    return listing


def sweep(env, http=_http, queries=QUERIES):
    """Return (items, stats). Without credentials: ([], {"state": "needs_key"})."""
    app_id, cert_id = env.get("EBAY_APP_ID"), env.get("EBAY_CERT_ID")
    if not (app_id and cert_id):
        return [], {"state": "needs_key", "read": 0}
    try:
        basic = base64.b64encode(f"{app_id}:{cert_id}".encode()).decode()
        token = http("POST", TOKEN_URL,
                     {"Authorization": f"Basic {basic}", "Content-Type": "application/x-www-form-urlencoded"},
                     b"grant_type=client_credentials&scope=https%3A%2F%2Fapi.ebay.com%2Foauth%2Fapi_scope")["access_token"]
        by_id, read = {}, 0
        for words, kind in queries:
            url = f"{SEARCH_URL}?{urllib.parse.urlencode({'q': words, 'limit': 200, 'filter': 'itemLocationCountry:US'})}"
            page = http("GET", url, {"Authorization": f"Bearer {token}", "X-EBAY-C-MARKETPLACE-ID": "EBAY_US"})
            for summary in page.get("itemSummaries") or []:
                read += 1
                if in_florida(summary.get("itemLocation")):
                    item = to_listing(summary, kind)
                    by_id.setdefault(item["id"], item)
        return list(by_id.values()), {"state": "online", "read": read}
    except Exception as error:
        return [], {"state": "failed", "read": 0, "error": type(error).__name__}
