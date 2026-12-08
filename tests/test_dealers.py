"""Highwaymen dealers lane, against the four dealer pages saved on 2026-12-08 (trimmed: the Wix pages keep
only their wix-warmup-data script, highwaymen.com loses its scripts and styles)."""
import json
import pathlib
import urllib.error

import pytest

from finder import geo
from finder.classify import classify
from finder.fetch import Blocked, NotAllowed
from finder.run import sort_finds
from finder.sources import Context, dealers

FIXTURES = pathlib.Path(__file__).parent / "fixtures" / "dealers"
SPECIALISTS = (FIXTURES / "highwaymenartspecialists_for_sale.html").read_text(errors="replace")
GALLERY = (FIXTURES / "highwaymengallery_page8.html").read_text(errors="replace")
GALLERY_PAGE1 = (FIXTURES / "highwaymengallery_page1.html").read_text(errors="replace")
LAKELAND = (FIXTURES / "floridahighwaymenartwork_shop.html").read_text(errors="replace")
HWCOM = (FIXTURES / "highwaymen_com_for_sale.html").read_text(errors="replace")
META = (FIXTURES / "highwaymen_com_page_meta.json").read_text()
MODIFIED = "2026-12-03T13:07:32"
TODAY = "2026-12-08"
GALLERY_URL = dealers.GALLERY_BASE + "/?page=8"


def _pages(**changes):
    pages = {dealers.ART_SPECIALISTS_URL: SPECIALISTS, GALLERY_URL: GALLERY, dealers.HWCOM_META: META,
             dealers.HWCOM_PAGE: HWCOM, dealers.LAKELAND_SHOP: LAKELAND}
    pages.update({url: value for url, value in changes.items()})
    return pages


def _site(pages=None):
    """fetch(url) from a {url: text or exception} map; every asked url is recorded."""
    pages = _pages() if pages is None else pages
    asked = []

    def fetch(url):
        asked.append(url)
        if url not in pages:
            raise AssertionError(f"unexpected request {url}")
        value = pages[url]
        if isinstance(value, Exception):
            raise value
        return value
    return fetch, asked


def _ctx(fetch, old=None):
    return Context(fetch=fetch, env={}, today=TODAY, old=old or {})


def _stored(items, **extra):
    """Items as the store keeps them: published fields only, body cut to a 220-character snippet."""
    kept, _ = sort_finds(items)
    return {item["id"]: dict(item, status="live", first_seen="2026-12-01", last_seen="2026-12-07", **extra)
            for item in kept}


def _gallery(total=None, products=None, page=GALLERY):
    """A saved Wix store page with its totalCount (or product list) changed."""
    start = page.index('id="wix-warmup-data">') + len('id="wix-warmup-data">')
    end = page.index("</script>", start)
    data = json.loads(page[start:end])
    found = dealers._walk(data, "productsWithMetaData")
    if total is not None:
        found["totalCount"] = total
    if products is not None:
        found["list"] = products
    return page[:start] + json.dumps(data) + page[end:]


def _verdict(item):
    return classify(item["title"], item["body"], item["query_kind"])


# -- Highwaymen Art Specialists ---------------------------------------------------------------------
def test_art_specialists_page_gives_every_priced_original():
    items, sold = dealers.parse_art_specialists(SPECIALISTS)
    assert len(items) == 19 and sold == 0
    by_id = {item["id"]: item for item in items}
    no10 = by_id["dealer:artspecialists:18791"]
    assert no10["title"] == "H. Newton 24x36 on Masonite (No. 10)" and no10["price"] == 12500
    assert no10["url"] == "https://highwaymenartspecialists.com/portfolio/no-10/"
    assert no10["image_url"].startswith("https://highwaymenartspecialists.com/wp-content/uploads/")
    assert (no10["seller"], no10["town"], no10["state"], no10["pin_accuracy"]) == (
        "Highwaymen Art Specialists", "Vero Beach", "fl", "approximate")
    assert no10["source"] == "dealers" and no10["query_kind"] == "direct"
    assert "Masonite" in no10["body"]
    assert sorted(item["price"] for item in items)[::18] == [2400, 12500]
    assert all(item["url"].startswith("https://highwaymenartspecialists.com/portfolio/") for item in items)


