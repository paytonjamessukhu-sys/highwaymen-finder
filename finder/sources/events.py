"""Highwaymen events: upcoming shows, auctions and sales, for the site's "coming up" strip and map.

Two pages:
  - floridahighwaymenpaintings.com's events calendar, once a day. Each card in its "Upcoming"
    section gives a kind (Auction, Event, Exhibition, Talk, Class), a free-text "when", a title
    linking to the organizer's page, a "where" (venue, street, town, FL) and a short summary.
  - the City of Fort Pierce's Highwaymen Heritage Trail Art Show & Festival page, at most once a
    week: on Mondays, plus the very first run (nothing from this lane stored yet). It names the
    edition and its date; between editions it still shows the last one, which is then not reported
    (and the page is still read only on Mondays, however long the city takes to post the next date).

The town is read from the "where" text and checked against the offline Census list (finder/geo.py),
so run.py can pin it with no outside lookup. Events outside Florida are dropped.

Items stay the same from day to day ("event:" + a hash of the link and start date), and an event
drops out once it is over. Because the festival page is read only weekly, the newest stored festival
that is still to come (and not already marked gone) is reported again on the other days, so it is not
taken as gone.

robots.txt allows both pages (checked 2026-12-08; the city asks for 10 s between requests, which
finder/fetch.py honours). Parsed against pages saved that day.
"""
import calendar
import datetime
import hashlib
import html as htmllib
import re
from urllib.parse import urljoin

from .. import geo
from ..artists import mentions_highwaymen
from ..fetch import Blocked, NotAllowed

NAME = "events"
LABEL = "Highwaymen events"
CONFIRMS_ABSENCE = True
PAGE = "https://www.floridahighwaymenpaintings.com/highwaymen-events/"
FESTIVAL_URL = "https://www.cityoffortpierce.com/483/Highwaymen-Heritage-Trail-Festival"
FESTIVAL_DAY = 0  # Monday

_UPCOMING = re.compile(r'id="upcoming"(.*?)(?:<section class="past-events"|</section>)', re.S)
_CARD = re.compile(r'<li class="event-card[^"]*"[^>]*>(.*?)</li>', re.S)
_ANY_CARD = re.compile(r'<li class="event-card[^"]*"')
_KIND = re.compile(r'<span class="event-kind">(.*?)</span>', re.S)
_WHEN = re.compile(r'<p class="event-when">(.*?)</p>', re.S)
_TITLE = re.compile(r'<h3 class="event-title">\s*<a [^>]*?href="([^"]+)"[^>]*>(.*?)</a>', re.S)
_WHERE = re.compile(r'<p class="event-where">(.*?)</p>', re.S)
_SUMMARY = re.compile(r'<p class="event-summary">(.*?)</p>', re.S)

_MONTHS = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6, "jul": 7, "aug": 8, "sep": 9, "oct": 10,
           "nov": 11, "dec": 12}
_MONTH = (r"(Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|"
          r"Sept?(?:ember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)")
_DATE = re.compile(r"\b" + _MONTH + r"\b\.?(?:\s+(\d{1,2})(?!\d))?(?:(?:st|nd|rd|th)?,?\s+(\d{4})\b)?")
# "Feb. 12-14", "Feb. 12–14", "Feb. 12 and 14": one month, two days (not "Jan. 15, 6 to 8 p.m.")
_COMPACT = re.compile(r"\b" + _MONTH + r"\b\.?\s+(\d{1,2})(?:st|nd|rd|th)?\s*(?:-|–|—|&|\band\b|\bto\b|\bthrough\b|\bthru\b)"
                      r"\s*(\d{1,2})(?:st|nd|rd|th)?\b(?!\s*(?::|[AaPp]\.?\s?[Mm]\b|noon\b|midnight\b))")
