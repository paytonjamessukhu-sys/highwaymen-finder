"""floridahighwaymenpaintings.com, against the for-sale page saved on 2026-12-08.

Fixture: fixtures/floridahighwaymen/for-sale.html.gz is the whole saved page (428 KB), gzipped to
keep it small. One change from the saved page: the text of every <span class="listing-seller"> (a
real eBay username and feedback figure) was replaced by a placeholder, "seller1 · 99% positive",
"seller2 · 99% positive" and so on, one number per distinct seller (56 in all), so the repo keeps no
eBay seller data. Nothing else was changed or trimmed. The research saved the page twice
(art-marketplaces/samples/floridahighwaymenpaintings/for-sale.html and
estate-local/samples/fhp_for_sale.html); the two files are byte-identical (checked with cmp), so
this one fixture covers both.
"""
import gzip
import pathlib
import re

from finder.fetch import Blocked, NotAllowed
from finder.sources import Context, floridahighwaymen as fhp

FIXTURE = pathlib.Path(__file__).parent / "fixtures" / "floridahighwaymen" / "for-sale.html.gz"


def page():
    return gzip.decompress(FIXTURE.read_bytes()).decode("utf-8")


def _ctx(fetch):
    return Context(fetch=fetch, env={}, today="2026-12-09")


def _sweep(text):
    asked = []

    def fetch(url):
        asked.append(url)
        return text
    items, stats = fhp.sweep(_ctx(fetch))
    return items, stats, asked


def test_saved_page_gives_every_listing():
    items, counts = fhp.parse_page(page())
    assert fhp.page_count(page()) == 166 and counts["cards"] == 166 and len(items) == 166
    assert len({item["id"] for item in items}) == 166
    assert all(item["source"] == "ebay" and item["id"].startswith("ebay:") for item in items)
    assert all(item["query_kind"] == "direct" for item in items)
    # the page has no location: the lane says nothing about town or state, so it never wipes the eBay lane's
    assert all("town" not in item and "state" not in item for item in items)


def test_known_listings_are_read_right():
    by_id = {item["id"]: item for item in fhp.parse_page(page())[0]}
    hair = by_id["ebay:960265572694"]
    assert hair["url"] == "https://www.ebay.com/itm/960265572694"
    assert hair["title"] == "Alfred Hair, Highwaymen, 24 By 36, Double Dune, Double Palm, Rare Coloration."
    assert hair["price"] == 5995 and hair["posted"] == "2026-12-02"
    assert hair["body"] == "Highwaymen artist: Alfred Hair"
    assert hair["image_url"] == "https://i.ebayimg.com/images/g/Rq8AAeSwiDZrEE~5/s-l500.jpg"
    black = by_id["ebay:227639712633"]
    assert (black["price"], black["posted"]) == (2000, "2026-11-30")
    # extra spaces in the page's title are collapsed; the newest card was listed early on 2026-12-08 UTC
    eddies = by_id["ebay:206754881869"]
    assert eddies["title"] == "Al Black Highwaymen Oil Painting. Nice Art ! Painting Of Eddies Place Bar"
    assert eddies["posted"] == "2026-12-08"
    # &quot; in titles is unescaped
    assert by_id["ebay:940149837881"]["title"].startswith('Charles "Chico" Wheeler (American, 1946-2019)')
    # cents are cut, like the eBay lane: $2,121.21 -> 2121
    assert by_id["ebay:117415993592"]["price"] == 2121


def test_artist_label_goes_into_body_as_words():
    by_id = {item["id"]: item for item in fhp.parse_page(page())[0]}
    # the card's own label, not the slug "rl-lewis-jr", so the classifier recognises it
    assert by_id["ebay:840093127977"]["body"] == "Highwaymen artist: R.L. Lewis"
    assert by_id["ebay:960172358716"]["body"] == "Highwaymen artist: Roy McLendon"


