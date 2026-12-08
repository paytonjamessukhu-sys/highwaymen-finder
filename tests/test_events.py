"""Highwaymen events lane, against the events calendar and the Fort Pierce festival page saved on 2026-12-08."""
import datetime
import pathlib

from finder import geo
from finder.classify import classify
from finder.fetch import Blocked, NotAllowed
from finder.run import sort_finds
from finder.sources import Context, events

FIXTURES = pathlib.Path(__file__).parent / "fixtures" / "events"
CALENDAR = (FIXTURES / "fhp_events.html").read_text(errors="replace")
FESTIVAL = (FIXTURES / "fortpierce_hhtf.html").read_text(errors="replace")
TUESDAY, MONDAY = "2026-12-08", "2026-12-14"


def _date(text):
    return datetime.date.fromisoformat(text)


def _site(calendar=CALENDAR, festival=FESTIVAL):
    asked = []

    def fetch(url):
        asked.append(url)
        if url == events.PAGE:
            return calendar
        if url == events.FESTIVAL_URL:
            return festival
        raise AssertionError(f"unexpected request {url}")
    return fetch, asked


def _ctx(fetch, today=TUESDAY, old=None):
    return Context(fetch=fetch, env={}, today=today, old=old or {})


def _stored_festival(date="2027-02-20"):
    item = events.festival_item({"edition": 10, "title": "10th Annual Highwaymen Heritage Trail Art Show & Festival",
                                 "date": _date(date), "when": "Saturday", "venue": "", "address": "", "sale": ""})
    item.pop("body"), item.pop("query_kind"), item.pop("kind")
    return {item["id"]: dict(item, snippet="Festival. Highwaymen artists selling their work.", status="live")}


# -- the calendar page ------------------------------------------------------------------------------
def test_upcoming_events_are_parsed_with_dates_towns_kinds_and_links():
    items, dropped = events.parse_events(CALENDAR, _date(TUESDAY))
    assert len(items) == 8 and dropped == {"past": 0, "elsewhere": 0, "undated": 0, "untitled": 0}
    by_title = {item["title"]: item for item in items}
    manor = by_title["Highwaymen Holidays 2026 auction"]
    assert (manor["event_date"], manor["town"], manor["state"], manor["kind"]) == ("2026-12-12", "Vero Beach", "fl", "Auction")
    assert manor["url"] == "https://www.liveauctioneers.com/catalog/439804_highwaymen-holidays-2026/"
    assert manor["seller"] == "Manor Auctions" and manor["price"] is None and manor["flags"] == ["event"]
    assert manor["source"] == "events" and manor["query_kind"] == "direct" and manor["id"].startswith("event:")
    assert manor["body"].startswith("Auction. Dec. 12, 2026, 1 p.m. Manor Auctions, Vero Beach, FL.")
    film = by_title["Film premiere: Sunrise City – The Florida Highwaymen Legacy"]
    assert (film["event_date"], film["town"], film["kind"], film["seller"]) == ("2026-12-28", "Fort Pierce", "Event",
                                                                                 "Sunrise Theatre")
    # a range starts on its first day and takes the year written after the second
    outsiders = by_title["Florida Outsiders: Reframing the Highwaymen"]
    assert (outsiders["event_date"], outsiders["kind"], outsiders["seller"]) == ("2027-01-08", "Exhibition",
                                                                                 "A.E. Backus Museum & Gallery")
    assert by_title["Highwaymen Weekend at the Backus Museum"]["event_date"] == "2027-02-12"
    talks = [item for item in items if item["kind"] == "Talk"]
    assert [(t["event_date"], t["town"]) for t in talks] == [("2026-12-08", "Jupiter"), ("2027-03-09", "Boca Raton")]
    assert len({t["id"] for t in talks}) == 2  # same title, different links and days
    # "On view through August 2027" is already open: no start date, kept
    sarasota = by_title["Florida Highwaymen Exhibit at the One Stop Shop"]
    assert sarasota["event_date"] is None and sarasota["town"] == "Sarasota"
    assert sarasota["seller"] is None  # "City of Sarasota ...": a city office, not a business
    # every town is one the offline Census list places, in Florida
    assert all(item["state"] == "fl" and geo.find_town(item["town"], "fl") for item in items)
    assert all(item["url"].startswith("https://") for item in items)