def test_art_specialists_initials_are_confirmed_as_the_right_artist():
    items, _ = dealers.parse_art_specialists(SPECIALISTS)
    artists = {item["id"].rsplit(":", 1)[1]: _verdict(item) for item in items}
    assert all(verdict["group"] == "confirmed" for verdict in artists.values())
    assert artists["18857"]["artist"] == "Willie Daniels"  # "W.Daniels": match_artist alone cannot tell which Daniels
    assert artists["18789"]["artist"] == "Roy McLendon"  # "RA McLendon"
    assert artists["18464"]["artist"] == "Livingston Roberts"  # "L.Roberts": not an initial match_artist knows
    assert artists["18859"]["artist"] == "Sam Newton" and artists["18791"]["artist"] == "Harold Newton"
    assert artists["18871"]["artist"] == "Alfred Hair" and artists["18873"]["artist"] == "James Gibson"


# -- Highwaymen Gallery (Wix) -----------------------------------------------------------------------
def test_gallery_store_skips_sold_and_reads_the_price_from_the_ribbon():
    products, total = dealers.wix_products(GALLERY)
    assert (len(products), total) == (169, 169)
    items, sold = dealers.parse_wix(products, "highwaymengallery", dealers.GALLERY_BASE, placeholder_price=2000)
    assert (len(items), sold) == (75, 94)
    sold_ids = {f"dealer:highwaymengallery:{p['id']}" for p in products if p["ribbon"].strip() == "Sold"}
    assert not sold_ids & {item["id"] for item in items}
    by_url = {item["url"].rsplit("/", 1)[1]: item for item in items}
    assert by_url["sam-newton-22"]["price"] == 6500
    assert by_url["h-newton-7"]["price"] == 15000 and by_url["h-newton-7"]["title"] == "H. Newton 24x36"
    assert by_url["james-gibson-8"]["price"] == 9000 and by_url["james-gibson-8"]["title"] == "James Gibson (set)"
    assert by_url["h-newton-6"]["price"] is None  # only the $2,000 placeholder
    assert 2000 not in {item["price"] for item in items}
    assert sum(1 for item in items if item["price"]) == 10  # 7 ribbon prices, 3 real price fields
    sam = by_url["sam-newton-22"]
    assert sam["url"] == "https://www.highwaymengallery.com/product-page/sam-newton-22"
    assert sam["image_url"].startswith("https://static.wixstatic.com/media/aacd8e_")
    assert (sam["seller"], sam["town"], sam["state"], sam["postal_code"]) == (
        "Antiques & Art Highwaymen Gallery", "New Smyrna Beach", "fl", "32168")
    assert len(by_url["h-newton-24-x36"]["photos"]) == 3
    assert all(item["id"].startswith("dealer:highwaymengallery:") and len(item["id"]) > 40 for item in items)


def test_gallery_initials_are_confirmed_and_other_painters_are_not():
    products, _ = dealers.wix_products(GALLERY)
    items, _ = dealers.parse_wix(products, "highwaymengallery", dealers.GALLERY_BASE, placeholder_price=2000)
    by_url = {item["url"].rsplit("/", 1)[1]: (item, _verdict(item)) for item in items}
    expected = {"i-knight": "Isaac Knight", "s-m-wells": "Sylvester Wells", "r-l-lewis-3": "Robert Lewis",
                "h-baker-2": "Hezekiah Baker", "r-a-mclendon-8": "Roy McLendon", "a-hair": "Alfred Hair",
                "h-newton-6": "Harold Newton", "james-gipson": "James Gibson", "chico-wheeler": "Charles Wheeler",
                "willie-daniels-4": "Willie Daniels", "mary-ann-carroll-2": "Mary Ann Carroll"}
    for slug, artist in expected.items():
        assert (by_url[slug][1]["group"], by_url[slug][1]["artist"]) == ("confirmed", artist), slug
    others = ["a-e-backus", "mark-stanford", "ahmed-s-eltemtamy-5", "e-west"]
    for slug in others:
        item, verdict = by_url[slug]
        assert verdict["group"] != "confirmed" and "highwaymen" not in item["body"].lower(), slug
    confirmed = [slug for slug, (_, verdict) in by_url.items() if verdict["group"] == "confirmed"]
    assert len(confirmed) == 75 - 6  # everything but A.E. Backus, 2 Mark Stanford, 2 Eltemtamy, E West


