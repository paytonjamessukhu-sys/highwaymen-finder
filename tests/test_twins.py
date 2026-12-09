"""The same painting on two websites."""
from finder import twins


def _l(key, url, title, artist="Al Black", price=1000, size=None, **extra):
    item = dict({"id": key, "url": url, "source": "dealers" if "ebay" not in url else "ebay", "title": title, "artist": artist, "price": price, "status": "live",
                 "group": "confirmed", "flags": []}, **extra)
    if size:
        item["size"] = {"w": size[0], "h": size[1]}
    return item


def _linked(*items):
    twins.link(items)
    return {item["id"]: item.get("same_as") for item in items}


def test_same_named_painting_on_two_sites_is_linked():
    got = _linked(_l("d:1", "https://www.floridahighwaymenartwork.com/p/1", '"Twin Palms" by Al Black - 16x20 Canvas Board', size=(16, 20)),
                  _l("ebay:9", "https://www.ebay.com/itm/9", "Al Black Florida Highwaymen Twin Palms 16 X 20 Original", size=(16, 20)))
    assert got == {"d:1": ["ebay:9"], "ebay:9": ["d:1"]}


def test_same_site_is_never_linked():
    got = _linked(_l("ebay:1", "https://www.ebay.com/itm/1", "Al Black Twin Palms"),
                  _l("ebay:2", "https://www.ebay.com/itm/2", "Al Black Twin Palms"))
    assert got == {"ebay:1": None, "ebay:2": None}


def test_common_subject_alone_is_not_enough():
    got = _linked(_l("a", "https://a.com/1", "Charles Chico Wheeler Royal Poinciana Tree 24x36", "Charles Wheeler", size=(24, 36)),
                  _l("b", "https://b.com/1", "Chico Wheeler Royal Poinciana Tree Original", "Charles Wheeler", size=(24, 36)))
    assert got == {"a": None, "b": None}


def test_names_and_nicknames_do_not_count():
    got = _linked(_l("a", "https://a.com/1", "Chico Wheeler", "Charles Wheeler"),
                  _l("b", "https://b.com/1", "Charles Chico Wheeler Signed HOF COA", "Charles Wheeler"))
    assert got == {"a": None, "b": None}


def test_different_sizes_or_artists_are_not_linked():
    got = _linked(_l("a", "https://a.com/1", "Al Black Twin Palms Hibiscus", size=(16, 20)),
                  _l("b", "https://b.com/1", "Al Black Twin Palms Hibiscus", size=(24, 36)),
                  _l("c", "https://c.com/1", "Twin Palms Hibiscus", artist="Sam Newton"))
    assert got == {"a": None, "b": None, "c": None}


def test_same_photo_links_even_with_plain_titles():
    got = _linked(_l("a", "https://a.com/1", "Al Black", image_url="https://img/x.jpg"),
                  _l("b", "https://b.com/1", "Highwaymen painting by Al Black", image_url="https://img/x.jpg"))
    assert got == {"a": ["b"], "b": ["a"]}


def test_gone_prints_and_unconfirmed_are_left_out_and_old_links_cleared():
    gone = _l("a", "https://a.com/1", "Al Black Twin Palms Hibiscus", status="gone", same_as=["b"])
    got = _linked(gone, _l("b", "https://b.com/1", "Al Black Twin Palms Hibiscus"),
                  _l("c", "https://c.com/1", "Al Black Twin Palms Hibiscus", flags=["print"]),
                  _l("d", "https://d.com/1", "Al Black Twin Palms Hibiscus", group="maybe"))
    assert got == {"a": None, "b": None, "c": None, "d": None}


def test_colours_dates_and_recurring_subjects_alone_do_not_link():
    got = _linked(_l("a", "https://a.com/1", "Al Black Early Pink Skies Cypress Swamp"),
                  _l("b", "https://b.com/1", "Al Black Mid Century Pink Sky Cypress Marsh"))
    assert got == {"a": None, "b": None}


def test_plurals_match_singulars():
    got = _linked(_l("a", "https://a.com/1", "Al Black Twin Palms Jupiter Skies"),
                  _l("b", "https://b.com/1", "Al Black Twin Palm Jupiter Sky"))
    assert got == {"a": ["b"], "b": ["a"]}


def test_two_craigslist_regions_are_one_site():
    a = _l("cl:1", "https://miami.craigslist.org/x/1.html", "Al Black Twin Palms Jupiter", source="craigslist")
    b = _l("cl:2", "https://orlando.craigslist.org/x/2.html", "Al Black Twin Palms Jupiter", source="craigslist")
    assert _linked(a, b) == {"cl:1": None, "cl:2": None}