def test_no_seller_and_no_affiliate_params():
    items = fhp.parse_page(page())[0]
    assert "seller1 · " in page()  # the page does name sellers (placeholders in the fixture) ...
    for item in items:
        assert "seller" not in item  # ... but we never keep them
        assert re.fullmatch(r"https://www\.ebay\.com/itm/\d+", item["url"])
        assert "s-l225" not in item["image_url"] and item["image_url"].startswith("https://i.ebayimg.com/")
    sellers = {name.split(" · ")[0] for name in re.findall(r'<span class="listing-seller">([^<]*)</span>', page())}
    assert len(sellers) > 20
    values = " ".join(str(value) for item in items for value in item.values())
    assert "campid" not in values and not any(name in values.split() for name in sellers)


def test_fixture_keeps_no_real_seller_data():
    spans = re.findall(r'<span class="listing-seller">([^<]*)</span>', page())
    assert len(spans) == 166
    assert all(re.fullmatch(r"seller\d+ · 99% positive", span) for span in spans)
    assert len(set(spans)) == 56
    # and none of the placeholders reaches an item, in any field
    values = " ".join(str(value) for item in fhp.parse_page(page())[0] for value in item.values())
    assert not re.search(r"seller\d|99% positive", values)


def test_placeholder_and_odd_prices():
    assert fhp.parse_price("0") is None and fhp.parse_price("1") is None
    assert fhp.parse_price("") is None and fhp.parse_price(None) is None
    assert fhp.parse_price("3999.99") == 3999 and fhp.parse_price("1995") == 1995
    assert fhp.parse_price("inf") is None and fhp.parse_price("1e309") is None and fhp.parse_price("nan") is None


def test_listed_day_is_utc():
    assert fhp.listed_day("1796715518000") == "2026-12-08"
    # 2026-12-08 00:33 UTC is still 2026-12-07 in Florida
    assert fhp.listed_day("1796690000000") == "2026-12-08"
    # a fixture card listed at 03:53 UTC on 2026-11-30 (the evening of 11-29 in Florida)
    assert {item["id"]: item for item in fhp.parse_page(page())[0]}["ebay:407398609189"]["posted"] == "2026-11-30"
    assert fhp.listed_day("") == "" and fhp.listed_day("0") == ""


def test_sweep_makes_exactly_one_request_and_is_online():
    items, stats, asked = _sweep(page())
    assert asked == [fhp.PAGE]
    assert stats["state"] == "online" and stats["read"] == len(items) == 166
    assert stats["page_says"] == 166 and stats["unreadable_cards"] == 0 and stats["duplicate_cards"] == 0


def test_empty_page_that_says_zero_is_layout_changed():
    no_cards = re.sub(r'<article class="listing".*?</article>', "", page(), flags=re.S)
    no_cards = no_cards.replace("Showing all 166 paintings", "Showing all 0 paintings")
    items, stats, _ = _sweep(no_cards)
    assert stats["page_says"] == 0
    assert items == [] and stats["state"] == "layout_changed"


def test_a_few_unreadable_cards_stop_the_lane_confirming_absence():
    # 10 of 166 cards lose their title markup: those listings are still for sale, so the day must not
    # count as a good read (CONFIRMS_ABSENCE would mark them gone)
    parts = page().split('<h2 class="listing-title">')
    changed = '<h2 class="listing-title">'.join(parts[:157]) + "".join(
        '<h2 class="item-heading">' + part for part in parts[157:])
    items, stats, _ = _sweep(changed)
    assert len(items) == 156 and stats["unreadable_cards"] == 10
    assert stats["state"] == "layout_changed" and "10" in stats["note"]


def test_one_bad_card_does_not_cost_the_page():
    # a price the float parser turns into infinity gives that card no price, not a failed day
    items, stats, _ = _sweep(page().replace('data-price="1995"', 'data-price="inf"', 1))
    assert stats["state"] == "online" and len(items) == 166
    assert {item["id"]: item for item in items}["ebay:206754881869"]["price"] is None


def test_a_card_that_raises_is_counted_unreadable(monkeypatch):
    real = fhp.parse_card

    def flaky(attrs_text, body):
        if "206754881869" in body:
            raise RuntimeError("odd card")
        return real(attrs_text, body)
    monkeypatch.setattr(fhp, "parse_card", flaky)
    items, stats, _ = _sweep(page())
    assert len(items) == 165 and stats["unreadable_cards"] == 1 and stats["state"] == "layout_changed"