def test_every_event_survives_classification():
    items, _ = events.parse_events(CALENDAR, _date(TUESDAY))
    for item in items:
        assert classify(item["title"], item["body"], item["query_kind"])["group"] != "junk", item["title"]
    kept, tossed = sort_finds(items)
    assert tossed == 0 and all("event" in item["flags"] for item in kept)
    assert not any("body" in item or "query_kind" in item for item in kept)


def test_a_card_without_the_word_highwaymen_is_marked_in_its_body():
    plain = CALENDAR.replace("Highwaymen Holidays 2026 auction", "Holiday auction").replace(
        "including Highwaymen paintings", "including paintings")
    items, _ = events.parse_events(plain, _date(TUESDAY))
    holiday = next(item for item in items if item["title"] == "Holiday auction")
    assert holiday["body"].startswith("Highwaymen event: Auction.")
    assert classify(holiday["title"], holiday["body"])["group"] != "junk"


def test_ids_are_stable_from_day_to_day():
    first = {item["title"]: item["id"] for item in events.parse_events(CALENDAR, _date("2026-12-08"))[0]}
    later = {item["title"]: item["id"] for item in events.parse_events(CALENDAR, _date("2026-12-20"))[0]}
    assert later and all(first[title] == later[title] for title in later)


def test_past_events_are_dropped_as_the_days_go_by():
    titles = lambda today: {item["title"] for item in events.parse_events(CALENDAR, _date(today))[0]}
    assert "The Art of A.E. Backus and Florida's Highwaymen: Idyllic Images and the Florida Dream" in titles("2026-12-08")
    on_9th = titles("2026-12-09")
    assert len(on_9th) == 7 and "Highwaymen Holidays 2026 auction" in on_9th
    assert "Highwaymen Holidays 2026 auction" not in titles("2026-12-13")
    items, dropped = events.parse_events(CALENDAR, _date("2027-01-20"))
    by_title = {item["title"]: item for item in items}
    # an exhibition that opened Jan. 8 and runs to Feb. 28 is still on: kept, with its opening day
    assert by_title["Florida Outsiders: Reframing the Highwaymen"]["event_date"] == "2027-01-08"
    assert "Florida Outsiders opening reception" not in by_title and dropped["past"] == 4
    assert set(by_title) == {"Florida Highwaymen Exhibit at the One Stop Shop", "Florida Outsiders: Reframing the Highwaymen",
                             "Highwaymen Weekend at the Backus Museum",
                             "The Art of A.E. Backus and Florida's Highwaymen: Idyllic Images and the Florida Dream"}
    # once August 2027 is over, even the Sarasota exhibit is gone
    assert events.parse_events(CALENDAR, _date("2027-09-01"))[0] == []


def test_the_past_events_section_is_never_read():
    titles = [item["title"] for item in events.parse_events(CALENDAR, _date("2025-01-01"))[0]]
    assert "Deck the Walls: Florida Highwaymen auction" not in titles and len(titles) == 8


def test_when_text_forms():
    today = _date("2026-12-08")
    d = datetime.date
    assert events.parse_when("Dec. 12, 2026, 1 p.m.", today) == (d(2026, 12, 12), d(2026, 12, 12))
    assert events.parse_when("Jan. 8 to Feb. 28, 2027, Wed. to Sat., 10 a.m.", today) == (d(2027, 1, 8), d(2027, 2, 28))
    assert events.parse_when("Sept. 9, 2025 to Jan. 4, 2026", today) == (d(2025, 9, 9), d(2026, 1, 4))
    assert events.parse_when("Dec. 30 to Jan. 2, 2027", today) == (d(2026, 12, 30), d(2027, 1, 2))
    assert events.parse_when("On view through August 2027, Mon. to Fri.", today) == (None, d(2027, 8, 31))
    assert events.parse_when("March 9, 2027, 3 to 4:30 p.m.", today) == (d(2027, 3, 9), d(2027, 3, 9))
    assert events.parse_when("Jan. 10, 10 a.m.", today) == (d(2027, 1, 10), d(2027, 1, 10))  # no year: next one
    assert events.parse_when("Regular museum hours", today) == (None, None)


