"""Craigslist, against pages saved on 2026-12-08."""
import pathlib

import pytest

from finder.fetch import Blocked
from finder.sources import Context, craigslist

FIXTURES = pathlib.Path(__file__).parent / "fixtures"


def page(name):
    return (FIXTURES / name).read_text(errors="replace")


def test_statewide_search_is_parsed_and_joined_to_its_map_data():
    items = craigslist.parse_search(page("craigslist_statewide.html"))
    assert len(items) == 60
    by_title = {item["title"]: item for item in items}
    gibson = by_title["HIGHWAYMEN PAINTING BY JAMES GIBSON"]
    assert gibson["id"] == "craigslist:1Qr35CPLivUEwXZ8mGf1FW" and gibson["price"] == 4500
    assert gibson["town"] == "Melbourne" and gibson["state"] == "fl"
    assert round(gibson["lat"], 3) == 28.084 and round(gibson["lon"], 3) == -80.626
    assert gibson["image_url"].startswith("https://images.craigslist.org/")
    # the four Jensen Beach ads share a seller's spot; the join keeps each title's own data
    assert by_title["Original Highway Al Black 24x30"]["price"] == 1900
    # an ad with no map data keeps its place words
    assert by_title["*WANTED* Florida Highwaymen Paintings"]["town"] == "Florida"


def test_old_regional_page_still_parses():
    items = craigslist.parse_search(page("craigslist_search.html"))
    assert any(item["id"] == "craigslist:s22ggA3YJmuUUm2tJfawt4" and item["price"] == 1900 for item in items)


def test_listing_page_gives_dates_region_postal_code_and_spot():
    detail = craigslist.parse_listing(page("craigslist_listing_gibson.html"))
    assert (detail["town"], detail["state"], detail["postal_code"]) == ("Melbourne", "fl", "32901")
    assert (detail["region"], detail["category"]) == ("spacecoast", "art")
    assert (detail["posted"], detail["updated"]) == ("2026-11-08", "2026-11-23")
    assert (detail["lat"], detail["lon"], detail["accuracy"]) == (28.083894, -80.625976, 15)
    assert len(detail["photos"]) == 2 and detail["body"].startswith("I HAVE A JAMES GIBSON")


def test_older_listing_page_still_parses():
    detail = craigslist.parse_listing(page("craigslist_listing.html"))
    assert detail["image_url"] == "https://images.craigslist.org/01515_gDeZ6T2QO6J_0CI0t2_600x450.jpg"
    assert detail["town"] == "Jensen Beach" and detail["price"] == 1900
    assert (detail["lat"], detail["lon"], detail["accuracy"]) == (27.315669, -80.225662, 10)


def test_placeholder_prices_become_none():
    assert craigslist.parse_price("$1") is None and craigslist.parse_price("$0") is None
    assert craigslist.parse_price("") is None and craigslist.parse_price("$2,500") == 2500


def test_every_query_fits_craigslists_length_limit():
    for words, _ in craigslist.QUERIES:
        craigslist.search_url(words)
    with pytest.raises(ValueError):
        craigslist.search_url("|".join(["highwaymen"] * 40))


def _ctx(fetch, old=None):
    return Context(fetch=fetch, env={}, today="2026-12-09", old=old or {})


def test_sweep_reads_each_query_once_and_opens_only_new_promising_pages():
    asked = []

    def fetch(url):
        asked.append(url)
        return page("craigslist_statewide.html") if "/search/" in url else page("craigslist_listing_gibson.html")

    old = {"craigslist:s22ggA3YJmuUUm2tJfawt4": {"snippet": "Original Al Black"}}
    items, stats = craigslist.sweep(_ctx(fetch, old), queries=[("highwaymen", "direct"), ("x", "direct")])
    searches = [url for url in asked if "/search/" in url]
    opened = [url for url in asked if "/view/" in url]
    assert len(searches) == 2 and all(url.startswith(craigslist.SEARCH) for url in searches)
    assert stats["state"] == "online" and stats["pages_ok"] == 2
    assert not any("al-black/s22ggA3YJmuUUm2tJfawt4" in url for url in opened)  # already known
    assert not any("buying" in url or "wanted" in url or "-style" in url for url in opened)  # junk
    assert any("highwaymen-painting-by-james" in url for url in opened)
    assert len(opened) == len(set(opened)) == stats["opened"]
    assert stats["read"] == len(items) + stats["dupes"]
    assert all(item["state"] == "fl" for item in items)


def test_listings_outside_florida_are_dropped():
    statewide = page("craigslist_statewide.html").replace('"addressRegion":"FL","addressLocality":"Lakeland"',
                                                          '"addressRegion":"GA","addressLocality":"Valdosta"')
    items, stats = craigslist.sweep(_ctx(lambda url: statewide if "/search/" in url else ""), queries=[("q", "direct")])
    assert stats["elsewhere"] >= 1 and not any(item["title"] == "Turkey and Deer Painting" for item in items)


def test_a_block_stops_the_lane_and_is_reported():
    def fetch(url):
        raise Blocked("www.craigslist.org: answered 403")
    items, stats = craigslist.sweep(_ctx(fetch))
    assert items == [] and stats["state"] == "blocked" and "403" in stats["note"]


def test_a_changed_page_is_reported_as_a_layout_change():
    items, stats = craigslist.sweep(_ctx(lambda url: "<html>new look</html>"), queries=[("q", "direct")])
    assert items == [] and stats["state"] == "layout_changed"


def test_everything_refused_is_failed():
    def fetch(url):
        raise OSError("refused")
    assert craigslist.sweep(_ctx(fetch))[1]["state"] == "failed"


def test_same_ad_in_several_regions_collapses():
    ad = {"title": "Florida Art", "price": None, "body": "Same words in every region " * 5}
    items = craigslist.collapse([dict(ad, id="craigslist:1"), dict(ad, id="craigslist:2", title="Florida Artwork")])
    assert len(items) == 1 and items[0]["flags"] == ["multi-region"]
