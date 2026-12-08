"""The publish-time scrubber (finder/scrub.py): no phone number, email address, street address or ZIP code
reaches a published title, snippet or seller, from any lane."""
import json

import pytest

from finder import scrub
from finder.run import PUBLIC_FIELDS, sort_finds

PHONES = ['7725551234', '772 555 1234', '(772)555-1234', '(772) 555-1234', '772-555-1234', '772.5551234', '772.555.1234', '1-772-555-1234', '1 772 555 1234', '+17725551234', '+1 (772) 555-1234', '772/555-1234', '772 5551234', '(772)5551234', '772–555–1234', '555-1234']
EMAILS = ['bob.smith@gmail.com', 'bob dot smith at gmail dot com', 'bobsmith(at)gmail.com', 'bobsmith (at) gmail (dot) com', 'bob [at] yahoo [dot] com', 'bob @ aol . com', 'bob at gmail', 'BOB AT HOTMAIL DOT COM', 'bob{at}comcast{dot}net']
STREETS = ['1234 Elm St', '1234 Elm Street', '1234 SE Elm Street', '4410 S.E. Elm St', '1234 NW 10th Ave', '1234 elm st', '77 Martin Luther King Jr Blvd', '12 Royal Palm Way', '560 Ocean Dr.', '1 Indian River Lane', '4410 Elm Street', 'PO Box 1234', 'P.O. Box 77']
ZIPS = ['zip 34994', 'zip: 34994', 'Stuart, FL 34994', 'Stuart FL 34994-1234', 'Florida 34994']


@pytest.mark.parametrize("detail", PHONES + EMAILS + STREETS + ZIPS)
def test_a_contact_detail_anywhere_in_a_title_is_removed(detail):
    for title in (f"Highwaymen painting {detail}", f"{detail} Highwaymen painting", f"Al Black oil, call {detail}, $400",
                  f"Harold Newton painting - Bob {detail}"):
        clean = scrub.scrub_title(title)
        assert detail.lower() not in clean.lower(), (title, clean)
        assert not scrub.has_contact(clean), (title, clean)
        assert clean  # a title is never left empty


@pytest.mark.parametrize("title, expected", [
    ("Highwaymen painting call 7725551234", "Highwaymen painting"),
    ("Highwaymen painting - 1234 SE Elm Street Stuart", "Highwaymen painting"),
    ("Al Black 24x36, pickup at 1234 Elm St, Stuart FL", "Al Black 24x36, Stuart FL"),
    ("Highwaymen painting bobsmith(at)gmail.com", "Highwaymen painting"),
    ("Highwaymen painting zip 34994", "Highwaymen painting"),
    ("Highwaymen painting, consignor Bob Smith 7725551234", "Highwaymen painting"),
    # nothing title-like is left: the listing keeps a plain title instead of the raw text
    ("7725551234", "Highwaymen painting"), ("call 772-555-1234 - $400", "Highwaymen painting"),
    ("1234 NW 10th Ave", "Highwaymen painting"), ("bob at gmail dot com", "Highwaymen painting"),
])
def test_a_title_loses_the_detail_and_the_part_it_was_in(title, expected):
    assert scrub.scrub_title(title) == expected


def test_text_keeps_whatever_is_left_around_the_detail():
    assert scrub.scrub_text("call 7725551234 - $400") == "$400"
    assert scrub.scrub_text("Lovely oil. Text 772 555 1234 or email bob@aol.com. Cash only", drop_parts=False) == \
        "Lovely oil. Cash only"


@pytest.mark.parametrize("title", [
    "Al Black 24x36 oil", "Harold Newton 24 x 36 in. beach scene", "24 X 36 Road scene, Sam Newton",
    "Mary Ann Carroll 1965 oil on board", "James Gibson, 1958, 24 x 36, $4,500", "$12,500 Harold Newton",
    "Lot 123: Al Black", "Lot 45 Harold Newton", "Al Black 23.5 x 35.75 inches", "Two paintings, 1960s, 18 x 24",
    "Vintage Florida Highwaymen Al Black Sunset 1960s", "Highwaymen Indian River Road 1965", "3 paintings by the way",
    "Highwaymen 3 St Augustine scenes", "Royal Poinciana Tree, Highwaymen", "Est. $400 - $600 Al Black",
    "Harold Newton 1955-1960 period", "Robert Butler Highwaymen Oil, Indian River", "One of a kind Al Black",
    "HIGHWAYMEN PAINTING BY JAMES GIBSON", "Lot 7 of 12 Highwaymen", "A.E. Backus 1950 Florida landscape 30x40",
])
def test_ordinary_titles_are_not_damaged(title):
    assert scrub.scrub_title(title) == title
    assert not scrub.has_contact(title)