_THROUGH = re.compile(r"^\s*(?:(?:on view|on display|now|ongoing|open|showing)\s+)?(?:through|thru|until|till)\b", re.I)
_MOVED = re.compile(r"\b(?:postponed|rescheduled|moved)\s+(?:to|until|till|for)\b", re.I)
_ALTERNATE = re.compile(r"\b(?:rain|weather|backup|alternate)\s+date\b", re.I)
_ZIP_TAIL = re.compile(r"(?:^|\s)(\d{5})(?:-\d{4})?$")
_FL_ZIP3 = {str(n) for n in [*range(320, 340), 341, 342, 344, 346, 347, 349]}
_STATE_WORDS = {"fl": "fl", "fla": "fl", "florida": "fl"}
_ADDRESS = re.compile(r"^\d|\b(online|floor|suite|ste|room|preview)\b", re.I)
_NOT_BUSINESS = re.compile(r"^(city|town|county|village) of\b", re.I)

_FESTIVAL = re.compile(r"(\d+)(?:st|nd|rd|th)\s+Annual\s+Highwaymen\s+Heritage\s+Trail\s+Art\s+Show\s+(?:&|and)\s+Festival",
                       re.I)
_FESTIVAL_DATE = re.compile(r"(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday),\s+([A-Z][a-z]+\.? \d{1,2},? \d{4})")
_HOURS = re.compile(r",?\s*\d{1,2}(?::\d\d)?\s*[AaPp]\.?[Mm]\.?\s*(?:to|-|–)\s*\d{1,2}(?::\d\d)?\s*[AaPp]\.?[Mm]\.?")
_FESTIVAL_PLACE = re.compile(r"\bat\s+([^,.]{3,60}?)\s*,\s*located at\s+([^,]{3,60}?)\s*,")
_FESTIVAL_SALE = re.compile(r"[^.]*\b(?:sell|selling|sale)\b[^.]*Highwaymen[^.]*\.|[^.]*Highwaymen[^.]*\b(?:sell|selling)\b[^.]*\.",
                            re.I)


def _text(fragment):
    return re.sub(r"\s+", " ", htmllib.unescape(re.sub(r"<[^>]+>", " ", fragment or ""))).strip()


def _page_text(page):
    return _text(re.sub(r"<(script|style)\b.*?</\1>", " ", page or "", flags=re.S | re.I))


def _day(year, month, day, last=False):
    if day is None:
        day = calendar.monthrange(year, month)[1] if last else 1
    try:
        return datetime.date(year, month, day)
    except ValueError:
        return None


def _expand_compact(text):
    def expand(m):
        first, second = int(m.group(2)), int(m.group(3))
        if not first < second <= 31:
            return m.group(0)
        return f"{m.group(1)} {first} to {m.group(1)} {second}"
    return _COMPACT.sub(expand, text)


def _tokens(text):
    tokens = []
    for m in _DATE.finditer(text):
        if m.group(2) is None and m.group(3) is None:
            continue  # a bare month word, e.g. "May" in a sentence
        tokens.append([_MONTHS[m.group(1)[:3].lower()], int(m.group(2)) if m.group(2) else None,
                       int(m.group(3)) if m.group(3) else None])
    return tokens


def parse_when(when, today):
    """Free-text "when" -> (start, end) dates. start is None for "On view through ...".

    'Dec. 12, 2026, 1 p.m.'                     -> (2026-12-12, 2026-12-12)
    'Jan. 8 to Feb. 28, 2027, Wed. ...'         -> (2027-01-08, 2027-02-28)
    'Feb. 12-14, 2027' (also "–", "and")        -> (2027-02-12, 2027-02-14)
    'On view through August 2027, ...'          -> (None, 2027-08-31); also "Now/Ongoing through ..."
    'Dec. 5, 2026 (postponed to Jan. 9, 2027)'  -> (2027-01-09, 2027-01-09): only the new date counts
    'Dec. 12, 2026; rain date Dec. 19, 2026'    -> (2026-12-12, 2026-12-12): a rain date is not read
    A date with no year takes the next date's year (a year earlier if that would put it after the
    next date), or else this year, moved to next year if that is more than 60 days back.
    (None, None) when no date is found.
    """
    text = _expand_compact(when or "")
    moved = None
    for moved in _MOVED.finditer(text):
        pass
    if moved and _tokens(text[moved.end():]):
        text = text[moved.end():]
    alternate = _ALTERNATE.search(text)
    if alternate and _tokens(text[:alternate.start()]):
        text = text[:alternate.start()]
    tokens = _tokens(text)
    if not tokens:
        return None, None
    for i in range(len(tokens) - 1, -1, -1):
        if tokens[i][2] is not None:
            continue
        later = next((t for t in tokens[i + 1:] if t[2] is not None), None)
        if later:
            year = later[2]
            if (tokens[i][0], tokens[i][1] or 1) > (later[0], later[1] or 1):
                year -= 1
        else:
            year = today.year
            guess = _day(year, tokens[i][0], tokens[i][1], last=True)
            if guess and (today - guess).days > 60:
                year += 1
        tokens[i][2] = year
    first, last = tokens[0], tokens[-1]
    end = _day(last[2], last[0], last[1], last=True)
    if _THROUGH.search(text):
        return None, end
    return _day(first[2], first[0], first[1]), end


