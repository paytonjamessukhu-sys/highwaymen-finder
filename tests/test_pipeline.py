import pathlib

from finder import notify
from finder.briefing import briefing
from finder.run import sort_finds
from finder.sources import craigslist, ebay
from finder.store import merge
from finder.value import estimate

FIXTURES = pathlib.Path(__file__).parent / "fixtures"


def _search():
    return craigslist.parse_search((FIXTURES / "craigslist_search.html").read_text(errors="replace"), "treasure")


# --- Craigslist, against pages saved on 2026-12-08 ---

def test_search_page_is_parsed():
    items = _search()
    by_title = {item["title"]: item for item in items}
    assert len(items) >= 10
    black = by_title["Original Highway Al Black 24x30"]
    assert black["id"] == "craigslist:s22ggA3YJmuUUm2tJfawt4"
    assert black["url"].startswith("https://www.craigslist.org/view/d/jensen-beach-original-highway-al-black/")
    assert black["region"] == "treasure" and black["price"] == 1900


def test_placeholder_prices_become_none():
    assert craigslist.parse_price("$1") is None and craigslist.parse_price("$0") is None
    assert craigslist.parse_price("") is None and craigslist.parse_price("$2,500") == 2500


def test_listing_page_is_parsed():
    detail = craigslist.parse_listing((FIXTURES / "craigslist_listing.html").read_text(errors="replace"))
    assert detail["image_url"] == "https://images.craigslist.org/01515_gDeZ6T2QO6J_0CI0t2_600x450.jpg"
    assert detail["town"] == "Jensen Beach" and detail["price"] == 1900
    assert detail["body"].startswith("Original Highwaymen Al Black") and "Oil on Masonite" in detail["body"]
    assert (detail["lat"], detail["lon"], detail["accuracy"]) == (27.315669, -80.225662, 10)


def test_sweep_survives_a_failing_region_and_opens_only_new_promising_pages():
    search = (FIXTURES / "craigslist_search.html").read_text(errors="replace")
    listing = (FIXTURES / "craigslist_listing.html").read_text(errors="replace")
    opened = []

    def fetch(url):
        if "down.craigslist" in url:
            raise OSError("refused")
        if "/search/" in url:
            return search
        opened.append(url)
        return listing

    known = {"craigslist:s22ggA3YJmuUUm2tJfawt4"}
    items, stats = craigslist.sweep(fetch, known, pause=0, regions=["treasure", "down"], queries=[("highwaymen", "direct")])
    assert stats["state"] == "online" and stats["pages_ok"] == 1 and stats["pages_failed"] == 1
    assert not any("al-black" in url for url in opened)          # already known: not opened again
    assert not any("buying" in url or "wanted" in url for url in opened)  # junk: never opened
    assert any("highwaymen-original-sam" in url for url in opened)


def test_sweep_reports_failed_when_everything_is_refused():
    def fetch(url):
        raise OSError("refused")
    items, stats = craigslist.sweep(fetch, set(), pause=0, regions=["a", "b"], queries=[("highwaymen", "direct")])
    assert items == [] and stats["state"] == "failed"


def test_same_ad_in_several_regions_collapses():
    ad = {"title": "Florida Art", "price": None, "body": "Same words in every region " * 5}
    items = craigslist.collapse([dict(ad, id="craigslist:1"), dict(ad, id="craigslist:2", title="Florida Artwork")])
    assert len(items) == 1 and items[0]["flags"] == ["multi-region"]


def test_sort_finds_counts_tossed_and_labels_the_rest():
    kept, tossed = sort_finds(_search())
    titles = {item["title"]: item for item in kept}
    assert tossed >= 3
    assert not any("buying" in title.lower() or "wanted" in title.lower() or "style" in title.lower() for title in titles)
    assert titles["Original Highway Al Black 24x30"]["artist"] == "Al Black"
    assert titles["Original Highway Al Black 24x30"]["group"] == "confirmed"


