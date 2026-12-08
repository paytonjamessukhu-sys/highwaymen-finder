"""Email alerts lane and its parser.

The .eml fixtures in tests/fixtures/alerts/ are SYNTHETIC (see the README there): no real alert email
has been seen yet. The IMAP server is a fake that answers the way imaplib returns Gmail's replies.
"""
import base64
import email
import email.policy
import imaplib
import pathlib

import pytest

from finder import alert_formats, ebay_shared
from finder.run import sort_finds
from finder.sources import Context, alerts, craigslist

FIXTURES = pathlib.Path(__file__).parent / "fixtures"
ALERTS = FIXTURES / "alerts"
TODAY = "2026-12-08"
FORWARDER = "owner.personal@example.com"
ENV = {"GMAIL_USER": "highwaymen.finder@example.com", "GMAIL_APP_PASSWORD": "abcd efgh ijkl mnop",
       "ALERT_FORWARDERS": f"{FORWARDER}, not-an-address"}


def eml(name):
    return (ALERTS / name).read_bytes()


def parse(name, forwarders=(FORWARDER,)):
    items, sender = alert_formats.parse_message(eml(name), forwarders, TODAY)
    return {item["id"]: item for item in items}, sender


# -- links ------------------------------------------------------------------------------------------
_B64 = base64.urlsafe_b64encode(b"https://www.ebay.com/itm/396555123456").decode().rstrip("=")


@pytest.mark.parametrize("url, expected", [
    ("https://www.craigslist.org/view/d/melbourne-highwaymen-painting-by-james/1Qr35CPLivUEwXZ8mGf1FW",
     "craigslist:1Qr35CPLivUEwXZ8mGf1FW"),
    ("https://daytona.craigslist.org/art/d/ormond-beach-highwaymen-painting/7801234567.html", "craigslist:7801234567"),
    ("https://www.ebay.com/itm/226512345678", "ebay:226512345678"),
    ("https://www.ebay.com/itm/Al-Black-Painting/135512345678?hash=item1", "ebay:135512345678"),
    ("https://rover.ebay.com/rover/0/0/0?mpre=https%3A%2F%2Fwww.ebay.com%2Fitm%2F226512345678%3F_trksid%3Dp1",
     "ebay:226512345678"),
    ("https://click.email.ebay.com/c/?r=" + _B64 + "&e=1", "ebay:396555123456"),
    ("https://www.liveauctioneers.com/item/239674503_james-gibson-early-highwaymen?utm_source=x",
     "liveauctioneers:239674503"),
    ("https://email.liveauctioneers.com/CL0/https:%2F%2Fwww.liveauctioneers.com%2Fitem%2F241234567_x/1/0100ab=1",
     "liveauctioneers:241234567"),
    ("https://www.invaluable.com/auction-lot/harold-newton-florida-highwaymen-daybreak-169035-c-9e429e3a33",
     "invaluable:9e429e3a33"),
    ("https://hibid.com/lot/96184797/a-large-highwaymen-landscape-painting-al-black", "hibid:96184797"),
    ("https://florida.hibid.com/lot/96200001/harold-newton", "hibid:96200001"),
    ("https://www.auctionzip.com/auction-lot/lot_EC9E046E1D", "auctionzip:EC9E046E1D"),
    ("https://www.lot-art.com/auction-lots/AL-BLACK-FLORIDA-HIGHWAYMEN-CRIMSON-DAWN/178009-black_florida-12.12.26-manor",
     "lot-art:178009-black_florida-12.12.26-manor"),
    ("https://www.1stdibs.com/art/paintings/landscape-paintings/sam-newton-cloudy-day-highwaymen/id-a_8737822/",
     "1stdibs:a_8737822"),
    ("https://www.artsy.net/artwork/harold-newton-untitled-2", "artsy:harold-newton-untitled-2"),
    ("https://www.chairish.com/product/38411871/highwaymen-painting", "chairish:38411871"),
    ("https://www.estatesales.net/FL/Vero-Beach/32966/4512345", "estatesales:4512345"),
    ("https://www.bonanza.com/listings/Highwaymen-Painting/1744923509", "bonanza:1744923509"),
    # not listings: look-alike domains, help pages, search pages, hidden trackers, mail links
    ("https://www.ebay.com.evil.example/itm/123456789012", None),
    ("https://notebay.com/itm/123456789012", None),
    ("https://www.ebay.com/help/home", None),
    ("https://www.craigslist.org/search/city/ocala-fl?cat=sss&query=highwaymen", None),
    ("https://u123.ct.sendgrid.net/ls/click?upn=abcdefgh", None),
    ("mailto:alerts@invaluable.com", None),
])
def test_listing_links_and_their_ids(url, expected):
    found = alert_formats.resolve(url)
    assert (found["id"] if found else None) == expected


def test_listing_links_give_clean_urls_and_place_details():
    assert alert_formats.resolve("https://rover.ebay.com/rover/0/0/0?mpre=https%3A%2F%2Fwww.ebay.com%2Fitm%2F226512345678")[
        "url"] == ebay_shared.item_url("ebay:226512345678")
    assert alert_formats.resolve("https://www.liveauctioneers.com/item/239674503_x?utm_source=e")["url"] == \
        "https://www.liveauctioneers.com/item/239674503"  # canonical: rebuilt from the lot id alone
    sale = alert_formats.resolve("https://www.estatesales.net/FL/Vero-Beach/32966/4512345")
    assert (sale["town"], sale["state"], sale["postal_code"]) == ("Vero Beach", "fl", "32966")
    assert alert_formats.resolve("https://www.lot-art.com/auction-lots/X/178009-black_florida-12.12.26-manor")[
        "event_date"] == "2026-12-12"


def test_unwrap_decodes_only_what_is_plainly_there():
    assert alert_formats.unwrap("https://t.example/r?u=https%3A%2F%2Fwww.chairish.com%2Fproduct%2F1") == \
        "https://www.chairish.com/product/1"
    hidden = "https://links.invaluable.com/ls/click?upn=Zz9kLmNvbS0xLTJCcVI4"
    assert alert_formats.unwrap(hidden) == hidden and alert_formats.looks_tracked(hidden)


def test_senders_are_matched_on_their_real_domain():
    assert alert_formats.site_for_address("noreply@email.liveauctioneers.com") == "liveauctioneers"
    assert alert_formats.site_for_address("ebay@ebay.com") == "ebay"
    assert alert_formats.site_for_address("ebay@ebay.com.phish.example") is None
    assert alert_formats.site_for_address("x@myebay.com") is None
    assert alert_formats.forwarders_from("A@Example.com; b@x.org,junk, me@finder.example", "me@finder.example") == \
        ["a@example.com", "b@x.org"]


# -- one email at a time --------------------------------------------------------------------------
def test_craigslist_alert_gives_the_same_ids_as_the_craigslist_lane():
    items, sender = parse("craigslist_alert.eml")
    assert sender == "craigslist" and len(items) == 3  # footer, "see all" and account links are not listings
    lane_ids = {item["id"] for item in craigslist.parse_search((FIXTURES / "craigslist_statewide.html").read_text(errors="replace"))}
    gibson = items["craigslist:1Qr35CPLivUEwXZ8mGf1FW"]
    assert gibson["id"] in lane_ids
    assert (gibson["title"], gibson["price"], gibson["town"]) == ("HIGHWAYMEN PAINTING BY JAMES GIBSON", 4500, "Melbourne")
    ormond = items["craigslist:7801234567"]
    assert (ormond["price"], ormond["town"], ormond["state"], ormond["region"]) == (395, "Ormond Beach", "fl", "daytona")
    assert items["craigslist:jFBPk3xY5eGcY3Dz8vtJCH"]["price"] is None  # a $1 placeholder
    assert all(item["query_kind"] == "direct" and item["source"] == "craigslist" for item in items.values())


def test_plain_text_alert_is_read_when_there_is_no_html():
    html_items, _ = parse("craigslist_alert.eml")
    text_items, _ = parse("craigslist_alert_plain.eml")
    assert set(text_items) == set(html_items)
    for key, item in text_items.items():
        assert (item["title"], item["price"], item["town"]) == \
            (html_items[key]["title"], html_items[key]["price"], html_items[key]["town"])
    assert "manage" not in text_items["craigslist:jFBPk3xY5eGcY3Dz8vtJCH"]["body"]


def test_ebay_alert_unwraps_trackers_and_reads_prices():
    items, sender = parse("ebay_saved_search.eml")
    assert sender == "ebay" and len(items) == 4  # no item from the footer's links or its "$10 off"
    newton = items["ebay:226512345678"]  # rover link
    assert newton["url"] == "https://www.ebay.com/itm/226512345678"
    assert newton["price"] == 2800 and (newton["town"], newton["state"]) == ("Vero Beach", "fl")  # not the $45 shipping
    assert newton["image_url"] == "https://i.ebayimg.com/images/g/AbCAAOSwx1AbCdEf/s-l225.jpg"
    black = items["ebay:135512345678"]  # an auction: the shown price is its current bid
    assert black["price"] is None and black["current_bid"] == 450 and black["town"] == "Fort Pierce"
    assert items["ebay:396555123456"]["price"] == 1250  # base64 click link
    hidden = [item for key, item in items.items() if key.startswith("ebay:mail-")]
    assert len(hidden) == 1  # a tracker hiding its target: kept, never opened, and never published as its link
    assert hidden[0]["title"] == "Mary Ann Carroll Highwaymen Poinciana Tree Painting" and hidden[0]["price"] == 1450
    assert hidden[0]["url"] == "https://www.ebay.com/"  # the tracker may carry a personal token: the site's front page
    assert hidden[0]["image_url"] == "https://i.ebayimg.com/images/g/TuvAAOSwx4QzQzQz/s-l225.jpg"
    assert "click.email" not in repr(list(items.values()))
    again, _ = parse("ebay_saved_search.eml")
    assert hidden[0]["id"] in again  # the hashed id is the same every day


def test_liveauctioneers_alert_gives_estimates_dates_and_houses():
    items, _ = parse("liveauctioneers_saved_search.eml")
    assert set(items) == {"liveauctioneers:239674503", "liveauctioneers:241234567"}  # wrapped photo link joins its lot
    gibson = items["liveauctioneers:239674503"]
    assert (gibson["estimate_low"], gibson["estimate_high"], gibson["price"]) == (1500, 2500, None)
    # "Vero Beach, FL, United States" is a bare place line, not a labelled one ("Located in ..."): not published
    assert (gibson["event_date"], gibson["seller"], gibson["town"], gibson["state"]) == \
        ("2026-12-12", "Manor Auctions", "", "")
    assert gibson["image_url"].startswith("https://p1.liveauctioneers.com/1121/")
    newton = items["liveauctioneers:241234567"]
    assert (newton["current_bid"], newton["estimate_low"], newton["event_date"]) == (3250, 4000, "2026-12-19")
    assert newton["seller"] == "Florida Highwaymen Auctions LLC" and newton["town"] == ""
    assert "auction_ends" not in gibson  # a start time, not a closing time


def test_hibid_digest_lots_take_their_closing_time_but_not_a_place_from_their_auction_heading():
    items, _ = parse("hibid_digest.eml")
    assert len(items) == 3
    black = items["hibid:96184797"]
    # a heading's bare "Fort Pierce, FL" could as well be the reader's own place: never published
    assert (black["town"], black["state"], black["event_date"], black["auction_ends"]) == \
        ("", "", "2026-12-10", "2026-12-10T19:00")
    assert all("postal_code" not in item for item in items.values())
    assert black["current_bid"] == 325 and black["price"] is None
    assert "current_bid" not in items["hibid:96184805"]  # an opening bid is not a bid
    newton = items["hibid:96200001"]
    assert (newton["town"], newton["auction_ends"], newton["current_bid"]) == ("", "2026-12-12T18:30", 900)
    assert not any(item.get("seller") for item in items.values())  # a sale's name is not a house name


def test_forwarded_alert_is_read_and_keeps_nothing_personal():
    items, sender = parse("forwarded_invaluable.eml")
    assert sender == "forwarded" and len(items) == 2
    lot = items["invaluable:9e429e3a33"]
    assert (lot["estimate_low"], lot["estimate_high"], lot["event_date"], lot["seller"]) == (3000, 5000, "2026-12-12",
                                                                                             "Manor Auctions")
    hidden = [item for key, item in items.items() if key.startswith("invaluable:mail-")]
    assert len(hidden) == 1 and hidden[0]["source"] == "invaluable"  # told by the forwarded "From:" line
    everything = repr(list(items.values())).lower()
    for personal in (FORWARDER, "robert", "dad", "highwaymen.finder@", "subject:", "forwarded", "links.invaluable"):
        assert personal not in everything
    assert hidden[0]["url"] == "https://www.invaluable.com/"