def test_compact_ranges_keep_their_end_day_and_year():
    today, d = _date("2026-12-08"), datetime.date
    for when in ("Feb. 12-14, 2027", "Feb. 12–14, 2027", "Feb. 12 - 14, 2027", "Feb. 12 and 14, 2027",
                 "Feb. 12-14, 2027, Regular museum hours", "February 12th–14th, 2027"):
        assert events.parse_when(when, today) == (d(2027, 2, 12), d(2027, 2, 14)), when
    assert events.parse_when("Dec. 30-31, 2027", today) == (d(2027, 12, 30), d(2027, 12, 31))
    assert events.parse_when("Feb. 12-14", today) == (d(2027, 2, 12), d(2027, 2, 14))  # no year: next one
    # times of day are not ranges of days
    assert events.parse_when("Jan. 15, 2027, 6 to 8 p.m.", today) == (d(2027, 1, 15), d(2027, 1, 15))
    assert events.parse_when("Jan. 15 to 4 p.m., 2027", today)[1] == d(2027, 1, 15)
    assert events.parse_when("Jan. 15, 10 to 12 noon, 2027", today)[1] == d(2027, 1, 15)


def test_a_compact_range_is_kept_through_its_last_day_and_never_comes_back():
    for dash in ("-", "–", " and "):
        calendar = CALENDAR.replace("Feb. 12 to Feb. 14, 2027", f"Feb. 12{dash}14, 2027")
        titles = lambda today: {item["title"]: item for item in events.parse_events(calendar, _date(today))[0]}
        weekend = titles("2027-02-13").get("Highwaymen Weekend at the Backus Museum")
        assert weekend and weekend["event_date"] == "2027-02-12", dash
        assert weekend["id"] == titles(TUESDAY)["Highwaymen Weekend at the Backus Museum"]["id"]
        for later in ("2027-02-15", "2027-04-20", "2027-06-01", "2027-12-01"):
            assert "Highwaymen Weekend at the Backus Museum" not in titles(later), (dash, later)


def test_postponed_rain_date_and_ongoing_when_texts():
    today, d = _date("2026-12-08"), datetime.date
    assert events.parse_when("Dec. 5, 2026 (postponed to Jan. 9, 2027)", today) == (d(2027, 1, 9), d(2027, 1, 9))
    assert events.parse_when("Dec. 5, 2026, rescheduled for Jan. 9, 2027, 1 p.m.", today) == (d(2027, 1, 9),
                                                                                             d(2027, 1, 9))
    assert events.parse_when("Dec. 12, 2026; rain date Dec. 19, 2026", today) == (d(2026, 12, 12), d(2026, 12, 12))
    assert events.parse_when("Now through March 1, 2027", today) == (None, d(2027, 3, 1))
    assert events.parse_when("Ongoing through March 1, 2027, Tue. to Sun.", today) == (None, d(2027, 3, 1))
    calendar = CALENDAR.replace("Dec. 12, 2026, 1 p.m.", "Dec. 5, 2026 (postponed to Jan. 9, 2027), 1 p.m.")
    by_title = {item["title"]: item for item in events.parse_events(calendar, _date(TUESDAY))[0]}
    assert by_title["Highwaymen Holidays 2026 auction"]["event_date"] == "2027-01-09"
    calendar = CALENDAR.replace("On view through August 2027", "Now through August 2027")
    by_title = {item["title"]: item for item in events.parse_events(calendar, _date("2027-08-20"))[0]}
    assert by_title["Florida Highwaymen Exhibit at the One Stop Shop"]["event_date"] is None