# -- Florida Highwaymen Artwork (Wix, Lakeland) ------------------------------------------------------
def test_lakeland_store_uses_its_real_price_field():
    products, total = dealers.wix_products(LAKELAND)
    items, sold = dealers.parse_wix(products, "flhwartwork", dealers.LAKELAND_BASE)
    assert (len(items), sold, total) == (2, 0, 2)
    pink = items[0]
    assert pink["title"] == '"Pink Skies" by Al Black - 16x20 on Canvas Board' and pink["price"] == 995
    assert pink["url"] == ("https://www.floridahighwaymenartwork.com/product-page/"
                           "pink-skies-by-al-black-16x20-on-canvas-board")
    assert (pink["town"], pink["seller"]) == ("Lakeland", "Florida Highwaymen Artwork")
    assert all(_verdict(item)["artist"] == "Al Black" for item in items)


# -- highwaymen.com ---------------------------------------------------------------------------------
def test_highwaymen_com_page_gives_numbered_paintings_without_prices():
    items, sold = dealers.parse_highwaymen_com(HWCOM, MODIFIED)
    assert (len(items), sold) == (21, 2)
    numbers = [item["id"].rsplit(":", 1)[1] for item in items]
    assert "104" not in numbers and "113" not in numbers  # SOLD
    no123 = items[-1]
    assert no123["id"] == "dealer:highwaymencom:123" and no123["title"] == "Harold Newton, 24x48 Masonite (#123)"
    assert no123["url"] == "https://highwaymen.com/florida-highwaymen-paintings-sale/#123"
    assert no123["updated"] == MODIFIED and (no123["town"], no123["state"]) == ("Fort Pierce", "fl")
    assert all(item["price"] is None for item in items)
    assert all(item["image_url"].startswith("https://highwaymen.com/wp-content/uploads/") for item in items)
    verdicts = {item["id"].rsplit(":", 1)[1]: _verdict(item) for item in items}
    assert all(verdict["group"] == "confirmed" for verdict in verdicts.values())
    assert verdicts["101"]["artist"] == "Charles Wheeler" and verdicts["114"]["artist"] == "Lemuel Newton"
    assert dealers.page_modified(META) == MODIFIED and dealers.page_modified("<html>") is None


def test_a_painting_without_its_photo_yet_gets_no_picture_not_the_next_one_on_the_page():
    # new stock goes at the end of the page; the last painting's chunk runs on past its own photo into
    # the page's other pictures (IMG_5944, IMG_6017), which are not that painting
    photo = "https://highwaymen.com/wp-content/uploads/2026/06/IMG_9339-scaled.jpeg"
    pixel = "https://highwaymen.com/wp-content/plugins/bb-plugin/img/pixel.png"
    heading = HWCOM.index('#123 Harold Newton')
    no_photo = HWCOM[:heading] + HWCOM[heading:].replace(photo, pixel, 1)
    assert no_photo.count(photo) == HWCOM.count(photo) - 1
    items, _ = dealers.parse_highwaymen_com(no_photo, MODIFIED)
    no123 = items[-1]
    assert no123["id"] == "dealer:highwaymencom:123" and no123["image_url"] is None
    # #119's photo is followed by a placeholder; it keeps its own photo
    no119 = next(item for item in items if item["id"] == "dealer:highwaymencom:119")
    assert no119["image_url"].endswith("/IMG_9972-scaled.jpeg")