def test_duplicate_cards_give_one_item_and_stay_online():
    card = re.search(r'<article class="listing".*?</article>', page(), flags=re.S).group(0)
    doubled = page().replace(card, card + card, 1)
    items, counts = fhp.parse_page(doubled)
    assert len(items) == 166 and counts["cards"] == 167 and counts["duplicate_cards"] == 1
    items, stats, _ = _sweep(doubled)
    assert stats["state"] == "online" and stats["unreadable_cards"] == 0 and stats["duplicate_cards"] == 1


def test_cards_from_another_marketplace_are_skipped_without_a_layout_alarm():
    card = re.search(r'<article class="listing".*?</article>', page(), flags=re.S).group(0)
    other = card.replace('data-source="ebay"', 'data-source="etsy"', 1).replace("206754881869", "111")
    items, stats, _ = _sweep(page().replace(card, card + other, 1))
    assert len(items) == 166 and stats["other_marketplace_cards"] == 1
    assert stats["unreadable_cards"] == 0 and stats["state"] == "online"


def test_a_parser_bug_becomes_failed(monkeypatch):
    def broken(page):
        raise RuntimeError("parser bug")
    monkeypatch.setattr(fhp, "parse_page", broken)
    items, stats, _ = _sweep(page())
    assert items == [] and stats["state"] == "failed" and "RuntimeError" in stats["note"]


def test_a_day_read_only_here_keeps_the_ebay_lanes_town():
    from finder.store import merge
    stored = {"ebay:960265572694": {"id": "ebay:960265572694", "source": "ebay", "town": "Stuart", "state": "fl",
                                    "lanes": ["ebay"], "status": "live", "first_seen": "2026-12-01",
                                    "last_seen": "2026-12-08", "price_history": []}}
    item = next(found for found in fhp.parse_page(page())[0] if found["id"] == "ebay:960265572694")
    merged = merge(stored, [dict(item, lanes=["floridahighwaymen"])], "2026-12-09", {"floridahighwaymen"})
    assert merged["ebay:960265572694"]["town"] == "Stuart" and merged["ebay:960265572694"]["state"] == "fl"


def test_layout_check_fires_when_cards_are_gone():
    no_cards = re.sub(r'<article class="listing".*?</article>', "", page(), flags=re.S)
    items, stats, asked = _sweep(no_cards)
    assert items == [] and stats["state"] == "layout_changed" and len(asked) == 1


def test_layout_check_fires_when_count_line_is_gone():
    items, stats, _ = _sweep(page().replace("Showing all 166 paintings", "166 results"))
    assert stats["state"] == "layout_changed" and "Showing all" in stats["note"]


def test_layout_check_fires_when_most_cards_do_not_parse():
    # the title markup changes on all but the first 50 cards
    parts = page().split('<h2 class="listing-title">')
    changed = '<h2 class="listing-title">'.join(parts[:51]) + "".join(
        '<h2 class="item-heading">' + part for part in parts[51:])
    items, stats, _ = _sweep(changed)
    assert len(items) == 50 and stats["state"] == "layout_changed"
    assert "50 of the 166" in stats["note"] and stats["unreadable_cards"] == 116


def test_blocked_not_allowed_and_errors_become_states():
    def raiser(error):
        def fetch(url):
            raise error
        return fetch
    items, stats = fhp.sweep(_ctx(raiser(Blocked("www.floridahighwaymenpaintings.com: answered 403"))))
    assert items == [] and stats["state"] == "blocked" and "403" in stats["note"]
    assert fhp.sweep(_ctx(raiser(NotAllowed(fhp.PAGE))))[1]["state"] == "blocked"
    items, stats = fhp.sweep(_ctx(raiser(TimeoutError("timed out"))))
    assert items == [] and stats["state"] == "failed" and "TimeoutError" in stats["note"]
    assert fhp.sweep(_ctx(lambda url: None))[1]["state"] == "layout_changed"  # nothing usable came back


def test_items_pass_the_classifier_as_confirmed():
    from finder.classify import classify
    items = fhp.parse_page(page())[0]
    assert all(classify(item["title"], item["body"], item["query_kind"])["group"] == "confirmed" for item in items)
