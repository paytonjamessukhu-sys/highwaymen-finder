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


# -- cross-posted series ----------------------------------------------------------------------------
def test_a_cross_posted_series_folds_into_one_ad():
    items = craigslist.parse_search(page("craigslist_statewide.html"))
    folded = craigslist.fold_series(items)
    series = [item for item in items if item not in folded]
    # 26 of the 27 bare "Florida Landscape and Wildlife ..." / "Original Florida Paintings" ads become one
    assert len(items) - len(folded) == 25
    kept = [item for item in folded if "multi-region" in (item.get("flags") or [])]
    assert [item["title"] for item in kept] == ["Florida Landscape and Wildlife Scene Art"]
    assert all(not item["price"] and not item.get("image_url") for item in series)
    titles = {item["title"] for item in folded}
    # a priced or photographed ad, and a bare ad naming the Highwaymen, is never folded
    for title in ("Turkey and Deer Painting", "Moonlight Waves Florida Beach Painting", "*WANTED* Florida Highwaymen Paintings",
                  "Old Florida Landscape Paintings", "Colleen's Estate Sale"):
        assert title in titles


def test_fewer_than_three_bare_ads_are_not_a_series():
    ads = [{"id": f"craigslist:{n}", "title": title, "price": None}
           for n, title in enumerate(["Florida Landscape Art", "Florida Landscape Paintings"])]
    assert craigslist.fold_series(ads) == ads


def test_priced_or_photographed_ads_with_the_same_template_are_kept():
    ads = [{"id": "craigslist:1", "title": "Florida Landscape Art", "price": 200},
           {"id": "craigslist:2", "title": "Florida Landscape Paintings", "price": None, "image_url": "https://x/1.jpg"},
           {"id": "craigslist:3", "title": "Florida Landscape Artwork", "price": None},
           {"id": "craigslist:4", "title": "Al Black Florida Landscape Art", "price": None},
           {"id": "craigslist:5", "title": "Florida Landscape Scenic Art", "price": None}]
    assert craigslist.fold_series(ads) == ads


def test_sweep_counts_the_folded_series():
    items, stats = craigslist.sweep(_ctx(lambda url: page("craigslist_statewide.html") if "/search/" in url else ""),
                                    queries=[("q", "direct")])
    # one of the 26 has the very same title as another, so the plain collapse already takes it
    assert stats["series_folded"] == 24 and stats["dupes"] >= 24  # dupes counts the folded ads too
    assert stats["read"] == len(items) + stats["dupes"]
    assert sum(1 for item in items if item["title"].startswith("Florida Landscape and Wildlife")) == 1


# -- tells on loose-search hits ----------------------------------------------------------------------
def _vague_page(title):
    return page("craigslist_statewide.html").replace("Moonlight Waves Florida Beach Painting", title)


def test_a_loose_hit_is_opened_and_kept_for_its_tells_on_later_days():
    from finder.classify import classify
    listing = page("craigslist_listing_gibson.html")
    start, end = listing.index('<section id="postingbody">'), listing.index("</section>", listing.index('<section id="postingbody">'))
    body = ("Lovely big painting from my grandmother's house, she hung it for years in the living room. " * 3
            + "Oil on Upson board in its crown molding frame, bought in Fort Pierce.")
    listing = listing[:start] + f'<section id="postingbody">{body}' + listing[end:]
    search = _vague_page("Old Florida painting signed")

    def fetch(url):
        return search if "/search/" in url else listing if "9sRa5VwgVK58r5raSvL4TL" in url else ""

    ctx = _ctx(fetch)
    items, _ = craigslist.sweep(ctx, queries=[("old florida painting signed", "vague")])
    hit = next(item for item in items if item["title"] == "Old Florida painting signed")
    verdict = classify(hit["title"], hit["body"], "vague")
    assert verdict["group"] == "maybe" and verdict["reason"].startswith("3 Highwaymen tells")
    assert ctx.memory["craigslist"]["tells"][hit["id"]] == "Upson board, crown molding, Fort Pierce"
    # the next day the stored 220-character snippet no longer holds the tells; the notes do
    old = {hit["id"]: {"snippet": body[:220]}}
    assert classify(hit["title"], body[:220], "vague")["group"] == "junk"
    later = Context(fetch=fetch, env={}, today="2026-12-10", old=old, memory=ctx.memory)
    again, _ = craigslist.sweep(later, queries=[("old florida painting signed", "vague")])
    same = next(item for item in again if item["id"] == hit["id"])
    assert classify(same["title"], same["body"], "vague")["group"] == "maybe"


