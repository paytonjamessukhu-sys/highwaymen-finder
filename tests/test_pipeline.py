import pathlib

from finder import notify
from finder.briefing import briefing
from finder.run import sort_finds
from finder.sources import craigslist
from finder.store import merge
from finder.value import estimate

FIXTURES = pathlib.Path(__file__).parent / "fixtures"


def _search():
    return craigslist.parse_search((FIXTURES / "craigslist_search.html").read_text(errors="replace"))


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
    status = job.run("2026-12-08", env={}, fetch=lambda url: search if "/search/" in url else listing)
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
                     "eBay is waiting to be set up."]


def test_briefing_quiet_day():
    assert briefing([], {"craigslist": {"state": "failed"}}, "2026-12-09") == [
        "Nothing new today.", "Craigslist could not be reached today."]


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


# --- lanes ---

class Lane:
    def __init__(self, name, items=(), state="online", confirms=True, crash=False):
        self.NAME, self.LABEL, self.CONFIRMS_ABSENCE = name, name, confirms
        self.items, self.state, self.crash = list(items), state, crash

    def sweep(self, ctx):
        if self.crash:
            raise RuntimeError("bug")
        return [dict(item) for item in self.items], {"state": self.state, "read": len(self.items)}


def _raw(key, **extra):
    return dict({"id": key, "source": "ebay", "url": "u", "title": "Highwaymen Al Black oil", "price": 2000}, **extra)


def _run(tmp_path, monkeypatch, today, lanes, env=None):
    from finder import run as job
    monkeypatch.setattr(job, "DATA", tmp_path)
    return job.run(today, env=env or {}, fetch=lambda url: "", lanes=lanes)


def _stored(tmp_path):
    import json
    return {item["id"]: item for item in json.loads((tmp_path / "listings.json").read_text())["listings"]}


def test_one_listing_through_two_lanes_is_one_listing_with_both_lanes(tmp_path, monkeypatch):
    api = Lane("ebay", [_raw("ebay:1", town="", postal_code="349**", state="fl")])
    aggregator = Lane("floridahighwaymen", [_raw("ebay:1", image_url="pic", town="Stuart")])
    status = _run(tmp_path, monkeypatch, "2026-12-08", [api, aggregator])
    item = _stored(tmp_path)["ebay:1"]
    assert item["lanes"] == ["ebay", "floridahighwaymen"] and item["image_url"] == "pic" and item["town"] == "Stuart"
    assert status["counts"]["dupes"] == 1 and status["counts"]["read"] == 2


def test_a_new_lanes_stock_is_backlog_not_news(tmp_path, monkeypatch):
    status = _run(tmp_path, monkeypatch, "2026-12-08", [Lane("craigslist", [_raw("craigslist:1", source="craigslist")])])
    assert status["counts"]["new_today"] == 0 and "backlog" in _stored(tmp_path)["craigslist:1"]["flags"]
    assert status["lanes_started"] == {"craigslist": "2026-12-08"}
    lanes = [Lane("craigslist", [_raw("craigslist:1", source="craigslist"), _raw("craigslist:2", source="craigslist")]),
             Lane("chairish", [_raw("chairish:9", source="chairish")])]
    status = _run(tmp_path, monkeypatch, "2026-12-09", lanes)
    stored = _stored(tmp_path)
    assert "backlog" not in stored["craigslist:2"]["flags"] and "backlog" in stored["chairish:9"]["flags"]
    assert status["counts"]["new_today"] == 1
    assert any(line.startswith("Started reading Chairish: 1 already") for line in status["briefing"])


def test_a_crashing_lane_and_a_switched_off_lane_do_not_stop_the_others(tmp_path, monkeypatch):
    lanes = [Lane("chairish", crash=True), Lane("craigslist", [_raw("craigslist:1", source="craigslist")]),
             Lane("bonanza", [_raw("bonanza:1")])]
    status = _run(tmp_path, monkeypatch, "2026-12-08", lanes, env={"SOURCES_OFF": "bonanza"})
    assert status["sources"]["chairish"]["state"] == "failed" and "bug" in status["sources"]["chairish"]["note"]
    assert status["sources"]["bonanza"] == {"state": "off", "read": 0}
    assert set(_stored(tmp_path)) == {"craigslist:1"}


