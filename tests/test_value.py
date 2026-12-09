"""Market value from real sales, and the deal flags worked out from it."""
import datetime
import json
import pathlib

from finder import notify
from finder.artists import ARTISTS
from finder.briefing import briefing
from finder.run import appraise
from finder.value import SEED_FILE, all_values, load_seed, typical, value_of

TODAY = "2026-12-08"
NOW = datetime.datetime(2026, 12, 8, 11, 0, tzinfo=datetime.timezone.utc)  # 6am in Florida


def _hours(n):
    return (NOW + datetime.timedelta(hours=n)).isoformat().replace("+00:00", "Z")


def _item(key="ebay:1", artist="Harold Newton", price=3400, **extra):
    return dict({"id": key, "source": "ebay", "title": f"Highwaymen {artist}", "artist": artist, "group": "confirmed",
                 "flags": [], "price": price, "town": "Vero Beach", "status": "live", "first_seen": TODAY,
                 "url": "u"}, **extra)


def _auction(key="ebay:9", artist="Al Black", bid=400, ends=10, **extra):
    return _item(key, artist, bid, buying=["auction"], auction_ends=_hours(ends), current_bid=bid, **extra)


def _appraised(*items, seed=None):
    items = [dict(item) for item in items]
    appraise(items, TODAY, NOW, seed)
    return {item["id"]: item for item in items}


# --- the seed and the typical price ---

def test_seed_file_keeps_its_sources_and_every_figure():
    data = json.loads(SEED_FILE.read_text())
    assert "revereauctions.com" in data["_about"] and "thehighwaymencollector.com" in data["_about"]
    assert "2026-12-08" in data["_about"] and len(data["artists"]) == 26
    assert data["artists"]["Harold Newton"]["revere_median_with_bp"] == 6950
    assert data["artists"]["Al Black"]["thc_avg_hammer_2025"] == 930


def test_revere_median_with_premium_is_used_as_published():
    assert typical("Harold Newton") == {
        "typical": 6950, "basis": "sales", "n": 345,
        "source": "Revere Auctions: median auction price incl. buyer's premium, 345 sales Jul 2023-Jun 2026"}
    assert typical("Sam Newton")["typical"] == 3475 and typical("Willie Daniels")["n"] == 264


def test_thc_average_is_turned_into_a_median_with_premium_rounded_to_50():
    assert typical("Al Black")["typical"] == 900          # 930 x 0.8 x 1.2 = 892.8
    assert typical("James Gibson")["typical"] == 2150     # 2257 x 0.96 = 2166.7
    assert typical("Robert Butler")["typical"] == 4650    # 4865 x 0.96 = 4670.4
    value = typical("Al Black")
    assert value["basis"] == "sales" and value["n"] == 0 and "count not published" in value["source"]


def test_low_count_artists_are_skipped():
    # THC average almost at (or at) the single top sale: only a handful of sales
    assert typical("Alfonso Moran") is None and typical("Charles Walker") is None and typical("Ellis Buckner") is None


def test_revere_needs_enough_results_else_thc_is_used():
    seed = {"X Y": {"revere_median_with_bp": 9000, "revere_n_3yr": 12, "thc_avg_hammer_2025": 1000,
                    "thc_top_hammer_2025": 5000}}
    assert typical("X Y", seed)["typical"] == 950 and "Collector" in typical("X Y", seed)["source"]


def test_seed_spellings_map_to_the_finders_names():
    assert typical("Cornell Smith")["typical"] == 2250    # seed: Carnell Smith, 2367
    assert typical("Charles Wheeler")["typical"] == 1450  # seed: Chico Wheeler, 1534
    names = {name for name, _, _ in ARTISTS}
    assert set(load_seed()) == names
    assert {name for name in names if not typical(name)} == {"Alfonso Moran", "Charles Walker", "Ellis Buckner"}