def test_where_text_with_a_zip_code():
    assert events.parse_where("Telfair Museums, 121 Barnard St., Savannah, GA 31401") == (
        "Savannah", "ga", "Telfair Museums")
    assert events.parse_where("Sunrise Theatre, 117 S. Second St., Fort Pierce, FL 34950") == (
        "Fort Pierce", "fl", "Sunrise Theatre")
    assert events.parse_where("Sunrise Theatre, 117 S. Second St., Fort Pierce, Florida 34950-1234") == (
        "Fort Pierce", "fl", "Sunrise Theatre")
    assert events.parse_where("Sunrise Theatre, 117 S. Second St., Fort Pierce, FL, 34950") == (
        "Fort Pierce", "fl", "Sunrise Theatre")
    assert events.parse_where("Some Hall, 1 Main St., Smalltown 34950")[1] == "fl"  # a Florida ZIP says Florida
    assert events.parse_where("Some Hall, 1 Main St., Smalltown 31401")[1] not in ("", "fl")  # elsewhere


def test_events_with_a_zip_code_are_kept_in_florida_and_dropped_elsewhere():
    moved = (CALENDAR.replace("Manor Auctions, Vero Beach, FL", "Manor Auctions, 121 Barnard St., Savannah, GA 31401")
             .replace("Sunrise Theatre, 117 S. Second St., Fort Pierce, FL",
                      "Sunrise Theatre, 117 S. Second St., Fort Pierce, FL 34950"))
    items, dropped = events.parse_events(moved, _date(TUESDAY))
    by_title = {item["title"]: item for item in items}
    assert dropped["elsewhere"] == 1 and "Highwaymen Holidays 2026 auction" not in by_title
    film = by_title["Film premiere: Sunrise City – The Florida Highwaymen Legacy"]
    assert (film["town"], film["state"], film["seller"], film["postal_code"]) == ("Fort Pierce", "fl",
                                                                                  "Sunrise Theatre", "34950")
    assert "postal_code" not in by_title["Highwaymen Weekend at the Backus Museum"]


def test_where_text_gives_town_state_and_venue():
    assert events.parse_where("Florida Highwaymen Auctions, 8214 Griffin Road, Davie, FL") == (
        "Davie", "fl", "Florida Highwaymen Auctions")
    assert events.parse_where("Gallery One, 100 Central Ave., St. Petersburg, Florida") == (
        "St. Petersburg", "fl", "Gallery One")
    assert events.parse_where("Riverside Hall, Vero Beach") == ("Vero Beach", "fl", "Riverside Hall")  # no "FL"
    assert events.parse_where("Circle Auction, online and in person, 901 Woodswether Rd., Kansas City, MO")[:2] == (
        "Kansas City", "mo")
    assert events.parse_where("online") == ("", "", "")


def test_events_outside_florida_are_dropped():
    moved = CALENDAR.replace("Manor Auctions, Vero Beach, FL", "Manor Auctions, Kansas City, MO")
    items, dropped = events.parse_events(moved, _date(TUESDAY))
    assert dropped["elsewhere"] == 1 and len(items) == 7
    assert "Highwaymen Holidays 2026 auction" not in {item["title"] for item in items}


# -- the festival page ------------------------------------------------------------------------------
def test_festival_page_is_parsed():
    festival = events.parse_festival(FESTIVAL)
    assert festival["edition"] == 9 and festival["date"] == datetime.date(2026, 2, 21)
    assert festival["title"] == "9th Annual Highwaymen Heritage Trail Art Show & Festival"
    assert festival["venue"] == "Moore’s Creek Linear Park" and festival["address"] == "435 N 7th Street"
    assert "selling their artwork" in festival["sale"]


def test_a_posted_festival_date_still_to_come_gives_one_item():
    next_year = FESTIVAL.replace("10th", "x").replace("9th Annual", "10th Annual").replace("February 21, 2026",
                                                                                          "February 20, 2027")
    fetch, asked = _site(festival=next_year)
    items, stats = events.sweep(_ctx(fetch, MONDAY))
    festival = [item for item in items if item["url"] == events.FESTIVAL_URL]
    assert len(festival) == 1 and stats["festival"] == "upcoming"
    item = festival[0]
    assert (item["event_date"], item["town"], item["state"]) == ("2027-02-20", "Fort Pierce", "fl")
    assert item["title"] == "10th Annual Highwaymen Heritage Trail Art Show & Festival"
    assert item["id"] == events.event_id(events.FESTIVAL_URL, "2027-02-20")
    assert classify(item["title"], item["body"])["group"] == "confirmed"