def test_a_lane_that_suddenly_finds_nothing_is_flagged_quiet(tmp_path, monkeypatch):
    full = [_raw(f"craigslist:{n}", source="craigslist") for n in range(5)]
    for day in ("2026-12-01", "2026-12-02", "2026-12-03"):
        _run(tmp_path, monkeypatch, day, [Lane("craigslist", full)])
    status = _run(tmp_path, monkeypatch, "2026-12-04", [Lane("craigslist", [])])
    assert status["sources"]["craigslist"]["state"] == "quiet"
    assert "Craigslist found nothing today, which is unusual." in status["briefing"]
    # and a quiet day does not count as a good read, so nothing is marked gone
    assert all(item["status"] == "live" for item in _stored(tmp_path).values())


def test_alert_only_listings_are_not_gone_the_next_day_but_expire(tmp_path, monkeypatch):
    alerts = Lane("alerts", [_raw("craigslist:7", source="craigslist")], confirms=False)
    _run(tmp_path, monkeypatch, "2026-12-01", [alerts, Lane("craigslist", [])])
    _run(tmp_path, monkeypatch, "2026-12-02", [Lane("alerts", [], confirms=False), Lane("craigslist", [])])
    assert _stored(tmp_path)["craigslist:7"]["status"] == "live"
    _run(tmp_path, monkeypatch, "2027-01-15", [Lane("alerts", [], confirms=False)])
    assert _stored(tmp_path)["craigslist:7"]["status"] == "gone"


def test_unknown_state_is_placed_by_zip_never_by_a_florida_namesake():
    from finder.run import place
    listing = {"town": "Jacksonville", "state": "", "postal_code": "285**"}  # Jacksonville, North Carolina
    place(listing)
    assert listing["geo"] == "area" and listing["lat"] > 34


class Remembering(Lane):
    def sweep(self, ctx):
        notes = ctx.notes(self.NAME)
        self.seen = dict(notes)
        notes["opened"] = sorted(set(notes.get("opened", [])) | {ctx.today})
        return super().sweep(ctx)


def test_a_lanes_notes_come_back_the_next_day(tmp_path, monkeypatch):
    lane = Remembering("chairish")
    _run(tmp_path, monkeypatch, "2026-12-08", [lane])
    assert lane.seen == {}
    _run(tmp_path, monkeypatch, "2026-12-09", [lane])
    assert lane.seen == {"opened": ["2026-12-08"]}


def test_a_lane_without_a_town_never_wipes_the_town_another_lane_gave():
    old = merge({}, [_raw("ebay:1", town="Ocala", state="fl", postal_code="344**")], "2026-12-08", set())
    item = _raw("ebay:1", town="", state="", postal_code="")
    stored = merge(old, [item], "2026-12-09", {"floridahighwaymen"})["ebay:1"]
    assert (stored["town"], stored["state"], stored["postal_code"]) == ("Ocala", "fl", "344**")


def test_a_lane_can_say_what_of_its_text_is_published():
    kept, _ = sort_finds([_raw("alert:1", body="Highwaymen Al Black oil. Forwarded by Jo Smith, 12 Elm St", snippet="")])
    assert kept[0]["snippet"] == ""


def test_a_lane_that_hides_its_text_keeps_it_hidden_when_merged(tmp_path, monkeypatch):
    plain = Lane("ebay", [_raw("ebay:5", body="")])
    private = Lane("alerts", [_raw("ebay:5", body="Highwaymen Al Black oil. Love, Mom, 12 Elm St", snippet="")], confirms=False)
    _run(tmp_path, monkeypatch, "2026-12-08", [plain, private])
    assert _stored(tmp_path)["ebay:5"]["snippet"] == ""


# --- market value and deals through the whole job ---

def _deal_lanes():
    import datetime
    ends = (datetime.datetime(2026, 12, 8, 11, 0, tzinfo=datetime.timezone.utc)
            + datetime.timedelta(hours=8)).isoformat()
    return [Lane("ebay", [
        _raw("ebay:10", title="Highwaymen Harold Newton oil", price=8000, state="fl", buying=["fixed"]),
        _raw("ebay:11", title="Highwaymen Harold Newton oil", price=3400, state="fl", town="Vero Beach",
             buying=["fixed", "best_offer"], original_price=4200, posted="2026-10-01"),
        _raw("ebay:12", title="Highwaymen Al Black oil", price=250, current_bid=250, bids=3, buying=["auction"],
             auction_ends=ends, state="fl"),
        _raw("ebay:13", title="Highwaymen Harold Newton giclee print", price=40, state="fl")])]