def test_unknown_or_missing_artist_has_no_sales_figure():
    assert typical(None) is None and typical("Newton (which one unknown)") is None
    assert typical("Harold Newton", seed={}) is None  # not in the seed
    assert load_seed(pathlib.Path("/nonexistent/prices.json")) == {}


def test_asking_prices_are_only_a_labelled_fallback():
    asks = [_item(f"c:{n}", "Charles Walker", 1000 * (n + 1)) for n in range(5)]
    value = value_of("Charles Walker", asks)
    assert value["basis"] == "asking" and value["typical"] == 3000 and value["n"] == 5 and "not sales" in value["source"]
    assert value_of("Charles Walker", asks[:4]) is None
    # with a sales figure, asking prices are ignored entirely
    assert value_of("Harold Newton", [_item(f"c:{n}", price=100) for n in range(9)])["typical"] == 6950


def test_all_values_lists_sales_artists_and_asking_only_artists_apart():
    asks = [_item(f"c:{n}", "Charles Walker", 2000) for n in range(5)]
    values = all_values(asks)
    assert values["Harold Newton"]["basis"] == "sales" and values["Harold Newton"]["value"] == 6950
    assert values["Charles Walker"]["basis"] == "asking"
    assert "Alfonso Moran" not in values and len([v for v in values.values() if v["basis"] == "sales"]) == 23


# --- deal flags ---

def test_bargain_and_under_market():
    got = _appraised(_item("a", price=3400), _item("b", price=5000), _item("c", price=6000),
                     _item("d", "Al Black", 675), _item("e", "Al Black", 450))
    assert got["a"]["deal"] == 0.49 and {"under_market", "bargain"} <= set(got["a"]["flags"])
    assert got["b"]["deal"] == 0.72 and got["b"]["flags"] == ["under_market"]
    assert got["c"]["deal"] == 0.86 and got["c"]["flags"] == []
    assert got["d"]["deal"] == 0.75 and got["d"]["flags"] == ["under_market"]  # the edges count
    assert got["e"]["deal"] == 0.5 and "bargain" in got["e"]["flags"]
    assert got["a"]["value"] == {"typical": 6950, "basis": "sales", "n": 345, "source": typical("Harold Newton")["source"]}


def test_prints_unnamed_maybe_and_events_are_never_valued_or_flagged():
    stale = ["bargain", "under_market", "underbid", "long_listed"]
    got = _appraised(
        _item("print", price=100, flags=["print"] + stale),
        _item("unnamed", None, 100, flags=list(stale)),
        _item("which", "Newton (which one unknown)", 100),
        _item("maybe", price=100, group="maybe", posted="2026-01-01"),
        _item("event", price=100, flags=["event"]),
        _auction("print-auction", bid=10, flags=["print"]),
        _item("old-print", price=100, flags=["print"], posted="2026-01-01", original_price=900))
    for item in got.values():
        assert "value" not in item and "deal" not in item
        assert not {"under_market", "bargain", "underbid", "long_listed", "markdown"} & set(item["flags"])


def test_asking_basis_gets_a_value_but_no_deal_and_no_flags():
    asks = [_item(f"w:{n}", "Charles Walker", 9000) for n in range(5)] + [_item("cheap", "Charles Walker", 500)]
    got = _appraised(*asks)
    assert got["cheap"]["value"]["basis"] == "asking" and "deal" not in got["cheap"]
    assert got["cheap"]["flags"] == []


def test_yesterdays_flags_go_when_the_price_rises():
    got = _appraised(_item("a", price=6900, flags=["bargain", "under_market", "relisted"]))
    assert got["a"]["flags"] == ["relisted"]


def test_gone_listing_keeps_its_value_but_no_flags():
    got = _appraised(_item("a", price=1000, status="gone", posted="2026-01-01"))
    assert got["a"]["deal"] == 0.14 and got["a"]["flags"] == []