def test_mail_from_unknown_senders_is_never_parsed():
    assert alert_formats.parse_message(eml("unknown_sender.eml"), (FORWARDER,), TODAY) == ([], None)
    assert alert_formats.parse_message(eml("forwarded_invaluable.eml"), (), TODAY) == ([], None)  # not a listed forwarder


def test_alert_items_go_through_the_usual_sorting():
    items = []
    for name in ("craigslist_alert.eml", "ebay_saved_search.eml", "liveauctioneers_saved_search.eml", "hibid_digest.eml"):
        items += alert_formats.parse_message(eml(name), (), TODAY)[0]
    kept, tossed = sort_finds(items)
    titles = {item["title"]: item for item in kept}
    assert tossed >= 1 and "Lot 113: Highwaymen Style Beach Scene, Signed" not in titles  # "style of" is tossed
    assert titles["James Gibson Early Highwaymen Painting on Upson Board"]["artist"] == "James Gibson"
    assert all("body" not in item for item in kept)


# -- privacy: nothing of an email but the listing ------------------------------------------------
# the forwarder's and account holder's details in the fixtures; none may appear in any item field
PERSONAL = ("robert", "example", "palm way", "ocala", "34470", "555-0147", "(352)", "robex", "owner.personal",
            "highwaymen.finder", "thought of you", "call me", "iphone", "forwarded", "subject", "sent this",
            "account protection", "hi ", "artist you follow", "saved search")


def _no_personal_data(items):
    for item in items:
        for key, value in item.items():
            for personal in PERSONAL:
                assert personal not in repr(value).lower(), (key, personal, value)
            assert "@" not in repr(value), (key, value)


def test_no_alert_item_ever_publishes_email_text():
    items = []
    for name in ALL + ["ebay_single_direct.eml", "forwarded_gmail_single.eml", "forwarded_plain_single.eml"]:
        items += alert_formats.parse_message(eml(name), (FORWARDER,), TODAY)[0]
    assert len(items) >= 16 and all(item["snippet"] == "" for item in items)  # the plain forward gives none
    kept, _ = sort_finds(items)
    assert kept and all(item["snippet"] == "" for item in kept)  # run.py publishes body[:220] only without a snippet


def test_single_listing_direct_alert_keeps_its_header_and_account_footer_out():
    items, sender = parse("ebay_single_direct.eml")
    assert sender == "ebay" and list(items) == ["ebay:286611223344"]
    item = items["ebay:286611223344"]
    assert item["title"] == "Florida Highwaymen estate auction find Harold Newton oil painting"
    # a fixed price, though the title says "auction"
    assert item["price"] == 1900 and "current_bid" not in item
    assert item["town"] == "" and item["state"] == "" and "postal_code" not in item  # not the footer's addresses
    assert item["body"] == "Florida Highwaymen estate auction find Harold Newton oil painting $1,900.00 or Best Offer Free shipping"
    assert item["image_url"] == "https://i.ebayimg.com/images/g/EstAAOSwx9EsTuVw/s-l225.jpg"
    _no_personal_data(items.values())


@pytest.mark.parametrize("name", ["forwarded_gmail_single.eml"])
def test_single_lot_forward_keeps_nothing_of_the_forwarder(name):
    items, sender = parse(name)
    assert sender == "forwarded" and list(items) == ["liveauctioneers:245550001"]
    lot = items["liveauctioneers:245550001"]
    assert lot["title"] == "Alfred Hair Florida Highwaymen River Scene Oil on Board"
    assert (lot["estimate_low"], lot["estimate_high"], lot["source"]) == (6000, 9000, "liveauctioneers")
    # the forwarder's "Ocala, FL 34470" signature never becomes the lot's place
    assert lot["town"] == "" and lot["state"] == "" and "postal_code" not in lot
    assert lot["body"].startswith("Alfred Hair Florida Highwaymen River Scene Oil on Board Est. $6,000 - $9,000")
    _no_personal_data(items.values())


def test_gmail_forward_still_gives_the_lots_date_and_photo():
    lot = parse("forwarded_gmail_single.eml")[0]["liveauctioneers:245550001"]
    assert lot["event_date"] == "2026-12-19"
    assert lot["image_url"].startswith("https://p1.liveauctioneers.com/2201/")


def _mail(html, sender=f"Robert Example <{FORWARDER}>"):
    message = email.message.EmailMessage()
    message["From"], message["To"], message["Subject"] = sender, ENV["GMAIL_USER"], "Fwd: alert"
    message.set_content(html, subtype="html")
    return bytes(message)


def test_a_forward_marker_inside_the_listings_block_drops_the_note_and_header_lines():
    # Outlook style: the note, the marker and the forwarded header are lines of the same block as the lot
    html = ("<div>Have a look at this one<br>Robert Example<br>1234 Palm Way, Ocala, FL 34470<br>"
            "-----Original Message-----<br>From: HiBid &lt;noreply@hibid.com&gt;<br>Sent: Sunday, December 6, 2026<br>"
            f"To: Robert Example &lt;{FORWARDER}&gt;<br>Subject: Your saved search<br>"
            '<a href="https://hibid.com/lot/96300001/harold-newton">Harold Newton Highwaymen Oil Painting</a><br>'
            "High Bid: $500.00 (3 bids)<br>Robert Example (robex_1234), you are receiving this alert</div>")
    items, sender = alert_formats.parse_message(_mail(html), (FORWARDER,), TODAY)
    assert sender == "forwarded" and [item["id"] for item in items] == ["hibid:96300001"]
    assert items[0]["current_bid"] == 500 and items[0]["town"] == ""
    _no_personal_data(items)


def test_a_forward_without_any_marker_is_not_read():
    html = ('<div>Robert Example, 1234 Palm Way, Ocala, FL 34470</div>'
            '<a href="https://hibid.com/lot/96300001/harold-newton">Harold Newton Highwaymen Oil Painting</a> $500')
    assert alert_formats.parse_message(_mail(html), (FORWARDER,), TODAY) == ([], "forwarded")


def test_a_forward_with_the_original_attached_reads_only_the_attachment():
    outer = email.message.EmailMessage()
    outer["From"], outer["To"], outer["Subject"] = f"Robert Example <{FORWARDER}>", ENV["GMAIL_USER"], "Fwd"
    outer.set_content("Robert Example\n1234 Palm Way\nOcala, FL 34470\n(352) 555-0147\n")
    outer.add_attachment(email.message_from_bytes(eml("ebay_single_direct.eml"), policy=email.policy.default))
    items, sender = alert_formats.parse_message(bytes(outer), (FORWARDER,), TODAY)
    assert sender == "forwarded" and [item["id"] for item in items] == ["ebay:286611223344"]
    _no_personal_data(items)


def test_outside_lines_are_stripped_even_inside_a_card():
    html = ('<table><tr><td><a href="https://www.ebay.com/itm/123456789012"><div>Harold Newton Highwaymen Oil</div>'
            "<div>$1,200.00</div><div>To: Robert Example</div><div>eBay sent this message to Robert Example (robex_1234)</div>"
            "<div>Hi Robert,</div><div>(352) 555-0147</div></a></td></tr></table>")
    (item,) = alert_formats.listings_from(alert_formats._html_tree(html), "ebay", alert_formats.as_date(TODAY))
    assert item["price"] == 1200 and item["body"] == "Harold Newton Highwaymen Oil $1,200.00"
    _no_personal_data([item])


def test_a_title_only_lot_does_not_grow_into_a_block_with_footer_text():
    # the lot has no details of its own; its container also holds the account footer with an address line
    html = ('<html><body><div class="wrap"><div class="lot"><p><a href="https://www.liveauctioneers.com/item/245550002_x">'
            "Alfred Hair Highwaymen Beach Scene</a></p></div>"
            "<div class='foot'><p>Robert Example, 1234 Palm Way, Ocala, FL 34470</p><p>Unsubscribe</p></div></div></body></html>")
    items, _ = alert_formats.parse_message(_mail(html, "LiveAuctioneers <noreply@liveauctioneers.com>"), (), TODAY)
    assert [item["id"] for item in items] == ["liveauctioneers:245550002"]
    assert items[0]["town"] == "" and items[0]["body"] == "Alfred Hair Highwaymen Beach Scene"
    _no_personal_data(items)


def test_a_card_stops_at_the_listings_own_details():
    # a tile with its own price and place: the promo text beside it, with another place, stays out
    html = ('<html><body><div class="wrap"><div><h3>Holiday gift picks from Miami, FL</h3><p>Gifts under $50</p></div>'
            '<div class="tile"><a href="https://www.ebay.com/itm/123456789012">Harold Newton Highwaymen Oil</a>'
            "<div>$1,200.00</div><div>Located in Stuart, FL</div></div></div></body></html>")
    (item,) = alert_formats.parse_message(_mail(html, "eBay <ebay@ebay.com>"), (), TODAY)[0]
    assert (item["price"], item["town"]) == (1200, "Stuart")
    assert item["body"] == "Harold Newton Highwaymen Oil $1,200.00 Located in Stuart, FL"


def test_a_link_around_a_whole_tile_takes_its_first_line_as_the_title():
    html = ('<table><tr><td><a href="https://www.ebay.com/itm/123456789012"><img src="https://i.ebayimg.com/a/s-l225.jpg">'
            "<div>Harold Newton Highwaymen Oil, Indian River</div><div>$1,200.00</div><div>Buy It Now</div>"
            "<div>Located in Stuart, FL</div></a></td></tr></table>")
    (item,) = alert_formats.listings_from(alert_formats._html_tree(html), "ebay", alert_formats.as_date(TODAY))
    assert item["title"] == "Harold Newton Highwaymen Oil, Indian River"
    assert (item["price"], item["town"], item["state"]) == (1200, "Stuart", "fl")


@pytest.mark.parametrize("words, bid", [
    ("$300.00 · 4 bids · 1d 2h left", 300),
    ("$300.00 · 3d 5h left", 300),
    ("$300.00 · Buy It Now · Estate auction lot", None),
    ("$300.00 or Best Offer", None),
])
def test_ebay_auctions_are_told_by_bid_wording_not_the_word_auction(words, bid):
    html = ('<table><tr><td><a href="https://www.ebay.com/itm/123456789012">Highwaymen auction painting, Al Black</a>'
            f"<br>{words}</td></tr></table>")
    (item,) = alert_formats.listings_from(alert_formats._html_tree(html), "ebay", alert_formats.as_date(TODAY))
    assert item.get("current_bid") == bid and item["price"] == (None if bid else 300)


def test_proxibid_links_keep_only_the_lot_number():
    found = alert_formats.resolve("https://www.proxibid.com/asp/lotdetail.asp?ahid=1&ln=55512&uid=owner123&utm_source=x")
    assert found["id"] == "proxibid:55512" and found["url"] == "https://www.proxibid.com/asp/lotdetail.asp?ln=55512"


# -- the IMAP flow ----------------------------------------------------------------------------------
class FakeGmail:
    """Answers like imaplib does against Gmail. Records what was asked."""

    def __init__(self, messages, gmail_search=True, all_mail=True, login_error=None, sizes=None):
        self.messages = dict(messages)  # uid -> raw bytes
        self.sizes = dict(sizes or {})  # uid -> RFC822.SIZE to report instead of the real size
        self.capabilities = ("IMAP4REV1", "X-GM-EXT-1") if gmail_search else ("IMAP4REV1",)
        self.all_mail, self.login_error = all_mail, login_error
        self.searches, self.header_uids, self.body_uids = [], [], []
        self.selected, self.logged_out = None, False

    def login(self, user, password):
        if self.login_error:
            raise imaplib.IMAP4.error(self.login_error)
        return "OK", [b"highwaymen.finder@example.com authenticated (Success)"]

    def list(self):
        lines = [b'(\\HasNoChildren) "/" "INBOX"', b'(\\HasChildren \\Noselect) "/" "[Gmail]"']
        if self.all_mail:
            lines.append(b'(\\All \\HasNoChildren) "/" "[Gmail]/All Mail"')
        return "OK", lines

    def select(self, mailbox, readonly=False):
        self.selected = (mailbox, readonly)
        return "OK", [str(len(self.messages)).encode()]

    def _from(self, raw):
        return str(email.message_from_bytes(raw, policy=email.policy.default).get("From", ""))

    def uid(self, command, *args):
        if command == "SEARCH":
            self.searches.append(args)
            if args[0] == "X-GM-RAW":  # Gmail's from: is loose; pretend it matched everything
                uids = sorted(self.messages)
            else:  # SINCE <date> FROM "<sender>"
                uids = [uid for uid, raw in sorted(self.messages.items()) if args[3].strip('"') in self._from(raw)]
            return "OK", [" ".join(map(str, uids)).encode()]
        assert command == "FETCH"
        data = []
        for uid in map(int, args[0].split(",")):
            raw = self.messages[uid]
            if "HEADER.FIELDS" in args[1]:
                assert "PEEK" in args[1]
                self.header_uids.append(uid)
                message = email.message_from_bytes(raw, policy=email.policy.default)
                lines = "".join(f"{key}: {value}\r\n" for key in ("From", "Authentication-Results")
                                for value in message.get_all(key, [])).encode() + b"\r\n"
                data += [(f"{uid} (UID {uid} RFC822.SIZE {self.sizes.get(uid, len(raw))} BODY[HEADER.FIELDS (FROM AUTHENTICATION-RESULTS)] "
                          f"{{{len(lines)}}}".encode(), lines), b")"]
            else:
                assert args[1] == "(BODY.PEEK[])"  # never marks mail read
                self.body_uids.append(uid)
                data += [(f"{uid} (UID {uid} BODY[] {{{len(raw)}}}".encode(), raw), b")"]
        return "OK", data

    def logout(self):
        self.logged_out = True
        return "BYE", [b"LOGOUT Requested"]