# -- names ------------------------------------------------------------------------------------------
@pytest.mark.parametrize("name, artist", [
    ("H.Newton", "Harold Newton"), ("W. Daniels", "Willie Daniels"), ("RA McLendon", "Roy McLendon"),
    ("M.A. Carroll", "Mary Ann Carroll"), ("I Knight 8x10", "Isaac Knight"), ("L.Roberts", "Livingston Roberts"),
    ("S M Wells", "Sylvester Wells"), ("Chico Wheeler", "Charles Wheeler"), ('"Twin Palms" by Al Black', "Al Black"),
    ("A.E. Backus", None), ("Mark Stanford", None), ("E West", None), ("Ahmed S Eltemtamy", None),
])
def test_dealer_names_resolve_to_one_of_the_26(name, artist):
    assert dealers.highwaymen_artist(name) == artist


def test_ids_are_stable_and_urls_absolute_across_reads():
    for _ in range(2):
        fetch, _ = _site()
        first, _ = dealers.sweep(_ctx(fetch))
        fetch, _ = _site()
        second, _ = dealers.sweep(_ctx(fetch))
        assert [item["id"] for item in first] == [item["id"] for item in second]
    assert len({item["id"] for item in first}) == len(first) == 19 + 75 + 21 + 2
    assert all(item["url"].startswith("https://") and item["source"] == "dealers" for item in first)


# -- the sweep --------------------------------------------------------------------------------------
def test_a_fresh_sweep_reads_each_dealer_once_and_all_are_ok():
    fetch, asked = _site()
    items, stats = dealers.sweep(_ctx(fetch))
    assert stats["state"] == "online" and stats["read"] == len(items) == 117
    assert stats["dealers"] == {"artspecialists": "ok", "highwaymengallery": "ok", "highwaymencom": "ok", "flhwartwork": "ok"}
    assert asked == [dealers.ART_SPECIALISTS_URL, GALLERY_URL, dealers.HWCOM_META, dealers.HWCOM_PAGE,
                     dealers.LAKELAND_SHOP]
    assert stats["requests"] == 5 and stats["sold_skipped"] == 96 and stats["carried"] == 0 and "note" not in stats


def test_wix_paging_asks_once_more_with_the_right_page_when_the_store_grows():
    bigger = _gallery(total=200)
    fetch, asked = _site(_pages(**{GALLERY_URL: bigger, dealers.GALLERY_BASE + "/?page=9": _gallery(total=200)}))
    items, stats = dealers.sweep(_ctx(fetch))
    gallery_asks = [url for url in asked if url.startswith(dealers.GALLERY_BASE)]
    assert gallery_asks == [GALLERY_URL, dealers.GALLERY_BASE + "/?page=9"]  # ceil(200 / 24) = 9
    assert stats["requests"] == 6  # the most a day can take: 1 + 2 + 2 + 1
    # the store still showed 169 of 200: the stored ones it left out are kept, with a note
    assert stats["dealers"]["highwaymengallery"] == "ok" and "only part" in stats["note"]


def test_a_store_that_shows_only_part_of_its_products_keeps_the_rest():
    fetch, _ = _site()
    full, _ = dealers.sweep(_ctx(fetch))
    old = _stored(full)
    # the site ignores ?page and sends the first 24 of 169: unlisted stored paintings are not taken as sold
    fetch, asked = _site(_pages(**{GALLERY_URL: GALLERY_PAGE1}))
    items, stats = dealers.sweep(_ctx(fetch, old))
    gallery = {item["id"] for item in items if item["id"].startswith("dealer:highwaymengallery:")}
    stored_gallery = {key for key in old if key.startswith("dealer:highwaymengallery:")}
    page1_sold = {f"dealer:highwaymengallery:{p['id']}" for p in dealers.wix_products(GALLERY_PAGE1)[0]
                  if p["ribbon"].strip() == "Sold"}
    assert gallery == stored_gallery - page1_sold and stats["carried"] > 0
    assert len([url for url in asked if url.startswith(dealers.GALLERY_BASE)]) == 1