def test_a_passed_festival_date_gives_no_item_and_a_note():
    fetch, asked = _site()
    items, stats = events.sweep(_ctx(fetch, MONDAY))
    assert not any(item["url"] == events.FESTIVAL_URL for item in items)
    assert stats["festival"] == "not_posted" and "festival date for the next edition not posted yet" in stats["note"]
    assert stats["state"] == "online"


def test_festival_is_fetched_only_on_mondays_once_one_is_stored():
    old = _stored_festival()
    fetch, asked = _site()
    items, stats = events.sweep(_ctx(fetch, TUESDAY, old))
    assert asked == [events.PAGE] and stats["festival"] == "not_checked_today"
    # the stored festival is still to come, so it is reported again and not taken as gone
    carried = [item for item in items if item["url"] == events.FESTIVAL_URL]
    assert [item["id"] for item in carried] == list(old)
    assert carried[0]["body"] and classify(carried[0]["title"], carried[0]["body"])["group"] == "confirmed"
    fetch, asked = _site()
    events.sweep(_ctx(fetch, MONDAY, old))
    assert asked == [events.PAGE, events.FESTIVAL_URL]


def test_festival_is_fetched_off_monday_only_on_the_first_run():
    fetch, asked = _site()
    events.sweep(_ctx(fetch, TUESDAY))
    assert asked == [events.PAGE, events.FESTIVAL_URL]  # nothing from this lane stored yet
    # calendar events stored but no festival (the city has not posted the next date): weekly, not daily
    calendar_only = {item["id"]: dict(item, status="live") for item in events.parse_events(CALENDAR, _date(TUESDAY))[0]}
    fetch, asked = _site()
    items, stats = events.sweep(_ctx(fetch, TUESDAY, calendar_only))
    assert asked == [events.PAGE] and stats["festival"] == "not_checked_today"
    # even an old, gone event from this lane means the bootstrap is done
    gone = {"event:x": {"id": "event:x", "source": "events", "url": events.PAGE, "status": "gone"}}
    fetch, asked = _site()
    events.sweep(_ctx(fetch, TUESDAY, gone))
    assert asked == [events.PAGE]


def test_a_not_posted_festival_page_is_read_at_most_weekly(tmp_path, monkeypatch):
    from finder import run as job
    monkeypatch.setattr(job, "DATA", tmp_path)
    day = _date(TUESDAY)
    asked_on = {}
    for n in range(21):  # three weeks, starting on a Tuesday
        fetch, asked = _site()
        job.run((day + datetime.timedelta(days=n)).isoformat(), env={}, fetch=fetch, lanes=[events])
        asked_on[day + datetime.timedelta(days=n)] = list(asked)
    assert all(asked.count(events.PAGE) == 1 for asked in asked_on.values())
    festival_days = [d for d, asked in asked_on.items() if events.FESTIVAL_URL in asked]
    assert festival_days == [day] + [d for d in asked_on if d != day and d.weekday() == events.FESTIVAL_DAY]
    assert len(festival_days) == 4  # day one, then the three Mondays


def test_a_stored_festival_that_is_over_is_not_carried():
    fetch, asked = _site()
    items, _ = events.sweep(_ctx(fetch, TUESDAY, _stored_festival("2026-02-21")))
    assert asked == [events.PAGE] and not any(item["url"] == events.FESTIVAL_URL for item in items)


def test_a_festival_marked_gone_is_not_carried_back_to_life():
    # the Feb. 20 date was postponed: the store has already marked it gone, the new date is live
    old = _stored_festival()
    old = {key: dict(item, status="gone", gone_on="2026-12-14") for key, item in old.items()}
    later = _stored_festival("2027-03-06")
    fetch, asked = _site()
    items, _ = events.sweep(_ctx(fetch, TUESDAY, {**old, **later}))
    assert asked == [events.PAGE]
    assert [item["id"] for item in items if item["url"] == events.FESTIVAL_URL] == list(later)


