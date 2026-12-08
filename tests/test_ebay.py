"""eBay (canned responses; not yet run against the live API).

tests/fixtures/ebay/*.json are SYNTHETIC: made up for these tests, shaped like the Browse API spec's
SearchPagedCollection and ItemSummary (buy_browse_v1_oas3.yaml v1.20.4), not copied from eBay.
"""
import datetime
import json
import pathlib
import urllib.error
import urllib.parse

from finder.classify import classify
from finder.ebay_shared import buying_from_options, id_from_url, listing_id
from finder.sources import Context, ebay

FIXTURES = pathlib.Path(__file__).parent / "fixtures" / "ebay"
NOW = datetime.datetime(2026, 12, 8, 12, 0, tzinfo=datetime.timezone.utc)
KEYS = {"EBAY_APP_ID": "a", "EBAY_CERT_ID": "c"}


def _ctx(env):
    return Context(fetch=None, env=env)


def _fixture(name):
    return json.loads((FIXTURES / f"{name}.json").read_text())


def _params(url):
    return {key: values[0] for key, values in urllib.parse.parse_qs(urllib.parse.urlsplit(url).query).items()}


def _which(url):
    """Which fixture answers this search URL."""
    params = _params(url)
    if "charity_ids" in params:
        return "charity"
    if "searchInDescription:true" in params["filter"]:
        return "description"
    if "deliveryOptions" in params["filter"]:
        return "pickup"
    if params["sort"] == "endingSoonest":
        return "ending" if params["q"].startswith(ebay.HIGHWAYMEN_Q) else "empty"
    return "newest" if params["q"].startswith(ebay.HIGHWAYMEN_Q) else "empty"


class FakeApi:
    def __init__(self, answer=None):
        self.calls, self.answer = [], answer

    def __call__(self, method, url, headers, data=None):
        self.calls.append((method, url))
        if method == "POST":
            assert url == ebay.TOKEN_URL and headers["Authorization"].startswith("Basic ")
            return _fixture("token")
        assert headers["Authorization"] == "Bearer " + _fixture("token")["access_token"]
        if self.answer:
            return self.answer(url)
        return _fixture(_which(url))

    @property
    def searches(self):
        return [url for method, url in self.calls if method == "GET"]


def _sweep(**kwargs):
    api = kwargs.pop("api", None) or FakeApi()
    items, stats = ebay.sweep(_ctx(kwargs.pop("env", KEYS)), http=api, now=NOW, **kwargs)
    return {item["id"]: item for item in items}, stats, api


def test_without_key_reports_needs_key():
    assert ebay.sweep(_ctx({})) == ([], {"state": "needs_key", "read": 0})


def test_ids_are_the_same_whichever_way_a_listing_is_found():
    assert listing_id("v1|276191330256|0") == listing_id("276191330256") == "ebay:276191330256"
    assert id_from_url("https://www.ebay.com/itm/276191330256?mkevt=1&campid=5") == "ebay:276191330256"
    assert id_from_url("https://www.ebay.com/itm/some-title/276191330256") == "ebay:276191330256"


def test_search_asks_for_auctions_cities_and_paintings():
    query = _params(ebay.search_url("(highwaymen, highwayman)", "551"))
    assert "AUCTION" in query["filter"] and query["fieldgroups"] == "EXTENDED"
    assert query["category_ids"] == "551" and len(query["q"]) <= 100


# --- URL building, one test per kind -------------------------------------------------------------

def _urls(kind):
    return [url_for(0) for _, _, url_for in ebay.plan((kind,), now=NOW)]


def test_urls_percent_encode_braces_pipes_colons_commas_and_spaces():
    url = ebay.search_url("(highwaymen, highwayman)", "551")
    raw = urllib.parse.urlsplit(url).query
    assert "filter=itemLocationCountry%3AUS%2CbuyingOptions%3A%7BFIXED_PRICE%7CAUCTION%7CBEST_OFFER%7D" in raw
    assert "q=%28highwaymen%2C%20highwayman%29" in raw  # the spec's own example: q=%28iphone%2c%20ipad%29
    assert not any(ch in raw for ch in "{}|: +")


def test_newest_kind_is_the_three_title_searches():
    urls = _urls("newest")
    assert len(urls) == 3
    first, free, artists = (_params(url) for url in urls)
    assert first["q"] == "(highwaymen, highwayman) -style -inspired -reproduction -repro -tribute"
    assert first["filter"] == "itemLocationCountry:US,buyingOptions:{FIXED_PRICE|AUCTION|BEST_OFFER}"
    assert first["sort"] == "newlyListed" and first["limit"] == "200" and first["offset"] == "0"
    assert "category_ids" not in free and artists["category_ids"] == "551"
    assert all(len(_params(url)["q"]) <= 100 for url in urls)