def test_underbid_auction_ending_within_a_day():
    got = _appraised(_auction("soon", bid=400, ends=10), _auction("later", bid=400, ends=30),
                     _auction("high", bid=500, ends=10), _auction("over", bid=100, ends=-1),
                     _auction("gone", bid=100, ends=5, status="gone"), _auction("sam", "Sam Newton", 1700, ends=23))
    assert got["soon"]["flags"] == ["underbid"]
    assert "deal" not in got["soon"]  # a live bid is not a price: no under_market or bargain from it
    assert got["soon"]["value"]["typical"] == 900
    for key in ("later", "high", "over", "gone"):
        assert "underbid" not in got[key]["flags"], key
    assert "underbid" in got["sam"]["flags"]  # 1700 <= 0.5 x 3475


def test_auction_without_buying_field_is_known_by_its_end_time():
    item = _item("cl", "Al Black", 300, auction_ends=_hours(3), current_bid=300)
    assert _appraised(item)["cl"]["flags"] == ["underbid"]


def test_penny_auction_with_no_bids_ending_soon_is_underbid():
    """Reviewer finding: a $0.99 / $1 / $1.50 eBay start reached appraise with current_bid None (truncated
    to 0 or 1, then dropped by the > $1 price rule), so underbid never fired on the cheapest auctions.
    Run the real eBay mapping, whatever it does today, and the bid must still count."""
    from finder.sources import ebay
    got = {}
    for start in ("0.99", "1.00", "1.50"):
        summary = {"itemId": f"v1|{start}|0", "legacyItemId": start.replace(".", ""), "title": "Harold Newton oil",
                   "buyingOptions": ["AUCTION"], "currentBidPrice": {"value": start, "currency": "USD"},
                   "price": {"value": start, "currency": "USD"}, "bidCount": 0, "itemEndDate": _hours(9),
                   "itemLocation": {"stateOrProvince": "Florida", "city": "STUART"}}
        listing = dict(ebay.to_listing(summary), group="confirmed", artist="Harold Newton", flags=[],
                       status="live", first_seen=TODAY)
        got[start] = _appraised(listing)[listing["id"]]
    for start, listing in got.items():
        assert "underbid" in listing["flags"], start


def test_auction_reporting_a_bid_count_but_no_bid_is_read_as_under_two_dollars():
    from finder.value import live_bid
    none_yet = _auction("none", "Harold Newton", None, ends=9, bids=0)
    one_bid = _auction("one", "Harold Newton", None, ends=9, bids=1)
    got = _appraised(none_yet, one_bid)
    assert got["none"]["flags"] == ["underbid"] and got["one"]["flags"] == ["underbid"]
    assert live_bid(got["none"]) == 1 and live_bid(dict(got["none"], current_bid=0)) == 0
    # no bid count either (an auction house lot with only an end time): nothing to judge, no flag
    assert "underbid" not in _appraised(_auction("lot", "Harold Newton", None, ends=9))["lot"]["flags"]
    assert live_bid(_item("fixed", price=None, bids=0)) is None  # not an auction


def test_briefing_says_no_bids_yet_on_a_penny_auction():
    auction = _auction("pn", "Harold Newton", None, ends=9, bids=0, first_seen="2026-12-01")
    cheap = _auction("cb", "Al Black", 1, ends=8, bids=0, first_seen="2026-12-01")
    items = [auction, cheap]
    appraise(items, TODAY, NOW)
    lines = briefing(items, {}, TODAY, changed={})
    assert "Al Black auction ends today 2pm with no bids yet (it opens at $1); they usually bring $900." in lines
    assert "Harold Newton auction ends today 3pm with no bids yet (it opens under $2); they usually bring $6,950." \
        in lines


def test_markdown_from_original_price():
    got = _appraised(_item("down", price=5000, original_price=6500), _item("same", price=6500, original_price=6500,
                                                                          flags=["markdown"]))
    assert "markdown" in got["down"]["flags"] and "markdown" not in got["same"]["flags"]