def test_only_the_newest_upcoming_stored_festival_is_carried():
    older = {key: dict(item, first_seen="2026-11-30", last_seen="2026-12-13")
             for key, item in _stored_festival().items()}
    newer = {key: dict(item, first_seen="2026-12-14", last_seen="2026-12-14")
             for key, item in _stored_festival("2027-03-06").items()}
    fetch, _ = _site()
    items, _ = events.sweep(_ctx(fetch, "2026-12-15", {**older, **newer}))
    assert [item["id"] for item in items if item["url"] == events.FESTIVAL_URL] == list(newer)


def test_a_postponed_festival_does_not_come_back_as_live(tmp_path, monkeypatch):
    import json

    from finder import run as job
    monkeypatch.setattr(job, "DATA", tmp_path)
    posted = FESTIVAL.replace("9th Annual", "10th Annual").replace("February 21, 2026", "February 20, 2027")
    postponed = posted.replace("February 20, 2027", "March 6, 2027")
    for today, page in (("2026-12-07", posted), ("2026-12-14", postponed), ("2026-12-15", postponed)):
        fetch, _ = _site(festival=page)
        job.run(today, env={}, fetch=fetch, lanes=[events])
    listings = json.loads((tmp_path / "listings.json").read_text())["listings"]
    festivals = {item["event_date"]: item for item in listings if item["url"] == events.FESTIVAL_URL}
    assert festivals["2027-03-06"]["status"] == "live"
    assert festivals["2027-02-20"]["status"] == "gone" and "relisted" not in festivals["2027-02-20"]["flags"]


def test_a_failed_festival_check_keeps_the_stored_festival():
    def fetch(url):
        if url == events.FESTIVAL_URL:
            raise Blocked("www.cityoffortpierce.com: answered 403")
        return CALENDAR
    old = _stored_festival()
    items, stats = events.sweep(_ctx(fetch, MONDAY, old))
    assert stats["state"] == "online" and stats["festival"] == "blocked" and "403" in stats["note"]
    assert any(item["id"] in old for item in items)


def test_a_changed_festival_page_is_noted_without_failing_the_lane():
    fetch, _ = _site(festival="<html>new look</html>")
    items, stats = events.sweep(_ctx(fetch, MONDAY))
    assert stats["state"] == "online" and stats["festival"] == "layout_changed" and len(items) == 6


# -- the whole sweep --------------------------------------------------------------------------------
def test_sweep_reads_the_calendar_once_and_reports_what_it_returns():
    fetch, asked = _site()
    items, stats = events.sweep(_ctx(fetch, "2026-12-09"))
    assert asked.count(events.PAGE) == 1 and len(asked) == 2  # calendar + festival (none stored yet)
    assert stats["state"] == "online" and stats["read"] == len(items) == 7 and stats["past"] == 1
    assert stats["pages_ok"] == 1 and stats["pages_failed"] == 0
    assert len({item["id"] for item in items}) == len(items)


def test_the_festival_card_on_the_calendar_and_the_festival_page_are_one_item():
    next_year = FESTIVAL.replace("9th Annual", "10th Annual").replace("February 21, 2026", "February 20, 2027")
    card = ('<li class="event-card"><p class="event-when"><span class="event-kind">Event</span> Feb. 20, 2027, 10 a.m.'
            '</p><h3 class="event-title"><a href="https://www.cityoffortpierce.com/483/Highwaymen-Heritage-Trail-Festival">'
            '10th Annual Highwaymen Heritage Trail Art Show &amp; Festival</a></h3><p class="event-where">Moore&#39;s '
            'Creek Linear Park, 435 N. 7th St., Fort Pierce, FL</p></li>')
    calendar = CALENDAR.replace('<ul class="event-list">', '<ul class="event-list">' + card, 1)
    fetch, _ = _site(calendar, next_year)
    items, _ = events.sweep(_ctx(fetch, MONDAY))
    assert sum(item["url"] == events.FESTIVAL_URL for item in items) == 1


def test_a_page_without_the_upcoming_list_is_a_layout_change():
    for page in ("<html>new look</html>",
                 CALENDAR.replace('id="upcoming"', 'id="soon"'),
                 CALENDAR.replace('class="event-card"', 'class="card"')):
        fetch, _ = _site(calendar=page)
        items, stats = events.sweep(_ctx(fetch, TUESDAY, _stored_festival()))
        assert items[1:] == [] and stats["state"] == "layout_changed", page[:40]