def test_ending_kind_asks_for_auctions_ending_within_48_hours_soonest_first():
    urls = _urls("ending")
    assert len(urls) == 2
    for url in urls:
        params = _params(url)
        assert params["sort"] == "endingSoonest" and params["category_ids"] == "551"
        assert params["filter"] == "itemLocationCountry:US,buyingOptions:{AUCTION},itemEndDate:[..2026-12-10T12:00:00Z]"
    assert "itemEndDate%3A%5B..2026-12-10T12%3A00%3A00Z%5D" in urls[0]
    assert {_params(url)["q"].split(" -")[0] for url in urls} == {ebay.HIGHWAYMEN_Q, ebay.ARTISTS_Q}


def test_description_kind_searches_descriptions_without_exclusions():
    (url,) = _urls("description")
    params = _params(url)
    assert params["filter"] == ("itemLocationCountry:US,buyingOptions:{FIXED_PRICE|AUCTION|BEST_OFFER},"
                                "searchInDescription:true")
    assert params["q"] == "(highwaymen, highwayman)"  # no -reproduction: "not a reproduction" is wanted
    assert params["category_ids"] == "551" and "searchInDescription%3Atrue" in url


def test_charity_kind_lists_eight_florida_goodwills_with_no_keyword():
    (url,) = _urls("charity")
    params = _params(url)
    assert "q" not in params and params["category_ids"] == "551" and params["sort"] == "newlyListed"
    eins = params["charity_ids"].split(",")
    assert len(eins) == 8 == len(set(eins)) and "591197040" in eins  # Gulfstream: the Treasure Coast
    assert all(len(ein) == 9 and ein.isdigit() for ein in eins)
    assert "charity_ids=590866126%2C591197040%2C" in url
    assert "BEST_OFFER" in params["filter"]  # without buyingOptions only Buy It Now would come back


def test_pickup_kind_sends_all_four_pickup_filters():
    (url,) = _urls("pickup")
    params = _params(url)
    filters = params["filter"].split(",")
    assert "deliveryOptions:{SELLER_ARRANGED_LOCAL_PICKUP}" in filters
    for required in ("pickupCountry:US", "pickupPostalCode:34950", "pickupRadius:75", "pickupRadiusUnit:mi"):
        assert required in filters  # spec error 12010: all four are required
    assert not any(f.startswith("itemLocationCountry") for f in filters)  # ignored with pickup filters
    assert "deliveryOptions%3A%7BSELLER_ARRANGED_LOCAL_PICKUP%7D" in url
    assert params["category_ids"] == "551" and "landscape" in params["q"]


# --- parsing --------------------------------------------------------------------------------------

def test_parses_markdown_buying_options_posted_and_never_seller_names():
    by_id, stats, _ = _sweep(kinds=("newest",))
    newton = by_id["ebay:256000000001"]
    assert newton["price"] == 4800 and newton["original_price"] == 6400
    assert newton["buying"] == ["fixed", "best_offer"] and newton["posted"] == "2026-10-20"
    assert newton["state"] == "fl" and newton["town"] == "Melbourne"
    assert newton["body"].startswith("Used: Oil on Upson board")  # shortDescription, for classify
    assert stats["state"] == "online" and stats["kinds"]["newest"]["read"] == 3
    dumped = json.dumps(list(by_id.values()))
    for name in ("verogallery", "somecollector", "feedback"):
        assert name not in dumped
    assert all("seller" not in item for item in by_id.values())


def test_parses_auction_bid_count_and_end():
    by_id, _, _ = _sweep(kinds=("newest",))
    gibson = by_id["ebay:256000000002"]
    assert gibson["buying"] == ["auction"] and gibson["bids"] == 14
    assert gibson["current_bid"] == gibson["price"] == 810
    assert gibson["auction_ends"] == "2026-12-09T15:00:00.000Z"
    assert "original_price" not in gibson and "bids" not in by_id["ebay:256000000001"]


def test_ending_kind_keeps_only_auctions_ending_within_48_hours():
    by_id, stats, _ = _sweep(kinds=("ending",))
    assert set(by_id) == {"ebay:256000000002", "ebay:256000000004", "ebay:256000000006"}  # Carroll ends in 78 hours
    sam = by_id["ebay:256000000004"]
    assert sam["current_bid"] == 120 and sam["bids"] == 3 and sam["query_kind"] == "direct"
    assert stats["kinds"]["ending"] == {"calls": 2, "read": 4, "kept": 3, "state": "ok"}