def _never_fetch(url):
    raise AssertionError(f"the alerts lane must not request {url}")


def ctx(env=ENV):
    return Context(fetch=_never_fetch, env=env, today=TODAY)


ALL = ["craigslist_alert.eml", "ebay_saved_search.eml", "liveauctioneers_saved_search.eml", "hibid_digest.eml",
       "forwarded_invaluable.eml", "unknown_sender.eml"]


def test_sweep_reads_read_only_and_opens_only_alert_senders():
    gmail = FakeGmail({uid: eml(name) for uid, name in enumerate(ALL, start=101)})
    items, stats = alerts.sweep(ctx(), connect=lambda: gmail)
    assert gmail.selected == ('"[Gmail]/All Mail"', True)  # EXAMINE: nothing is marked read or moved
    (search,) = gmail.searches
    assert search[0] == "X-GM-RAW"
    query = search[1]
    assert query.startswith('"from:(craigslist.org OR ebay.com OR liveauctioneers.com') and query.endswith('newer_than:3d"')
    assert FORWARDER not in query and "not-an-address" not in query  # forwards are never searched for
    assert 106 not in gmail.body_uids and 106 in gmail.header_uids  # the unknown sender: header only
    assert sorted(gmail.body_uids) == [101, 102, 103, 104]  # 105, the forwarded alert, is never searched for
    assert gmail.logged_out
    assert stats["state"] == "online" and stats["read"] == len(items) == 12
    assert stats["messages"] == 4 and stats["ignored"] == 2 and stats["search"] == "gmail"  # unknown sender + the forward
    assert stats["by_sender"] == {"craigslist": 1, "ebay": 1, "liveauctioneers": 1, "hibid": 1}
    assert len({item["id"] for item in items}) == len(items)
    assert "abcd efgh" not in repr(stats) and FORWARDER not in repr(stats)


def test_without_gmails_search_it_falls_back_to_since_and_from():
    gmail = FakeGmail({1: eml("craigslist_alert.eml"), 2: eml("unknown_sender.eml")}, gmail_search=False, all_mail=False)
    items, stats = alerts.sweep(ctx(), connect=lambda: gmail)
    assert gmail.selected == ("INBOX", True)
    assert all(search[:3] == ("SINCE", "05-Dec-2026", "FROM") for search in gmail.searches)
    assert {search[3] for search in gmail.searches} == {f'"{d}"' for d in alert_formats.SENDER_DOMAINS}
    assert gmail.body_uids == [1] and stats["search"] == "imap" and len(items) == 3


def test_at_most_cap_messages_are_read_newest_first():
    gmail = FakeGmail({uid: eml("craigslist_alert.eml") for uid in range(1, 251)})
    items, stats = alerts.sweep(ctx(), connect=lambda: gmail)
    assert len(gmail.body_uids) == alerts.CAP == 200 and len(gmail.header_uids) == 200
    assert gmail.body_uids[0] == 250 and min(gmail.body_uids) == 51
    assert stats["capped"] and "newest 200" in stats["note"] and len(items) == 3  # the same three, once each


def test_no_credentials_means_needs_key_and_no_connection():
    def connect():
        raise AssertionError("must not connect")
    for env in ({}, {"GMAIL_USER": "x@example.com"}, {"GMAIL_APP_PASSWORD": "secret"}):
        items, stats = alerts.sweep(ctx(env), connect=connect)
        assert items == [] and stats["state"] == "needs_key" and stats["read"] == 0


def test_a_refused_login_is_failed_and_never_shows_the_password():
    gmail = FakeGmail({}, login_error=f"[AUTHENTICATIONFAILED] Invalid credentials for {ENV['GMAIL_APP_PASSWORD']}")
    items, stats = alerts.sweep(ctx(), connect=lambda: gmail)
    assert items == [] and stats["state"] == "failed" and "login" in stats["note"]
    assert ENV["GMAIL_APP_PASSWORD"] not in stats["note"] and "AUTHENTICATIONFAILED" in stats["note"]
    assert gmail.logged_out


def test_an_unreachable_server_is_failed():
    def connect():
        raise OSError("Network is unreachable")
    items, stats = alerts.sweep(ctx(), connect=connect)
    assert items == [] and stats["state"] == "failed" and "imap.gmail.com" in stats["note"]


def test_forged_alert_senders_are_skipped():
    forged = eml("ebay_saved_search.eml").replace(b"dmarc=pass", b"dmarc=fail")
    gmail = FakeGmail({1: forged})
    items, stats = alerts.sweep(ctx(), connect=lambda: gmail)
    assert items == [] and gmail.body_uids == [] and stats["forged"] == 1


def _empty_hibid(words=b"Your saved search has no new lots today."):
    empty = eml("hibid_digest.eml").split(b"\r\n\r\n", 1)[0] + b"\r\n\r\n" + words + b"\r\n"
    return empty.replace(b"text/html", b"text/plain").replace(b"quoted-printable", b"7bit")


def test_alerts_with_no_listings_from_a_sender_that_had_some_are_a_layout_change():
    lane = ctx()
    lane.memory[alerts.NAME] = {"listings_seen": {"hibid": "2026-12-01", "ebay": "2026-10-01"}}
    gmail = FakeGmail({1: _empty_hibid(), 2: _empty_hibid()})
    items, stats = alerts.sweep(lane, connect=lambda: gmail)
    assert items == [] and stats["state"] == "layout_changed" and stats["without_listings"] == 2
    assert "hibid" in stats["note"] and "empty_by_sender" not in stats
    assert lane.memory[alerts.NAME] == {"listings_seen": {"hibid": "2026-12-01"}}  # old entries are pruned


def test_mail_without_listings_from_a_new_sender_is_not_a_layout_change():
    # the week the owner sets alerts up: confirmations and welcome mail from senders never seen with listings
    lane = ctx()
    welcome = _empty_hibid(b"Your saved search was created. We will email you when new lots match.")
    gmail = FakeGmail({1: welcome, 2: welcome, 3: welcome})
    items, stats = alerts.sweep(lane, connect=lambda: gmail)
    assert items == [] and stats["state"] == "online" and stats["without_listings"] == 3
    assert "held no listings" in stats["note"]
    assert lane.memory[alerts.NAME] == {"listings_seen": {}}


def test_a_sender_with_listings_today_is_remembered_and_its_odd_email_is_fine():
    lane = ctx()
    lane.memory[alerts.NAME] = {"listings_seen": {"hibid": "2026-12-01"}}
    gmail = FakeGmail({1: _empty_hibid(), 2: _empty_hibid(), 3: eml("hibid_digest.eml"), 4: eml("forwarded_invaluable.eml")})
    items, stats = alerts.sweep(lane, connect=lambda: gmail)
    assert stats["state"] == "online" and len(items) == 3  # the forwarded Invaluable alert is not read
    assert lane.memory[alerts.NAME] == {"listings_seen": {"hibid": TODAY}}
    assert FORWARDER not in repr(lane.memory)  # the notes are public: site names and days only


def test_mail_over_the_size_limit_is_never_opened():
    gmail = FakeGmail({1: eml("ebay_saved_search.eml"), 2: eml("craigslist_alert.eml")}, sizes={1: alerts.MAX_BYTES + 1})
    items, stats = alerts.sweep(ctx(), connect=lambda: gmail)
    assert gmail.body_uids == [2] and 1 in gmail.header_uids
    assert stats["too_big"] == 1 and stats["messages"] == 1 and len(items) == 3


def test_a_quiet_inbox_is_online_with_a_note():
    items, stats = alerts.sweep(ctx(), connect=lambda: FakeGmail({}))
    assert items == [] and stats["state"] == "online" and "no alert emails" in stats["note"]


def test_the_lane_says_silence_proves_nothing():
    assert alerts.NAME == "alerts" and alerts.LABEL == "Email alerts" and alerts.CONFIRMS_ABSENCE is False


# -- regressions: the second privacy review ------------------------------------------------------------
# Each case is an attack from the review: a private detail must never reach a published field.
PUBLISHED = ("id", "source", "url", "title", "price", "current_bid", "estimate_low", "estimate_high", "town", "state",
             "postal_code", "region", "image_url", "photos", "seller", "event_date", "auction_ends", "snippet")
PRIVATE = ("robert", "example", "linda", "mom", "ocala", "gainesville", "34470", "32601", "owner.personal", "robex",
           "highwaymen.finder", "googleusercontent", "uid=", "email=", "@")
LA = "LiveAuctioneers <noreply@liveauctioneers.com>"
EBAY = "eBay <ebay@ebay.com>"
ME = f"Robert Example <{FORWARDER}>"


def _message(html=None, text=None, sender=ME, to=None):
    message = email.message.EmailMessage()
    message["From"], message["To"], message["Subject"] = sender, to or ENV["GMAIL_USER"], "Fwd: alert"
    if html is not None and text is not None:
        message.set_content(text)
        message.add_alternative(html, subtype="html")
    elif html is not None:
        message.set_content(html, subtype="html")
    else:
        message.set_content(text)
    return bytes(message)


def _published(raw, forwarders=(FORWARDER,), private=(ENV["GMAIL_USER"],)):
    items, sender = alert_formats.parse_message(raw, forwarders, TODAY, private=private)
    for item in items:
        for key in PUBLISHED:
            for secret in PRIVATE:
                assert secret not in repr(item.get(key)).lower(), (key, secret, item.get(key))
        assert item["snippet"] == "" and "postal_code" not in item
    return items, sender


_GMAIL_FWD = ('<div class="gmail_quote"><div class="gmail_attr">---------- Forwarded message ---------<br>'
              'From: {site} &lt;{address}&gt;<br>To: Robert &lt;owner.personal@example.com&gt;</div>{body}</div>')


@pytest.mark.parametrize("raw", [
    # a digest heading or "your location" line holding the reader's own City, ST ZIP (direct alerts)
    _message('<html><body><h2>Lots near Ocala, FL 34470</h2><div><p><a href="https://www.liveauctioneers.com/item/'
             '245550009_x">Alfred Hair Highwaymen Beach Scene</a></p></div><p>Unsubscribe</p></body></html>', sender=LA),
    _message('<html><body><p>Your location: Ocala, FL 34470</p><div><p><a href="https://www.liveauctioneers.com/item/'
             '245550010_x">Alfred Hair Highwaymen Beach Scene</a></p></div></body></html>', sender=LA),
    # a forward of a forward: the middle forwarder's signature sits below the first marker
    _message('<div dir="ltr">FYI</div><div class="gmail_quote"><div class="gmail_attr">---------- Forwarded message '
             '---------<br>From: Linda Example &lt;linda@example.com&gt;<br>To: Robert &lt;owner.personal@example.com&gt;'
             '</div><div dir="ltr">Isn\'t this pretty? Love, Mom</div><div class="gmail_signature">Linda Example<br>'
             'Gainesville, FL 32601</div>' + _GMAIL_FWD.format(
                 site="LiveAuctioneers", address="noreply@liveauctioneers.com",
                 body='<div class="lot"><p><a href="https://www.liveauctioneers.com/item/245550011_x">Alfred Hair '
                      'Highwaymen Beach Scene</a></p></div>') + '</div>'),
    # signature lines in the lot's own cell, with and without a price
    _message(_GMAIL_FWD.format(site="eBay", address="ebay@ebay.com", body=(
        '<table><tr><td><a href="https://www.ebay.com/itm/123456789013">Harold Newton Highwaymen Oil</a><br>Buy It Now'
        '<br>Robert<br>Gainesville, FL 32601</td></tr></table>'))),
    _message(_GMAIL_FWD.format(site="eBay", address="ebay@ebay.com", body=(
        '<table><tr><td><a href="https://www.ebay.com/itm/123456789013">Harold Newton Highwaymen Oil</a><br>$1,200.00'
        '<br>Robert<br>Gainesville, FL 32601</td></tr></table>'))),
    # Outlook: trailing sibling rows after the lot
    _message('<div>See below</div><div id="appendonsend"></div><hr><div id="divRplyFwdMsg"><b>From:</b> eBay '
             '&lt;ebay@ebay.com&gt;<br><b>To:</b> Robert</div><div><a href="https://www.ebay.com/itm/123456789025">'
             'Harold Newton Highwaymen Oil</a></div><div>Robert Example<br>Ocala, FL 34470</div>'),
], ids=["digest-heading", "your-location", "forward-of-a-forward", "sig-in-cell",
        "sig-in-cell-priced", "outlook-trailing-rows"])