def test_snippet_and_seller_are_scrubbed_too():
    listing = {"title": "Al Black oil", "snippet": "Pickup at 4410 Elm Street, Stuart. Call 772-555-1234.",
               "seller": "Bob 772 555 1234"}
    scrub.scrub_listing(listing)
    assert listing["title"] == "Al Black oil" and "seller" not in listing  # a seller holding a number is dropped
    assert "4410" not in listing["snippet"] and "555" not in listing["snippet"] and "Stuart" in listing["snippet"]
    business = {"title": "x oil", "seller": "Manor Auctions"}
    assert scrub.scrub_listing(business)["seller"] == "Manor Auctions"


def test_the_finders_like_a_regex():
    assert scrub.PHONE.search("call 772.555.1234") and not scrub.PHONE.search("24 x 36, 1965")
    assert scrub.STREET.match("Painting at 1234 Elm St") and scrub.EMAIL.search("bob dot smith at gmail dot com")
    assert scrub.PHONE.sub("#", "call 7725551234 now") == "call # now"


def test_sort_finds_scrubs_what_it_keeps():
    kept, _ = sort_finds([{"id": "craigslist:1", "source": "craigslist", "url": "u", "price": 400,
                           "title": "Harold Newton Highwaymen oil - call Bob 772-555-1234",
                           "body": "Harold Newton oil. Pickup at 1234 Elm St, Stuart FL 34994. bob dot smith at gmail dot com"}])
    published = json.dumps([{key: item[key] for key in PUBLIC_FIELDS if key in item} for item in kept])
    assert kept[0]["title"] == "Harold Newton Highwaymen oil"
    for leak in ("555", "1234", "Elm", "34994", "smith", "gmail"):
        assert leak not in published, leak


def test_the_daily_job_publishes_no_contact_details_from_any_lane(tmp_path, monkeypatch):
    from finder import run as job

    class Lane:
        NAME, LABEL, CONFIRMS_ABSENCE = "craigslist", "Craigslist", True

        def sweep(self, ctx):
            return [{"id": "craigslist:7801234567", "source": "craigslist", "url": "https://treasure.craigslist.org/x.html",
                     "title": "Harold Newton Highwaymen painting text 772 555 1234", "price": 400, "town": "Stuart",
                     "state": "fl", "seller": "Bob (772) 555-1234",
                     "snippet": "Highwaymen oil, pickup at 4410 SE Elm Street 34994, email bob(at)gmail.com"},
                    {"id": "liveauctioneers:245660009", "source": "liveauctioneers", "url": "https://www.liveauctioneers.com/item/245660009",
                     "title": "Highwaymen painting, consignor Bob Smith 7725551234", "price": None, "snippet": ""}], \
                {"state": "online", "read": 2}

    monkeypatch.setattr(job, "DATA", tmp_path)
    # a listing stored before the scrubber existed is scrubbed too
    (tmp_path / "listings.json").write_text(json.dumps({"listings": [{
        "id": "ebay:1", "source": "ebay", "url": "u", "title": "Al Black oil 1234 Elm St", "first_seen": "2026-12-01",
        "last_seen": "2026-12-01", "status": "live", "price": 900, "price_history": [], "lanes": ["ebay"],
        "group": "confirmed", "artist": "Al Black", "flags": []}]}))
    job.run("2026-12-08", env={}, fetch=lambda url: "", lanes=[Lane()])
    published = (tmp_path / "listings.json").read_text() + (tmp_path / "status.json").read_text()
    for leak in ("555 1234", "555-1234", "Elm", "34994", "gmail", "(at)", "7725551234"):
        assert leak not in published, leak
    titles = {item["id"]: item["title"] for item in json.loads((tmp_path / "listings.json").read_text())["listings"]}
    assert titles == {"craigslist:7801234567": "Harold Newton Highwaymen painting",
                      "liveauctioneers:245660009": "Highwaymen painting", "ebay:1": "Al Black oil"}


# -- regressions: the sixth privacy review ------------------------------------------------------------
import pathlib
import time