def test_long_listed_fixed_price_and_best_offer():
    got = _appraised(_item("fixed", price=6000, buying=["fixed"], posted="2026-11-08"),
                     _item("offer", price=12000, buying=["best_offer"], posted="2026-10-01"),  # takes offers: any price
                     _item("young", price=6000, buying=["fixed"], posted="2026-11-09"),
                     _auction("auction", bid=800, ends=100, posted="2026-10-01"),
                     _item("plain", price=6000, posted="2026-10-01"),  # any lane: no buying field, no auction
                     _item("undated", price=6000, buying=["fixed"]),
                     _item("overpriced", price=12000, buying=["fixed"], posted="2026-10-01"))  # stale and dear: noise
    assert "long_listed" in got["fixed"]["flags"] and "long_listed" in got["offer"]["flags"]  # 30 days counts
    assert "long_listed" in got["plain"]["flags"]
    for key in ("young", "auction", "undated", "overpriced"):
        assert "long_listed" not in got[key]["flags"], key


# --- briefing ---

def test_briefing_leads_with_deals_and_underbid_auctions():
    auction = _item("ab", "Al Black", 250, buying=["auction"], current_bid=250, first_seen="2026-12-01",
                    auction_ends="2026-12-09T19:00:00.000Z")  # 2pm tomorrow in Florida
    items = [_item("hn", price=3400), _item("hn2", price=5000, town=""), auction]
    appraise(items, TODAY, datetime.datetime(2026, 12, 8, 21, 0, tzinfo=datetime.timezone.utc))
    assert auction["flags"] == ["underbid"]
    lines = briefing(items, {}, TODAY, changed={})
    assert lines[0] == "Harold Newton in Vero Beach at $3,400 — about half what they usually sell for ($6,950)."
    assert lines[1] == "Harold Newton at $5,000 — about 30% under what they usually sell for ($6,950)."
    assert lines[2] == "Al Black auction ends tomorrow 2pm at $250; they usually bring $900."
    assert lines[3].startswith("2 new today:")


def test_briefing_deal_words():
    items = _appraised(*[_item(f"x{n}", price=price) for n, price in enumerate((1500, 2500, 3500))])
    lines = briefing(list(items.values()), {}, TODAY, changed={})
    assert lines[0].endswith("under a third of what they usually sell for ($6,950).")
    assert lines[1].endswith("about a third of what they usually sell for ($6,950).")
    assert lines[2].endswith("about half what they usually sell for ($6,950).")


def test_briefing_shows_three_deals_then_counts_the_rest():
    items = _appraised(*[_item(f"x{n}", price=3000 + n) for n in range(5)])
    lines = briefing(list(items.values()), {}, TODAY, changed={})
    assert lines[3] == "2 more are priced well under what they usually sell for."


def test_briefing_markdowns_and_relists_only_when_they_happened_today():
    items = _appraised(_item("md", "Sam Newton", 3400, original_price=4000, first_seen="2026-11-01"),
                       _item("rl", "Sam Newton", 3400, town="Stuart", first_seen="2026-11-01", flags=["relisted"]))
    listings = list(items.values())
    lines = briefing(listings, {}, TODAY, changed={"md": {"markdown"}, "rl": {"relisted"}})
    assert lines == ["Sam Newton in Vero Beach was marked down from $4,000 to $3,400.",
                     "The Sam Newton in Stuart that came down earlier is back up for sale at $3,400.",
                     "No new listings today."]
    assert briefing(listings, {}, TODAY, changed={}) == ["Nothing new today."]


def test_briefing_relist_under_a_new_id():
    item = _appraised(_item("new", "Sam Newton", 3400, relist_of="ebay:old", flags=["relisted"]))["new"]
    assert "The Sam Newton in Vero Beach that came down earlier is back up for sale at $3,400." in briefing([item], {}, TODAY)


def test_auction_end_times_read_in_florida_time():
    from finder.briefing import _ends
    assert _ends("2026-12-08T23:30:00Z", TODAY) == "today 6:30pm"
    assert _ends("2026-12-09T17:00:00.000Z", TODAY) == "tomorrow noon"
    assert _ends("2026-12-11T15:00:00Z", TODAY) == "Friday 10am"
    assert _ends("", TODAY) == ""