def test_a_bare_city_state_zip_line_is_never_a_listings_place(raw):
    items, _ = _published(raw)
    assert len(items) == 1
    assert items[0]["town"] == "" and items[0]["state"] == ""


def test_a_labelled_place_in_a_signature_below_the_lot_is_not_the_lots():
    html = _GMAIL_FWD.format(site="eBay", address="ebay@ebay.com", body=(
        '<table><tr><td><a href="https://www.ebay.com/itm/123456789013">Harold Newton Highwaymen Oil</a><br>$1,200.00'
        '<br>Robert<br>Location: Ocala, FL</td></tr></table>'))
    (item,), _ = _published(_message(html))
    assert (item["price"], item["town"], item["state"]) == (1200, "", "")


def test_a_delivery_line_is_neither_a_place_nor_eats_the_price():
    html = ('<table><tr><td><a href="https://www.ebay.com/itm/123456789012">Harold Newton Highwaymen Oil</a><br>$1,200.00'
            '<br>Delivery to Ocala, FL 34470</td></tr></table>')
    (item,), _ = _published(_message(html, sender=EBAY), ())
    assert (item["price"], item["town"], item["state"]) == (1200, "", "")


def test_a_labelled_place_is_kept_but_never_its_postal_code():
    html = ('<html><body><div class="lot"><p><a href="https://www.liveauctioneers.com/item/245550013_x">Alfred Hair '
            'Highwaymen Beach Scene</a></p><p>Location: Davie, FL 33314</p><p>Est. $1,000 - $2,000</p></div></body></html>')
    (item,), _ = _published(_message(html, sender=LA), ())
    assert (item["town"], item["state"], item["estimate_low"]) == ("Davie", "fl", 1000) and "postal_code" not in item


def test_listing_photos_come_only_from_listing_image_hosts_without_query_or_fragment():
    assert alert_formats.listing_image("https://i.ebayimg.com/images/g/AbCAAOSwx1AbCdEf/s-l225.jpg?email=owner.personal"
                                       "%40example.com&uid=robex_1234#frag") == \
        "https://i.ebayimg.com/images/g/AbCAAOSwx1AbCdEf/s-l225.jpg"
    for odd in ("https://i.ebayimg.com/images/g/3525550147/s-l500.jpg", "https://i.ebayimg.com/images/g/Ocala-FL-34470/s-l225.jpg"):
        assert alert_formats.listing_image(odd) is None  # not eBay's 16-character picture id: could hold a phone or ZIP
    for src in ("https://ci3.googleusercontent.com/meips/ADKq_NZabc123=s0-d-e1-ft#https://i.ebayimg.com/images/g/xQzQzQzQzQzQzQzQ/s.jpg",
                "http://i.ebayimg.com/images/g/xQzQzQzQzQzQzQzQ/s-l225.jpg", "https://i.ebayimg.com.evil.example/x.jpg",
                "https://user@i.ebayimg.com/x.jpg", "https://cdn.hibid.com/img.axd?id=7712001&w=100",
                "https://example.com/photo.jpg"):
        assert alert_formats.listing_image(src) is None, src
    direct = ('<table><tr><td><a href="https://www.ebay.com/itm/123456789014"><img src="https://i.ebayimg.com/images/g/'
              'xQzQzQzQzQzQzQzQ/s-l225.jpg?email=owner.personal%40example.com&amp;uid=robex_1234"></a><a href="https://www.ebay.com/itm/'
              '123456789014">Harold Newton Highwaymen Oil</a><br>$1,200.00</td></tr></table>')
    (item,), _ = _published(_message(direct, sender=EBAY), ())
    assert item["image_url"] == "https://i.ebayimg.com/images/g/xQzQzQzQzQzQzQzQ/s-l225.jpg"
    proxied = _GMAIL_FWD.format(site="eBay", address="ebay@ebay.com", body=(
        '<table><tr><td><a href="https://www.ebay.com/itm/123456789015"><img src="https://ci3.googleusercontent.com/meips/'
        'ADKq_NZabc123=s0-d-e1-ft#https://i.ebayimg.com/images/g/xQzQzQzQzQzQzQzQ/s-l225.jpg"></a><a href="https://www.ebay.com/itm/'
        '123456789015">Harold Newton Highwaymen Oil</a><br>$1,200.00</td></tr></table>'))
    (item,), _ = _published(_message(proxied))
    assert item["image_url"] is None and item["price"] == 1200


@pytest.mark.parametrize("href, url", [
    ("https://www.ebay.com/itm/123456789016?mkevt=1&email=owner.personal@example.com", "https://www.ebay.com/itm/123456789016"),
    ("https://www.artsy.net/artwork/harold-newton-x/owner.personal@example.com", "https://www.artsy.net/artwork/harold-newton-x"),
    ("https://www.1stdibs.com/u/robex_1234/favorites/id-a_8737822/", "https://www.1stdibs.com/id-a_8737822/"),
    ("https://ocala.craigslist.org/art/d/robert-example-owner/7801234567.html", "https://ocala.craigslist.org/art/7801234567.html"),
    ("https://www.craigslist.org/view/d/robert-example-owner/1Qr35CPLivUEwXZ8mGf1FW",
     "https://www.craigslist.org/view/d/listing/1Qr35CPLivUEwXZ8mGf1FW"),
    ("https://www.lot-art.com/auction-lots/ROBERT-EXAMPLE/178009-black_florida-12.12.26-manor",
     "https://www.lot-art.com/auction-lots/lot/178009-black_florida-12.12.26-manor"),
    ("https://www.chairish.com/product/38411871/x;jsessionid=owner.personal@example.com", "https://www.chairish.com/product/38411871"),
    ("https://www.invaluable.com/auction-lot/robert-example-9e429e3a33?email=x", "https://www.invaluable.com/auction-lot/lot-9e429e3a33"),
    ("https://www.proxibid.com/robex/lot-information/55512?uid=owner", "https://www.proxibid.com/asp/lotdetail.asp?ln=55512"),
    ("https://florida.hibid.com/lot/96200001/robert-example", "https://hibid.com/lot/96200001"),
    ("https://www.liveauctioneers.com/item/245550009_robert-example#x", "https://www.liveauctioneers.com/item/245550009"),
    ("https://www.auctionzip.com/auction-lot/robex/lot_EC9E046E1D?u=1", "https://www.auctionzip.com/auction-lot/lot_EC9E046E1D"),
    ("https://www.bonanza.com/listings/robex-1234/1744923509", "https://www.bonanza.com/listings/1744923509"),
    ("https://www.estatesales.net/FL/Vero-Beach/32966/4512345?u=robex", "https://www.estatesales.net/FL/Vero-Beach/32966/4512345"),
])
def test_listing_urls_are_rebuilt_from_the_listing_id(href, url):
    found = alert_formats.resolve(href)
    assert found["url"] == url
    assert alert_formats.resolve(url)["id"] == found["id"]  # the canonical url names the same listing


@pytest.mark.parametrize("html", [
    '<table><tr><td><b>Robert, we found 1 new match for highwaymen</b><br><a href="https://www.ebay.com/itm/123456789020">'
    '<img src="https://i.ebayimg.com/a/s-l225.jpg" alt=""></a><br>$1,200.00</td></tr></table>',
    '<table><tr><td><a href="https://click.ebay.com/c/abcdef?u=robex">Robert Example\'s pick: Harold Newton Highwaymen Oil'
    '</a><br>$1,200.00</td></tr></table>',
    '<p><a href="https://click.ebay.com/x?e=owner.personal@example.com">Robert\'s Highwaymen watch list $99</a></p>',
], ids=["we-found", "name-s-pick", "watch-list"])
def test_reader_addressed_lines_are_never_titles(html):
    items, _ = _published(_message(html, sender=EBAY), ())
    assert items == []


def test_a_plain_text_line_addressed_to_the_reader_is_not_a_title():
    text = "Robert, here is a new Harold Newton Highwaymen painting: https://www.ebay.com/itm/123456789021 $1,200\n"
    assert _published(_message(text=text, sender=EBAY), ())[0] == []


def test_names_from_the_headers_are_dropped_from_cards_and_titles():
    # the forwarder's own name closing the note inside the lot's block, ending like a house name
    html = _GMAIL_FWD.format(site="HiBid", address="noreply@hibid.com", body=(
        '<div><a href="https://hibid.com/lot/96300009/x">Harold Newton Highwaymen Oil Painting</a><br>High Bid: $500.00'
        '<br>Cheers,<br>Robert Example Auctions</div>'))
    (item,), _ = _published(_message(html))
    assert item["current_bid"] == 500 and "seller" not in item and "robert" not in item["body"].lower()
    stop = alert_formats.stop_list(email.message_from_bytes(_message(html), policy=email.policy.default),
                                   ["From: Linda Example <linda@example.com>"], private=(ENV["GMAIL_USER"],))
    for line in ("Robert Example Auctions", "robert", "Linda", "write to LINDA@example.com", "owner.personal",
                 "Highwaymen.Finder"):
        assert stop(line), line
    for line in ("Robert Butler Highwaymen Oil", "Harold Newton Highwaymen Oil Painting", "hibid", "eBay"):
        assert not stop(line), line


def test_a_seller_label_takes_only_a_business_name():
    html = ('<html><body><div><p><a href="https://www.liveauctioneers.com/item/245550014_x">Alfred Hair Highwaymen Beach '
            'Scene</a></p><p>Seller: robex_1234</p><p>Est. $1,000 - $2,000</p></div></body></html>')
    (item,), _ = _published(_message(html, sender=LA), ())
    assert "seller" not in item


@pytest.mark.parametrize("html", [
    # Gmail reply: bare gmail_quote with an attribution line, no forward marker
    '<div dir="ltr">Nice find, sis!</div><br><div class="gmail_quote"><div dir="ltr" class="gmail_attr">On Mon, Dec 7, '
    '2026 at 8:00 PM Linda Example &lt;linda@example.com&gt; wrote:<br></div><blockquote class="gmail_quote"><div dir="ltr">'
    'Look what I found! <a href="https://www.ebay.com/itm/123456789030">Harold Newton Highwaymen Oil</a> $1,200<br><br>'
    'Linda<br>Gainesville, FL 32601</div></blockquote></div>',
    # Apple Mail reply: blockquote type=cite
    '<div>Agreed</div><div><br><blockquote type="cite"><div>On Dec 7, Linda wrote:</div><div><a href="https://hibid.com/'
    'lot/96300031/x">Harold Newton Highwaymen Oil Painting</a></div><div>Linda Example</div><div>Gainesville, FL 32601'
    '</div></blockquote></div>',
], ids=["gmail-reply", "apple-reply"])
def test_an_ordinary_reply_from_a_forwarder_is_not_read(html):
    assert alert_formats.parse_message(_message(html), (FORWARDER,), TODAY) == ([], "forwarded")


def test_a_forward_whose_header_names_no_alert_site_is_not_read():
    text = ("Look at this\nRobert\nGainesville, FL 32601\n\n-----Original Message-----\nFrom: eBay\nSent: Sunday\n"
            "To: Robert\nSubject: x\n\nHarold Newton Highwaymen Oil - $1,200 https://www.ebay.com/itm/123456789018\n")
    assert alert_formats.parse_message(_message(text=text), (FORWARDER,), TODAY) == ([], "forwarded")


def test_a_reply_attribution_inside_a_forward_never_sets_the_sale_date():
    html = _GMAIL_FWD.format(site="LiveAuctioneers", address="noreply@liveauctioneers.com", body=(
        '<div class="lot"><div>On Dec 7, 2026, Linda &lt;linda@example.com&gt; wrote:</div><p><a href="https://www.'
        'liveauctioneers.com/item/245550015_x">Alfred Hair Highwaymen Beach Scene</a></p><p>Est. $1,000 - $2,000</p></div>'))
    (item,), _ = _published(_message(html))
    assert item["estimate_low"] == 1000 and "event_date" not in item and "auction_ends" not in item