def test_a_99_cent_auction_still_has_its_current_bid():
    """currentBidPrice 0.99 is a real bid: current_bid must not be None, or underbid can never fire on the
    most underbid auctions. price keeps its > $1 rule (a 99-cent start is no price to show)."""
    by_id, _, _ = _sweep(kinds=("ending",))
    newton = by_id["ebay:256000000006"]
    assert newton["current_bid"] == 1 and newton["bids"] == 0 and newton["price"] is None
    summary = {"itemId": "v1|7|0", "title": "x", "buyingOptions": ["AUCTION"], "itemLocation": {},
               "price": {"value": "1.50", "currency": "USD"}, "currentBidPrice": {"value": "1.50", "currency": "USD"}}
    assert ebay.to_listing(summary)["current_bid"] == 2  # rounded up, never down to nothing
    no_bid_field = dict(summary, price={"value": "0.99", "currency": "USD"})
    del no_bid_field["currentBidPrice"]
    assert ebay.to_listing(no_bid_field)["current_bid"] == 1
    assert "current_bid" not in ebay.to_listing(dict(summary, buyingOptions=["FIXED_PRICE"]))


def test_a_named_newton_at_99_cents_hours_before_the_end_is_flagged_underbid():
    from finder import run
    by_id, _, _ = _sweep(kinds=("ending",))
    item = by_id["ebay:256000000006"]
    verdict = classify(item["title"], item.get("body", ""), item["query_kind"])
    listing = dict(item, group=verdict["group"], artist=verdict["artist"], flags=verdict["flags"], status="live")
    run.appraise([listing], "2026-12-08", NOW)
    assert listing["artist"] == "Harold Newton" and "underbid" in listing["flags"]


def test_description_kind_is_direct_only_when_title_or_short_description_says_so():
    by_id, _, _ = _sweep(kinds=("description",))
    assert by_id["ebay:256000000010"]["query_kind"] == "direct"  # shortDescription names Harold Newton
    assert by_id["ebay:256000000011"]["query_kind"] == "vague"
    assert by_id["ebay:256000000012"]["query_kind"] == "vague"


def test_charity_kind_leaves_every_painting_to_classify():
    """No lane-side word filter: a Goodwill painting whose only clues are Highwaymen tells in
    shortDescription (Upson board, 1960s, crown molding) must reach classify, which keeps it."""
    by_id, stats, _ = _sweep(kinds=("charity",))
    assert set(by_id) == {f"ebay:2560000000{n}" for n in (20, 21, 22, 23, 24, 25)}
    assert all(item["query_kind"] == "vague" for item in by_id.values())
    assert stats["kinds"]["charity"]["read"] == 6 and stats["kinds"]["charity"]["kept"] == 6
    upson = by_id["ebay:256000000025"]
    assert upson["title"] == "Vintage Original Oil Painting Signed" and "Upson" in upson["body"]
    assert classify(upson["title"], upson["body"], "vague")["group"] == "maybe"


def test_vague_kinds_junk_is_tossed_by_classify_and_a_described_newton_is_kept():
    by_id, _, _ = _sweep(kinds=("description", "charity", "pickup"))

    def verdict(n):
        item = by_id[f"ebay:{n}"]
        return classify(item["title"], item.get("body", ""), item["query_kind"])

    real = verdict(256000000010)  # "Vintage Florida Landscape Oil Painting"; the Newton is in shortDescription
    assert real["group"] == "confirmed" and real["artist"] == "Harold Newton"
    assert verdict(256000000020)["group"] == "confirmed"  # Goodwill title says A. Hair Highwaymen
    # a plain landscape oil with one tell: never confirmed (maybe or junk is classify's call, not this lane's)
    assert verdict(256000000011)["group"] != "confirmed"
    assert verdict(256000000025)["group"] == "maybe"  # Goodwill, three tells in shortDescription
    assert verdict(256000000030)["group"] == "maybe"  # local pickup landscape
    for junk in (256000000012, 256000000022, 256000000023, 256000000024,  # lamp, still life, giclee, portrait
                 256000000031, 256000000032):  # "style", print set
        assert verdict(junk)["group"] == "junk", junk