def test_sweep_numbers_add_up(tmp_path, monkeypatch):
    from finder import run as job
    search = (FIXTURES / "craigslist_search.html").read_text(errors="replace")
    listing = (FIXTURES / "craigslist_listing.html").read_text(errors="replace")
    monkeypatch.setattr(job, "DATA", tmp_path)
    status = job.run("2026-12-08", env={}, fetch=lambda url: search if "/search/" in url else listing, pause=0)
    c = status["counts"]
    assert c["dupes"] > 0  # every opened page is the same ad, so they fold into one
    assert c["read"] == c["tossed"] + c["kept"] + c["dupes"]
    import json
    listings = json.loads((tmp_path / "listings.json").read_text())["listings"]
    assert listings and all(item["geo"] in ("pin", "town", "zip", "area", "region") for item in listings)
    assert all(24 < item["lat"] < 31.5 and -88 < item["lon"] < -79.5 for item in listings)


def test_stored_coordinates_survive_a_day_without_them():
    day1 = merge({}, [dict(_listing(), lat=27.316, lon=-80.226, geo="pin")], "2026-12-08", {"craigslist"})
    day2 = merge(day1, [_listing()], "2026-12-09", {"craigslist"})
    assert (day2["craigslist:1"]["lat"], day2["craigslist:1"]["geo"]) == (27.316, "pin")


def test_muted_seller_is_tossed():
    item = {"id": "ebay:1", "title": "Highwaymen Harold Newton", "seller": "fakes4u"}
    assert sort_finds([item], {"fakes4u"}) == ([], 1)


# --- store ---

def _listing(key="craigslist:1", price=2500, source="craigslist"):
    return {"id": key, "source": source, "title": "Highwaymen Al Black", "artist": "Al Black", "group": "confirmed",
            "flags": [], "price": price, "town": "Jensen Beach", "url": "u", "image_url": "pic"}


def test_first_run_everything_is_new_and_nothing_gone():
    merged = merge({}, [_listing()], "2026-12-08", {"craigslist"})
    item = merged["craigslist:1"]
    assert item["first_seen"] == item["last_seen"] == "2026-12-08" and item["status"] == "live"
    assert item["price_history"] == [{"date": "2026-12-08", "price": 2500}]


def test_price_change_is_recorded_and_old_photo_kept():
    day1 = merge({}, [_listing()], "2026-12-08", {"craigslist"})
    again = dict(_listing(price=2000), image_url=None)
    day2 = merge(day1, [again], "2026-12-09", {"craigslist"})
    item = day2["craigslist:1"]
    assert item["price"] == 2000 and item["first_seen"] == "2026-12-08" and item["last_seen"] == "2026-12-09"
    assert [point["price"] for point in item["price_history"]] == [2500, 2000]
    assert item["image_url"] == "pic"


def test_missing_listing_is_gone_only_if_its_source_was_read():
    day1 = merge({}, [_listing(), _listing("ebay:9", source="ebay")], "2026-12-08", {"craigslist", "ebay"})
    day2 = merge(day1, [], "2026-12-09", {"craigslist"})  # eBay failed today
    assert day2["craigslist:1"]["status"] == "gone" and day2["craigslist:1"]["gone_on"] == "2026-12-09"
    assert day2["ebay:9"]["status"] == "live"


def test_relisted_listing_is_flagged():
    day1 = merge({}, [_listing()], "2026-12-08", {"craigslist"})
    day2 = merge(day1, [], "2026-12-09", {"craigslist"})
    day3 = merge(day2, [_listing()], "2026-12-10", {"craigslist"})
    assert day3["craigslist:1"]["status"] == "live" and "relisted" in day3["craigslist:1"]["flags"]
    assert "gone_on" not in day3["craigslist:1"]


def test_unpriced_listing_has_empty_history():
    merged = merge({}, [_listing(price=None)], "2026-12-08", {"craigslist"})
    assert merged["craigslist:1"]["price_history"] == []


# --- value ---

def test_value_needs_five_priced_originals():
    four = [_listing(f"c:{n}", 1000 * (n + 1)) for n in range(4)]
    assert estimate("Al Black", four) is None
    five = four + [_listing("c:9", 9000)]
    assert estimate("Al Black", five) == {"value": 3000, "n": 5, "low": 1000, "high": 9000}


def test_value_ignores_prints_unpriced_and_unknown_artists():
    items = [_listing(f"c:{n}", 1000) for n in range(4)]
    items += [dict(_listing("c:p", 50), flags=["print"]), _listing("c:n", None)]
    assert estimate("Al Black", items) is None
    assert estimate("Newton (which one unknown)", items) is None


# --- briefing ---