def test_a_stored_photographed_maybe_is_not_folded_into_a_series():
    from finder.classify import classify
    search = page("craigslist_statewide.html")
    target = next(item for item in craigslist.parse_search(search, "vague") if item["title"] == "Original Florida Landscape Art")
    photo = "https://images.craigslist.org/x.jpg"
    old = {target["id"]: {"title": target["title"], "image_url": photo, "photos": [photo], "group": "maybe",
                          "snippet": "Oil on Upson board, crown molding frame. 1960s.", "status": "live"}}
    assert classify(target["title"], old[target["id"]]["snippet"], "vague")["group"] == "maybe"
    items, stats = craigslist.sweep(_ctx(lambda url: search if "/search/" in url else "", old),
                                    queries=[("old florida painting signed", "vague")])
    kept = next(item for item in items if item["id"] == target["id"])
    assert kept["image_url"] == photo and kept["photos"] == [photo]
    assert stats["series_folded"] == 23  # the series still folds, less the stored ad


def test_a_stored_photoless_ad_of_a_series_stays_and_stands_for_it():
    search = page("craigslist_statewide.html")
    members = [item for item in craigslist.parse_search(search, "vague") if item["title"].startswith("Florida Wildlife and Landscape")]
    stored = members[-1]
    old = {stored["id"]: {"title": stored["title"], "snippet": "", "group": "maybe", "status": "live"}}
    items, stats = craigslist.sweep(_ctx(lambda url: search if "/search/" in url else "", old),
                                    queries=[("old florida painting signed", "vague")])
    assert any(item["id"] == stored["id"] for item in items)
    assert stats["series_folded"] == 24  # it, not the first ad, stands for the series
    assert sum(1 for item in items if item["title"].startswith(("Florida Landscape and Wildlife", "Florida Wildlife and Landscape"))) == 1


def test_tells_notes_survive_a_blocked_or_partial_day():
    notes = {"craigslist:abc": "Upson board, crown molding"}
    search = page("craigslist_statewide.html")

    def blocked(url):
        raise Blocked("403")

    def partial(url):
        if "/search/" in url and "old+florida" in url:
            raise OSError("timeout")
        return search if "/search/" in url else ""

    for fetch in (blocked, partial):
        ctx = Context(fetch=fetch, env={}, today="2026-12-09", old={}, memory={"craigslist": {"tells": dict(notes)}})
        craigslist.sweep(ctx, queries=[("highwaymen", "direct"), ("old florida painting signed", "vague")])
        assert ctx.memory["craigslist"]["tells"] == notes


def test_a_tells_only_maybe_survives_a_blocked_day_then_a_good_one():
    from finder.classify import classify
    search = _vague_page("Old Florida painting signed")
    hit = next(item for item in craigslist.parse_search(search, "vague") if item["title"] == "Old Florida painting signed")
    snippet = "Lovely big painting from my grandmother's house, she hung it for years in the living room."
    old = {hit["id"]: {"title": hit["title"], "snippet": snippet, "group": "maybe", "status": "live"}}
    memory = {"craigslist": {"tells": {hit["id"]: "Upson board, crown molding, Fort Pierce"}}}

    def blocked(url):
        raise Blocked("403")

    craigslist.sweep(Context(fetch=blocked, env={}, today="2026-12-09", old=old, memory=memory),
                     queries=[("old florida painting signed", "vague")])
    good = Context(fetch=lambda url: search if "/search/" in url else "", env={}, today="2026-12-10", old=old, memory=memory)
    items, _ = craigslist.sweep(good, queries=[("old florida painting signed", "vague")])
    same = next(item for item in items if item["id"] == hit["id"])
    assert classify(same["title"], same["body"], "vague")["group"] == "maybe"


def test_tells_notes_are_pruned_to_ads_still_up():
    ctx = _ctx(lambda url: page("craigslist_statewide.html") if "/search/" in url else "")
    ctx.memory["craigslist"] = {"tells": {"craigslist:gone": "upson, poinciana"}}
    craigslist.sweep(ctx, queries=[("q", "direct")])
    assert ctx.memory["craigslist"]["tells"] == {}