def test_unchanged_highwaymen_com_page_is_not_read_again():
    fetch, _ = _site()
    first, _ = dealers.sweep(_ctx(fetch))
    old = _stored([item for item in first if item["id"].startswith("dealer:highwaymencom:")])
    assert all(item["updated"] == MODIFIED for item in old.values())
    fetch, asked = _site()
    items, stats = dealers.sweep(_ctx(fetch, old))
    assert dealers.HWCOM_PAGE not in asked and asked.count(dealers.HWCOM_META) == 1
    assert [url for url in asked if "highwaymen.com/" in url and "highwaymengallery" not in url] == [dealers.HWCOM_META]
    assert stats["dealers"]["highwaymencom"] == "unchanged" and stats["state"] == "online"
    carried = [item for item in items if item["id"].startswith("dealer:highwaymencom:")]
    assert {item["id"] for item in carried} == set(old) and len(carried) == 21
    assert all(item["updated"] == MODIFIED and item["town"] == "Fort Pierce" for item in carried)
    # the carried snippet still confirms the right artist
    assert all(_verdict(item)["group"] == "confirmed" for item in carried)
    assert {_verdict(item)["artist"] for item in carried} >= {"Lemuel Newton", "Charles Wheeler", "Mary Ann Carroll"}


def test_a_changed_or_unreadable_modified_time_reads_the_page():
    fetch, _ = _site()
    first, _ = dealers.sweep(_ctx(fetch))
    old = _stored([item for item in first if item["id"].startswith("dealer:highwaymencom:")])
    newer = META.replace(MODIFIED, "2026-12-08T09:00:00")
    for meta in (newer, urllib.error.HTTPError(dealers.HWCOM_META, 404, "Not Found", {}, None),
                 NotAllowed(dealers.HWCOM_META), "<html>not json</html>"):
        fetch, asked = _site(_pages(**{dealers.HWCOM_META: meta}))
        items, stats = dealers.sweep(_ctx(fetch, old))
        assert dealers.HWCOM_PAGE in asked and stats["dealers"]["highwaymencom"] == "ok"
        assert stats["requests"] == 5
        fresh = [item for item in items if item["id"].startswith("dealer:highwaymencom:")]
        assert len(fresh) == 21
        if meta is newer:  # the new time is remembered for tomorrow
            assert {item["updated"] for item in fresh} == {"2026-12-08T09:00:00"}


def test_one_dealer_failing_keeps_its_stored_paintings_and_the_lane_online():
    fetch, _ = _site()
    first, _ = dealers.sweep(_ctx(fetch))
    old = _stored(first)
    stored_gallery = {key for key in old if key.startswith("dealer:highwaymengallery:")}
    for failure, status in ((Blocked("www.highwaymengallery.com: answered 403"), "blocked"),
                            (NotAllowed(GALLERY_URL), "failed"),
                            (urllib.error.HTTPError(GALLERY_URL, 500, "Server Error", {}, None), "failed"),
                            ("<html><body>We are updating our store</body></html>", "layout_changed")):
        fetch, asked = _site(_pages(**{GALLERY_URL: failure}))
        items, stats = dealers.sweep(_ctx(fetch, old))
        assert stats["state"] == "online" and stats["dealers"]["highwaymengallery"] == status
        assert all(stats["dealers"][key] == "ok" for key in ("artspecialists", "flhwartwork"))
        assert "Highwaymen Gallery" in stats["note"] and stats["dealers"]["highwaymencom"] == "unchanged"
        assert stats["carried"] == len(stored_gallery) + 21  # the gallery's, and highwaymen.com's unchanged page
        carried = {item["id"]: item for item in items if item["id"].startswith("dealer:highwaymengallery:")}
        assert set(carried) == stored_gallery
        assert all(item["town"] == "New Smyrna Beach" and item["postal_code"] == "32168" for item in carried.values())
        assert asked.count(GALLERY_URL) == 1  # never retried
    # carried paintings keep their price and are still confirmed from their stored snippet
    kept, tossed = sort_finds(carried.values())
    assert tossed == 0 and all(item["group"] == "confirmed" for item in kept)
    assert {item["price"] for item in carried.values()} >= {6500, 15000, 9000}