# --- email ---

class FakeSmtp:
    sent = []

    def __init__(self, *args, **kwargs): pass
    def __enter__(self): return self
    def __exit__(self, *args): return False
    def login(self, user, password): pass
    def send_message(self, message): FakeSmtp.sent.append(message)


ENV = {"GMAIL_USER": "me@example.com", "GMAIL_APP_PASSWORD": "p", "DAD_EMAIL": "dad@example.com"}


def test_email_goes_out_for_a_deal_on_a_day_with_nothing_new():
    FakeSmtp.sent = []
    auction = _appraised(_auction("ab", bid=250, ends=5))["ab"]
    assert notify.send_if_new([], ["Al Black auction ends today 4pm at $250."], ENV, smtp=FakeSmtp, deals=[auction]) == "sent"
    message = FakeSmtp.sent[0]
    assert message["Subject"] == "Highwaymen auction ending soon with low bids"
    assert "Al Black" in message.get_body(("plain",)).get_content()
    bargain = _appraised(_item("hn", price=3000))["hn"]
    assert notify.send_if_new([], [], ENV, smtp=FakeSmtp, deals=[bargain]) == "sent"
    assert FakeSmtp.sent[1]["Subject"] == "Highwaymen painting priced well under the usual"


def test_deals_that_are_prints_or_unnamed_do_not_trigger_the_email():
    assert notify.send_if_new([], [], ENV, smtp=FakeSmtp, deals=[_item("p", flags=["print"]), _item("u", None)]) \
        == "nothing new"
    assert notify.send_if_new([], [], {}, deals=[_item("hn")]) == "no credentials"


def test_new_paintings_keep_the_old_subject_and_list_deals_once():
    FakeSmtp.sent = []
    item = _item("hn", price=3000)
    assert notify.send_if_new([item], ["x"], ENV, smtp=FakeSmtp, deals=[item]) == "sent"
    message = FakeSmtp.sent[0]
    assert message["Subject"] == "1 new Highwaymen painting in Florida"
    assert message.get_body(("plain",)).get_content().count("Highwaymen Harold Newton") == 1


# --- size ---

def test_a_large_painting_is_judged_against_large_ones():
    from finder.value import sized
    got = _appraised(_item("ebay:1", "Harold Newton", 6000, title="Harold Newton 24x36 beach"),
                     _item("ebay:2", "Harold Newton", 6000, title="Harold Newton 12x16 beach"),
                     _item("ebay:3", "Harold Newton", 6000))
    big, small, plain = got["ebay:1"], got["ebay:2"], got["ebay:3"]
    assert big["size"]["bucket"] == "L" and small["size"]["bucket"] == "S" and "size" not in plain
    assert big["value"]["artist_typical"] == plain["value"]["typical"]
    assert big["value"]["typical"] > plain["value"]["typical"] > small["value"]["typical"]
    assert big["value"]["typical"] % 50 == 0 and big["value"]["size"] == "24 x 36 in"
    assert big["deal"] < 1 < small["deal"]   # the same $6,000 is cheap for a big one, dear for a small one
    assert "size" not in plain["value"] and "sized by" in big["value"]["source"]
    assert sized(None, "Harold Newton", big["size"]) is None


def test_an_artist_without_his_own_size_row_uses_every_artists_row():
    from finder.value import size_ratio
    assert size_ratio("Al Black", "L")[1] == "all artists'"
    assert size_ratio("Harold Newton", "L")[1] == "Harold Newton"
    assert size_ratio("Al Black", "S")[0] < 1 < size_ratio("Al Black", "L")[0]


def test_asking_price_basis_is_never_sized():
    from finder.value import sized
    asking = {"typical": 1000, "basis": "asking", "n": 5, "source": "x"}
    assert sized(asking, "Nobody", {"bucket": "L", "label": "24 x 36 in"}) is asking