def test_cards_without_titles_are_a_layout_change():
    fetch, _ = _site(calendar=CALENDAR.replace('<h3 class="event-title">', '<h4 class="event-title">'))
    items, stats = events.sweep(_ctx(fetch, TUESDAY, _stored_festival()))
    assert stats["state"] == "layout_changed" and stats["untitled"] == 8


def test_cards_that_are_all_undated_or_untitled_are_a_layout_change():
    renamed = CALENDAR.replace('<p class="event-when">', '<p class="event-date">')
    reformatted = CALENDAR
    for when in ("On view through August 2027", "Dec. 8, 2026", "Dec. 12, 2026", "Dec. 28, 2026", "Jan. 8 to Feb. 28, 2027",
                 "Jan. 15, 2027", "Feb. 12 to Feb. 14, 2027", "March 9, 2027"):
        reformatted = reformatted.replace(when, "2027-01-01", 1)
    one_untitled = renamed.replace('<h3 class="event-title">', '<h4 class="event-title">', 1)
    for page in (renamed, reformatted, one_untitled):
        fetch, _ = _site(calendar=page)
        items, stats = events.sweep(_ctx(fetch, TUESDAY, _stored_festival()))
        assert stats["state"] == "layout_changed" and stats["undated"] + stats["untitled"] == 8
        assert "note" in stats and items[1:] == []
    # cards that are all over are not a layout change: the lane is online, with nothing to report
    fetch, _ = _site()
    items, stats = events.sweep(_ctx(fetch, "2027-09-01", _stored_festival()))
    assert stats["state"] == "online" and stats["past"] == 8


def test_a_block_is_reported_and_nothing_is_retried():
    asked = []

    def fetch(url):
        asked.append(url)
        raise Blocked("www.floridahighwaymenpaintings.com: answered 403")
    items, stats = events.sweep(_ctx(fetch, TUESDAY, _stored_festival()))
    assert stats["state"] == "blocked" and "403" in stats["note"] and asked == [events.PAGE]
    assert [item["url"] for item in items] == [events.FESTIVAL_URL]  # the stored festival is kept alive


def test_robots_refusal_and_errors_are_failures_not_crashes():
    def refuse(url):
        raise NotAllowed(url)

    def broken(url):
        raise OSError("connection refused")
    for fetch in (refuse, broken):
        items, stats = events.sweep(_ctx(fetch, TUESDAY))
        assert items == [] and stats["state"] == "failed" and stats["read"] == 0


def test_the_lane_never_raises():
    items, stats = events.sweep(Context(fetch=lambda url: None, env={}, today=TUESDAY, old={"x": None}))
    assert items == [] and stats["state"] == "failed" and stats["read"] == 0


def test_events_go_through_the_daily_run_and_land_on_the_map(tmp_path, monkeypatch):
    import json

    from finder import run as job
    monkeypatch.setattr(job, "DATA", tmp_path)
    next_year = FESTIVAL.replace("9th Annual", "10th Annual").replace("February 21, 2026", "February 20, 2027")
    fetch, asked = _site(festival=next_year)
    status = job.run(TUESDAY, env={}, fetch=fetch, lanes=[events])
    assert status["sources"]["events"]["state"] == "online" and status["counts"]["tossed"] == 0
    listings = json.loads((tmp_path / "listings.json").read_text())["listings"]
    assert len(listings) == 9 and all(item["geo"] == "town" and item["state"] == "fl" for item in listings)
    assert all(item["status"] == "live" and "event" in item["flags"] for item in listings)
    # next day (a Wednesday): the festival page is not asked for, and the stored festival stays live
    fetch, asked = _site(festival=next_year)
    job.run("2026-12-09", env={}, fetch=fetch, lanes=[events])
    assert asked == [events.PAGE]
    listings = {item["title"]: item for item in json.loads((tmp_path / "listings.json").read_text())["listings"]}
    assert listings["10th Annual Highwaymen Heritage Trail Art Show & Festival"]["status"] == "live"
    gone = [item for item in listings.values() if item["status"] == "gone"]
    assert [item["event_date"] for item in gone] == ["2026-12-08"]  # the talk that was on the 8th is over