def test_an_outlook_desktop_forward_with_bold_labels_is_read():
    html = ("<div class=WordSection1><p class=MsoNormal>Take a look<o:p></o:p></p><p class=MsoNormal>Robert Example<br>"
            "Gainesville, FL 32601</p><div style='border:none;border-top:solid #E1E1E1 1.0pt'><p class=MsoNormal>"
            "<b>From:</b> eBay &lt;ebay@ebay.com&gt; <br><b>Sent:</b> Sunday<br><b>To:</b> Robert Example "
            "&lt;owner.personal@example.com&gt;<br><b>Subject:</b> new</p></div><table><tr><td><a href=\"https://www.ebay.com"
            "/itm/123456789017\">Harold Newton Highwaymen Oil</a><br>$1,200.00</td></tr></table></div>")
    (item,), sender = _published(_message(html))
    assert sender == "forwarded" and (item["id"], item["price"], item["town"]) == ("ebay:123456789017", 1200, "")


def test_a_forwards_plain_text_from_a_site_other_than_craigslist_gives_no_item():
    html = "<div>Take a look</div><div>Robert Example</div><div>(the alert was pasted as an image)</div>"
    text = ("Take a look\nRobert Example\nGainesville, FL 32601\n\n-----Original Message-----\n"
            "From: eBay <ebay@ebay.com>\nSent: Sunday\nTo: Robert Example <owner.personal@example.com>\nSubject: new\n\n"
            "Harold Newton Highwaymen Oil - $1,200\nhttps://www.ebay.com/itm/123456789019\n")
    # the plain text is read, but an eBay plain-text link has no words of its own: no item rather than a guessed title
    assert _published(_message(html, text))[0] == []


@pytest.mark.parametrize("error", [
    "[AUTHENTICATIONFAILED] Invalid credentials for Highwaymen.Finder@EXAMPLE.com",
    "LOGIN failed abcdefghijklmnop", "LOGIN failed ABCD EFGH IJKL MNOP", "bad owner.personal@example.com",
    "user HIGHWAYMEN.FINDER unknown", "denied for someone.else@example.org",
])
def test_login_errors_in_the_public_notes_carry_no_address_or_password(error):
    items, stats = alerts.sweep(ctx(), connect=lambda: FakeGmail({}, login_error=error))
    note = stats["note"].lower()
    for secret in ("highwaymen.finder", "abcdefghijklmnop", "abcd efgh", "owner.personal", "someone.else", "@"):
        assert secret not in note, (secret, note)
    assert stats["state"] == "failed" and len(stats["note"]) <= 300


def test_a_mid_read_failure_note_never_echoes_a_forwarder():
    class Echo(FakeGmail):
        def uid(self, command, *args):
            if command == "SEARCH":
                raise imaplib.IMAP4.abort(f"SEARCH failed near {FORWARDER} " + "x" * 400)
            return super().uid(command, *args)
    items, stats = alerts.sweep(ctx(), connect=lambda: Echo({}, gmail_search=False))
    assert stats["state"] == "failed" and FORWARDER not in stats["note"] and "owner.personal" not in stats["note"]
    assert len(stats["note"]) <= 200


def test_the_finders_own_address_reaches_the_parser_as_private(monkeypatch):
    seen, real = {}, alert_formats.parse_message

    def spy(raw, forwarders=(), today=None, private=()):
        seen["private"] = private
        return real(raw, forwarders, today, private=private)
    monkeypatch.setattr(alert_formats, "parse_message", spy)
    alerts.sweep(ctx(), connect=lambda: FakeGmail({1: eml("craigslist_alert.eml")}))
    assert seen["private"] == (ENV["GMAIL_USER"],)


# -- regressions: the third privacy review ------------------------------------------------------------
_EB_FWD = ('<div dir="ltr">FYI</div><div class="gmail_quote"><div class="gmail_attr">---------- Forwarded message '
           '---------<br>From: {site}<br>Date: Sun, Dec 6, 2026<br>Subject: alert<br>To: Robert Example '
           '&lt;owner.personal@example.com&gt;</div><br>{body}</div>{after}')


def _fwd(body, site="eBay &lt;ebay@ebay.com&gt;", after=""):
    return _message(_EB_FWD.format(site=site, body=body, after=after))


_LOT = ('<table><tr><td><a href="https://www.ebay.com/itm/223456789001">Harold Newton Highwaymen Oil</a><br>$1,200.00'
        '<br>{line}</td></tr></table>')


@pytest.mark.parametrize("raw", [
    _message(_LOT.format(line="Location: 45 miles from Ocala, FL"), sender=EBAY),
    _message(_LOT.format(line="Location: my house in Ocala, FL"), sender=EBAY),
    _fwd(_LOT.format(line="Location: my house in Ocala, FL")),
    _message(_LOT.format(line="Pickup in Gainesville, FL works for me"), sender=EBAY),
], ids=["miles-from", "my-house", "my-house-forwarded", "works-for-me"])
def test_a_labelled_place_counts_only_when_it_is_just_a_town_and_state(raw):
    (item,), _ = _published(raw, private=())
    assert item["town"] == "" and item["state"] == ""


@pytest.mark.parametrize("raw", [
    eml("forwarded_plain_single.eml"),
    # a bottom-posted note and town under the lot
    _message(text="---------- Forwarded message ---------\nFrom: LiveAuctioneers <noreply@liveauctioneers.com>\n"
                  "To: Robert <owner.personal@example.com>\n\nAlfred Hair Highwaymen Beach Scene\n"
                  "https://www.liveauctioneers.com/item/245550012_x\nLove this one, Mom\nGainesville, FL 32601\n"),
    # Thunderbird: the HTML header block names no site, so the plain text is read
    _message('<p>fyi</p><div class="moz-forward-container">-------- Forwarded Message --------<table class="moz-email-'
             'headers-table"><tr><th>From: </th><td>HiBid &lt;noreply@hibid.com&gt;</td></tr></table><div><a href="https:'
             '//hibid.com/lot/96300301/x">Harold Newton Highwaymen Oil Painting</a><br>High Bid: $500.00</div></div>',
             "fyi\n\n-------- Forwarded Message --------\nSubject: \tnew\nFrom: \tHiBid <noreply@hibid.com>\n"
             "To: \tRobert Example <owner.personal@example.com>\n\n\n\nHarold Newton Highwaymen Oil Painting\n"
             "https://hibid.com/lot/96300301/x\nHigh Bid: $500.00\nLocation: Robert's barn, Micanopy, FL\nRob\n"),
    # a note typed into the lot's own block
    _message(text="---------- Forwarded message ---------\nFrom: HiBid <noreply@hibid.com>\nDate: Sun, Dec 6, 2026\n"
                  "Subject: lot\nTo: Robert <owner.personal@example.com>\n\nHarold Newton Highwaymen Oil Painting\n"
                  "https://hibid.com/lot/96300103/x\nHigh Bid: $500.00\nPickup in Gainesville, FL works for me\n"
                  "Sunshine Coast Gallery\nDec 20 is good\n"),
    # a site's own plain-text alert, the title on the line above its link
    _message(text="Harold Newton Highwaymen Oil Painting\nhttps://hibid.com/lot/96300104/x\nHigh Bid: $500.00\n",
             sender="HiBid <noreply@hibid.com>"),
], ids=["apple-mail-forward", "bottom-post", "thunderbird", "note-in-block", "direct"])
def test_a_plain_text_alert_from_a_site_other_than_craigslist_gives_no_item(raw):
    # its links have no words of their own; a line near one may be a heading or someone's note
    assert _published(raw)[0] == []


def test_a_labelled_place_line_is_never_a_title():
    html = ('<table><tr><td><b>Location: 12 mi from Ocala, FL</b><br><a href="https://www.ebay.com/itm/623456789006">'
            '<img src="https://i.ebayimg.com/images/g/w6QzQzQzQzQzQzQz/s-l225.jpg" alt=""></a><br>$1,200.00</td></tr></table>')
    items, _ = _published(_message(html, sender=EBAY), ())
    assert all("location" not in item["title"].lower() and "12 mi" not in item["title"] for item in items)


def test_real_labelled_places_are_still_kept():
    for line, place in (("Located in Vero Beach, FL", ("Vero Beach", "fl")), ("Item location: Fort Pierce, Florida, "
                        "United States", ("Fort Pierce", "fl")), ("Location: Davie, FL 33314", ("Davie", "fl"))):
        (item,), _ = _published(_message(_LOT.format(line=line), sender=EBAY), ())
        assert (item["town"], item["state"]) == place
    yahoo = ('<div>look</div><div class="yahoo_quoted"><div>----- Forwarded Message -----</div><div><b>From:</b> eBay '
             '&lt;ebay@ebay.com&gt;</div><div><b>To:</b> Robert Example</div><br><table><tr><td><a href="https://www.ebay'
             '.com/itm/423456789004">Harold Newton Highwaymen Oil</a><br>$1,200.00<br>Item location: Vero Beach, FL</td>'
             '</tr></table></div>')
    (item,), _ = _published(_message(yahoo))
    assert (item["price"], item["town"], item["state"]) == (1200, "Vero Beach", "fl")


_NOTE = '<div>Pickup in Gainesville, FL works for me</div><div>Sunshine Coast Gallery</div><div>Dec 20 is good</div>'


@pytest.mark.parametrize("raw", [
    # Gmail: the note is typed below the forwarded block
    _fwd('<table><tr><td><a href="https://hibid.com/lot/96300201/x">Harold Newton Highwaymen Oil Painting</a></td></tr>'
         '</table>', site="HiBid &lt;noreply@hibid.com&gt;", after=_NOTE),
    _fwd('<table><tr><td><a href="https://www.ebay.com/itm/423456789001">Harold Newton Highwaymen Oil</a></td></tr></table>',
         after="<div>Location: my house in Ocala, FL</div><div>$40 for the frame</div>"),
    # the note typed into the lot's own block
    _fwd('<div><a href="https://hibid.com/lot/96300102/x">Harold Newton Highwaymen Oil Painting</a><br>High Bid: $500.00'
         '<br><br>Pickup in Gainesville, FL works for me<br>Sunshine Coast Gallery<br>Dec 20 is good</div>',
         site="HiBid &lt;noreply@hibid.com&gt;"),
    # Apple Mail: a "Located in" note after the forwarded blockquote
    _message('<div>Look!</div><div><br><blockquote type="cite"><div>Begin forwarded message:</div><br><div><b>From: </b>'
             'LiveAuctioneers &lt;noreply@liveauctioneers.com&gt;</div><br><div><a href="https://www.liveauctioneers.com/'
             'item/245559001_x">Alfred Hair Highwaymen Beach Scene</a></div></blockquote></div><div>Located in Ocala, FL<br>'
             'Sunshine Coast Gallery<br>Dec 20</div>'),
], ids=["gmail-note-below", "gmail-note-below-price", "note-in-lot-block", "apple-note-below"])
def test_a_forwarders_note_below_the_alert_gives_the_lot_nothing(raw):
    (item,), _ = _published(raw)
    assert item["town"] == "" and item["state"] == ""
    assert "seller" not in item and "event_date" not in item and "auction_ends" not in item
    assert item["price"] in (None, 1200) and item.get("current_bid") in (None, 500)  # never the note's "$40"


def test_a_forward_still_gives_the_lots_own_details():
    lot = ('<table><tr><td><a href="https://hibid.com/lot/96300401/x">Harold Newton Highwaymen Oil Painting</a><br>'
           'Manor Auctions<br>Located in Vero Beach, FL<br>High Bid: $500.00 (3 bids)<br>Lot closes: Dec 12, 2026 7:00 PM'
           '</td></tr></table>')
    (item,), _ = _published(_fwd(lot, site="HiBid &lt;noreply@hibid.com&gt;", after=_NOTE))
    assert (item["seller"], item["town"], item["current_bid"], item["event_date"], item["auction_ends"]) == \
        ("Manor Auctions", "Vero Beach", 500, "2026-12-12", "2026-12-12T19:00")


_HEADING = ('<table><tr><td><b>{0}</b><br><a href="https://www.ebay.com/itm/62345678900{1}"><img src="https://i.ebayimg.com/'
            'images/g/w{1}/s-l225.jpg" alt=""></a><br>$1,200.00</td></tr></table>')
_TO_ROBERT = "Robert Example <finder@example.com>"