def test_a_page_with_no_paintings_where_several_were_stored_is_a_layout_change():
    fetch, _ = _site()
    first, _ = dealers.sweep(_ctx(fetch))
    old = _stored(first)
    all_sold = HWCOM.replace('Masonite</span>', 'Masonite SOLD</span>').replace('Upson</span>', 'Upson SOLD</span>')
    all_sold = all_sold.replace('Canvas</span>', 'Canvas SOLD</span>').replace('Board</span>', 'Board SOLD</span>')
    all_sold = all_sold.replace('Painting</span>', 'Painting SOLD</span>').replace('signature.</span>', 'signature. SOLD</span>')
    assert dealers.parse_highwaymen_com(all_sold)[0] == []
    empty_store = _gallery(total=0, products=[])
    fetch, _ = _site(_pages(**{dealers.HWCOM_META: META.replace(MODIFIED, "2026-12-08T00:00:00"),
                               dealers.HWCOM_PAGE: all_sold, GALLERY_URL: empty_store}))
    items, stats = dealers.sweep(_ctx(fetch, old))
    assert stats["dealers"]["highwaymencom"] == "layout_changed" and stats["dealers"]["highwaymengallery"] == "layout_changed"
    assert stats["state"] == "online"
    ids = {item["id"] for item in items}
    assert {key for key in old if key.startswith(("dealer:highwaymencom:", "dealer:highwaymengallery:"))} <= ids
    # with fewer than 3 stored, an empty store is just an empty store
    small = {key: value for key, value in old.items() if key.startswith("dealer:flhwartwork:")}
    empty_shop = _gallery(total=0, products=[], page=LAKELAND)
    fetch, _ = _site(_pages(**{dealers.LAKELAND_SHOP: empty_shop}))
    assert len(small) == 2 and dealers.wix_products(empty_shop) == ([], 0)
    items, stats = dealers.sweep(_ctx(fetch, small))
    assert stats["dealers"]["flhwartwork"] == "ok" and not any(i["id"].startswith("dealer:flhwartwork:") for i in items)


def test_every_dealer_blocked_is_a_blocked_lane_that_keeps_everything():
    fetch, _ = _site()
    first, _ = dealers.sweep(_ctx(fetch))
    old = _stored(first)
    pages = {url: Blocked(f"{url}: answered 403") for url in _pages()}
    fetch, asked = _site(pages)
    items, stats = dealers.sweep(_ctx(fetch, old))
    assert stats["state"] == "blocked" and set(stats["dealers"].values()) == {"blocked"}
    assert dealers.HWCOM_PAGE not in asked and len(asked) == 4  # one try per dealer, nothing more
    assert {item["id"] for item in items} == set(old)
    for name in ("Highwaymen Art Specialists", "Highwaymen Gallery", "highwaymen.com", "Florida Highwaymen Artwork"):
        assert name in stats["note"]


