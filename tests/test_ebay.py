"""eBay (canned responses; not yet run against the live API)."""
import urllib.parse

from finder.ebay_shared import id_from_url, listing_id
from finder.sources import Context, ebay


def _ctx(env):
    return Context(fetch=None, env=env)


def test_without_key_reports_needs_key():
    assert ebay.sweep(_ctx({})) == ([], {"state": "needs_key", "read": 0})


def test_ids_are_the_same_whichever_way_a_listing_is_found():
    assert listing_id("v1|276191330256|0") == listing_id("276191330256") == "ebay:276191330256"
    assert id_from_url("https://www.ebay.com/itm/276191330256?mkevt=1&campid=5") == "ebay:276191330256"
    assert id_from_url("https://www.ebay.com/itm/some-title/276191330256") == "ebay:276191330256"


def test_search_asks_for_auctions_cities_and_paintings():
    query = urllib.parse.parse_qs(urllib.parse.urlsplit(ebay.search_url("(highwaymen, highwayman)", "551")).query)
    assert "AUCTION" in query["filter"][0] and query["fieldgroups"] == ["EXTENDED"]
    assert query["category_ids"] == ["551"] and len(query["q"][0]) <= 100


def test_keeps_us_items_labels_florida_and_maps_auctions():
    calls = []

    def http(method, url, headers, data=None):
        if method == "POST":
            assert headers["Authorization"].startswith("Basic ")
            return {"access_token": "t"}
        calls.append(url)
        assert headers["Authorization"] == "Bearer t"
        return {"itemSummaries": [
            {"itemId": "v1|1|0", "legacyItemId": "1", "title": "Highwaymen Harold Newton", "price": {"value": "6400.00"},
             "itemLocation": {"postalCode": "329**", "country": "US"}, "itemWebUrl": "https://ebay/1",
             "image": {"imageUrl": "https://img/1"}, "seller": {"username": "verogallery"},
             "buyingOptions": ["FIXED_PRICE"], "itemOriginDate": "2026-12-01T10:00:00.000Z"},
            {"itemId": "v1|2|0", "title": "Highwaymen James Gibson", "price": {"value": "100.00"},
             "currentBidPrice": {"value": "810.00"}, "itemEndDate": "2026-12-12T20:00:00.000Z",
             "itemLocation": {"postalCode": "34950", "country": "US"}, "buyingOptions": ["AUCTION"]},
            {"itemId": "v1|3|0", "title": "Highwaymen Al Black", "price": {"value": "900.00"},
             "itemLocation": {"postalCode": "100**", "country": "US", "city": "NEW YORK"}},
            {"itemId": "v1|4|0", "title": "Highwaymen Al Black", "price": {"value": "900.00"},
             "itemLocation": {"postalCode": "340**", "country": "US"}},
        ]}

    items, stats = ebay.sweep(_ctx({"EBAY_APP_ID": "a", "EBAY_CERT_ID": "c"}), http=http,
                              queries=[("highwaymen", "551", "direct")])
    assert stats["state"] == "online" and stats["read"] == 4 and stats["in_florida"] == 2 and len(calls) == 1
    by_id = {item["id"]: item for item in items}
    assert by_id["ebay:1"]["price"] == 6400 and by_id["ebay:1"]["state"] == "fl" and "seller" not in by_id["ebay:1"]
    assert by_id["ebay:1"]["posted"] == "2026-12-01"
    assert by_id["ebay:2"]["price"] == 810 and by_id["ebay:2"]["auction_ends"].startswith("2026-12-12")
    assert by_id["ebay:3"]["state"] == "" and by_id["ebay:3"]["town"] == "New York"
    assert by_id["ebay:4"]["state"] == ""  # 340 is military mail, not Florida


def test_failure_is_reported_not_raised():
    def http(*args, **kwargs):
        raise OSError("down")
    items, stats = ebay.sweep(_ctx({"EBAY_APP_ID": "a", "EBAY_CERT_ID": "c"}), http=http)
    assert items == [] and stats["state"] == "failed"