@pytest.mark.parametrize("raw", [
    # the To header names Robert: his first name anywhere in a line, outside an artist's full name
    *(_message(_HEADING.format(head, i), sender=EBAY, to=_TO_ROBERT) for i, head in enumerate((
        "Robert, 2 new Harold Newton Highwaymen listings", "Thanks, Robert! Harold Newton Highwaymen oil",
        "Happy Monday Robert: Harold Newton Highwaymen", "Robert – Harold Newton Highwaymen found",
        "ROBERT, NEW HAROLD NEWTON HIGHWAYMEN"))),
    # no name in the headers: the wording alone gives it away
    *(_message(_HEADING.format(head, i), sender=EBAY) for i, head in enumerate((
        "Robert, 1 new result: Harold Newton Highwaymen", "Good news, Robert! A new Harold Newton Highwaymen oil",
        "Robert's daily Highwaymen digest", "Welcome back Robert - Harold Newton Highwaymen",
        "Robert — 3 new Highwaymen listings", "Only for Robert: Harold Newton Highwaymen",
        "Robert Example: Harold Newton Highwaymen", "Picked by Robert: Harold Newton Highwaymen",
        "Hi Robert, a new Harold Newton Highwaymen oil painting was listed in Florida today"))),
    # the same words as a photo's alt text
    *(_message('<table><tr><td><a href="https://www.ebay.com/itm/22345678920{1}"><img src="https://i.ebayimg.com/images/g/'
               'b{1}/s-l225.jpg" alt="{0}"></a><br>$1,200.00</td></tr></table>'.format(alt, i), sender=EBAY)
      for i, alt in enumerate(("Good news, Robert! Harold Newton Highwaymen oil", "Bob's Highwaymen alert: Harold Newton"))),
    _fwd(_HEADING.format("Good news, Robert! A new Harold Newton Highwaymen oil", 7)),
    # Outlook forward to Linda: a card line to her
    _message('<p>See this</p><div><p><b>From:</b> eBay &lt;ebay@ebay.com&gt;</p><p><b>Sent:</b> Sunday</p><p><b>To:</b> '
             'Linda Example</p><p><b>Subject:</b> alert</p></div><table><tr><td><a href="https://www.ebay.com/itm/'
             '423456789003"><img src="https://i.ebayimg.com/images/g/zQzQzQzQzQzQzQzQ/s-l225.jpg" alt=""></a><br>Linda, 1 new result: '
             'Harold Newton Highwaymen<br>$1,200.00</td></tr></table>'),
    # a hidden tracker's words
    _message('<table><tr><td><a href="https://click.ebay.com/c/abc?x=1">Robert, 1 new: Harold Newton Highwaymen oil</a>'
             '<br>$1,200.00</td></tr></table>', sender=EBAY),
])
def test_titles_addressed_to_the_reader_are_never_published(raw):
    items, _ = _published(raw, forwarders=(FORWARDER,))
    for item in items:
        assert not any(name in item["title"].lower() for name in ("robert", "linda", "bob")), item["title"]


def test_an_artists_name_is_not_the_readers():
    # Robert Butler is a Highwayman: a reader named Robert does not lose his listings
    html = ('<table><tr><td><a href="https://www.ebay.com/itm/623456789008">Robert Butler Highwaymen Oil, Indian River</a>'
            '<br>$1,200.00</td></tr></table>')
    (item,), _ = alert_formats.parse_message(_message(html, sender=EBAY, to=_TO_ROBERT), (), TODAY)
    assert item["title"] == "Robert Butler Highwaymen Oil, Indian River"
    stop = alert_formats.StopList([("Robert Example", "finder@example.com")])
    assert not stop("Robert Butler Highwaymen Oil") and stop("Robert's pick: Robert Butler oil")


@pytest.mark.parametrize("src", [
    "https://i.ebayimg.com/images/robex_1234/s-l225.jpg",
    "https://files.artsy.net/images/owner.personal/large.jpg",
    "https://p1.liveauctioneers.com/users/robert-example/1.jpg",
    "https://i.ebayimg.com/thumbs/Ocala-FL-34470/s-l225.jpg",
    "https://i.ebayimg.com/images/g/RobertExampleQzQ/s-l225.jpg",  # the listing shape, but naming the forwarder
    # fourth review: hosts with no known photo path shape, whose paths may hold a ZIP, phone or user name
    "https://cdn.hibid.com/img/34470/1001.jpg",
    "https://picturescdn.estatesales.net/34470/12345.jpg",
    "https://images.craigslist.org/u3525550147/00a0a_abc123_600x450.jpg",
    "https://images.bonanzastatic.com/afu/images/bsmith1957/1234.jpg",
    "https://files.artsy.net/images/jo1957/large.jpg",
    "https://a.1stdibscdn.com/linda2/1.jpg",
])
def test_a_photo_path_with_a_name_or_place_is_never_published(src):
    html = (f'<table><tr><td><a href="https://www.ebay.com/itm/323456789100"><img src="{src}"></a><br><a href="https://'
            'www.ebay.com/itm/323456789100">Harold Newton Highwaymen Oil</a><br>$1,200.00</td></tr></table>')
    (item,), _ = _published(_fwd(html))
    assert item["image_url"] is None and item["price"] == 1200


def test_listing_photo_shapes_of_the_sites_are_kept():
    for src in ("https://i.ebayimg.com/images/g/AbCAAOSwx1AbCdEf/s-l225.jpg", "https://i.ebayimg.com/thumbs/images/g/Ab1QzQzQzQzQzQzQ/s-l140.jpg",
                "https://p1.liveauctioneers.com/1121/312345/239674503_1_x.jpg",
                "https://image.invaluable.com/housePhotos/manor/35/774135/H1234-L369035000_original.jpg",
                "https://images.craigslist.org/00X0X_3ODQ7wZr0sV_0CI0t2_600x450.jpg"):
        assert alert_formats.listing_image(src + "?h=1") == src, src
    assert alert_formats.listing_image("https://images.craigslist.org/robert_example_600x450.jpg") is None


@pytest.mark.parametrize("error", [
    "pw ABCD-EFGH-IJKL-MNOP", "pw abcd%20efgh%20ijkl%20mnop", "b'abcdefgh' b'ijklmnop'", "pw a.b.c.d.e.f.g.h.i.j.k.l.m.n.o.p",
    "user Highwaymen.Finder%40example.com", "user highwaymen\\x2efinder", "fwd owner.personal%40example.com",
    "fwd OWNER-PERSONAL", "user HIGHWAYMEN_FINDER",
])
def test_notes_are_scrubbed_of_every_spelling_of_a_secret(error):
    note = alerts._scrub(error, ENV["GMAIL_APP_PASSWORD"], ENV["GMAIL_USER"], FORWARDER).lower()
    for secret in ("abcd", "efgh", "ijkl", "mnop", "highwaymen", "finder", "owner", "personal", "example.com", "%40", "@"):
        assert secret not in note, (secret, note)
    assert len(note) <= alerts.NOTE_MAX


# -- regressions: the fourth privacy review -------------------------------------------------------------
_PLAIN_FWD = ("---------- Forwarded message ---------\nFrom: eBay <ebay@ebay.com>\nDate: Sun, Dec 6, 2026\n"
              "Subject: New listing\nTo: Robert <owner.personal@example.com>\n\n")
_GRANDMA = "Grandma Jo has this same Highwaymen piece in Micanopy"
_PHOTO = '<a href="https://www.ebay.com/itm/{0}"><img src="https://i.ebayimg.com/images/g/AbC123QzQzQzQzQz/s-l225.jpg"></a>'


@pytest.mark.parametrize("raw", [
    # plain-text forward, the URL alone on its line: a note above the title, between it and the URL, or instead of it
    _message(text=_PLAIN_FWD + f"{_GRANDMA}\nHarold Newton Highwaymen Oil\nhttps://www.ebay.com/itm/423456789001\n$1,200.00\n"),
    _message(text=_PLAIN_FWD + f"Harold Newton Highwaymen Oil\n{_GRANDMA}\nhttps://www.ebay.com/itm/423456789001\n$1,200.00\n"),
    _message(text=_PLAIN_FWD + f"{_GRANDMA}\n$1,200.00\nhttps://www.ebay.com/itm/423456789001\n"),
    # Gmail HTML forward, a photo-only link: the note in the cell above the title line, or with no title line
    _fwd("<table><tr><td>" + _PHOTO.format(423456789004) + f"<br>{_GRANDMA}<br>Harold Newton Highwaymen Oil<br>"
         "$1,200.00</td></tr></table>"),
    _fwd("<table><tr><td>" + _PHOTO.format(423456789003) + f"<br>{_GRANDMA}<br>$1,200.00</td></tr></table>"),
    # Yahoo forward
    _message('<div>for you mom</div><div class="yahoo_quoted"><div>----- Forwarded Message -----<br>From: eBay &lt;ebay@'
             'ebay.com&gt;<br>To: Robert &lt;owner.personal@example.com&gt;</div><table><tr><td>' + _PHOTO.format(523456789002)
             + '<br>Saw this at the Micanopy flea, Highwaymen too!<br>US $1,200.00</td></tr></table></div><div>Bob</div>'),
], ids=["plain-note-above", "plain-note-between", "plain-note-instead", "html-note-above", "html-note-instead", "yahoo"])
def test_a_forwarders_note_near_a_wordless_link_is_never_its_title(raw):
    items, _ = _published(raw)
    assert items == []  # which line is the title cannot be told: the lot is left out rather than guessed


@pytest.mark.parametrize("text, title", [
    *((f"{head}\nHarold Newton Highwaymen Oil\nhttps://www.ebay.com/itm/62345678900{i}\n$1,200.00\n",
       "Harold Newton Highwaymen Oil") for i, head in enumerate((
           "Highwaymen paintings around Ocala", "Results for highwaymen in Ocala, FL", "highwaymen - Ocala area - 1 new post",
           "Highwaymen listings close to Micanopy", "Bobby, one more Highwaymen turned up today"))),
    ("Harold Newton Highwaymen Oil\nEst. $1,000 - $2,000\nhttps://www.ebay.com/itm/623456789009\n",
     "Harold Newton Highwaymen Oil"),  # detail lines between the title and its link are skipped
])
def test_a_plain_text_link_never_takes_a_line_above_it_as_its_title(text, title):
    # only Craigslist's own "<title> - $price (Town) <url>" lines title a plain-text link; any other site's
    # plain-text link has no words of its own and gives no item (a line above may be a heading or a note)
    assert _published(_message(text=text, sender=EBAY), ())[0] == []
    craigslist = text.replace("https://www.ebay.com/itm/6234567890", "https://treasure.craigslist.org/art/d/x/77123456")
    assert _published(_message(text=craigslist, sender="craigslist <robot@craigslist.org>"), ())[0] == []


def test_a_craigslist_search_heading_gives_neither_title_nor_town():
    text = ("highwaymen (ocala area)\nHarold Newton highwaymen painting - $900 (Vero Beach) "
            "https://treasure.craigslist.org/art/d/vero-beach-harold-newton/7712345678.html\n")
    (item,), _ = _published(_message(text=text, sender="craigslist <robot@craigslist.org>"), ())
    assert (item["title"], item["town"], item["state"], item["price"]) == \
        ("Harold Newton highwaymen painting", "Vero Beach", "fl", 900)


@pytest.mark.parametrize("line, title", [
    ("Harold Newton Highwaymen Oil https://www.ebay.com/itm/323456789003  <-- just like the one at Grandma Jo's in Micanopy!",
     None),  # words after the link: the line is not exactly "<title> <url>", and eBay plain text is never titled
    ("https://www.ebay.com/itm/323456789004 Harold Newton Highwaymen Oil - Grandma Jo has this one over her couch in Micanopy",
     None),
], ids=["note-after-link", "words-only-after-link"])
def test_words_after_a_plain_text_link_never_title_it(line, title):
    items, _ = _published(_message(text=_PLAIN_FWD + line + "\n$1,200.00\n"))
    assert [item["title"] for item in items] == ([title] if title else [])
    craigslist = line.replace("https://www.ebay.com/itm/", "https://treasure.craigslist.org/art/d/x/")
    items, _ = _published(_message(text=craigslist + "\n", sender="craigslist <robot@craigslist.org>"), ())
    assert items == []  # a Craigslist line with words after its link is not "<title> <url>" either


def test_a_craigslist_plain_text_line_is_titled_by_its_words_before_the_link():
    line = "Harold Newton Highwaymen Oil - $1,200 (Stuart) https://treasure.craigslist.org/art/d/x/7712345601.html"
    (item,), _ = _published(_message(text=line + "\n", sender="craigslist <robot@craigslist.org>"), ())
    assert (item["title"], item["price"], item["town"]) == ("Harold Newton Highwaymen Oil", 1200, "Stuart")


_TO_BOB = [
    "Bob, a Harold Newton Highwaymen oil just listed", "Bob - a Harold Newton Highwaymen oil just listed",
    "Bob — Harold Newton Highwaymen oil is back", "Bobby's Highwaymen Watch: Harold Newton beach",
    "Hey there Bob, Harold Newton Highwaymen oil", "Psst, Bob: Harold Newton Highwaymen oil",
    "Bob, a match: Harold Newton Highwaymen oil", "Still looking, Bob? Harold Newton Highwaymen oil",
    "Bob Smith in Ocala: Harold Newton Highwaymen oil", "Harold Newton Highwaymen oil, picked out for Bob"]