def test_a_listing_found_two_ways_is_one_listing_and_direct_wins():
    by_id, stats, _ = _sweep()
    gibson = by_id["ebay:256000000002"]
    assert gibson["found_by"] == ["newest", "ending"]
    assert len(by_id) == stats["read"] == 3 + 2 + 3 + 6 + 3  # newest 3, ending +2, description 3, charity 6, pickup 3
    assert stats["state"] == "online" and stats["complete"] is True


# --- budget and kinds ------------------------------------------------------------------------------

def test_default_plan_fits_the_budget():
    assert ebay.planned_calls() <= ebay.MAX_CALLS == 12
    assert ebay.planned_calls(ebay.FAST_KINDS, pages=1) == 6


def test_full_sweep_stays_within_budget_even_when_every_page_has_more():
    def answer(url):
        page = _fixture("newest")
        page["next"] = url + "&more"
        return page
    by_id, stats, api = _sweep(api=FakeApi(answer), pages=10)
    assert len(api.calls) == stats["calls"] == ebay.MAX_CALLS
    assert stats["complete"] is False and "budget" in stats["note"]
    assert stats["state"] == "online"


def test_newest_reads_a_second_page_only_when_ebay_has_one():
    def answer(url):
        params = _params(url)
        if params["q"].startswith(ebay.HIGHWAYMEN_Q) and params["offset"] == "0":
            return dict(_fixture("newest"), next=url.replace("offset=0", "offset=200"))
        return _fixture("empty")
    _, stats, api = _sweep(api=FakeApi(answer), kinds=("newest",))
    offsets = [_params(url)["offset"] for url in api.searches]
    assert offsets == ["0", "200", "0", "0"] and stats["calls"] == 5


def test_kinds_option_runs_only_the_kinds_asked_for():
    _, stats, api = _sweep(kinds=ebay.FAST_KINDS, pages=1)
    assert {_which(url) for url in api.searches} <= {"newest", "ending", "empty"}
    assert len(api.calls) == 6 and set(stats["kinds"]) == {"newest", "ending"}
    assert stats["complete"] is False  # a partial sweep must not be taken as proof a listing came down

    _, stats, api = _sweep(env=dict(KEYS, EBAY_KINDS="charity, pickup"))
    assert [_which(url) for url in api.searches] == ["charity", "pickup"] and len(api.calls) == 3


def test_one_kind_failing_does_not_cost_the_others():
    def answer(url):
        if "charity_ids" in _params(url):
            raise OSError("down")
        return _fixture(_which(url))
    by_id, stats, _ = _sweep(api=FakeApi(answer))
    assert stats["state"] == "online" and stats["complete"] is False
    assert stats["kinds"]["charity"]["state"] == "failed: OSError" and "ebay:256000000030" in by_id


def test_quota_or_refusal_stops_the_sweep():
    def answer(url):
        raise urllib.error.HTTPError(url, 429, "Too Many Requests", {}, None)
    items, stats = ebay.sweep(_ctx(KEYS), http=FakeApi(answer), now=NOW)
    assert items == [] and stats["state"] == "blocked" and stats["calls"] == 2


def test_failure_is_reported_not_raised():
    def http(*args, **kwargs):
        raise OSError("down")
    items, stats = ebay.sweep(_ctx(KEYS), http=http)
    assert items == [] and stats["state"] == "failed"


def test_buying_names_drop_unknown_options():
    assert buying_from_options(["AUCTION", "CLASSIFIED_AD", "BEST_OFFER"]) == ["auction", "best_offer"]
    assert buying_from_options(None) == []


# --- absence: when a listing missing today may be taken as gone -----------------------------------
# run.py marks a listing gone when every lane that reported it has CONFIRMS_ABSENCE and read normally.
# Most kinds read one page (charity, a no-keyword search, has far more than 200 items), so eBay's
# CONFIRMS_ABSENCE is set by each sweep: True only when every stored eBay listing missing today was
# found before by a search that this sweep read to its end.

def _store(*numbers, lanes=("ebay",)):
    return {f"ebay:{n}": {"id": f"ebay:{n}", "title": "t", "status": "live", "lanes": list(lanes)} for n in numbers}


_LAMP = _fixture("description")["itemSummaries"][2]  # junk, there only so a page is not empty


def _more(kind):
    """Every search answered from its fixture, but the given kind's says eBay has another page (an
    empty page is the end, whatever it says)."""
    def answer(url):
        name = _which(url)
        page = _fixture(name)
        if name != kind:
            return page
        return dict(page, itemSummaries=page.get("itemSummaries") or [_LAMP], next=url + "&more")
    return answer