def _zip_state(code):
    """The state a ZIP code is in: 'fl' for Florida's prefixes, else the state of the nearest Census
    place to the ZIP's centre ('' if the ZIP is unknown)."""
    if code[:3] in _FL_ZIP3:
        return "fl"
    spot = geo._load("zips").get(code)
    if not spot:
        return ""
    best, best_d = "", None
    for key, (lat, lon) in geo._load("places").items():
        state = key.split("|", 1)[0]
        if state == "fl":
            continue
        d = (lat - spot[0]) ** 2 + (lon - spot[1]) ** 2
        if best_d is None or d < best_d:
            best, best_d = state, d
    return best


def parse_zip(where):
    """The ZIP code at the end of a "where" text ('..., Savannah, GA 31401' -> '31401'), or ''."""
    parts = [part.strip() for part in (where or "").split(",") if part.strip()]
    m = _ZIP_TAIL.search(parts[-1].rstrip(".")) if parts else None
    return m.group(1) if m else ""


def parse_where(where):
    """'Sunrise Theatre, 117 S. Second St., Fort Pierce, FL' -> ('Fort Pierce', 'fl', 'Sunrise Theatre').

    The town is the last part that the offline Census list knows (in the named state, else Florida).
    state is 'fl' when the text says FL or Florida or names a Florida town; another state's code when
    it names one, or failing that the state of a trailing ZIP code ("Savannah, GA 31401"); '' when it
    cannot tell. venue is the first part when it names a place rather than an address, a town or
    "online"; '' otherwise.
    """
    parts = [part.strip() for part in (where or "").split(",") if part.strip()]
    code = parse_zip(where)
    if code:
        rest = _ZIP_TAIL.sub("", parts[-1].rstrip(".")).strip()
        parts = parts[:-1] + ([rest] if rest else [])
    named = ""
    if parts:
        tail = parts[-1].lower().rstrip(".")
        if tail in _STATE_WORDS:
            named = "fl"
        elif tail in geo.STATES or tail in set(geo.STATES.values()):
            named = geo.STATES.get(tail, tail)
        if named:
            parts = parts[:-1]
    if not named and code:
        named = _zip_state(code)
    town, state = "", named
    for part in reversed(parts):
        if _ADDRESS.search(part):
            continue
        if geo.find_town(part, named or "fl"):
            town, state = part, named or "fl"
            break
    if not town and named and parts and not _ADDRESS.search(parts[-1]):
        town = parts[-1]  # a place the Census list does not know; run.py leaves it unpinned
    venue = parts[0] if parts else ""
    if (len(parts) < 2 or _ADDRESS.search(venue) or venue == town or _NOT_BUSINESS.search(venue)
            or geo.find_town(venue, state or "fl")):
        venue = ""
    return town, state, venue


def event_id(link, date_key):
    return "event:" + hashlib.sha1(f"{link}|{date_key}".encode()).hexdigest()[:12]


def is_events_page(page):
    return bool(_UPCOMING.search(page or "")) and bool(_ANY_CARD.search(page or ""))