from finder.sources import craigslist

FIXTURES = pathlib.Path(__file__).parent / "fixtures"

MORE_PHONES = ['call 772-555-1234', '772-555-1234 or 772-555-9999', 'Call or text (772) 555-1234']
MORE_EMAILS = ['bob at earthlink', 'bob at sbcglobal.net', 'bob@floridaart.gallery', 'bob (at) floridaart (dot) com']
MORE_STREETS = ['1234 ocean way', '1234 elm road', '1234 elm drive', '1234 elm lane', '1234 elm court', '1234 elm place', '1234 elm circle', '1234-B Elm St', '1234 St Lucie Blvd', 'pickup at 1962 Elm St']
MORE_ZIPS = ['Stuart, FL34994', 'zip34994']


@pytest.mark.parametrize("detail", MORE_PHONES + MORE_EMAILS + MORE_STREETS + MORE_ZIPS)
def test_more_ways_of_writing_a_contact_detail_are_removed(detail):
    for title in (f"Highwaymen painting {detail}", f"{detail} Highwaymen painting", f"Harold Newton painting - Bob {detail}"):
        clean = scrub.scrub_title(title)
        assert not scrub.has_contact(clean), (title, clean)
        for piece in ("555", "1234", "gmail", "earthlink", "floridaart", "Elm", "34994", "994", "Box 99", "Avenue A",
                      "A1A", "SR 70", "CR 512", "US 1", "Main"):
            if piece.lower() in detail.lower():
                assert piece.lower() not in clean.lower(), (title, clean)


@pytest.mark.parametrize("title", [
    # a year, a decade or a count before a street name; St before a saint's name
    "Harold Newton 1962 Moonlight St Lucie River", "Highwaymen 1960 Indian River St Lucie", "Al Black 1962 Sunset St Augustine",
    "A. Hair 3 Poincianas St Lucie", "James Gibson 3 Palms St Lucie Inlet", "Al Black 1960s Indian River Dr",
    "Highwaymen original 24x36 1960s Old Dixie Hwy", "1960 Highwaymen Moonlit Way", "Al Black 1970 Beach Way",
    "Mary Ann Carroll 1965 Ocean Dr", "Harold Newton 1959 Dirt Road", "Highwaymen painting 2 of 3 Royal Palm Way",
    "Highwaymen 1975 Old Dixie Hwy scene", "Highwaymen 1965 Main Street", "Robert Butler 1972 Cypress Court",
    "Highwaymen Ft Pierce 1965 Backus St", "Al Black 2 Dirt Road paintings", "Highwaymen Painting #2 Sunset Ct",
    "Al Black 16 Poinciana Ave print", "Livingston Roberts 1970 Poinciana St Lucie County", "Al Black 1960s Moonlit St. Johns",
    # lot and item numbers, life dates, prices
    "Lot 12345 Highwaymen landscape", "James Gibson No. 12345", "Harold Newton (1934-1994) 1962 Poinciana",
    "Harold Newton 1934 - 1994, 1962", "Highwaymen painting $12,500", "Highwaymen painting 07/04/1965 10:30",
    "Al Black 24.25 x 36.125 in", "Highwaymen at 50 St Petersburg", "Highwaymen 100 St Augustine",
    # sizes, years and unmarked prices side by side; "@" and "(A)" in a title; certificate numbers
    "Harold Newton 24 x 36 1965 1,500", "Harold Newton Original 24x36 1965 1,500 obo", "Al Black 1975 24 36 1200",
    "Al Black 1960s Sunset 18 x 24 450", "Highwaymen Sam Newton 16x20 SOLD 22 500", "Highwaymen painting 24 by 36 Banyan Grove",
    "Highwaymen painting 2 ft by 4 ft Pine Ridge", "Mary Ann Carroll 2 Palms Sunset Key",
    "Livingston Roberts Sunset (A) and Moonlight (B)", "Harold Newton Sunset @ Indian River", "Harold Newton COA #2345678",
    "Item 1234567890 Harold Newton", "A. Hair 3 of 4 Elm Lane",
])
def test_years_counts_saints_and_lot_numbers_are_not_addresses(title):
    assert scrub.scrub_title(title) == title and not scrub.has_contact(title)