@pytest.mark.parametrize("raw", [
    # direct eBay to a bare address: the name is in the wording only, as link words or bold under a photo link
    *(_message(f'<table><tr><td><a href="https://www.ebay.com/itm/1234567890{i:02d}">{head}</a><br>$1,200.00</td></tr>'
               '</table>', sender=EBAY, to=FORWARDER) for i, head in enumerate(_TO_BOB)),
    *(_message("<table><tr><td>" + _PHOTO.format(f"2234567890{i:02d}") + f"<br><b>{head}</b><br>$1,200.00</td></tr></table>",
               sender=EBAY, to=FORWARDER) for i, head in enumerate(_TO_BOB)),
    # the name only in the address's local part
    *(_message(f'<table><tr><td><a href="https://www.ebay.com/itm/32345678900{i}">{head}</a><br>$1,200.00</td></tr>'
               '</table>', sender=EBAY, to="bob.smith1957@gmail.com") for i, head in enumerate((
                   "Bob, a Harold Newton Highwaymen oil just listed", "Smith family pick: Harold Newton Highwaymen oil"))),
    # a nested forward whose inner To: is a bare address, the alert greeting her by a nickname
    _message('<div dir="ltr">fyi</div><div class="gmail_quote"><div class="gmail_attr">---------- Forwarded message ------'
             '---<br>From: Linda Example &lt;lj57@aol.com&gt;<br>To: Robert &lt;owner.personal@example.com&gt;</div><div>Love,'
             ' Mom</div><div class="gmail_quote"><div class="gmail_attr">---------- Forwarded message ---------<br>From: eBay '
             '&lt;ebay@ebay.com&gt;<br>To: lj57@aol.com</div><table><tr><td><a href="https://www.ebay.com/itm/523456789001">'
             'Jo, a Harold Newton Highwaymen oil just listed</a><br>$1,200.00</td></tr></table></div></div>'),
])
def test_titles_written_to_someone_are_never_published_even_without_their_name_in_the_headers(raw):
    items, _ = _published(raw, forwarders=(FORWARDER,))
    for item in items:
        title = item["title"].lower()
        assert not any(word in title for word in ("bob", "smith", "jo,", "ocala")), item["title"]


def test_the_words_of_an_address_local_part_are_on_the_stop_list():
    stop = alert_formats.StopList([("", "bob.smith1957@gmail.com"), ("", "newton.fan@example.com")])
    assert stop("Smith family pick") and stop("Hi BOB") and stop("bob.smith1957")
    assert not stop("Harold Newton Highwaymen Oil")  # an artist's name in a local part is not the reader's


@pytest.mark.parametrize("title", [
    "Harold Newton Highwaymen Oil", "HIGHWAYMEN PAINTING BY JAMES GIBSON", "Robert Butler Highwaymen Oil, Indian River",
    "Newton, Harold - Florida Highwaymen beach", "Fish Camp At Dusk - Florida Highwaymen", "Royal Poinciana Tree, Highwaymen",
    "Original Highwaymen painting, signed", "Highwaymen painting - Vero Beach", "Florida Highwaymen: Harold Newton sunset",
    "Lot 45: Harold Newton", "Mary Ann Carroll Highwaymen oil, 24x36", "Just Listed: Al Black Highwaymen",
    "Gorgeous! Harold Newton original", "Vintage Florida Highwaymen Al Black Sunset 1960s"])
def test_titles_about_the_painting_are_still_titles(title):
    assert alert_formats._title_ok(title)


@pytest.mark.parametrize("line", ["Pickup at: Grandma Jo Ocala, FL", "Located in Bob Smith Ocala, FL", "Location: Home, FL",
                                  "Location: Ocala Area, FL", "Location: My Place, FL"])
def test_a_labelled_place_must_be_a_real_town(line):
    html = (f'<div><p><a href="https://www.liveauctioneers.com/item/245550001">Alfred Hair Highwaymen Beach Scene</a></p>'
            f'<p>Est. $2,000 - $3,000</p><p>{line}</p></div>')
    (item,), _ = alert_formats.parse_message(_message(html, sender=LA, to="Linda Example <linda@example.com>"), (), TODAY)
    assert (item["town"], item["state"]) == ("", "")
    assert alert_formats.place_only("Port St. Lucie, FL") == ("Port St. Lucie", "fl")


def test_forwarded_alerts_are_never_opened_even_from_a_listed_forwarder():
    # a forward mixes a family member's own notes with the alert; only mail straight from a site is read
    gmail = FakeGmail({1: eml("forwarded_invaluable.eml"), 2: eml("craigslist_alert.eml")})
    items, stats = alerts.sweep(ctx(), connect=lambda: gmail)
    assert 1 not in gmail.body_uids and "forwarded" not in stats["by_sender"]
    assert {item["source"] for item in items} == {"craigslist"}


@pytest.mark.parametrize("title", [
    "Highwaymen near Ocala 34470", "highwaymen - Ocala, FL 34470-1234", "Harold Newton Highwaymen Oil (saved by Robert)",
    "Harold Newton Highwaymen Oil via Robert", "Harold Newton Highwaymen Oil matches Robert's search",
    "Harold Newton Highwaymen Oil for Robert & Linda", "Robert Example recommends Harold Newton Highwaymen Oil",
])
def test_a_title_holding_a_zip_code_or_crediting_a_person_is_never_published(title):
    html = (f'<html><body><table><tr><td><a href="https://www.ebay.com/itm/223456789077">{title}</a><br>$1,200.00'
            '</td></tr></table></body></html>')
    published, _ = _published(_message(html, sender=EBAY), ())
    assert all(title not in item.get("title", "") for item in published)


@pytest.mark.parametrize("title", ["Harold Newton Highwaymen Oil Painting 24x36", "Lot 123: Alfred Hair Beach Scene $12,500",
                                   "Sam Newton Florida Landscape 1965"])
def test_ordinary_painting_titles_still_pass(title):
    assert alert_formats._title_ok(alert_formats._clean_title(title))


def test_shopgoodwill_item_links_are_read_and_rebuilt():
    assert alert_formats.resolve("https://shopgoodwill.com/item/223344556?utm_source=x&uid=robex") == {
        "source": "shopgoodwill", "id": "shopgoodwill:223344556", "url": "https://shopgoodwill.com/item/223344556"}
    assert alert_formats.allowed_sender("ShopGoodwill <noreply@shopgoodwill.com>") == "shopgoodwill"


# -- regressions: the fifth privacy review ------------------------------------------------------------
_CARD = ('<html><body><table><tr><td><a href="https://www.ebay.com/itm/{0}">Harold Newton Highwaymen Oil</a><br>$1,200.00'
         '</td></tr></table></body></html>')
_GOOGLE = "mx.google.com; dkim=pass header.i=@{0}; spf=pass smtp.mailfrom=bounce@{0}; dmarc=pass (p=REJECT) header.from={0}"


def _signed(html, sender=EBAY, results=(_GOOGLE.format("ebay.com"),), froms=None):
    """A message whose Authentication-Results headers are `results`, topmost first."""
    message = email.message.EmailMessage()
    message["From"], message["To"], message["Subject"] = (froms or [sender])[0], ENV["GMAIL_USER"], "alert"
    for value in results:
        message["Authentication-Results"] = value
    message.set_content(html, subtype="html")
    extra = "".join(f"From: {value}\n" for value in (froms or [])[1:]).encode()  # the email package allows one From
    return bytes(message).replace(b"To:", extra + b"To:", 1)


def test_mail_is_opened_only_when_gmail_says_dmarc_passed_for_the_from_domain():
    gmail = FakeGmail({
        1: _signed(_CARD.format(223456789101)),  # the only good one
        2: _signed(_CARD.format(223456789102), results=()),  # no Authentication-Results at all (an IMAP import)
        3: _signed(_CARD.format(223456789103), results=("mx.google.com; dkim=pass header.i=@ebay.com",)),
        4: _signed(_CARD.format(223456789104), results=("mx.google.com; dmarc=none header.from=ebay.com",)),
        5: _signed(_CARD.format(223456789105), results=(_GOOGLE.format("evil.example"),)),  # a pass for another domain
        6: _signed(_CARD.format(223456789106), results=("evil.example; dmarc=pass header.from=ebay.com",)),
        # the sender's own header below Gmail's: only Gmail's (the topmost) counts
        7: _signed(_CARD.format(223456789107), results=("mx.google.com; dkim=none", _GOOGLE.format("ebay.com"))),
        8: _signed(_CARD.format(223456789108), froms=[EBAY, "Bob <bob@evil.example>"]),  # two From headers
        9: _signed(_CARD.format(223456789109), results=("mx.google.com; dmarc=fail (p=REJECT) header.from=ebay.com",)),
    })
    items, stats = alerts.sweep(ctx(), connect=lambda: gmail)
    assert gmail.body_uids == [1] and [item["id"] for item in items] == ["ebay:223456789101"]
    assert (stats["unverified"], stats["forged"]) == (7, 1)
    assert alert_formats.dmarc_verified("eBay <ebay@ebay.com>", [_GOOGLE.format("ebay.com")])
    assert not alert_formats.dmarc_verified("eBay <ebay@reply.ebay.com>", [_GOOGLE.format("ebay.com")])


def test_two_from_headers_are_never_parsed():
    raw = _signed(_CARD.format(223456789110), froms=[EBAY, "Bob <bob@evil.example>"])
    assert alert_formats.parse_message(raw, (), TODAY) == ([], None)


@pytest.mark.parametrize("sender, names, not_names", [
    # a person's address on a site's domain: address, local part, words and display name are all stop-listed
    ("Jane Doe <jane.doe@ebay.com>", ["Jane", "doe", "jane.doe", "jane.doe@ebay.com"], []),
    ("<jane.doe@ebay.com>", ["jane", "Doe", "jane.doe"], []),
    ("eBay Member <bob_smith1957@members.ebay.com>", ["bob", "smith", "bob_smith1957", "Member"], []),
    # a relay's random local part is a machine's, but the display name on it is a person's
    ("Jane Doe <ab12cd34ef@reply.craigslist.org>", ["Jane", "Jane Doe", "doe"], ["ab12cd34ef"]),
    # an automated mailbox with a person's name on it
    ("Robert Example <ebay@ebay.com>", ["Robert", "Example"], []),
    ("Bob <noreply@liveauctioneers.com>", ["Bob"], []),
    # the site itself names no one
    ("eBay <ebay@ebay.com>", [], ["eBay", "ebay"]),
    ("craigslist <robot@craigslist.org>", [], ["craigslist", "robot"]),
    ("LiveAuctioneers <noreply@email.liveauctioneers.com>", [], ["LiveAuctioneers", "noreply"]),
    ("HiBid <notifications@hibid.com>", [], ["HiBid"]),
    ("ShopGoodwill <alerts@shopgoodwill.com>", [], ["ShopGoodwill"]),
])
def test_people_on_a_sites_own_domain_are_on_the_stop_list(sender, names, not_names):
    message = email.message_from_bytes(_signed("<p>x</p>", sender=sender), policy=email.policy.default)
    stop = alert_formats.stop_list(message, [], ())
    for name in names:
        assert stop(f"Harold Newton oil {name}"), name
    for name in not_names:
        assert not stop(f"Harold Newton oil {name}"), name


@pytest.mark.parametrize("header", ["To", "Cc", "Reply-To"])
def test_a_person_in_to_cc_or_reply_to_on_a_site_domain_is_stop_listed(header):
    message = email.message.EmailMessage()
    message["From"], message[header] = EBAY, "Linda Smith <linda.smith@ebay.com>"
    message.set_content("x")
    stop = alert_formats.stop_list(email.message_from_bytes(bytes(message), policy=email.policy.default), [], ())
    assert stop("Linda's Highwaymen") and stop("smith") and stop("linda.smith")


@pytest.mark.parametrize("sender", ["Jane Doe <jane.doe@ebay.com>", "Jane Doe <ab12cd34ef@reply.craigslist.org>",
                                    "<3f2a1b9c8d7e4f60a1b2c3d4e5f60718@sale.craigslist.org>"])
def test_mail_from_a_person_writing_through_a_site_is_never_opened(sender):
    text = "My Highwaymen painting from my late husband Tom https://treasure.craigslist.org/art/d/x/7801234567.html\n"
    domain = sender.rsplit("@", 1)[1].strip(">")
    raw = _message(text=text, sender=sender)
    assert alert_formats.parse_message(raw, (), TODAY) == ([], None)
    signed = raw.replace(b"From:", f"Authentication-Results: {_GOOGLE.format(domain)}\nFrom:".encode(), 1)
    gmail = FakeGmail({1: signed})
    items, stats = alerts.sweep(ctx(), connect=lambda: gmail)
    assert items == [] and gmail.body_uids == [] and stats["ignored"] == 1