def test_briefing_new_drop_gone_and_sources():
    day1 = merge({}, [_listing(), _listing("craigslist:2", 900)], "2026-12-08", {"craigslist"})
    day2 = merge(day1, [_listing(price=2000), dict(_listing("craigslist:3", 5000), artist="Sam Newton")],
                 "2026-12-09", {"craigslist"})
    lines = briefing(list(day2.values()), {"craigslist": {"state": "online"}, "ebay": {"state": "needs_key"}}, "2026-12-09")
    assert lines == ["1 new today: Sam Newton in Jensen Beach at $5,000.",
                     "Al Black in Jensen Beach dropped $500 to $2,000.",
                     "1 listing came down today.",
                     "eBay is waiting for its key."]


def test_briefing_quiet_day():
    assert briefing([], {"craigslist": {"state": "failed"}}, "2026-12-09") == [
        "Nothing new today.", "Craigslist could not be reached today."]


# --- eBay (canned responses; not yet run against the live API) ---

def test_ebay_without_key_reports_needs_key():
    assert ebay.sweep({}) == ([], {"state": "needs_key", "read": 0})


def test_ebay_keeps_florida_items_and_maps_auctions():
    def http(method, url, headers, data=None):
        if method == "POST":
            assert headers["Authorization"].startswith("Basic ")
            return {"access_token": "t"}
        assert headers["Authorization"] == "Bearer t"
        return {"itemSummaries": [
            {"itemId": "v1|1|0", "title": "Highwaymen Harold Newton", "price": {"value": "6400.00"},
             "itemLocation": {"postalCode": "329**", "country": "US"}, "itemWebUrl": "https://ebay/1",
             "image": {"imageUrl": "https://img/1"}, "seller": {"username": "verogallery"}, "buyingOptions": ["FIXED_PRICE"]},
            {"itemId": "v1|2|0", "title": "Highwaymen James Gibson", "price": {"value": "100.00"},
             "currentBidPrice": {"value": "810.00"}, "itemEndDate": "2026-12-12T20:00:00.000Z",
             "itemLocation": {"postalCode": "34950", "country": "US"}, "buyingOptions": ["AUCTION"]},
            {"itemId": "v1|3|0", "title": "Highwaymen Al Black", "price": {"value": "900.00"},
             "itemLocation": {"postalCode": "10001", "country": "US"}},
        ]}

    items, stats = ebay.sweep({"EBAY_APP_ID": "a", "EBAY_CERT_ID": "c"}, http=http, queries=[("highwaymen painting", "direct")])
    assert stats == {"state": "online", "read": 3}
    assert [item["id"] for item in items] == ["ebay:v1|1|0", "ebay:v1|2|0"]
    assert items[0]["price"] == 6400 and items[0]["seller"] == "verogallery"
    assert items[1]["price"] == 810 and items[1]["current_bid"] == 810 and items[1]["auction_ends"].startswith("2026-12-12")


def test_ebay_failure_is_reported_not_raised():
    def http(*args, **kwargs):
        raise OSError("down")
    items, stats = ebay.sweep({"EBAY_APP_ID": "a", "EBAY_CERT_ID": "c"}, http=http)
    assert items == [] and stats["state"] == "failed"


# --- email ---

def test_email_only_for_named_originals():
    new = [_listing(), dict(_listing("c:2"), flags=["print"]), dict(_listing("c:3"), artist=None),
           dict(_listing("c:4"), artist="Newton (which one unknown)")]
    assert [item["id"] for item in notify.worth_emailing(new)] == ["craigslist:1"]
    assert notify.send_if_new([], [], {}) == "nothing new"
    assert notify.send_if_new(new, ["x"], {}) == "no credentials"


def test_email_is_built_and_sent():
    sent = []

    class FakeSmtp:
        def __init__(self, *args, **kwargs): pass
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def login(self, user, password): sent.append(("login", user))
        def send_message(self, message): sent.append(message)

    env = {"GMAIL_USER": "me@example.com", "GMAIL_APP_PASSWORD": "p", "DAD_EMAIL": "dad@example.com"}
    assert notify.send_if_new([_listing()], ["1 new today."], env, smtp=FakeSmtp) == "sent"
    message = sent[1]
    assert message["To"] == "dad@example.com" and message["Subject"] == "1 new Highwaymen painting in Florida"
    assert "Al Black" in message.get_body(("plain",)).get_content()