def test_a_cut_leaves_the_rest_of_the_punctuation_alone():
    text = "On view Mon. to Fri., 8 a.m. to 5 p.m. Pickup at 1575 Elm St., Sarasota. Call 772-555-1234."
    assert scrub.scrub_text(text, drop_parts=False) == "On view Mon. to Fri., 8 a.m. to 5 p.m. Sarasota."


@pytest.mark.parametrize("text", ["a_dot_" * 300 + "b", "a-" * 3000, "bob at " * 500, "1 " * 3000, "Elm " * 2000 + "1234",
                                  "x_y." * 2000 + "at_gmail"])
def test_no_text_makes_the_scrubber_slow(text):
    started = time.time()
    scrub.scrub_text(text, drop_parts=False)
    assert time.time() - started < 1


@pytest.mark.parametrize("tail", ["Call 772-555-1234 anytime", "Email bob.smith@gmail.com", "Pick up at 1234 SE Elm Street Stuart"])
def test_a_detail_cut_in_half_by_the_snippets_length_is_still_removed(tail):
    body = ("Beautiful original Harold Newton Highwaymen painting of the Indian River with royal poincianas, in its original "
            "frame, great condition, measures 24 x 36 inches. Serious buyers only please. " + tail)
    for shift in range(30):
        kept, _ = sort_finds([{"id": "craigslist:1", "source": "craigslist", "url": "u", "title": "Harold Newton Highwaymen oil",
                               "body": "x" * shift + body, "state": "fl"}])
        snippet = kept[0]["snippet"]
        assert len(snippet) <= 220
        for piece in ("772", "555", "bob", "gmai", "Elm", "seven seven"):
            assert piece not in snippet, (shift, snippet)


def _search_page(location, href="https://www.craigslist.org/view/d/stuart-harold-newton/ZZZtest1"):
    block = (f'<li class="cl-static-search-result" title="Harold Newton Highwaymen painting"><a href="{href}">'
             f'<div class="title">Harold Newton Highwaymen painting</div><div class="details"><div class="location">'
             f'{location}</div></div></a></li>')
    page = (FIXTURES / "craigslist_search.html").read_text()
    return page.replace('<li class="cl-static-hub-links">', block + '<li class="cl-static-hub-links">', 1)


@pytest.mark.parametrize("location, town", [
    ("pickup 1234 se elm st 34994", ""), ("call 772-555-1234", ""), ("bob at gmail dot com", ""), ("Bob Smith's house", ""),
    ("PSL Sandpiper", ""), ("Stuart near my house on Elm", "Stuart"), ("Jensen Beach", "Jensen Beach"), ("Stuart, FL", "Stuart, Fl"),
])
def test_a_craigslist_search_results_place_words_are_published_only_as_a_known_town(location, town):
    items = [item for item in craigslist.parse_search(_search_page(location)) if item["id"].endswith("ZZZtest1")]
    kept, _ = sort_finds(items)
    assert kept[0]["town"] == town


def test_the_daily_job_publishes_no_seller_typed_place_slug_or_craigslist_zip(tmp_path, monkeypatch):
    from finder import run as job
    search = _search_page("pickup 1234 se elm st 34994", "https://www.craigslist.org/view/d/stuart-772-555-1234-harold/ZZZtest1")
    listing = (FIXTURES / "craigslist_listing.html").read_text()
    monkeypatch.setattr(job, "DATA", tmp_path)
    job.run("2026-12-08", env={}, fetch=lambda url: search if "/search/" in url else listing, lanes=[craigslist])
    published = (tmp_path / "listings.json").read_text() + (tmp_path / "status.json").read_text()
    for leak in ("772", "Elm", "34994", "34957", "Sandpiper", "stuart-harold", "al-black/"):
        assert leak not in published, leak
    listings = {item["id"]: item for item in json.loads((tmp_path / "listings.json").read_text())["listings"]}
    assert listings["craigslist:ZZZtest1"]["url"] == "https://www.craigslist.org/view/d/listing/ZZZtest1"
    assert not any(item.get("postal_code") for item in listings.values())
    assert all(item.get("geo") for item in listings.values())  # the unpublished ZIP still places them on the map