def _day(old, memory, **kwargs):
    ctx = Context(fetch=None, env=kwargs.pop("env", KEYS), old=old, memory=memory)
    items, stats = ebay.sweep(ctx, http=kwargs.pop("api", None) or FakeApi(), now=NOW, **kwargs)
    return {item["id"]: item for item in items}, stats


def test_a_listing_only_charity_found_is_not_called_gone_when_it_slips_off_the_page():
    from finder.store import merge
    memory = {}
    found, _ = _day({}, memory)  # day 1: the Goodwill A. Hair is on the charity page
    assert memory["ebay"]["found_in"]["ebay:256000000020"] == ["charity0"]
    day1 = merge({}, [dict(found["ebay:256000000020"], flags=[])], "2026-12-08", {"ebay"})

    def answer(url):  # day 2: newer Goodwill paintings push it past the first 200
        if _which(url) == "charity":
            return dict(_fixture("empty"), itemSummaries=[_LAMP], next=url + "&more")
        return _fixture(_which(url))
    _, stats = _day(day1, memory, api=FakeApi(answer))
    assert ebay.CONFIRMS_ABSENCE is False and stats["absence"] == {"missing": 1, "unconfirmed": 1}
    day2 = merge(day1, [], "2026-12-09", {"ebay"} if ebay.CONFIRMS_ABSENCE else set())
    assert day2["ebay:256000000020"]["status"] == "live"
    day3 = merge(day2, [dict(found["ebay:256000000020"], flags=[])], "2026-12-10", {"ebay"})
    assert "relisted" not in day3["ebay:256000000020"]["flags"]  # it never came down


def test_a_listing_a_fully_read_search_no_longer_returns_is_gone():
    memory = {"ebay": {"found_in": {"ebay:256000000099": ["newest0"]}}}
    _, stats = _day(_store(256000000099), memory)  # the 551 highwaymen search was read to its end
    assert ebay.CONFIRMS_ABSENCE is True and stats["absence"] == {"missing": 1, "unconfirmed": 0}


def test_absence_is_not_confirmed_past_the_pages_a_sweep_reads():
    memory = {"ebay": {"found_in": {"ebay:256000000099": ["newest0"]}}}
    _day(_store(256000000099), memory, api=FakeApi(_more("newest")))  # offset 400 and on unread
    assert ebay.CONFIRMS_ABSENCE is False


def test_a_fast_sweep_confirms_nothing_the_kinds_it_skipped_had_found():
    memory = {"ebay": {"found_in": {"ebay:256000000098": ["pickup0"], "ebay:256000000099": ["newest0"]}}}
    _, stats = _day(_store(256000000098, 256000000099), memory, kinds=ebay.FAST_KINDS, pages=1)
    assert ebay.CONFIRMS_ABSENCE is False and stats["absence"] == {"missing": 2, "unconfirmed": 1}


def test_a_listing_with_no_record_needs_every_newest_search_read_to_its_end():
    _day(_store(256000000099), {})  # stored before the lane kept records: the old lane ran only newest
    assert ebay.CONFIRMS_ABSENCE is True
    _day(_store(256000000099), {}, api=FakeApi(_more("empty")))  # the artist search has more pages
    assert ebay.CONFIRMS_ABSENCE is False


def test_a_failed_or_keyless_sweep_confirms_nothing_and_other_lanes_listings_are_not_counted():
    _day(_store(256000000099), {})
    assert ebay.CONFIRMS_ABSENCE is True
    ebay.sweep(Context(fetch=None, env={}, old=_store(256000000099)))
    assert ebay.CONFIRMS_ABSENCE is False
    _, stats = _day(_store(256000000097, lanes=("floridahighwaymen",)), {})
    assert stats["absence"] == {"missing": 0, "unconfirmed": 0}


def test_records_are_kept_only_for_listings_classify_keeps_and_pruned_when_gone():
    memory = {"ebay": {"found_in": {"ebay:1": ["charity0"], "ebay:256000000099": ["newest0"]}}}
    _day(_store(256000000099), memory)
    found_in = memory["ebay"]["found_in"]
    assert "ebay:1" not in found_in and found_in["ebay:256000000099"] == ["newest0"]  # not stored: pruned
    assert found_in["ebay:256000000002"] == ["newest0", "ending0"]
    assert "ebay:256000000022" not in found_in and "ebay:256000000012" not in found_in  # still life, lamp
    assert "ebay:256000000025" in found_in  # the Upson-board Goodwill maybe