def parse_events(page, today):
    """Return (items, dropped) for the Upcoming section. dropped counts {"past", "elsewhere",
    "undated", "untitled"}. Only events still to come (or still on view) are kept. Items also carry
    "kind" (Auction, Event, Exhibition, Talk, Class, Festival); run.py does not publish it."""
    dropped = {"past": 0, "elsewhere": 0, "undated": 0, "untitled": 0}
    found = _UPCOMING.search(page or "")
    items = []
    for card in _CARD.findall(found.group(1) if found else ""):
        title = _TITLE.search(card)
        if not title:
            dropped["untitled"] += 1
            continue
        link, title = urljoin(PAGE, htmllib.unescape(title.group(1)).strip()), _text(title.group(2))
        kind = _KIND.search(card)
        kind = _text(kind.group(1)) if kind else ""
        when = _WHEN.search(card)
        when = _text(_KIND.sub(" ", when.group(1))) if when else ""
        where = _WHERE.search(card)
        where = _text(where.group(1)) if where else ""
        summary = _SUMMARY.search(card)
        summary = _text(summary.group(1)) if summary else ""
        start, end = parse_when(when, today)
        if end is None:
            dropped["undated"] += 1
            continue
        if end < today:
            dropped["past"] += 1
            continue
        town, state, venue = parse_where(where)
        if state and state != "fl":
            dropped["elsewhere"] += 1
            continue
        body = " ".join(part.rstrip(".") + "." for part in (kind, when, where, summary) if part)
        if not mentions_highwaymen(f"{title} {body}"):
            body = "Highwaymen event: " + body
        item = {
            "id": event_id(link, start.isoformat() if start else f"through {end.isoformat()}"),
            "source": NAME, "url": link, "title": title,
            "event_date": start.isoformat() if start else None,
            "town": town, "flags": ["event"], "price": None, "query_kind": "direct",
            "seller": venue or None, "body": body, "kind": kind,
        }
        if state:
            item["state"] = state
        code = parse_zip(where)
        if code:
            item["postal_code"] = code
        items.append(item)
    return items, dropped


def parse_festival(page):
    """The festival page -> {"edition", "title", "date", "venue", "address", "sale"} or None if
    the page no longer names an edition and its date."""
    text = _page_text(page)
    edition = _FESTIVAL.search(text)
    if not edition:
        return None
    day = _FESTIVAL_DATE.search(text, edition.start())
    if not day:
        return None
    m = _DATE.match(day.group(1))
    if not (m and m.group(2) and m.group(3)):
        return None
    date = _day(int(m.group(3)), _MONTHS[m.group(1)[:3].lower()], int(m.group(2)))
    if date is None:
        return None
    hours = _HOURS.match(text, day.end())
    place = _FESTIVAL_PLACE.search(text, day.end())
    sale = _FESTIVAL_SALE.search(text, edition.start())
    number = int(edition.group(1))
    suffix = "th" if 10 <= number % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(number % 10, "th")
    return {"edition": number, "title": f"{number}{suffix} Annual Highwaymen Heritage Trail Art Show & Festival",
            "date": date, "when": day.group(0) + (hours.group(0) if hours else ""),
            "venue": place.group(1).strip() if place else "", "address": place.group(2).strip() if place else "",
            "sale": re.sub(r"^[^A-Za-z0-9]+", "", sale.group(0)).strip() if sale else ""}


def festival_item(festival):
    where = ", ".join(part for part in (festival["venue"], festival["address"], "Fort Pierce, FL") if part)
    body = " ".join(part.rstrip(".") + "." for part in ("Festival", festival["when"].strip(" ,"), where, festival["sale"])
                    if part)
    return {"id": event_id(FESTIVAL_URL, festival["date"].isoformat()), "source": NAME, "url": FESTIVAL_URL,
            "title": festival["title"], "event_date": festival["date"].isoformat(), "town": "Fort Pierce",
            "state": "fl", "flags": ["event"], "price": None, "query_kind": "direct", "seller": None,
            "body": body, "kind": "Festival"}


def _stored_festivals(old):
    return [item for item in (old or {}).values() if item.get("url") == FESTIVAL_URL and item.get("source") == NAME]