def test_the_sites_robots_are_not_people():
    for sender in (EBAY, "craigslist <robot@craigslist.org>", LA, "Invaluable <alerts@invaluable.com>",
                   "HiBid <noreply@hibid.com>", "eBay <ebay@reply.ebay.com>", "<bounce-12ab@ebay.com>"):
        assert not alert_formats.from_a_person(sender), sender


_IMG = '<img src="https://i.ebayimg.com/images/g/AbCAAOSwx1AbCdEf/s-l225.jpg" alt="{0}">'


@pytest.mark.parametrize("html", [
    # the saved search's name typed by the owner, as a heading above, beside or below a photo-only link
    f'<div><h2>highwaymen near my house on Elm St</h2><a href="https://www.ebay.com/itm/226512345678">{_IMG.format("")}</a>'
    '<p>$400.00</p></div>',
    f'<div><p>"highwaymen near Robert\'s house"</p><a href="https://www.ebay.com/itm/226512345678">{_IMG.format("")}</a>'
    '<p>$400.00</p></div>',
    f'<table><tr><td><a href="https://www.ebay.com/itm/226512345678">{_IMG.format("")}</a></td></tr><tr><td>highwaymen for '
    'my den</td></tr><tr><td>$400.00</td></tr></table>',
    # a member's message typed next to a photo link, or to a link whose words are its own URL
    '<p>New message from: bob_smith1957 (152)</p><table><tr><td><p>I also have this Highwaymen painting my aunt Mary bought'
    f'</p><a href="https://www.ebay.com/itm/226512345678">{_IMG.format("")}</a><p>$400.00</p></td></tr></table>',
    '<div><p>Highwaymen painting I can deliver, cash only</p><p><a href="https://www.ebay.com/itm/226512345678">'
    'https://www.ebay.com/itm/226512345678</a></p><p>$400.00</p></div>',
    # a photo's alt text outside the link
    f'<div><a href="https://www.ebay.com/itm/226512345678">{_IMG.format("")}</a>{_IMG.format("Highwaymen for the den")}'
    '<p>$400.00</p></div>',
])
def test_a_link_with_no_words_or_alt_text_of_its_own_gives_no_item(html):
    assert _published(_message(f"<html><body>{html}</body></html>", sender=EBAY), ())[0] == []


def test_a_photo_links_own_alt_text_is_its_title():
    html = (f'<div><p>highwaymen near my house</p><a href="https://www.ebay.com/itm/226512345678">'
            f'{_IMG.format("Al Black Highwaymen Painting")}</a><p>$400.00</p></div>')
    (item,), _ = _published(_message(f"<html><body>{html}</body></html>", sender=EBAY), ())
    assert (item["title"], item["price"]) == ("Al Black Highwaymen Painting", 400)


@pytest.mark.parametrize("title", [
    "Highwaymen painting call 7725551234", "Highwaymen painting text 772 555 1234", "Highwaymen painting (772)555-1234",
    "Highwaymen painting pickup at 1234 Elm St", "Highwaymen painting - 1234 SE Elm Street Stuart",
    "Highwaymen painting email bob dot smith at gmail dot com", "Highwaymen painting bobsmith(at)gmail.com",
])
def test_a_sellers_contact_details_never_reach_a_published_alert_title(title):
    craigslist = (f'<html><body><p><a href="https://treasure.craigslist.org/art/d/stuart-x/7801234567.html">{title}</a> '
                  '$400 (Stuart)</p></body></html>')
    lot = (f'<html><body><div><a href="https://www.liveauctioneers.com/item/245550009_x">{title}</a><p>Est. $400 - $600'
           '</p></div></body></html>')
    plain = f"{title} - $400 (Stuart) https://treasure.craigslist.org/art/d/stuart-x/7801234567.html\n"
    for raw in (_message(craigslist, sender="craigslist <robot@craigslist.org>"), _message(lot, sender=LA),
                _message(text=plain, sender="craigslist <robot@craigslist.org>")):
        kept, _ = sort_finds(alert_formats.parse_message(raw, (), TODAY)[0])
        for item in kept:
            assert not alert_formats.scrub.has_contact(item["title"]), item["title"]
            for leak in ("555", "1234", "elm", "gmail", "five"):
                assert leak not in item["title"].lower(), item["title"]


@pytest.mark.parametrize("error", [
    "bad pw YWJjZCBlZmdoIGlqa2wgbW5vcA==",  # base64 of the password as given
    "pw " + base64.b64encode(b"abcdefghijklmnop").decode(),
    "pw " + base64.urlsafe_b64encode(b"ABCD-EFGH-IJKL-MNOP").decode(),
    "AUTH PLAIN " + base64.b64encode(b"\0highwaymen.finder@example.com\0abcd efgh ijkl mnop").decode(),
    "AUTH PLAIN " + base64.b64encode(b"\0highwaymen.finder@example.com\0abcdefghijklmnop").decode(),
    "XOAUTH2 " + base64.b64encode(b"user=highwaymen.finder@example.com\x01auth=Bearer x\x01\x01").decode(),
    "user " + base64.b64encode(b"highwaymen.finder").decode(),
])
def test_base64_forms_of_the_password_and_address_are_scrubbed_from_notes(error):
    note = alerts._scrub(error, ENV["GMAIL_APP_PASSWORD"], ENV["GMAIL_USER"], FORWARDER)
    secret = error.split()[-1]
    assert note.endswith("***") and secret.rstrip("=")[:12] not in note and secret[-12:].rstrip("=") not in note


def test_a_refused_logins_note_keeps_only_gmails_response_code():
    for error, said in (("[AUTHENTICATIONFAILED] Invalid credentials for Robert Example (Failure)", "[AUTHENTICATIONFAILED]"),
                        ("Web login required: Robert Example YWJjZCBlZmdoIGlqa2wgbW5vcA==", "nothing more")):
        items, stats = alerts.sweep(ctx(), connect=lambda: FakeGmail({}, login_error=error))
        assert stats["note"].endswith("Gmail said: " + said) and "Robert" not in stats["note"]


# -- regressions: the sixth privacy review ------------------------------------------------------------
_BONANZA_CARD = ('<html><body><a href="https://www.bonanza.com/listings/123456789">Harold Newton painting from my mother\'s house'
                 '</a> $500</body></html>')


@pytest.mark.parametrize("results", [
    # "dmarc=pass" in an envelope address or a comment the sender controls, beside Gmail's own dmarc=none
    "mx.google.com; spf=pass smtp.mailfrom=dmarc=pass.header.from=bonanza.com@attacker.example; dmarc=none header.from=bonanza.com",
    "mx.google.com; spf=pass (dmarc=pass header.from=bonanza.com) smtp.mailfrom=x@attacker.example",
    'mx.google.com; spf=pass smtp.mailfrom="x;dmarc=pass header.from=bonanza.com"@attacker.example',
    "mx.google.com; dkim=pass header.s=dmarc=pass header.i=@attacker.example; arc=pass (i=1 dmarc=pass fromdomain=bonanza.com)",
    # two dmarc clauses: not Gmail's own verdict
    "mx.google.com; dmarc=pass header.from=bonanza.com; dmarc=none header.from=bonanza.com",
])
def test_dmarc_pass_counts_only_as_gmails_own_dmarc_clause(results):
    sender = "Bonanza <noreply@bonanza.com>"
    gmail = FakeGmail({1: _signed(_BONANZA_CARD, sender=sender, results=(results,))})
    items, stats = alerts.sweep(ctx(), connect=lambda: gmail)
    assert items == [] and gmail.body_uids == [] and stats["unverified"] == 1
    assert alert_formats.dmarc_verified(sender, ["mx.google.com; dmarc=pass (p=NONE sp=NONE) header.from=bonanza.com"])


@pytest.mark.parametrize("sender", [
    "<sale-5ub4d-6789012345@craigslist.org>", "<4kj9x2mn7p@reply.craigslist.org>", "<reply-jane.doe@craigslist.org>",
    "eBay <jane.doe@ebay.com>", "<jane.doe@liveauctioneers.com>", "LiveAuctioneers <jane@liveauctioneers.com>",
    "Craigslist Reply <xyzzy-qwerty@reply.craigslist.org>", "<info.jane.doe@hibid.com>",
])
def test_any_site_address_that_is_no_known_machine_mailbox_is_a_person_and_never_opened(sender):
    text = "Harold Newton my late husband's painting https://treasure.craigslist.org/art/d/x/7801234567.html\n"
    domain = sender.rsplit("@", 1)[1].strip(">")
    raw = _message(text=text, sender=sender)
    assert alert_formats.from_a_person(sender) and alert_formats.parse_message(raw, (), TODAY) == ([], None)
    signed = raw.replace(b"From:", f"Authentication-Results: {_GOOGLE.format(domain)}\nFrom:".encode(), 1)
    gmail = FakeGmail({1: signed})
    items, stats = alerts.sweep(ctx(), connect=lambda: gmail)
    assert items == [] and gmail.body_uids == [] and stats["ignored"] == 1


@pytest.mark.parametrize("address, names", [
    ("info.jane.doe@liveauctioneers.com", ["jane", "info.jane.doe"]), ("support-bob-smith@hibid.com", ["bob", "smith"]),
    ("ebay.jsmith1957@ebay.com", ["jsmith1957"]), ("reply+jane.doe@ebay.com", ["jane", "doe"]),
    ("news_robert@chairish.com", ["robert"]), ("noreply-janedoe@craigslist.org", ["janedoe", "noreply-janedoe"]),
])
def test_a_machine_mailboxs_name_with_a_persons_name_tagged_on_is_a_person(address, names):
    assert not alert_formats.automated_mailbox(address) and alert_formats.from_a_person(f"<{address}>")
    stop = alert_formats.StopList([("", address)])
    for name in names:
        assert stop(f"Harold Newton oil {name}"), name
    for machine in ("noreply@ebay.com", "bounce-12ab34@ebay.com", "reply+3f2a1b9c@ebay.com", "robot@craigslist.org", "alerts2@hibid.com"):
        assert alert_formats.automated_mailbox(machine), machine


@pytest.mark.parametrize("title", [
    "Highwaymen painting 1234 A1A Jensen", "Highwaymen painting call7725551234", "Highwaymen painting 1234 ocean way",
    "Highwaymen painting 1234 Seabranch Trace", "Highwaymen painting bob(@)gmail.com", "Highwaymen painting Stuart FL34994",
    "Highwaymen painting 1234 US 1",
])
def test_more_forms_of_a_sellers_contact_details_never_reach_a_published_alert_title(title):
    craigslist_html = (f'<html><body><p><a href="https://treasure.craigslist.org/art/d/stuart-x/7801234567.html">{title}</a> '
                       '$400 (Stuart)</p></body></html>')
    plain = f"{title} - $400 (Stuart) https://treasure.craigslist.org/art/d/stuart-x/7801234567.html\n"
    for raw in (_message(craigslist_html, sender="craigslist <robot@craigslist.org>"),
                _message(text=plain, sender="craigslist <robot@craigslist.org>")):
        kept, _ = sort_finds(alert_formats.parse_message(raw, (), TODAY)[0])
        for item in kept:
            assert not alert_formats.scrub.has_contact(item["title"]), item["title"]
            for leak in ("555", "1234", "gmail", "34994", "a1a", "ocean way", "seabranch"):
                assert leak not in item["title"].lower(), item["title"]


@pytest.mark.parametrize("title", ["Harold Newton 1962 Moonlight St Lucie River", "Highwaymen 1960 Indian River St Lucie"])
def test_a_saints_name_after_a_year_is_no_street_in_an_alert_title(title):
    html = (f'<html><body><p><a href="https://treasure.craigslist.org/art/d/stuart-x/7801234567.html">{title}</a> '
            '$400 (Stuart)</p></body></html>')
    kept, _ = sort_finds(alert_formats.parse_message(_message(html, sender="craigslist <robot@craigslist.org>"), (), TODAY)[0])
    assert [item["title"] for item in kept] == [title]


def test_mail_from_an_unknown_mailbox_at_a_site_is_skipped_and_named_by_site_only():
    raw = eml("craigslist_alert.eml").replace(b"robot@craigslist.org", b"jane.doe@craigslist.org")
    gmail = FakeGmail({1: raw})
    items, stats = alerts.sweep(ctx(), connect=lambda: gmail)
    assert items == [] and gmail.body_uids == [] and stats["skipped_by_site"] == {"craigslist": 1}
    assert "craigslist" in stats["note"] and "jane" not in repr(stats)