def test_a_dealer_is_carried_only_for_a_while_after_its_last_good_read():
    fetch, _ = _site()
    ctx = _ctx(fetch)
    first, _ = dealers.sweep(ctx)
    old = _stored(first)
    assert ctx.memory[dealers.NAME]["last_ok"] == {key: TODAY for key in dealers.DEALERS}
    stored_gallery = {key for key in old if key.startswith("dealer:highwaymengallery:")}
    blocked = _pages(**{GALLERY_URL: Blocked("www.highwaymengallery.com: answered 403")})
    # the read went fine CARRY_DAYS ago: still carried
    memory = {dealers.NAME: {"last_ok": {key: "2026-11-24" for key in dealers.DEALERS}}}
    fetch, _ = _site(blocked)
    items, stats = dealers.sweep(Context(fetch=fetch, env={}, today=TODAY, old=old, memory=memory))
    assert stored_gallery <= {item["id"] for item in items}
    assert memory[dealers.NAME]["last_ok"]["highwaymengallery"] == "2026-11-24"  # a blocked day is no good read
    assert memory[dealers.NAME]["last_ok"]["artspecialists"] == TODAY
    # one day more: the gallery's paintings are no longer reported, and the note says why
    memory = {dealers.NAME: {"last_ok": {key: "2026-11-23" for key in dealers.DEALERS}}}
    fetch, _ = _site(blocked)
    items, stats = dealers.sweep(Context(fetch=fetch, env={}, today=TODAY, old=old, memory=memory))
    assert not stored_gallery & {item["id"] for item in items}
    assert stats["state"] == "online" and stats["dealers"]["highwaymengallery"] == "blocked"
    assert "not read since 2026-11-23" in stats["note"]


def test_a_store_that_keeps_showing_only_part_of_its_products_stops_carrying_the_rest():
    fetch, _ = _site()
    full, _ = dealers.sweep(_ctx(fetch))
    old = _stored(full)
    page1 = {f"dealer:highwaymengallery:{p['id']}" for p in dealers.wix_products(GALLERY_PAGE1)[0]}
    memory = {dealers.NAME: {"last_ok": {key: "2026-11-01" for key in dealers.DEALERS}}}
    fetch, _ = _site(_pages(**{GALLERY_URL: GALLERY_PAGE1}))
    items, stats = dealers.sweep(Context(fetch=fetch, env={}, today=TODAY, old=old, memory=memory))
    gallery = {item["id"] for item in items if item["id"].startswith("dealer:highwaymengallery:")}
    assert gallery and gallery <= page1  # the stored ones the store left out are no longer carried
    assert stats["dealers"]["highwaymengallery"] == "ok" and "not read in full since 2026-11-01" in stats["note"]
    assert memory[dealers.NAME]["last_ok"]["highwaymengallery"] == "2026-11-01"  # a partial read is not a full one


def test_without_a_note_the_carry_is_counted_from_the_stored_last_seen():
    # data from before the lane kept notes: the clock starts at the stored paintings' last day seen
    fetch, _ = _site()
    first, _ = dealers.sweep(_ctx(fetch))
    old = _stored([item for item in first if item["id"].startswith("dealer:highwaymengallery:")])
    blocked = _pages(**{GALLERY_URL: Blocked("www.highwaymengallery.com: answered 403")})
    ctx = Context(fetch=_site(blocked)[0], env={}, today=TODAY, old=old)
    items, _ = dealers.sweep(ctx)
    assert {item["id"] for item in items} >= set(old)
    assert ctx.memory[dealers.NAME]["last_ok"]["highwaymengallery"] == "2026-12-07"


def test_every_page_changed_is_a_layout_change_and_errors_are_failures():
    junk = "<html><body>Under construction</body></html>"
    fetch, _ = _site({url: junk for url in _pages()})
    items, stats = dealers.sweep(_ctx(fetch))
    assert stats["state"] == "layout_changed" and items == []
    fetch, _ = _site({url: OSError("connection refused") for url in _pages()})
    items, stats = dealers.sweep(_ctx(fetch))
    assert stats["state"] == "failed" and set(stats["dealers"].values()) == {"failed"}


def test_the_lane_never_raises():
    items, stats = dealers.sweep(Context(fetch=lambda url: None, env={}, today=TODAY, old={"x": None}))
    assert items == [] and stats["state"] in ("failed", "layout_changed") and stats["read"] == 0
    items, stats = dealers.sweep(Context(fetch=None, env={}, today=TODAY, old=None))
    assert items == [] and stats["state"] == "failed"