def _deal_run(tmp_path, monkeypatch, today, lanes, env=None):
    import datetime
    from finder import run as job
    monkeypatch.setattr(job, "DATA", tmp_path)
    now = datetime.datetime.fromisoformat(today + "T11:00:00+00:00")
    return job.run(today, env=env or {}, fetch=lambda url: "", lanes=lanes, now=now)


def test_the_job_values_listings_flags_deals_and_sorts_them_first(tmp_path, monkeypatch):
    import json
    status = _deal_run(tmp_path, monkeypatch, "2026-12-08", _deal_lanes())
    stored = _stored(tmp_path)
    cheap, auction, dear, poster = stored["ebay:11"], stored["ebay:12"], stored["ebay:10"], stored["ebay:13"]
    assert cheap["value"]["typical"] == 6950 and cheap["value"]["basis"] == "sales" and cheap["deal"] == 0.49
    assert {"under_market", "bargain", "markdown", "long_listed"} <= set(cheap["flags"])
    assert cheap["original_price"] == 4200 and cheap["buying"] == ["fixed", "best_offer"]
    assert auction["flags"].count("underbid") == 1 and "deal" not in auction and auction["bids"] == 3
    assert dear["deal"] == 1.15 and not {"under_market", "bargain"} & set(dear["flags"])
    assert "value" not in poster and "deal" not in poster
    order = [item["id"] for item in json.loads((tmp_path / "listings.json").read_text())["listings"]]
    assert order.index("ebay:11") < order.index("ebay:10") and order.index("ebay:12") < order.index("ebay:10")
    assert status["values"]["Harold Newton"]["typical"] == 6950 and status["values"]["Al Black"]["basis"] == "sales"
    assert status["briefing"][0] == "Harold Newton in Vero Beach at $3,400 — about half what they usually sell for ($6,950)."
    assert status["briefing"][1].startswith("Al Black auction ends today 2pm at $250; they usually bring $900")
    # nothing is news on a lane's first day, but the deals still send the email
    assert status["counts"]["new_today"] == 0 and status["emailed"] == "no credentials"


def test_a_standing_bargain_does_not_email_every_day_and_stale_markdowns_go(tmp_path, monkeypatch):
    import json as _json
    _deal_run(tmp_path, monkeypatch, "2026-12-08", _deal_lanes())
    lanes = _deal_lanes()
    lanes[0].items = [item for item in lanes[0].items if item["id"] != "ebay:12"]  # the auction ended
    for item in lanes[0].items:
        item.pop("original_price", None)  # the seller took the markdown off
    status = _deal_run(tmp_path, monkeypatch, "2026-12-09", lanes)
    cheap = _stored(tmp_path)["ebay:11"]
    assert "bargain" in cheap["flags"] and "markdown" not in cheap["flags"] and "original_price" not in cheap
    assert status["emailed"] == "nothing new"
    assert "underbid" not in _json.dumps(_stored(tmp_path)["ebay:12"]["flags"])


def test_a_listing_back_from_gone_is_told_in_the_briefing(tmp_path, monkeypatch):
    lane = [Lane("ebay", [_raw("ebay:20", title="Highwaymen Sam Newton oil", price=5000, town="Stuart", state="fl")])]
    _deal_run(tmp_path, monkeypatch, "2026-12-08", lane)
    _deal_run(tmp_path, monkeypatch, "2026-12-09", [Lane("ebay", [])])
    status = _deal_run(tmp_path, monkeypatch, "2026-12-10", lane)
    assert "The Sam Newton in Stuart that came down earlier is back up for sale at $5,000." in status["briefing"]
    status = _deal_run(tmp_path, monkeypatch, "2026-12-11", lane)
    assert not any("back up" in line for line in status["briefing"])


def test_email_with_deals_says_a_deal_is_not_a_valuation():
    deal = dict(_listing(), id="ebay:9", flags=["under_market"], deal=0.4)
    message = notify.build([], ["1 deal."], "finder@example.com", "dad@example.com", deals=[deal])
    plain = message.get_body(("plain",)).get_content()
    page = message.get_body(("html",)).get_content()
    assert "isn't a value for the painting itself" in plain
    assert "a value for the painting itself" in page
    # no deals, no caveat
    quiet = notify.build([_listing()], ["1 new."], "finder@example.com", "dad@example.com")
    assert "value for the painting" not in quiet.get_body(("plain",)).get_content()