@pytest.mark.parametrize("listing, published", [
    ({"source": "craigslist", "postal_code": "34957"}, None), ({"source": "ebay", "postal_code": "349**"}, None),
    ({"source": "events", "postal_code": "34950"}, None), ({"source": "dealers", "postal_code": "32168"}, "32168"),
    ({"source": "estatesales", "postal_code": "34994", "url": "https://www.estatesales.net/FL/Stuart/34994/4567890"}, "34994"),
    ({"source": "estatesales", "postal_code": "34994", "url": "https://www.estatesales.net/FL/Stuart/34957/4567890"}, None),
])
def test_a_zip_code_is_published_only_from_a_dealer_or_an_estatesales_link(listing, published):
    listing = scrub.scrub_listing(dict(listing, title="Al Black oil"))
    assert listing.get("postal_code") == published
    assert published or listing["_postal_code"]  # kept, unpublished, to place it on the map


@pytest.mark.parametrize("url, published", [
    ("https://www.craigslist.org/view/d/stuart-772-555-1234-harold/ZZZ1", "https://www.craigslist.org/view/d/listing/ZZZ1"),
    ("https://treasure.craigslist.org/art/d/stuart-bob-smith/7801234567.html", "https://treasure.craigslist.org/art/7801234567.html"),
    ("https://www.chairish.com/product/38448944/call-772-555-1234-highwaymen", "https://www.chairish.com/product/38448944"),
    ("https://www.chairish.com/product/38448944/florida-highwaymen-oil", "https://www.chairish.com/product/38448944/florida-highwaymen-oil"),
    ("https://www.ebay.com/itm/226512345678", "https://www.ebay.com/itm/226512345678"),
    ("https://treasure.craigslist.org/7801234567.html", "https://treasure.craigslist.org/7801234567.html"),
])
def test_a_link_keeps_no_slug_a_seller_typed(url, published):
    assert scrub.public_url(url) == published


@pytest.mark.parametrize("source, seller, published", [
    ("chairish", "Jane Doe", None), ("chairish", "Miami Vintage Decor", "Miami Vintage Decor"), ("events", "Bob Smith", None),
    ("events", "Manor Auctions", "Manor Auctions"), ("events", "A.E. Backus Museum & Gallery", "A.E. Backus Museum & Gallery"),
    ("dealers", "Highwaymen.com", "Highwaymen.com"), ("chairish", "Bob's Antiques 772-555-1234", None),
])
def test_a_seller_is_published_only_as_a_business(source, seller, published):
    assert scrub.scrub_listing({"source": source, "title": "Al Black oil", "seller": seller}).get("seller") == published


@pytest.mark.parametrize("town, state, published", [
    ("Psl Sandpiper", "fl", ""), ("Port St. Lucie", "fl", "Port St. Lucie"), ("Ocala / Gainesville", "fl", "Ocala / Gainesville"),
    ("my house in Ocala", "fl", ""), ("Stuart near my house", "fl", "Stuart"), ("1234 Elm St Stuart", "fl", ""), ("Bob Smith", "fl", ""),
])
def test_a_town_is_published_only_as_a_known_place(town, state, published):
    assert scrub.public_town(town, state) == published


@pytest.mark.parametrize("source, seller, published", [
    ("chairish", "Two Pink Parrots", "Two Pink Parrots"), ("events", "OLLI at FAU Jupiter", "OLLI at FAU Jupiter"),
    ("chairish", "Jane Q. Doe", None),
])
def test_a_shop_or_venue_name_is_published_but_a_bare_personal_name_is_not(source, seller, published):
    assert scrub.public_seller({"source": source, "seller": seller}) == published


def test_a_photo_named_after_a_title_with_a_phone_number_is_dropped():
    base = "https://chairish-prod.freetls.fastly.net/image/product/sized/abc/harold-newton-highwaymen-painting-"
    dropped = scrub.scrub_listing({"source": "chairish", "title": "x", "image_url": base + "call-772-555-1234-1970?x=1"})
    kept = scrub.scrub_listing({"source": "chairish", "title": "x", "image_url": base + "1970"})
    assert "image_url" not in dropped and kept["image_url"] == base + "1970"


def test_a_venues_public_street_address_stays_in_an_events_snippet_but_never_a_phone():
    text = "Event. A.E. Backus Museum & Gallery, 500 N. Indian River Dr., Fort Pierce, FL. Call 772-555-1234."
    out = scrub.scrub_listing({"source": "events", "title": "x", "snippet": text})["snippet"]
    assert "500 N. Indian River Dr." in out and "555" not in out
    assert "Indian River Dr" not in scrub.scrub_listing({"source": "craigslist", "title": "x", "snippet": text})["snippet"]