# -- through the daily run --------------------------------------------------------------------------
def test_dealers_go_through_the_daily_run_and_land_in_their_towns(tmp_path, monkeypatch):
    from finder import run as job
    monkeypatch.setattr(job, "DATA", tmp_path)
    fetch, asked = _site()
    status = job.run(TODAY, env={}, fetch=fetch, lanes=[dealers])
    assert status["sources"]["dealers"]["state"] == "online" and len(asked) == 5
    listings = json.loads((tmp_path / "listings.json").read_text())["listings"]
    assert len(listings) == 117 - 6 and status["counts"]["tossed"] == 6  # the six non-Highwaymen paintings
    assert all(item["group"] == "confirmed" and item["status"] == "live" for item in listings)
    towns = {}
    for item in listings:
        towns.setdefault(item["seller"], set()).add((item["town"], item["state"], item["geo"]))
        assert [item["lat"], item["lon"]] == geo.find_town(item["town"], "fl")
    assert towns == {"Highwaymen Art Specialists": {("Vero Beach", "fl", "town")},
                     "Antiques & Art Highwaymen Gallery": {("New Smyrna Beach", "fl", "town")},
                     "Highwaymen.com": {("Fort Pierce", "fl", "town")},
                     "Florida Highwaymen Artwork": {("Lakeland", "fl", "town")}}
    by_id = {item["id"]: item for item in listings}
    assert by_id["dealer:artspecialists:18857"]["artist"] == "Willie Daniels"
    assert by_id["dealer:highwaymencom:123"]["updated"] == MODIFIED

    # next day: the gallery is down and highwaymen.com unchanged; nothing is taken as sold
    fetch, asked = _site(_pages(**{GALLERY_URL: Blocked("www.highwaymengallery.com: answered 403")}))
    status = job.run("2026-12-09", env={}, fetch=fetch, lanes=[dealers])
    assert dealers.HWCOM_PAGE not in asked and len(asked) == 4
    assert status["sources"]["dealers"]["dealers"]["highwaymengallery"] == "blocked"
    listings = json.loads((tmp_path / "listings.json").read_text())["listings"]
    assert len(listings) == 111 and all(item["status"] == "live" and item["group"] == "confirmed" for item in listings)
    assert {item["artist"] for item in listings if item["id"].startswith("dealer:highwaymencom:")} >= {"Lemuel Newton"}

    # the day after: Art Specialists has sold No. 10 (its card is gone), the rest read normally
    card = SPECIALISTS.index("data-id='18791'")
    start = SPECIALISTS.rindex("<div class='", 0, card)
    end = SPECIALISTS.index("<div class='pfp-col-md-4", card)
    fetch, _ = _site(_pages(**{dealers.ART_SPECIALISTS_URL: SPECIALISTS[:start] + SPECIALISTS[end:]}))
    job.run("2026-12-10", env={}, fetch=fetch, lanes=[dealers])
    listings = {item["id"]: item for item in json.loads((tmp_path / "listings.json").read_text())["listings"]}
    assert listings["dealer:artspecialists:18791"]["status"] == "gone"
    assert sum(1 for item in listings.values() if item["status"] == "live") == 110


def test_a_dealer_blocked_for_weeks_has_its_paintings_taken_down(tmp_path, monkeypatch):
    from finder import run as job
    monkeypatch.setattr(job, "DATA", tmp_path)
    job.run(TODAY, env={}, fetch=_site()[0], lanes=[dealers])
    blocked = _pages(**{GALLERY_URL: Blocked("www.highwaymengallery.com: answered 403")})

    def gallery():
        listings = json.loads((tmp_path / "listings.json").read_text())["listings"]
        return {item["status"] for item in listings if item["id"].startswith("dealer:highwaymengallery:")}

    job.run("2026-12-22", env={}, fetch=_site(blocked)[0], lanes=[dealers])  # 14 days on: still kept
    assert gallery() == {"live"}
    status = job.run("2026-12-23", env={}, fetch=_site(blocked)[0], lanes=[dealers])
    assert gallery() == {"gone"} and status["sources"]["dealers"]["state"] == "online"
    assert "Highwaymen Gallery" in status["sources"]["dealers"]["note"]