def _carried(stored, today):
    """The newest stored festival item still to come, re-reported so a day without a check does not
    mark it gone. One the store has already marked gone (the date was postponed or the page dropped
    it on a day it was read) stays gone, and an older date superseded by a newer one is not kept up."""
    upcoming = [item for item in stored
                if item.get("status") != "gone" and (item.get("event_date") or "") >= today.isoformat()]
    items = []
    for item in sorted(upcoming, key=lambda item: (item.get("last_seen") or "", item.get("first_seen") or "",
                                                   item.get("event_date") or ""))[-1:]:
        items.append({"id": item["id"], "source": NAME, "url": item["url"], "title": item.get("title", ""),
                      "event_date": item["event_date"], "town": item.get("town") or "Fort Pierce",
                      "state": item.get("state") or "fl", "flags": ["event"], "price": None, "query_kind": "direct",
                      "seller": item.get("seller"), "body": item.get("snippet") or "Highwaymen festival.",
                      "kind": "Festival"})
    return items


def _today(ctx):
    try:
        return datetime.date.fromisoformat(ctx.today)
    except (TypeError, ValueError):
        return datetime.date.today()


def sweep(ctx):
    """Read the events calendar (and, weekly, the festival page). Returns (items, stats). Never raises."""
    try:
        return _sweep(ctx)
    except Exception as error:  # a bug here must not cost the other lanes anything
        return [], {"state": "failed", "read": 0, "note": f"{type(error).__name__}: {error}"[:200]}


def _sweep(ctx):
    today = _today(ctx)
    notes, stats = [], {"pages_ok": 0, "pages_failed": 0, "past": 0, "elsewhere": 0, "undated": 0, "untitled": 0}
    by_id, state = {}, None
    try:
        page = ctx.fetch(PAGE)
    except Blocked as error:
        state, page = "blocked", None
        notes.append(str(error))
    except NotAllowed as error:
        state, page = "failed", None
        notes.append(f"robots.txt does not allow {error}")
    except Exception as error:
        state, page = "failed", None
        notes.append(f"events page: {type(error).__name__}")
    if page is not None:
        if not is_events_page(page):
            state = "layout_changed"
            stats["pages_failed"] += 1
            notes.append("the events page no longer has its Upcoming list of event cards")
        else:
            items, dropped = parse_events(page, today)
            stats.update(dropped)
            stats["pages_ok"] += 1
            if (not items and dropped["untitled"] + dropped["undated"]
                    and not dropped["past"] + dropped["elsewhere"]):
                # every card failed to parse: the page changed, not the calendar. Reporting it as read
                # would mark every stored event gone.
                state = "layout_changed"
                if dropped["untitled"]:
                    notes.append("the event cards no longer have a linked title")
                if dropped["undated"]:
                    notes.append("the event cards no longer have a date it can read")
            else:
                state = "online"
            for item in items:
                by_id.setdefault(item["id"], item)
    else:
        stats["pages_failed"] += 1

    stored = _stored_festivals(ctx.old)
    first_run = not any(item.get("source") == NAME for item in (ctx.old or {}).values())
    festival_found = False
    if today.weekday() == FESTIVAL_DAY or first_run:
        try:
            festival = parse_festival(ctx.fetch(FESTIVAL_URL))
        except Blocked as error:
            stats["festival"], festival = "blocked", None
            notes.append(f"festival page: {error}")
        except Exception as error:
            stats["festival"], festival = "failed", None
            notes.append(f"festival page: {type(error).__name__}")
        else:
            if festival is None:
                stats["festival"] = "layout_changed"
                notes.append("the festival page no longer names an edition and its date")
            elif festival["date"] < today:
                stats["festival"] = "not_posted"
                notes.append("festival date for the next edition not posted yet")
                festival_found = True  # the page was read: a stored festival that is not on it is over
            else:
                stats["festival"] = "upcoming"
                festival_found = True
                item = festival_item(festival)
                by_id.setdefault(item["id"], item)
    else:
        stats["festival"] = "not_checked_today"
    if not festival_found:
        for item in _carried(stored, today):
            by_id.setdefault(item["id"], item)

    items = list(by_id.values())
    stats.update(state=state, read=len(items))
    if notes:
        stats["note"] = "; ".join(notes)
    return items, stats
