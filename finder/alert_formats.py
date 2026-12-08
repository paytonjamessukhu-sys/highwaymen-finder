"""Read listings out of marketplace alert emails (saved searches, followed sellers, keyword alerts).

NOT YET CHECKED AGAINST A REAL ALERT EMAIL. No real alert from any of these sites has been seen, so
this parser does not rely on any one site's layout. It is table-driven and generic:

- SITES says, for each marketplace, which sender domains it mails from and which link shapes mark
  a listing (and give it a stable id that matches the finder's other lanes where they overlap).
- Every link in the email is unwrapped from click-tracking redirects when the real address is
  plainly inside it (a url=/u=/mpre=... parameter, percent-encoded, or plain base64), then matched
  against SITES. Links that match nothing (help, account, unsubscribe) are ignored.
- Each listing's "card" is the smallest part of the email around its links that holds the listing's
  own details (a price, bid, estimate, place or date) and no other listing. It never grows into a
  part that holds text from outside the listing: greetings, forwarded-mail headers, reply attributions,
  signatures, footers, account lines ("eBay sent this message to ..."), or a line naming anyone on the
  email's stop-list (every display name, any word of one, address, local part and word of a local part
  ("bob.smith1957" -> "bob", "smith") in its From/To/Cc/Reply-To headers and in forwarded header blocks, plus
  the finder's own address and the forwarders). Price, estimate, bid, sale date and seller come from that card.
- A title is ONLY the link's own words (the text of an anchor whose href resolves to the listing) or the alt
  text of a photo inside that anchor. Never a nearby line, a heading, the line above or the words around it.
  In plain text, only a Craigslist alert's line that is exactly "<title> <url>" or "<title> - $price (Town)
  <url>" gives its words; any other site's plain-text link has no words of its own. A link with no usable
  words or alt text gives no item. Titles are never lines to or about a person ("Robert, we found ...",
  "Bob, a ...", "Psst, Bob: ...", "Bobby's ...", "... picked out for Bob", "Bob Smith in Ocala: ..."), nor
  lines holding a phone number, street address or email address, and in a forward never a line that reads
  like a note ("Grandma has this same one"). run.py scrubs every published title again (finder/scrub.py).
- The stop-list's people: every sender, To, Cc and Reply-To, even on a site's own domain, unless its local part
  is a site's automated mailbox (noreply@, alerts@, robot@, a relay's random local part); a display name that is
  not the site's own name ("eBay", "craigslist") is always on it. Mail from a person writing through a site
  (a relay address, or "Jane Doe <jane.doe@ebay.com>") is not read at all.
- Published fields are kept to the listing's own: the url is CANONICAL, rebuilt from the listing id
  (no slug, parameter or fragment of the email's link survives); a photo only from a listing-image
  host whose photo path shape is known (IMAGE_HOSTS) without its query string or fragment; a town/state only
  from an explicitly labelled line of the card whose value is ONLY "Town, ST" with Town a real town of the
  Census gazetteer ("Located in Stuart, FL"; not "Location: 45 miles from Ocala, FL", "Pickup at: Grandma Jo
  Ocala, FL" or "Location: Home, FL"), Craigslist's "(Town)" (also a real town), or the listing url; a postal
  code only from the url; a seller only when it is a business's name; a photo path only of the host's
  listing-photo shape, naming no one.
- In a forward, a card keeps only its title and the detail lines next to it (prices, bids, closing times,
  "Town, ST", a house name): a forwarder may type a note anywhere, so the block ends at the first other
  line, and everything after the forward's wrapper (gmail_quote, blockquote, ...) is dropped.
- A forwarded alert is read only when original_sender() names an alert site and it has a real forward
  marker ("---------- Forwarded message", "Begin forwarded message:", "-----Original Message-----",
  Outlook's divRplyFwdMsg/appendonsend or bold "From:" header block naming the site, or the alert
  attached), and only below that marker. An ordinary reply (a bare gmail_quote, blockquote type=cite,
  "On ... wrote:") is not read at all. The HTML part is read first, the plain-text part if it gives nothing.
- Email text is private: items carry snippet "" so none of it is published. A link whose real target
  a tracker hides is never published either (it may carry a personal token): such an item gets the
  site's home page as its url.

Nothing in an email is ever fetched: not a listing page, not a tracker, not an image.
When a real sample of a site's alert arrives, pin a test to it and adjust only what it shows.
"""
import base64
import datetime
import email
import email.policy
import hashlib
import html as htmllib
import re
from email.utils import getaddresses, parseaddr
from html.parser import HTMLParser
from urllib.parse import parse_qsl, unquote, urlsplit

from . import artists, ebay_shared, geo, scrub

SHOP, AUCTION = "shop", "auction"  # auction kinds keep price None unless a buy-now price is shown
CARD_MAX = 1200      # characters of text a listing's card may hold
CONTEXT_MAX = 600    # characters of section heading (auction name, place, date) a card may borrow
TITLE_MAX = 200
BODY_MAX = 1000


def _on(domain):
    """Regex prefix: an http(s) URL on this domain or one of its subdomains (not 'notebay.com')."""
    return r"^https?://(?:([a-z0-9-]+)\.)*?" + re.escape(domain) + r"(?::\d+)?/"


def _p(domain, rest):
    return re.compile(_on(domain) + rest, re.I)


# Each site: source name, sender domains, kind, and link patterns. A pattern's last group (or the
# group named "id") is the listing's stable id. Patterns marked "shape unverified" are guesses from
# the site's public pages, not from an alert email.
SITES = [
    {"source": "craigslist", "senders": ("craigslist.org",), "kind": SHOP, "links": [
        # /view/d/<slug>/<token> (statewide search) and /<cat>/d/<slug>/<token or post id>.html (regional)
        _p("craigslist.org", r"(?P<cat>(?:[a-z0-9]+/)*?)d/[^/?#\s]+/(?P<id>[A-Za-z0-9]{6,})(?:\.html)?/?(?:[?#]|$)"),
        _p("craigslist.org", r"(?P<cat>(?:[a-z]{3,4}/){1,2})(?P<id>\d{9,11})\.html"),
    ]},
    {"source": "ebay", "senders": ("ebay.com",), "kind": SHOP, "links": [
        _p("ebay.com", r"itm/(?:[^/?#\s]+/)?(?P<id>\d{9,15})"),
    ]},
    {"source": "liveauctioneers", "senders": ("liveauctioneers.com",), "kind": AUCTION, "links": [
        _p("liveauctioneers.com", r"item/(?P<id>\d{5,})"),
    ]},
    {"source": "invaluable", "senders": ("invaluable.com",), "kind": AUCTION, "links": [
        # the last 10 hex characters are the lot ref (AuctionZip shows the same refs, upper case)
        _p("invaluable.com", r"auction-lot/[a-z0-9-]*?-(?P<id>[0-9a-f]{10})(?![0-9a-z])"),
    ]},
    {"source": "hibid", "senders": ("hibid.com",), "kind": AUCTION, "links": [
        _p("hibid.com", r"(?:[a-z]+/)?lot/(?P<id>\d+)"),
    ]},
    {"source": "auctionzip", "senders": ("auctionzip.com",), "kind": AUCTION, "links": [
        _p("auctionzip.com", r"auction-lot/(?:[^/?#\s]*/)?lot_(?P<id>[0-9a-f]{10})(?![0-9a-z])"),
        _p("auctionzip.com", r"listings/(?P<id>\d+)\.html"),  # a whole sale, not one lot
    ]},
    {"source": "proxibid", "senders": ("proxibid.com",), "kind": AUCTION, "links": [
        # shape unverified: no Proxibid lot link has been seen yet
        _p("proxibid.com", r"(?:[^?#\s]*/)?lot-?information/(?P<id>\d+)"),
        _p("proxibid.com", r"asp/lotdetail\.asp\?(?:[^#\s]*&)?ln=(?P<id>\d+)"),
    ]},
    {"source": "lot-art", "senders": ("lot-art.com",), "kind": AUCTION, "links": [
        # /auction-lots/<TITLE>/<lot>-<artist key>-<d>.<m>.<yy>-<house>
        _p("lot-art.com", r"auction-lots/[^/?#\s]+/(?P<id>\d+-[a-z0-9_]+-(?P<d>\d{1,2})\.(?P<m>\d{1,2})\.(?P<y>\d{2})-[a-z0-9_]+)"),
    ]},
    {"source": "1stdibs", "senders": ("1stdibs.com",), "kind": SHOP, "links": [
        _p("1stdibs.com", r"(?:[^?#\s]*?/)?id-(?P<id>[af]_\d+)"),
    ]},
    {"source": "artsy", "senders": ("artsy.net",), "kind": SHOP, "links": [
        _p("artsy.net", r"artwork/(?P<id>[a-z0-9][a-z0-9-]*)"),
    ]},
    {"source": "chairish", "senders": ("chairish.com",), "kind": SHOP, "links": [
        _p("chairish.com", r"product/(?P<id>\d+)"),
    ]},
    {"source": "estatesales", "senders": ("estatesales.net",), "kind": AUCTION, "links": [
        # a sale, not one item: /<ST>/<City>/<zip>/<sale id>
        _p("estatesales.net", r"(?P<st>[a-z]{2})/(?P<city>[^/?#\s]+)/(?P<zip>\d{5})/(?P<id>\d+)"),
    ]},
    {"source": "bonanza", "senders": ("bonanza.com",), "kind": SHOP, "links": [
        _p("bonanza.com", r"listings/(?:[^/?#&\s]+/)?(?P<id>\d{6,})"),
    ]},
    {"source": "shopgoodwill", "senders": ("shopgoodwill.com",), "kind": AUCTION, "links": [
        # Goodwill's own auction site (Personal Shopper emails). Shape unverified: /item/<item id> is the
        # site's public item page; no alert email has been seen yet
        _p("shopgoodwill.com", r"item/(?P<id>\d{5,})"),
    ]},
]
BY_SOURCE = {site["source"]: site for site in SITES}


def home_page(source):
    """The site's front page: the only url published for a listing behind a hidden tracker."""
    site = BY_SOURCE.get(source)
    return f"https://www.{site['senders'][0]}/" if site else None

SENDER_DOMAINS = tuple(domain for site in SITES for domain in site["senders"])
# Florida Craigslist sites (subdomains); a link on one of these is a Florida listing
_FL_CRAIGSLIST = ("miami", "treasure", "orlando", "tampa", "jacksonville", "daytona", "spacecoast", "fortmyers",
                  "sarasota", "gainesville", "ocala", "tallahassee", "pensacola", "lakeland", "keys", "staugustine",
                  "panamacity", "okaloosa", "lakecity", "cfl")


# -- senders --------------------------------------------------------------------------------------
def _domain_of(address):
    return address.rsplit("@", 1)[-1].lower().strip(" .>") if "@" in address else ""


def site_for_address(address):
    """'ebay@reply.ebay.com' -> 'ebay'. Unknown or look-alike domains ('ebay.com.example') -> None."""
    domain = _domain_of(address or "")
    for site in SITES:
        if any(domain == d or domain.endswith("." + d) for d in site["senders"]):
            return site["source"]
    return None


# the mailboxes a site's own machines send from. Any other address on a site's domain is a person's (a member,
# an employee, a buyer writing through the site): it and its display name go on the email's stop-list.
_AUTOMATED = ("noreply", "no-reply", "donotreply", "alerts", "alert", "notifications", "notify", "robot", "bounce",
              "mailer", "news", "newsletter", "info", "support", "ebay", "members", "reply")
_AUTOMATED_LOCAL = re.compile(r"(?:" + "|".join(re.escape(word) for word in _AUTOMATED) + r")\d{0,3}")
# a bounce or reply mailbox's machine tag: "bounce-12ab", "reply+3f2a1b9c" (hex, with a digit; never a name)
_TAGGED_LOCAL = re.compile(r"(?:bounce|bounces|reply|mailer)[+_.-](?=[0-9a-f]*\d)[0-9a-f]{4,}")
# a relay's random local part ("ab12cd34ef", "sale-3f2a1b9c8d7e"; on Craigslist also "4kj9x2mn7p",
# "sale-5ub4d-6789012345"): a machine's address, but the mail through it is a person's
_RELAY_LOCAL = re.compile(r"(?:[a-z]{2,6}-)?(?=[0-9a-f]*\d[0-9a-f]*\d)(?=[0-9a-f]*[a-f][0-9a-f]*[a-f])[0-9a-f]{8,}")
_CRAIGSLIST_RELAY = re.compile(r"(?=(?:[^0-9]*[0-9]){2})[a-z0-9]{4,}(?:-[a-z0-9]{4,}){0,3}")
_SITE_NAMES = {re.sub(r"[^a-z0-9]", "", name) for name in
               [site["source"] for site in SITES] + list(SENDER_DOMAINS) + [d.split(".")[0] for d in SENDER_DOMAINS]}


def _local(address):
    return (address or "").split("@", 1)[0].strip().lower()


def known_mailbox(address):
    """Is this one of a site's own machine mailboxes (noreply@, alerts@, robot@, bounce-12ab@)? Only these
    exact names: "info.jane.doe@", "reply+jane.doe@" or "news_robert@" are a person's."""
    local = _local(address)
    return bool(_AUTOMATED_LOCAL.fullmatch(local) or _TAGGED_LOCAL.fullmatch(local))


def relay_mailbox(address):
    """Is this a relay's random address, standing in for a person's?"""
    local = _local(address)
    if _RELAY_LOCAL.fullmatch(local):
        return True
    return site_for_address(address) == "craigslist" and bool(_CRAIGSLIST_RELAY.fullmatch(local))


def automated_mailbox(address):
    """Is this a site's machine mailbox or a relay's random local part (an address that names no one)?"""
    return known_mailbox(address) or relay_mailbox(address)


def site_name(name):
    """Is this display name just a site's own name ("eBay", "craigslist", "LiveAuctioneers")?"""
    return re.sub(r"[^a-z0-9]", "", (name or "").lower()) in _SITE_NAMES


def from_a_person(from_header):
    """Is a site-domain sender a person writing through the site rather than the site's alert robot? Any
    address that is not one of the site's known machine mailboxes is a person's: a relay ("<4kj9x2mn7p@reply.
    craigslist.org>"), a member or an employee ("eBay <jane.doe@ebay.com>"), with or without a display name.
    So is a machine mailbox under a display name that is neither the site's own nor "<name> via <site>".
    Their mail is text a person typed and is never read."""
    name, address = parseaddr(from_header or "")
    if not known_mailbox(address):
        return True
    return bool(name.strip()) and not site_name(name) and not _via_site(name)


def _via_site(name):
    """"Robert Smith via HiBid": a site's own alert about a person, whose name goes on the stop-list."""
    m = re.fullmatch(r".+\s+via\s+(.+)", name.strip(), re.I)
    return bool(m) and site_name(m.group(1))


def forwarders_from(text, own_address=""):
    """ALERT_FORWARDERS ('a@x.com, b@y.org') -> lower-case addresses. The finder's own address is left
    out so its morning email is never read back in as alerts."""
    found = []
    for address in re.split(r"[,;\s]+", text or ""):
        address = address.strip().lower()
        if re.fullmatch(r"[a-z0-9._%+'-]+@[a-z0-9.-]+\.[a-z]{2,}", address) and address != (own_address or "").lower():
            if address not in found:
                found.append(address)
    return found


def allowed_sender(from_header, forwarders=()):
    """The site name for a known alert sender, "forwarded" for an ALERT_FORWARDERS address, else None."""
    address = parseaddr(from_header or "")[1].lower()
    if not address:
        return None
    if address in {f.lower() for f in forwarders}:
        return "forwarded"
    return site_for_address(address)


def _clauses(header):
    """An Authentication-Results value as its ";"-separated clauses, with quoted strings and (comments)
    taken out first, so nothing a sender wrote (an envelope address, a selector) can pose as a clause."""
    text = re.sub(r'"(?:[^"\\]|\\.)*"', '""', re.sub(r"\s+", " ", str(header or "")))
    while True:
        bare = re.sub(r"\([^()]*\)", " ", text)
        if bare == text:
            break
        text = bare
    return [clause.strip() for clause in text.split(";")]


def _dmarc(header):
    """(result, header.from) of Gmail's one dmarc clause, or None when there is not exactly one."""
    clauses = _clauses(header)
    if clauses[0].lower() != "mx.google.com":
        return None
    found = [clause for clause in clauses[1:] if re.match(r"dmarc\s*=", clause, re.I)]
    if len(found) != 1:
        return None
    result = re.match(r"dmarc\s*=\s*(\w+)", found[0], re.I).group(1).lower()
    properties = dict((key.lower(), value) for key, value in re.findall(r"([\w.-]+)\s*=\s*(\S+)", found[0])[1:])
    return result, properties.get("header.from", "").lower().rstrip(".")


def spoofed(authentication_results):
    """True when Gmail's own check says the From domain was forged (DMARC failed)."""
    return bool(re.search(r"\bdmarc=fail\b", authentication_results or "", re.I))


def dmarc_verified(from_header, results):
    """True only when Gmail's own Authentication-Results header (the topmost one, from mx.google.com) has one
    dmarc clause, and it says pass for the From address's own domain. results: the message's
    Authentication-Results values in order. Any other header (none, a sender's own, dmarc=none, a pass for
    another domain, "dmarc=pass" inside an envelope address or a comment) is unverified."""
    domain = _domain_of(parseaddr(from_header or "")[1])
    verdict = _dmarc(results[0]) if results else None
    return bool(domain) and verdict == ("pass", domain)


# -- links ----------------------------------------------------------------------------------------
_TARGET_KEYS = ("url", "u", "mpre", "redirect", "redirect_url", "redirecturl", "redirect_uri", "target", "dest",
                "destination", "link", "loc", "ru", "to", "goto", "r", "l", "href")
_URLISH = re.compile(r"^https?://[a-z0-9.-]+\.[a-z]{2,}(?::\d+)?(?:[/?#]\S*)?$", re.I)


def _as_url(value):
    """A parameter or path piece that plainly is a URL: as is, percent-encoded or base64."""
    value = (value or "").strip()
    for _ in range(2):
        if value.lower().startswith(("http%3a", "https%3a")):
            value = unquote(value)
    if _URLISH.match(value):
        return value
    if len(value) >= 16 and re.fullmatch(r"[A-Za-z0-9_\-+/]+={0,2}", value):
        try:
            decoded = base64.urlsafe_b64decode(value.replace("+", "-").replace("/", "_").rstrip("=")
                                               + "=" * (-len(value.rstrip("=")) % 4)).decode("ascii")
        except (ValueError, UnicodeDecodeError):
            return None
        if _URLISH.match(decoded):
            return decoded
    return None


def _inner(url):
    """The URL a click-tracker redirects to, when it is plainly in the link; else None."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    params = parse_qsl(parts.query, keep_blank_values=False)
    params.sort(key=lambda kv: kv[0].lower() not in _TARGET_KEYS)  # the usual names first
    for _, value in params:
        found = _as_url(value)
        if found:
            return found
    for piece in parts.path.split("/"):  # e.g. Amazon SES: /CL0/https:%2F%2Fwww.ebay.com%2Fitm%2F1.../1/...
        if piece.lower().startswith("http"):
            found = _as_url(unquote(piece))
            if found:
                return found
    return None


def unwrap(url, depth=4):
    """Follow tracker wrapping inside the link text only (never over the network)."""
    for _ in range(depth):
        inner = _inner(url)
        if not inner or inner == url:
            break
        url = inner
    return url


def _match(url):
    for site in SITES:
        for pattern in site["links"]:
            m = pattern.search(url)
            if m:
                return site, m
    return None


def resolve(href):
    """A link -> {"source", "id", "url", ...extra} for a listing link (after unwrapping), else None."""
    href = htmllib.unescape((href or "").strip())
    if not href.lower().startswith(("http://", "https://")):
        return None
    seen, url = [], href
    for _ in range(5):
        found = _match(url)
        if found:
            return _listing(*found, url)
        seen.append(url)
        inner = _inner(url)
        if not inner or inner in seen:
            return None
        url = inner
    return None


def _listing(site, m, url):
    """The listing's id and a CANONICAL url rebuilt from that id alone: no slug, path piece, parameter
    or fragment of the email's link is ever kept (any of them may carry a name, address or token)."""
    source, key = site["source"], m.group("id")
    groups = m.groupdict()
    found = {"source": source, "id": f"{source}:{key}"}
    if source == "ebay":
        found["id"] = ebay_shared.id_from_url(url) or f"ebay:{key}"
        found["url"] = ebay_shared.item_url(found["id"])
    elif source == "craigslist":
        region = (m.group(1) or "www").lower()
        if not re.fullmatch(r"[a-z0-9]{2,20}", region):
            region = "www"
        if key.isdigit():  # a regional post: /<category>/<post id>.html
            category = "/".join(piece for piece in (groups.get("cat") or "").split("/")
                                if re.fullmatch(r"[a-z]{3,4}", piece) and piece != "view")
            found["url"] = f"https://{region}.craigslist.org/{category + '/' if category else ''}{key}.html"
        else:  # a statewide result: /view/d/<slug>/<token>; the slug is replaced (link shape unverified)
            found["url"] = f"https://www.craigslist.org/view/d/listing/{key}"
        if region in _FL_CRAIGSLIST:
            found["region"], found["state"] = region, "fl"
    elif source == "liveauctioneers":
        found["url"] = f"https://www.liveauctioneers.com/item/{key}"
    elif source == "invaluable":
        found["id"] = f"invaluable:{key.lower()}"
        found["url"] = f"https://www.invaluable.com/auction-lot/lot-{key.lower()}"
    elif source == "hibid":
        found["url"] = f"https://hibid.com/lot/{key}"
    elif source == "auctionzip":
        if len(key) == 10 and not key.isdigit():
            found["id"], found["url"] = f"auctionzip:{key.upper()}", f"https://www.auctionzip.com/auction-lot/lot_{key.upper()}"
        else:
            found["id"], found["url"] = f"auctionzip:listing-{key}", f"https://www.auctionzip.com/listings/{key}.html"
    elif source == "proxibid":  # keep only the lot number, never other (tracking) parameters or path pieces
        found["url"] = f"https://www.proxibid.com/asp/lotdetail.asp?ln={key}"
    elif source == "lot-art":
        found["id"] = f"lot-art:{key.lower()}"
        found["url"] = f"https://www.lot-art.com/auction-lots/lot/{key.lower()}"
    elif source == "1stdibs":
        found["url"] = f"https://www.1stdibs.com/id-{key}/"
    elif source == "artsy":
        found["id"] = f"artsy:{key.lower()}"
        found["url"] = f"https://www.artsy.net/artwork/{key.lower()}"
    elif source == "chairish":
        found["url"] = f"https://www.chairish.com/product/{key}"
    elif source == "estatesales":  # a sale's own place is in its url: /<ST>/<City>/<zip>/<sale id>
        city = re.sub(r"[^A-Za-z]+", " ", unquote(groups["city"])).strip()
        found["state"] = groups["st"].lower()
        found["town"] = city.title()
        found["postal_code"] = groups["zip"]
        found["url"] = (f"https://www.estatesales.net/{groups['st'].upper()}/{city.replace(' ', '-')}/{groups['zip']}/{key}"
                        if city else home_page(source))
    elif source == "bonanza":
        found["url"] = f"https://www.bonanza.com/listings/{key}"
    elif source == "shopgoodwill":
        found["url"] = f"https://shopgoodwill.com/item/{key}"
    else:
        found["url"] = home_page(source)
    if source == "lot-art":
        try:
            found["event_date"] = datetime.date(2000 + int(groups["y"]), int(groups["m"]), int(groups["d"])).isoformat()
        except ValueError:
            pass
    return found


_TRACKER_HOST = re.compile(r"(?:^|\.)(?:click|clicks|links?|link\d*|email|emails|e|em|mail|mailer|trk|track|tracking|t|r|"
                           r"go|ct|url\d*|lnk|elink|rover|redirect|news|info|comms?)\.", re.I)
_TRACKER_NAMES = ("sendgrid.net", "mandrillapp.com", "list-manage.com", "mailchi.mp", "exct.net", "sailthru.com",
                  "hubspotlinks.com", "awstrack.me", "rs6.net", "klclick", "ct.sendgrid", "mcsv.net", "bnc.lt")
_TRACKER_PATH = re.compile(r"/(?:ls/|wf/)?click|/track|/redirect|/rover/|^/(?:c|r|l|t|e|ls|cl|ss)/|/CL0/", re.I)


def looks_tracked(href):
    """A redirect link whose target is hidden (we cannot see where it goes and never ask)."""
    try:
        parts = urlsplit(htmllib.unescape(href or ""))
    except ValueError:
        return False
    host = parts.netloc.lower()
    return parts.scheme in ("http", "https") and bool(
        _TRACKER_HOST.search(host) or any(name in host for name in _TRACKER_NAMES) or _TRACKER_PATH.search(parts.path))


# -- a small HTML tree -----------------------------------------------------------------------------
class _Node:
    __slots__ = ("tag", "attrs", "children", "parent", "keys")

    def __init__(self, tag, attrs, parent):
        self.tag, self.attrs, self.children, self.parent, self.keys = tag, attrs, [], parent, set()


_VOID = {"img", "br", "hr", "meta", "link", "input", "col", "area", "base", "wbr", "source"}
_SKIP = {"script", "style", "head", "title", "noscript"}
_BLOCK = {"p", "div", "tr", "li", "table", "tbody", "thead", "tfoot", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6",
          "br", "hr", "td", "th", "section", "article", "header", "footer", "center", "blockquote", "dd", "dt", "dl",
          "line", "para"}
# a start tag of the key closes an open one of the same tag, but not past these
_AUTOCLOSE = {"li": {"ul", "ol"}, "tr": {"table"}, "td": {"tr", "table"}, "th": {"tr", "table"},
              "p": {"div", "td", "th", "li", "table"}}


class _Tree(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = _Node("root", {}, None)
        self.stack, self.skip = [self.root], 0

    def handle_starttag(self, tag, attrs):
        if tag in _SKIP:
            self.skip += 1
            return
        if self.skip:
            return
        if tag in _AUTOCLOSE:
            for i in range(len(self.stack) - 1, 0, -1):
                if self.stack[i].tag in _AUTOCLOSE[tag]:
                    break
                if self.stack[i].tag == tag:
                    del self.stack[i:]
                    break
        node = _Node(tag, {k: (v or "") for k, v in attrs}, self.stack[-1])
        self.stack[-1].children.append(node)
        if tag not in _VOID:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        if tag in _SKIP or self.skip:
            return
        self.stack[-1].children.append(_Node(tag, {k: (v or "") for k, v in attrs}, self.stack[-1]))

    def handle_endtag(self, tag):
        if tag in _SKIP:
            self.skip = max(0, self.skip - 1)
            return
        if self.skip:
            return
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                break

    def handle_data(self, data):
        if not self.skip:
            self.stack[-1].children.append(data)


def _walk(node):
    yield node
    for child in node.children:
        if isinstance(child, _Node):
            yield from _walk(child)


def _raw_text(node, out):
    for child in node.children:
        if isinstance(child, str):
            out.append(child)
        else:
            if child.tag in _BLOCK:
                out.append("\n")
            _raw_text(child, out)
            if child.tag in _BLOCK:
                out.append("\n")


def _lines(text):
    lines = (re.sub(r"[ \t\r\f\v ​‌͏]+", " ", line).strip() for line in text.split("\n"))
    return "\n".join(line for line in lines if line)


def _text(node, cache):
    key = id(node)
    if key not in cache:
        out = []
        if isinstance(node, str):
            out.append(node)
        else:
            _raw_text(node, out)
        cache[key] = _lines("".join(out))
    return cache[key]


def _html_tree(markup):
    tree = _Tree()
    try:
        tree.feed(markup)
        tree.close()
    except Exception:  # html.parser is forgiving; keep whatever was built
        pass
    return tree.root


_TEXT_ATTR = " text"  # a plain-text link's words (a name no real HTML attribute can have)
_URL_IN_TEXT = re.compile(r"https?://[^\s<>\"'()\[\]]+", re.I)


def _text_tree(text):
    """Plain text as a tree: paragraph > chunk > line, links as <a>. A paragraph holding several
    listing links is split after each link's line, so each chunk ends at its own link."""
    root = _Node("root", {}, None)
    for paragraph in re.split(r"\n\s*\n", text.replace("\r\n", "\n")):
        lines = [line.strip() for line in paragraph.split("\n") if line.strip()]
        if not lines:
            continue
        para = _Node("para", {}, root)
        root.children.append(para)
        chunk = None
        for line in lines:
            if chunk is None:
                chunk = _Node("div", {}, para)
                para.children.append(chunk)
            node = _Node("line", {}, chunk)
            chunk.children.append(node)
            last, has_listing = 0, False
            links = list(_URL_IN_TEXT.finditer(line))
            for m in links:
                url = m.group(0).rstrip(".,;:!?")
                if line[last:m.start()]:
                    node.children.append(line[last:m.start()])
                # a link's words only when its line is exactly "<words> <url>" ("Title - $395 (Town) https://..."):
                # nothing after the link and no other link on the line. Only Craigslist's own alerts may use them
                # (see _words)
                whole = len(links) == 1 and not line[m.start() + len(url):].strip()
                words = line[last:m.start()].strip(" -:|·<>") if whole else ""
                anchor = _Node("a", {"href": url, _TEXT_ATTR: words}, node)
                node.children.append(anchor)
                last = m.start() + len(url)
                has_listing = has_listing or resolve(url) is not None
            if line[last:]:
                node.children.append(line[last:])
            if has_listing:
                chunk = None
    return root


# -- reading one card -----------------------------------------------------------------------------
_STOP_START = re.compile(r"^(?:view|see|shop|bid|buy|watch|open|more|details|click|learn|place|register|follow|save|"
                         r"share|reply|show|go|start|get|explore|browse|unsubscribe|manage|update|privacy|help|terms|"
                         r"contact|sign|log|download|visit|read|check|edit|delete|turn|change|new|similar|all)\b", re.I)
_FOOTER = re.compile(r"unsubscribe|privacy|preferences|view (?:this|in) (?:email|browser)|copyright|©|all rights reserved|"
                     r"manage (?:your )?(?:saved )?(?:alerts|emails|notifications|searches)|email settings|you (?:are )?receiv|"
                     r"you(?:'re| are) receiving|sent (?:this|the) (?:message|email|e-mail|alert) to|"
                     r"(?:this|the) (?:message|email|e-mail|alert) was sent to|was sent to you|intended (?:only )?for|"
                     r"account protection|sign(?:ed)? in as|logged in as|member id|user ?id\b", re.I)
_PRICE_ONLY = re.compile(r"^[\s$\d.,USD-]*$|^(?:price|estimate|est\.?|current bid|bids?)\b", re.I)


def _title_like(text):
    text = (text or "").strip()
    if len(text) < 4 or _URL_IN_TEXT.fullmatch(text) or _PRICE_ONLY.match(text) or _FOOTER.search(text):
        return False
    if _PLACE_LABEL.match(text) or _SELLER_LABEL.match(text):  # "Location: 12 mi from Ocala, FL" is no title
        return False
    if _STOP_START.match(text) and len(text.split()) <= 5:
        return False
    return bool(re.search(r"[A-Za-z]{3}", text))


def _clean_title(text):
    text = re.sub(r"\s+", " ", text or "").strip(" -|·:")
    text = re.split(r"\s+[-–|·]\s+(?=\$)", text)[0]  # "Title - $395 (Town)" in plain-text alerts
    return text[:TITLE_MAX].strip()


_MONEY = r"(?:US\s?|USD\s?)?\$\s?(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d{2}))?"
_EST = re.compile(r"\b(?:est(?:imate[ds]?)?|estimated)\.?\s*:?\s*" + _MONEY + r"\s*(?:-|–|—|to)\s*(?:US\s?|USD\s?)?\$?\s?"
                  r"(\d{1,3}(?:,\d{3})+|\d+)(?:\.\d{2})?", re.I)
_RANGE = re.compile(_MONEY + r"\s*(?:-|–|—|to)\s*(?:US\s?|USD\s?)?\$?\s?(\d{1,3}(?:,\d{3})+|\d+)(?:\.\d{2})?", re.I)
_BID = re.compile(r"\b(?:current|high|highest|winning|leading|top)\s+bid\b\s*:?\s*" + _MONEY + r"|\bbid\s*:\s*" + _MONEY, re.I)
_BIDS_AFTER = re.compile(_MONEY + r"\s*(?:[·•|,()\-]\s*)?\(?\s*\d+\s+bids?\b", re.I)
_START_BID = re.compile(r"\b(?:starting|opening|start|min(?:imum)?)\s+(?:bid|price)\b\s*:?\s*" + _MONEY, re.I)
# "+$45.00 shipping", "Shipping: $45": on one line only, and never "$1,200.00" over a "Delivery to <place>" line
_SHIPPING = re.compile(r"\+?[ \t]?" + _MONEY + r"[ \t]*(?:shipping|postage|delivery(?![ \t]+(?:to|by|date|est))|s&h|s/h)|"
                       r"\b(?:shipping|postage|delivery)[ \t]*:?[ \t]*\+?[ \t]?" + _MONEY, re.I)
_BUY_NOW = re.compile(r"\b(?:buy it now|buy now)\b\s*:?\s*(?:for\s*)?" + _MONEY + r"|" + _MONEY
                      + r"\s*(?:[·•|,\-]\s*)?\(?buy it now", re.I)
_WAS = re.compile(r"\b(?:was|orig(?:inal(?:ly)?)?\.?|list price|msrp|sold for|realized|hammer(?: price)?)\s*:?\s*" + _MONEY, re.I)
_ANY_MONEY = re.compile(_MONEY, re.I)
# eBay: wording that shows a listing is an auction (never the bare word "auction", which titles use)
_AUCTIONY = re.compile(r"\b\d+\s+bids?\b|\bplace (?:a )?bid\b|\btime left\b|\b\d+\s?[dhm](?:\s?\d+\s?[hms])*\s+left\b|"
                       r"\bbidding ends\b", re.I)


def _dollars(whole, cents=None):
    value = int(whole.replace(",", ""))
    if cents and int(cents) >= 50:
        value += 1
    return value


def _blank(text, span):
    return text[:span[0]] + " " * (span[1] - span[0]) + text[span[1]:]


def _money_fields(text, kind, title_at, source, untitled=None):
    """Price (fixed prices only), estimate range and current bid from one card's text. untitled: the
    card without its title, for telling an eBay auction from a fixed price (titles say "auction find")."""
    out = {}
    auctiony = bool(_AUCTIONY.search(text if untitled is None else untitled))
    m = _EST.search(text)
    if m:
        out["estimate_low"], out["estimate_high"] = _dollars(m.group(1)), _dollars(m.group(3))
        text = _blank(text, m.span())
    for found in list(_START_BID.finditer(text)):  # an opening bid is not a bid yet
        text = _blank(text, found.span())
    m = _BID.search(text)
    if m:
        whole, cents = (m.group(1), m.group(2)) if m.group(1) else (m.group(3), m.group(4))
        out["current_bid"] = _dollars(whole, cents)
        text = _blank(text, m.span())
    buy_now = None
    m = _BUY_NOW.search(text)
    if m:
        whole, cents = (m.group(1), m.group(2)) if m.group(1) else (m.group(3), m.group(4))
        buy_now = _dollars(whole, cents)
        text = _blank(text, m.span())
    m = _BIDS_AFTER.search(text)
    if m and "current_bid" not in out:
        out["current_bid"] = _dollars(m.group(1), m.group(2))
        text = _blank(text, m.span())
    for pattern in (_SHIPPING, _WAS):
        for found in list(pattern.finditer(text)):
            text = _blank(text, found.span())
    m = _RANGE.search(text)
    if m and "estimate_low" not in out:
        out["estimate_low"], out["estimate_high"] = _dollars(m.group(1)), _dollars(m.group(3))
        text = _blank(text, m.span())
    price = buy_now
    if price is None and kind == SHOP:
        amounts = [(abs(found.start() - title_at), _dollars(found.group(1), found.group(2)))
                   for found in _ANY_MONEY.finditer(text)]
        if amounts:
            nearest = min(amounts)[1]
            if source == "ebay" and auctiony and "current_bid" not in out:
                out["current_bid"] = nearest  # an eBay auction's shown price is its current bid
            else:
                price = nearest
    out["price"] = price if price and price > 1 else None  # $0 and $1 are placeholders
    return out


_MONTHS = {name: i for i, name in enumerate(
    ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}
_MONTH = (r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|"
          r"oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?")
_DATES = [
    ("mdy", re.compile(r"\b" + _MONTH + r"\s+(\d{1,2})(?:st|nd|rd|th)?(?:,?\s+(\d{4}))?\b", re.I)),
    ("dmy", re.compile(r"\b(\d{1,2})\s+" + _MONTH + r",?\s+(\d{4})\b", re.I)),
    ("num", re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{4}|\d{2})\b")),
    ("iso", re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")),
]
_TIME = re.compile(r"^\s*(?:,|at|@|-|·|\|)?\s*(?:at\s+)?(\d{1,2})(?::(\d{2}))?\s*([ap])\.?\s?m\b\.?", re.I)
_CLOSE_WORD = re.compile(r"\b(?:ends?|ending|closes?|closing|close)\b[^\n]{0,20}$", re.I)


def _year_for(month, day, today):
    """A date shown without a year: this year, or next year if that is long past."""
    for year in (today.year, today.year + 1):
        try:
            when = datetime.date(year, month, day)
        except ValueError:
            return None
        if when >= today - datetime.timedelta(days=60):
            return when
    return None


def find_date(text, today):
    """The first sale/auction date in the text: (iso date, "HH:MM" or None, is_a_closing_time) or None."""
    best = None
    for kind, pattern in _DATES:
        for m in pattern.finditer(text):
            try:
                if kind == "mdy":
                    month, day = _MONTHS[m.group(1).lower()[:3]], int(m.group(2))
                    when = datetime.date(int(m.group(3)), month, day) if m.group(3) else _year_for(month, day, today)
                elif kind == "dmy":
                    when = datetime.date(int(m.group(3)), _MONTHS[m.group(2).lower()[:3]], int(m.group(1)))
                elif kind == "num":
                    year = int(m.group(3)) + (2000 if len(m.group(3)) == 2 else 0)
                    when = datetime.date(year, int(m.group(1)), int(m.group(2)))
                else:
                    when = datetime.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            except (ValueError, KeyError):
                continue
            if when is None or not (today - datetime.timedelta(days=400) <= when <= today + datetime.timedelta(days=400)):
                continue
            if best is None or m.start() < best[0]:
                best = (m.start(), m.end(), when)
            break
    if best is None:
        return None
    start, end, when = best
    clock = None
    t = _TIME.match(text[end:end + 20])
    if t:
        hour = int(t.group(1)) % 12 + (12 if t.group(3).lower() == "p" else 0)
        minute = int(t.group(2) or 0)
        if hour < 24 and minute < 60:
            clock = f"{hour:02d}:{minute:02d}"
    return when.isoformat(), clock, bool(_CLOSE_WORD.search(text[max(0, start - 30):start]))


_STATES = {"AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "DC", "FL", "GA", "HI", "ID", "IL", "IN", "IA", "KS", "KY",
           "LA", "ME", "MD", "MA", "MI", "MN", "MS", "MO", "MT", "NE", "NV", "NH", "NJ", "NM", "NY", "NC", "ND", "OH",
           "OK", "OR", "PA", "RI", "SC", "SD", "TN", "TX", "UT", "VT", "VA", "WA", "WV", "WI", "WY"}
_NOT_TOWN = {"lot", "lots", "est", "estimate", "bid", "bids", "sale", "auction", "auctions", "gallery", "galleries", "llc",
             "inc", "located", "location", "pickup", "pick", "in", "at", "near", "from", "item", "items", "ships",
             "live", "online", "closes", "ends", "starts", "begins", "date", "time", "price", "and"} | set(_MONTHS) | {
             "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday", "mon", "tue", "tues", "wed",
             "thu", "thur", "thurs", "fri", "sat", "sun", "january", "february", "march", "april", "june", "july",
             "august", "september", "october", "november", "december", "sept"} | {
             "home", "house", "here", "there", "mine", "ours", "barn", "shop", "store", "office", "work", "garage", "my",
             "our", "your", "his", "her", "their", "grandma", "grandpa", "mom", "dad"}


def known_town(town, state):
    """Is the whole text exactly one town of the Census gazetteer in that state ("Vero Beach", "Port St. Lucie")?
    Not "Grandma Jo Ocala", "Bob Smith Ocala", "Home" or "Ocala area": a labelled place that is not a town
    is never published."""
    full = geo.norm_place(town)
    full = geo.ALIASES.get(full, full)
    names, named_state = geo.candidates(town)
    return bool(full) and names == [full] and named_state is None and geo.find_town(town, (state or "").lower()) is not None


# a place the listing itself labels: "Located in Vero Beach, FL", "Location: Davie, FL", "Item location:
# ...", "Pickup in Stuart, FL"; never a bare "City, ST 12345" line, which may be anyone's address
_PLACE_LABEL = re.compile(r"^(?:item\s+)?(?:located\s+in|location|pick\s?-?\s?up\s+(?:in|at|location))\b\s*:?\s*(.+)$", re.I)
# the WHOLE text is a place: "Vero Beach, FL", "Davie, FL 33314", "Fort Pierce, Florida, United States". Not
# "45 miles from Ocala, FL", "my house in Ocala, FL" or "Robert's barn, Micanopy, FL".
_PLACE_ONLY = re.compile(r"^((?:[A-Z][A-Za-z.'\-]*[ \t]+){0,3}[A-Z][A-Za-z.'\-]*),[ \t]*(Florida|[A-Z]{2})"
                         r"(?:,?[ \t]+\d{5}(?:-\d{4})?)?(?:,?[ \t]*(?:United States|USA|U\.S\.A?\.?|US))?[ \t]*\.?$")


def place_only(text):
    """("Vero Beach", "fl") when the whole text is just a town and state (a postal code after it is
    allowed but never kept), else None."""
    m = _PLACE_ONLY.match((text or "").strip(" ·•|-"))
    if not m:
        return None
    state = "fl" if m.group(2) == "Florida" else m.group(2)
    if state != "fl" and state not in _STATES:
        return None
    words = m.group(1).split()
    if any(word.lower().strip(".:'") in _NOT_TOWN or word.lower().endswith("'s") for word in words):
        return None
    if not known_town(" ".join(words), state):
        return None
    return " ".join(words), state.lower()


def labelled_place(text):
    """("Vero Beach", "fl") from the first explicitly labelled place line whose value is only a town
    and state, else None. A label followed by anything else ("45 miles from Ocala, FL", "my house in
    Ocala, FL", "Gainesville, FL works for me") gives nothing. No postal code: one is never taken from
    an email's text."""
    for line in text.split("\n"):
        for piece in re.split(r"\s+[·•|]\s+", line.strip(" ·•|-")):
            m = _PLACE_LABEL.match(piece.strip(" ·•|-"))
            if m:
                place = place_only(m.group(1))
                if place:
                    return place
    return None


_SELLER_LABEL = re.compile(r"^(?:auction house|auctioneer|seller|presented by|hosted by|sold by|offered by|"
                           r"conducted by)\s*:?\s*(.{3,80})$", re.I)
# "Manor Auctions", "Burchard Galleries", "A-1 Auction Company"; not a sale's name ("... Estate Auction")
_SELLER_NAME = re.compile(r"^([A-Z0-9][\w&.,' -]{1,70}?\b(?:Auctions|Auction (?:House|Company|Co\.?|Gallery|Galleries|"
                          r"Services?)|Galleries|Gallery|Auctioneers?)(?:,? (?:LLC|Inc\.?|Ltd\.?))?)$")


def find_seller(text, title):
    """An auction house's name from the listing's own lines: a business name ("Manor Auctions"), plain
    or after a label ("Seller: ..."). A label followed by anything else (a person's or user's name) is
    not taken."""
    for line in text.split("\n"):
        line = line.strip(" ·|-")
        if not line or line == title or "$" in line or "@" in line:
            continue
        label = _SELLER_LABEL.match(line)
        name = (label.group(1) if label else line).strip(" .,:")
        m = _SELLER_NAME.match(name)
        if m and not re.search(r"\d{3}", m.group(1)):
            return m.group(1).strip(" .,")
    return None


# -- one email --------------------------------------------------------------------------------------
def _parts(message):
    html_parts, text_parts = [], []
    for part in message.walk():
        if part.is_multipart():
            continue
        kind = part.get_content_type()
        if kind not in ("text/html", "text/plain") or part.get_content_disposition() == "attachment":
            continue
        try:
            content = part.get_content()
        except Exception:
            payload = part.get_payload(decode=True) or b""
            content = payload.decode(part.get_content_charset() or "utf-8", errors="replace")
        (html_parts if kind == "text/html" else text_parts).append(content)
    return html_parts, text_parts


def original_sender(message, text):
    """For a forwarded alert: the site it came from, from an attached original or a 'From:' line."""
    for part in message.walk():
        if part.get_content_type() == "message/rfc822":
            payload = part.get_payload()
            inner = payload[0] if isinstance(payload, list) and payload else None
            if inner is not None:
                source = site_for_address(parseaddr(str(inner.get("From", "")))[1])
                if source:
                    return source
    for m in re.finditer(r"^[\s>]*From:\s*(.+)$", text, re.M | re.I):
        for _, address in getaddresses([m.group(1)]):
            source = site_for_address(address)
            if source:
                return source
        for address in re.findall(r"[\w.+-]+@[\w.-]+\.[a-z]{2,}", m.group(1), re.I):
            source = site_for_address(address)
            if source:
                return source
    return None


def _anchors(root):
    found = []
    for node in _walk(root):
        if node.tag == "a" and node.attrs.get("href"):
            found.append(node)
    return found


def _anchor_text(node, cache, stop=None):
    """A link's words. A link wrapping a whole tile (title, price, "Buy It Now", place on their own
    lines) gives its first title-like line, not all of them joined."""
    if _TEXT_ATTR in node.attrs:
        return node.attrs[_TEXT_ATTR]
    text = _text(node, cache)
    if "\n" in text:
        for line in text.split("\n"):
            if _title_ok(_clean_title(line), stop):
                return line
    return re.sub(r"\s+", " ", text).strip()


# The listing-photo hosts of the alert sites whose photo path shape is known. A picture anywhere else (a mail
# client's image proxy such as googleusercontent, a tracker, a forwarder's own picture) is never published.
# The other sites' photo hosts (cdn.hibid.com, images.proxibid.com, a.1stdibscdn.com, files.artsy.net,
# chairish-prod.freetls.fastly.net, picturescdn.estatesales.net, images.bonanzastatic.com) are left out until
# a real alert shows their path shape: a free-form path there may hold a ZIP code, phone number or user name.
_EXT = r"\.(?:jpe?g|png|webp|gif)$"
_IMAGE_SHAPES = {
    # eBay's picture id is always 16 characters ("t8sAAeSw5M9p5rKH"): anything else could be a ZIP or phone
    "i.ebayimg.com": re.compile(r"^/(?:thumbs/)?images/g/[A-Za-z0-9~_-]{16}/s-l\d{2,4}" + _EXT),
    "p1.liveauctioneers.com": re.compile(r"^/\d+/\d+/\d+_\d+_[a-z]{1,3}" + _EXT, re.I),
    "image.invaluable.com": re.compile(r"^/housePhotos/[A-Za-z0-9]+/\d+/\d+/H\d+-L\d+(?:_[a-z]+)?" + _EXT, re.I),
    "d32dm0rphc51dk.cloudfront.net": re.compile(r"^/[A-Za-z0-9_-]{10,40}/(?:large|larger|medium|small|square|tall|"
                                                r"normalized|main)" + _EXT, re.I),
    # "/00X0X_3ODQ7wZr0sV_0CI0t2_600x450.jpg": one file, no folder
    "images.craigslist.org": re.compile(r"^/[A-Za-z0-9]{5}_[A-Za-z0-9]{8,20}(?:_[A-Za-z0-9]{4,8})?_\d{2,4}x\d{2,4}c?"
                                        r"\.jpg$"),
}
IMAGE_HOSTS = tuple(_IMAGE_SHAPES)
_IMAGE_PATH = re.compile(r"^/[A-Za-z0-9._~/-]*\.(?:jpe?g|png|webp|gif)$", re.I)


def listing_image(src, stop=None):
    """A listing photo's url with its query string and fragment removed, if it is on a known listing-image
    host, has that host's listing-photo path shape, and names no one on the email's stop-list; else None.
    A photo is dropped rather than risk a name or place in its path."""
    try:
        parts = urlsplit(htmllib.unescape(src or "").strip())
    except ValueError:
        return None
    host = (parts.hostname or "").lower()
    if parts.scheme.lower() != "https" or parts.username or parts.password or parts.port or host not in IMAGE_HOSTS:
        return None
    path = parts.path
    if not _IMAGE_PATH.match(path) or "@" in path or not _IMAGE_SHAPES[host].match(path):
        return None
    if stop is not None and (stop(" ".join(re.split(r"[/._~-]+", path))) or stop.inside(path)):
        return None
    return f"https://{host}{path}"


def _images(node, stop=None):
    for inner in _walk(node):
        if inner.tag != "img":
            continue
        size = [inner.attrs.get("width", ""), inner.attrs.get("height", "")]
        if any(s.strip().rstrip("px") in ("0", "1", "2") for s in size if s):
            continue
        src = listing_image(inner.attrs.get("src", ""), stop)
        if not src or re.search(r"logo|pixel|spacer|icon|blank\.gif|/open|track|beacon|badge|social|facebook|twitter|"
                                r"instagram|pinterest|app-?store|google-?play|avatar|profile|signature", src, re.I):
            continue
        yield src, inner.attrs.get("alt", "")


# lines that would carry a person's name or address: forwarded-mail headers, reply attributions
# ("On Mon, Dec 7, 2026 at 8:00 PM Linda <...> wrote:") and greetings
_PERSONAL = re.compile(r"^(?:>\s*)*(?:(?:from|to|cc|bcc|date|sent|subject|reply-to)\s*:|-+\s*forwarded message|"
                       r"-+\s*original message|begin forwarded message|(?:hi|hello|dear|hey|greetings|howdy)\b(?![-'])|"
                       r"good (?:morning|afternoon|evening|day)\b|on\b[^\n]{0,160}\bwrote\s*:?\s*$)", re.I)
_WROTE = re.compile(r"\bwrote\s*:\s*$", re.I)


# lines written to the reader, not about the listing: "Hi Robert,", "1 new result for your saved
# search", "a new lot from an artist you follow", "within 250 mi of 34470", "Robert, we found...",
# "Robert Example's pick: ...", "Robert's watch list", "Robert, 2 new ...", "Good news, Robert!",
# "Thanks, Robert", "Happy Monday Robert", "Welcome back", "Only for Robert", "Picked by Robert",
# "Bob's Highwaymen alert", "Robert's daily digest", "12 mi from Ocala, FL"
_READER = re.compile(r"\byour (?:saved|search|alert|keyword|account|watch|follow|feed|profile|favou?rite)|\byou follow|"
                     r"\b(?:for|near|to) you\b|\bwithin \d+\s*(?:mi|miles|km)\b|\bthought of you\b|\bsaved search|"
                     r"\bwatch ?list\b|\bwe (?:found|picked|thought)\b|\bnew (?:match(?:es)?|results?|listings?|items?|lots?)"
                     r" (?:for|from|matching)\b|"
                     r"\b\d+\s+new\b[^\n]{0,40}?\b(?:results?|match(?:es)?|listings?|items?|lots?|finds?|alerts?)\b|"
                     r"\b\d+\s+new\s*[:!]|\b\d+(?:\.\d+)?\s*(?:mi|miles|km)\.?\s+(?:from|of|away)\b|"
                     r"\b(?:good|great|exciting) news\b|\bthanks?\b|\bthank you\b|\bwelcome\b|\bcongrat\w*|\bheads[- ]up\b|"
                     r"\bhappy\s+(?:(?:mon|tues|wednes|thurs|fri|satur|sun)day|weekend|holidays?|birthday|new year|"
                     r"thanksgiving|hanukkah|christmas)\b|\b(?:only|just|especially|exclusively|specially)\s+for\b|"
                     r"\b(?:picked|chosen|selected|recommended|curated|hand-?picked)\s+(?:out\s+|up\s+)?(?:for|by)\b|"
                     r"\b(?:picks?|favou?rites?|choice)\s*:|\bdigest\b|\bnewsletter\b|"
                     r"\w's\s+(?:[\w-]+\s+){0,2}(?:picks?|favou?rites?|finds?|choice|list|saved|alerts?|digest|updates?|"
                     r"roundup|matches|results|feed)\b|"
                     r"^\s*(?:[A-Z][\w'.-]*\s+){0,2}[A-Z][\w'.-]*\s*[,!]\s*(?:\d|(?-i:(?:we|here|you|your|check|look|this|"
                     r"these|there|new|good|great|just|today|did|don't|have|thought|take|see|guess|wow|fyi))\b)", re.I)
_SURNAMES = {last for _, _, last in artists.ARTISTS}
_LISTING_WORDS = {"lot", "highwaymen", "highwayman", "florida", "original", "estate", "signed", "vintage", "rare",
                  "antique", "auction", "sale", "sold", "featured", "item", "new", "painting", "listing", "title",
                  "artist", "gallery", "collection", "fine", "american", "early", "large", "small", "untitled",
                  "authentic", "genuine", "important", "museum", "black", "artwork", "oil"}


# words a real title may open or close with before a comma, dash or colon ("Beautiful, Rare Highwaymen ...",
# "... Oil, Indian River", "Price Drop: ..."): with these, such a piece is about the painting, not a name
_ABOUT_WORDS = _LISTING_WORDS | {
    "beautiful", "gorgeous", "stunning", "lovely", "huge", "listed", "famous", "iconic", "classic", "superb", "excellent",
    "nice", "unframed", "quality", "scene", "sea", "ocean", "moon", "moonlit", "night", "coastal", "tropical", "floral",
    "egret", "heron", "birds", "bird", "tree", "trees", "price", "drop", "reduced", "buy", "now", "just", "ending",
    "soon", "hot", "deal", "sponsored", "update", "collector", "collectors", "mid", "century", "the", "a", "an", "of",
    "and", "by", "on", "for", "sale", "lots", "piece", "pieces", "work", "works", "description", "size", "medium",
    "water", "moonlight", "dusk", "dawn", "lake", "lagoon", "bay", "inlet", "creek", "swamp", "cypress", "oak", "oaks",
    "pine", "pines", "cloud", "clouds", "storm", "surf", "wave", "waves", "shore", "coast", "dune", "dunes", "island",
    "boat", "boats", "sailboat", "dock", "cabin", "camp", "sky", "skies", "glade", "glades", "hammock", "prairie",
    "field", "fields", "grove", "mangrove", "mangroves", "flamingo", "flamingos", "pelican", "pelicans", "crane",
    "cranes", "ibis", "deer", "wetlands", "keys", "tropics", "paradise", "evening", "morning", "afternoon", "golden",
    "red", "blue", "green", "purple", "pink", "orange", "yellow", "autumn", "winter", "summer", "spring", "big",
    "two", "three", "style", "school", "impressionist", "folk", "outsider", "african", "acrylic", "watercolor",
    "print", "prints", "giclee", "lithograph", "poster", "mixed", "media", "panel", "masonite", "upson", "x"}
_NAME_WORD = r"[A-Z][\w'.-]*"


def _about(words, surnames=True):
    """Does any of these words say the piece is about the painting (an art or listing word, a number, a state
    code, or with surnames=True an artist's surname) rather than a name?"""
    for word in words:
        bare = re.sub(r"'s$", "", word.lower().strip("'.,-!?:"))
        if (not bare or (surnames and bare in _SURNAMES) or bare in _ABOUT_WORDS or artists._ART_WORD.fullmatch(bare)
                or re.search(r"\d", bare) or (len(word) == 2 and word.isupper() and word in _STATES)):
            return True
    return False


# "Bob, a Harold Newton ...", "Bob - a ...", "Bob — ...", "Psst, Bob: ...", "Still looking, Bob? ...": a name
# (one to three capitalised words, none about the painting) opening a title before a comma, dash, colon, ! or ?
_LEAD_NAME = re.compile(r"^\W*(?:(?i:psst+|yo|ok(?:ay)?|so|oh|o+h+|wow|look|fyi|ps|still\s+(?:looking|searching|hunting)|"
                        r"hey(?:\s+there)?|hi(?:\s+there)?)\b\W*)?((?:" + _NAME_WORD + r"\s+){0,2}" + _NAME_WORD
                        + r")\s*(?:[,:!?]|\s[-–—]+\s|[-–—]+\s)")
# "... picked out for Bob", "... oil, Bob": a name closing a title; ", Bob?" or ", Bob!" anywhere
_TAIL_NAME = re.compile(r"(?:\bfor|,)\s+((?:" + _NAME_WORD + r"\s+)?" + _NAME_WORD + r")\s*[.!?]*\s*$")
_MID_NAME = re.compile(r",\s*(" + _NAME_WORD + r")\s*[?!]")
# "Bobby's Highwaymen Watch: ...": a title opening with someone's possessive
_LEAD_POSSESSIVE = re.compile(r"^\W*(" + _NAME_WORD + r")'s\b")
# "Bob Smith in Ocala: ...", "Smith family pick: ...": whatever stands before a title's colon must be about the painting
_COLON_PREFIX = re.compile(r"^\s*([^:\n]{1,60}?)\s*:\s")
# in a forward, a line that reads like a person's note ("Grandma Jo has this same one", "Saw this at the flea")
_CHATTY = re.compile(r"\b(?:i|i'm|i've|i'd|i'll|im|me|my|mine|we|we're|our|ours|us|you|you're|your|yours|u|ur|she|her|"
                     r"hers|he|his|him|they|them|their|mom|mother|dad|father|grandma|grandpa|granny|nana|papa|aunt|auntie|"
                     r"uncle|sis|sister|bro|brother|cousin|honey|hon|dear|love|lol|omg|fyi|btw|saw|seen|look|looks|same|"
                     r"this one|just like|over (?:her|his|my|our) )\b|!{2,}|<-+|-+>", re.I)


def _addressed(text):
    """Is this title written to (or about) a person rather than about the painting? A name opening it before
    a comma, dash, colon, ! or ? ("Bob, a ...", "Psst, Bob: ..."), a possessive opening it ("Bobby's ..."),
    a name closing it ("... for Bob", "..., Bob?"), or a colon after words none of which is about the
    painting ("Bob Smith in Ocala: ...")."""
    text = (text or "").strip()
    for pattern in (_LEAD_NAME, _LEAD_POSSESSIVE, _TAIL_NAME, _MID_NAME):
        for m in pattern.finditer(text):
            if not _about(m.group(1).split()):
                return True
    m = _COLON_PREFIX.match(text)
    if m:
        words = re.findall(r"[\w'.-]+", m.group(1))
        if len(words) <= 6 and not _about(words, surnames=False) and not artists.match_artist(m.group(1)):
            return True
    return False


class StopList:
    """The people an email is from, to and about: every display name, address and local part in its
    From/To/Cc/Reply-To headers and in forwarded header blocks, plus the finder's own address. A line
    holding any of them (an address, a local part, a full name, or any one word of a name outside a
    Highwayman's own full name) is never read."""

    _GENERIC = {"highwaymen", "highwayman", "florida", "painting", "paintings", "art", "auction", "auctions", "alert",
                "alerts", "info", "noreply", "no-reply", "mail", "email", "news", "support", "hello", "team", "me",
                "you", "the", "and", "fwd", "undisclosed-recipients", "undisclosed recipients"} | {
                site["source"] for site in SITES} | {d.split(".")[0] for d in SENDER_DOMAINS}

    _HONORIFICS = {"mr", "mrs", "ms", "miss", "dr", "jr", "sr", "ii", "iii", "iv", "prof", "rev"}
    _ARTIST_NAMES = sorted((name.lower() for name, _, _ in artists.ARTISTS), key=len, reverse=True)

    def __init__(self, entries=()):
        phrases, self.solo = set(), set()
        for name, address in entries:
            name = re.sub(r"\s+", " ", (name or "").strip(" \"'<>()")).strip()
            address = (address or "").strip(" <>\"'").lower()
            if "@" not in address:  # "From: eBay" or "To: Robert": a display name only
                name, address = (name or address), ""
            if address and site_for_address(address) and automated_mailbox(address):
                address = ""  # a site's machine: its address names no one, but a person's display name on it does
                if not name or site_name(name):
                    continue
            if address:
                phrases.add(address)
                local = address.split("@", 1)[0]
                if len(local) >= 4:
                    phrases.add(local)
                # and its pieces as written ("ebay.jsmith1957" -> "jsmith1957")
                phrases.update(piece for piece in re.split(r"[._+-]+", local) if len(piece) >= 4 and re.search(r"\d", piece))
                # the words of a local part ("bob.smith1957" -> "bob", "smith"), unless they are about the art
                for piece in re.findall(r"[a-z]{3,}", local):
                    if piece not in self._GENERIC and not _about([piece], surnames=False):
                        self.solo.add(piece)
            words = [w.strip(".,'\"") for w in re.split(r"[\s,]+", name) if w.strip(".,'\"")]
            if not words or name.lower() in self._GENERIC:
                continue
            if len(words) > 1:
                phrases.add(" ".join(words).lower())
            for word in words:  # each word of a name: "Thanks, Robert!", "ROBERT, NEW ...", "Robert's picks"
                if len(word) >= 2 and word.lower() not in self._GENERIC and word.lower() not in self._HONORIFICS:
                    self.solo.add(word.lower())
        phrases = sorted((p for p in phrases if len(p) >= 3 and p not in self._GENERIC), key=len, reverse=True)
        self.pattern = re.compile(r"(?<![\w.+-])(?:" + "|".join(re.escape(p).replace(r"\ ", r"\s+") for p in phrases)
                                  + r")(?![\w])", re.I) if phrases else None
        # for text with no word breaks (a photo's path "RobertExample"): the longer names run together
        self.runs = {re.sub(r"[^a-z0-9]+", "", p.lower()) for p in phrases} | {w for w in self.solo if len(w) >= 4}
        self.runs = {run for run in self.runs if len(run) >= 4}
        self.word = re.compile(r"(?<![\w])(?:" + "|".join(re.escape(w) for w in sorted(self.solo, key=len, reverse=True))
                               + r")(?![\w])", re.I) if self.solo else None

    def __call__(self, line):
        """Does the line name anyone on the list? A first or last name of theirs anywhere in it counts,
        except inside a Highwayman's own full name ("Robert Butler" is the painter, not the reader)."""
        line = (line or "").strip()
        if self.pattern is not None and self.pattern.search(line):
            return True
        if self.word is None:
            return False
        rest = line.lower()
        for name in self._ARTIST_NAMES:
            rest = re.sub(r"(?<![\w])" + re.escape(name).replace(r"\ ", r"\s+") + r"(?![\w])", " ", rest)
        return bool(self.word.search(rest))

    def inside(self, text):
        """Does the text hold any of the names or addresses, even run together ("robertexample")?"""
        squashed = re.sub(r"[^a-z0-9]+", "", (text or "").lower())
        return any(run in squashed for run in self.runs)


_ADDRESS_LINE = re.compile(r"^[\s>]*(?:from|to|cc|bcc|reply-to)\s*:\s*(.+)$", re.I | re.M)
_ATTRIBUTION = re.compile(r"((?:[A-Z][\w'.-]*[ \t]+){0,3}[A-Z][\w'.-]*)?[ \t]*<([^<>\s]+@[^<>\s]+)>[ \t]*wrote\b", re.I)


def stop_list(message, texts=(), private=()):
    """The StopList for one email: its own headers, an attached original's, the header blocks and
    reply attributions inside its text, and the private addresses given (GMAIL_USER, forwarders)."""
    entries = [("", address) for address in private if address]
    messages = [message]
    for part in message.walk():
        if part.get_content_type() == "message/rfc822":
            payload = part.get_payload()
            inner = payload[0] if isinstance(payload, list) and payload else payload
            if hasattr(inner, "get_all"):
                messages.append(inner)
    for one in messages:
        for key in ("From", "To", "Cc", "Reply-To", "Sender"):
            entries += getaddresses([str(v) for v in (one.get_all(key) or [])])
    for text in texts:
        for m in _ADDRESS_LINE.finditer(text or ""):
            entries += getaddresses([m.group(1)])
            entries += [("", a) for a in re.findall(r"[\w.+-]+@[\w.-]+\.[a-z]{2,}", m.group(1), re.I)]
        for m in _ATTRIBUTION.finditer(text or ""):
            name = re.sub(r"^(?:[AP]M\b\s*)", "", m.group(1) or "", flags=re.I)
            entries.append((name, m.group(2)))
    return StopList(entries)


# a signature's start; phone numbers, street addresses and email addresses (also spelled out) anywhere in a
# line, as the publish-time scrubber finds them (finder/scrub.py)
_SIGNATURE = re.compile(r"^(?:--\s*|__+|sent from my\b.*|get outlook for\b.*)$", re.I)
_PHONE, _STREET, _EMAIL = scrub.PHONE, scrub.STREET, scrub.EMAIL


def _outside(line, stop=None):
    """A line from outside any listing: a forwarded-mail header, reply attribution, greeting, footer,
    account line, signature, words to the reader, or a line naming someone on the email's stop-list."""
    line = line.strip()
    return bool(_PERSONAL.match(line) or _WROTE.search(line) or _FOOTER.search(line) or _READER.search(line)
                or _SIGNATURE.match(line) or _STREET.search(line) or _PHONE.search(line) or "@" in line
                or _EMAIL.search(line) or (stop is not None and stop(line)))


def _impersonal(text, stop=None):
    return "\n".join(line for line in text.split("\n") if not _outside(line, stop))


_DETAIL = re.compile(r"\$\s?\d|(?i:\bUSD\b|\bbids?\b|\best(?:imate)?\b|\blocated\b|\b(?:ends?|ending|closes?|closing)\b)|"
                     r"\b[A-Z][A-Za-z.'-]+,\s*(?:[A-Z]{2}|Florida)\b|\([A-Z][A-Za-z .'/-]{1,40}\)")


# the words a listing's own detail lines are made of: prices, bids, estimates, closing times, shipping
_DETAIL_WORDS = frozenset("""price prices current high highest winning leading top opening starting start min minimum
    bid bids bidding est estimate estimates estimated buy it now or best offer offers obo free shipping postage handling
    left d h m s hr hrs min mins day days hour hours time ends end ending closes close closing closed auction date sale
    lot lots live starts begins usd us am pm et edt ct cst cdt pt pst pdt mt mst utc gmt sold realized hammer reserve
    no not met view item details watchers sponsored new used condition at on to""".split()) | set(_MONTHS) | {
    "january", "february", "march", "april", "june", "july", "august", "september", "october", "november", "december",
    "sept", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday", "mon", "tue", "tues", "wed",
    "thu", "thur", "thurs", "fri", "sat", "sun"}


def _detail_line(line):
    """Is the whole line one of a listing's own detail lines: a price/bid/estimate/closing-time line made
    only of those words and numbers, a town-and-state line ("Vero Beach, FL", "Located in Stuart, FL") or an
    auction house's name? In a forward, the listing's block ends at the first line that is none of these
    (the forwarder may have typed a note there: "Pickup in Gainesville, FL works for me", "Dec 20 is good")."""
    line = (line or "").strip(" ·•|-")
    if not line:
        return True
    if place_only(line) or labelled_place(line):
        return True
    label = _SELLER_LABEL.match(line)
    if _SELLER_NAME.match((label.group(1) if label else line).strip(" .,:")):
        return True
    words = re.findall(r"[A-Za-z][A-Za-z']*", _ANY_MONEY.sub(" ", line))
    return all(word.lower().strip("'") in _DETAIL_WORDS for word in words)


def _listing_lines(lines, at):
    """A forward's card: the title line, the detail lines just below it (up to the first other line) and
    the detail lines above it. Without a title line, the detail lines from the top down to the first other."""
    if at is None:
        end = next((i for i, line in enumerate(lines) if not _detail_line(line)), len(lines))
        return lines[:end]
    end = next((i for i in range(at + 1, len(lines)) if not _detail_line(lines[i])), len(lines))
    return [line for line in lines[:at] if _detail_line(line)] + lines[at:end]


def _has_details(text, title):
    """Does this text hold a listing's own details (price, bid, estimate, place, closing) besides its title?"""
    rest = text.replace(title, " ") if title else text
    return bool(_DETAIL.search(rest))


def _foreign(parent, node, cache, stop=None):
    """Does parent hold, besides node, text from outside the listing?"""
    for child in parent.children:
        if child is node:
            continue
        if any(_outside(line, stop) for line in _text(child, cache).split("\n")):
            return True
    return False


def _card(anchor, key, title, cache, stop=None):
    """The smallest element around the anchor that holds the listing's own details, never one that
    holds another listing or text from outside the listing, plus the id-free rows just after it (some
    layouts put the price in the next table row)."""
    node = anchor
    while not _has_details(_text(node, cache), title):
        parent = node.parent
        if parent is None or parent.tag in ("root", "html", "body") or not parent.keys <= {key} \
                or len(_text(parent, cache)) > CARD_MAX or _foreign(parent, node, cache, stop):
            break
        node = parent
    pieces = [_text(node, cache)]
    if node.parent is not None:
        siblings = node.parent.children
        index = next(i for i, child in enumerate(siblings) if child is node)
        added = 0
        for sibling in siblings[index + 1:index + 6]:
            if isinstance(sibling, _Node) and sibling.keys:
                break
            words = _text(sibling, cache)
            if not words:
                continue
            if any(_outside(line, stop) for line in words.split("\n")) or added + len(words) > CARD_MAX // 2:
                break
            pieces.append(words)
            added += len(words)
    lines = "\n".join(piece for piece in pieces if piece).split("\n")
    at = next((i for i, line in enumerate(lines) if title and title in line), None)
    if at is not None:  # the listing's block ends at the first line from outside it below its title (a signature)
        end = next((i for i in range(at + 1, len(lines)) if _outside(lines[i], stop)), len(lines))
        lines = lines[:end]
    return node, _impersonal("\n".join(lines), stop)


def _tile(node, key, cache, levels=3, stop=None):
    """The block around a card that may hold its photo: up a few levels, never into another listing,
    the email's top, or text from outside the listing."""
    for _ in range(levels):
        parent = node.parent
        if parent is None or parent.tag in ("root", "html", "body") or not parent.keys <= {key} \
                or len(_text(parent, cache)) > CARD_MAX or _foreign(parent, node, cache, stop):
            break
        node = parent
    return node


def _context(node, cache, stop=None, forwarded=False):
    """Section headings above a card (a digest's auction name and date), nearest first. Used for a
    sale's date only: never for a place, postal code or seller (a heading may be the reader's own place)."""
    for _ in range(8):
        parent = node.parent
        if parent is None:
            return ""
        siblings = parent.children
        index = next(i for i, child in enumerate(siblings) if child is node)
        found, outside = [], False
        for sibling in reversed(siblings[:index]):
            if isinstance(sibling, _Node) and sibling.keys:
                break
            lines = [line for line in _text(sibling, cache).split("\n") if line]
            if forwarded:
                lines = [line for line in lines if _detail_line(line)]
            for at in range(len(lines) - 1, -1, -1):
                if _outside(lines[at], stop):  # a greeting, header or forwarded-mail block: keep only what is below it
                    lines, outside = lines[at + 1:], True
                    break
            if lines:
                found.insert(0, "\n".join(lines))
            if outside or sum(len(w) for w in found) > CONTEXT_MAX:
                break
        text = "\n".join(found)[-CONTEXT_MAX:]
        if text:
            return text
        if outside:
            return ""  # above this card is the email's own header, not a section heading
        node = parent
    return ""


def as_date(today):
    """A date from a date or "YYYY-MM-DD"; today if neither."""
    if isinstance(today, datetime.date):
        return today
    try:
        return datetime.date.fromisoformat(today)
    except (TypeError, ValueError):
        return datetime.date.today()


# A title is published, so one holding a ZIP code (a saved search's heading, "Highwaymen near Ocala 34470")
# or crediting a person ("saved by Robert", "matches Robert's search", "for Robert & Linda") is never used.
# A painting title with a five-digit number in it is lost with them: publishing less is the rule here.
_TITLE_ZIP = re.compile(r"(?<![\d$,.])\d{5}(?:-\d{4})?(?![\d,.])")
_TITLE_CREDIT = re.compile(r"\b(?:saved|shared|sent|found|posted|added|spotted|picked)\s+by\b|\brecommends?\b|"
                           r"\bmatch(?:es|ed)?\s+[\w.-]+'s\b|\bvia\s+(?-i:[A-Z])|"
                           r"\bfor\s+(?-i:[A-Z][a-z]+)\s*(?:&|and|\+)\s*(?-i:[A-Z][a-z]+)", re.I)


def _title_ok(text, stop=None, forwarded=False):
    """Title-like, and not a line to the reader, a header, greeting, a line naming someone or written to or
    about a person ("Bob, a ...", "... for Bob"), nor one holding a ZIP code or crediting a person. In a
    forward, also not a line that reads like a note."""
    return (_title_like(text) and not _outside(text, stop) and not _addressed(text)
            and not _TITLE_ZIP.search(text) and not _TITLE_CREDIT.search(text)
            and not (forwarded and _CHATTY.search(text)))


def listings_from(root, sender_source, today, stop=None, forwarded=False):
    """Every listing in one parsed email body. sender_source: the site the email came from (for
    links whose real target a tracker hides), or None. stop: the email's StopList. forwarded: the body
    is a forward, so a card keeps only lines shaped like the listing's own (see _listing_lines)."""
    cache = {}
    groups = {}  # key -> {"anchors": [...], "found": resolve() result or None}
    for anchor in _anchors(root):
        href = anchor.attrs["href"]
        found = resolve(href)
        if found:
            key = found["id"]
        elif sender_source and looks_tracked(href) and _title_ok(_clean_title(_anchor_text(anchor, cache, stop)), stop):
            key = "hidden:" + re.sub(r"\W+", " ", _anchor_text(anchor, cache, stop).lower()).strip()
        else:
            continue
        group = groups.setdefault(key, {"anchors": [], "found": found, "href": htmllib.unescape(href)})
        group["anchors"].append(anchor)
        node = anchor
        while node is not None:
            node.keys.add(key)
            node = node.parent
    items = []
    for key, group in groups.items():
        item = _item(key, group, sender_source, today, cache, stop, forwarded)
        if item:
            items.append(item)
    return items


def _craigslist_town(card, title):
    """Craigslist's "(Town)" at the end of the listing's own title line."""
    for line in card.split("\n"):
        if title and title in line:
            m = re.search(r"\(([A-Za-z][A-Za-z .'/-]{1,40})\)\s*$", line)
            if m:
                return m.group(1).strip().title()
    return None


def _words(anchor, cache, stop, plain_ok):
    """A link's own words: an HTML link's text, or a plain-text link's line before it ("<title> - $price
    (Town) <url>") only when plain_ok (Craigslist's own alert linking to Craigslist). Nothing else: never a
    nearby line, a heading or the line above."""
    if _TEXT_ATTR in anchor.attrs:
        return anchor.attrs[_TEXT_ATTR] if plain_ok else ""
    return _anchor_text(anchor, cache, stop)


def _item(key, group, sender_source, today, cache, stop=None, forwarded=False):
    found = group["found"]
    plain_ok = sender_source == "craigslist" and found is not None and found["source"] == "craigslist"
    worded = [(a, _clean_title(_words(a, cache, stop, plain_ok))) for a in group["anchors"]]
    titled = [(a, t) for a, t in worded if _title_ok(t, stop, forwarded)]
    primary = max(titled, key=lambda pair: len(pair[1]))[0] if titled else group["anchors"][0]
    title = max((t for _, t in titled), key=len, default="")
    node, card = _card(primary, key, title, cache, stop)
    linked = [pair for a in group["anchors"] for pair in _images(a, stop)]  # photos inside the links
    images = linked + list(_images(_tile(node, key, cache, stop=stop), stop))
    # a link whose own words read like a title but are not one ("Bob, a Harold Newton ...") is written to
    # someone: its photo's alt text is not taken instead
    addressed = not title and any(_title_like(t) for _, t in worded)
    if not title and not addressed:  # a photo link: the alt text of a photo inside the link, nothing else
        title = next((_clean_title(alt) for _, alt in linked if _title_ok(_clean_title(alt), stop, forwarded)), "")
    if not title:
        return None  # a link with no words or alt text of its own gives no item
    if forwarded:  # a forwarder may type anywhere in what they forward: keep only the listing's own lines
        lines = card.split("\n")
        card = "\n".join(_listing_lines(lines, next((i for i, line in enumerate(lines) if title in line), None)))
    source = found["source"] if found else sender_source
    kind = BY_SOURCE.get(source, {}).get("kind", SHOP)
    title_at = max(card.find(title), 0)
    untitled = card.replace(title, " ") if title else card
    money = _money_fields(card, kind, title_at, source, untitled)
    if found is None:
        # a hidden tracker: only believe it is a listing if its card looks like one
        if money["price"] is None and "estimate_low" not in money and "current_bid" not in money:
            return None
        digest = hashlib.sha1(f"{sender_source}|{title.lower()}|{money['price'] or ''}".encode()).hexdigest()[:12]
        # the tracker link itself may carry a personal token and is never published: the site's front page is
        item = {"id": f"{source}:mail-{digest}", "source": source, "url": home_page(source)}
    else:
        item = dict(found)
    item.update(title=title, query_kind="direct", snippet="")  # email text is private: none of it is published
    item.update({k: v for k, v in money.items() if v is not None or k == "price"})
    item.setdefault("state", "")
    item.setdefault("town", "")
    item["image_url"] = images[0][0] if images else None
    if kind == AUCTION:
        when = find_date(card, today) or find_date(_context(node, cache, stop, forwarded), today)
        if when and not item.get("event_date"):
            item["event_date"] = when[0]
        if when and when[1] and when[2]:
            item["auction_ends"] = f"{when[0]}T{when[1]}"  # local time of the sale; the zone is not given
        seller = find_seller(card, title)  # the listing's own block only, never a heading above it
        if seller:
            item["seller"] = seller
    # a place only from an explicitly labelled line of the listing's own block ("Located in ...") or a
    # Craigslist "(Town)" title suffix; never a bare "City, ST 12345" line, never a postal code from text
    place = labelled_place(untitled)
    if not place and source == "craigslist":
        town = _craigslist_town(card, title)
        # only a real town (Craigslist's statewide search is Florida's): never "(ocala area)", "(my place)"
        if town and known_town(town, item.get("state") or "fl"):
            place = (town, item.get("state", ""))
    if place and not item.get("town"):
        item["town"] = place[0]
        if place[1]:
            item["state"] = place[1]
    body = _EMAIL.sub(" ", _URL_IN_TEXT.sub(" ", card))
    body = _PHONE.sub(" ", body)
    item["body"] = re.sub(r"\s+", " ", body).strip()[:BODY_MAX]
    return item


# where a forwarded message starts: Gmail, Outlook, Apple Mail, Yahoo, Thunderbird. A reply's quote
# (Gmail's bare gmail_quote, Apple Mail's <blockquote type="cite">, "On ... wrote:") is NOT a forward:
# a message from a forwarder with no real forward marker is not read at all.
_FORWARD_LINE = re.compile(r"^[\s>]*(?:-{2,}\s*(?:forwarded message|original message)\s*-*|begin forwarded message\s*:?|"
                           r"-{2,}\s*forwarded message\s*-{2,}|forwarded message\s*:?|-{5,}\s*original message\s*-{5,})\s*$",
                           re.I)
_OUTLOOK_RULE = re.compile(r"^[\s>]*_{10,}\s*$")  # Outlook's plain-text line above a forward's header block
_HEADER_LINE = re.compile(r"^(?:from|to|cc|bcc|date|sent|subject|reply-to)\s*:", re.I)
_OUTLOOK_NODE = (("id", re.compile(r"^(?:divRplyFwdMsg|appendonsend)$")),)
_FORWARD_HEADER_NODE = (("class", re.compile(r"(?:^|\s)gmail_attr(?:\s|$)")), ("id", re.compile(r"^divRplyFwdMsg$")))
# the element a mail client wraps a forwarded message in: whatever follows it is the forwarder's own writing
_FORWARD_CONTAINER = (("class", re.compile(r"(?:^|\s)(?:gmail_quote|yahoo_quoted|moz-forward-container)(?:\s|$)")),
                      ("type", re.compile(r"^cite$", re.I)))


def _names_site(line):
    return any(site_for_address(address) for address in re.findall(r"[\w.+-]+@[\w.-]+\.[a-z]{2,}", line, re.I))


def _header_block(lines):
    """(names an alert site in a From: line, lines after the header block) for the lines just below a
    forward marker; (False, ...) when they are not a header block whose From: names an alert site."""
    at = 0
    while at < len(lines) and (not lines[at].strip() or _FORWARD_LINE.match(lines[at]) or _OUTLOOK_RULE.match(lines[at])):
        at += 1
    named = False
    while at < len(lines) and (_HEADER_LINE.match(lines[at].strip()) or (  # a blank line inside the block
            not lines[at].strip() and at + 1 < len(lines) and _HEADER_LINE.match(lines[at + 1].strip()))):
        line = lines[at].strip()
        if line.lower().startswith("from:") and _names_site(line):
            named = True
        at += 1
    return named, lines[at:]


def forwarded_text(text):
    """Only the forwarded part of a plain-text forward: below its last real forward marker
    ("---------- Forwarded message", "Begin forwarded message:", "-----Original Message-----", or
    Outlook's "______" rule) whose header block's From: names an alert site, without the marker, the
    header block or ">" quoting. "" when there is no such marker."""
    lines = [re.sub(r"^(?:\s*>)+ ?", "", line) for line in (text or "").replace("\r\n", "\n").split("\n")]
    for start in reversed([i for i, line in enumerate(lines) if _FORWARD_LINE.match(line) or _OUTLOOK_RULE.match(line)]):
        named, rest = _header_block(lines[start + 1:])
        if named:
            return "\n".join(rest)
    return ""


def _is(node, rules):
    return any(pattern.search(node.attrs.get(attr, "")) for attr, pattern in rules)


def _markers(root):
    """Places a forward may start, in document order: (node's index in _walk order, child index or None)."""
    cache, found = {}, []
    for n, node in enumerate(_walk(root)):
        if node is not root and _is(node, _OUTLOOK_NODE):
            found.append((n, 0))
        if node.tag in ("b", "strong") and re.fullmatch(r"from\s*:", _text(node, cache), re.I):
            found.append((n, None))  # Outlook desktop: "<b>From:</b> eBay <ebay@ebay.com>"
        for at, child in enumerate(node.children):
            if isinstance(child, str) and _FORWARD_LINE.match(child.strip()):
                found.append((n, at))
    return found


def _cut(root, n, at):
    """Remove everything before the marker (n, at), at every level up to the root. Returns the block
    the marker is in."""
    node = next(node for i, node in enumerate(_walk(root)) if i == n)
    if at is None:  # a bold "From:": cut before it inside its parent
        block = node.parent
        at = next(i for i, child in enumerate(block.children) if child is node)
    else:
        block = node
    del block.children[:at]
    node = block
    while node.parent is not None:
        siblings = node.parent.children
        del siblings[:next(i for i, child in enumerate(siblings) if child is node)]
        node = node.parent
    return block


def _drop_after_container(block):
    """Remove everything after the forward's wrapper (Gmail's gmail_quote, Apple Mail's blockquote,
    Yahoo's yahoo_quoted, Thunderbird's moz-forward-container): a note typed below a forward is not the
    alert's. Without a wrapper (Outlook), nothing is removed here."""
    container = block
    while container is not None and not (container.tag == "blockquote" or _is(container, _FORWARD_CONTAINER)):
        container = container.parent
    node = container
    while node is not None and node.parent is not None:
        siblings = node.parent.children
        del siblings[next(i for i, child in enumerate(siblings) if child is node) + 1:]
        node = node.parent


def _forwarded_root(markup):
    """Cut a forwarded HTML email down to its forwarded part: below the LAST real forward marker whose
    header block's From: names an alert site. Everything before it (the forwarder's note and signature,
    an earlier forwarder's note in a forward of a forward) is removed, and so is the header block.
    None when there is no such marker (then nothing of this HTML part is read)."""
    count = len(_markers(_html_tree(markup)))
    for index in reversed(range(count)):
        root = _html_tree(markup)  # a fresh tree for each try: _cut changes the tree
        n, at = _markers(root)[index]
        block = _cut(root, n, at)
        named, _ = _header_block(_text(root, {}).split("\n"))
        if not named:
            continue
        _drop_after_container(block)
        for node in list(_walk(root)):
            if _is(node, _FORWARD_HEADER_NODE) and node.parent is not None:
                node.parent.children.remove(node)
        lines = _text(block, {}).split("\n")
        if block.parent is not None and any(child is block for child in block.parent.children) and all(_HEADER_LINE.match(line) or _FORWARD_LINE.match(line) for line in lines if line):
            block.parent.children.remove(block)  # the marker's block is only the header: drop it whole
        return root
    return None


def _forwarded_original(message):
    """The original alert attached to a forward (message/rfc822) when it is from a known site, else None."""
    for part in message.walk():
        if part.get_content_type() == "message/rfc822":
            payload = part.get_payload()
            inner = payload[0] if isinstance(payload, list) and payload else payload
            if hasattr(inner, "get") and site_for_address(parseaddr(str(inner.get("From", "")))[1]):
                return inner
    return None


def _gather(roots, source, today, stop, forwarded=False):
    by_id = {}
    for root in roots:
        for item in listings_from(root, source, today, stop, forwarded):
            first = by_id.setdefault(item["id"], item)
            for k, v in item.items():
                if first.get(k) in (None, "") and v not in (None, ""):
                    first[k] = v
    return list(by_id.values())


def parse_message(raw, forwarders=(), today=None, private=()):
    """Listings in one alert email (bytes). Returns (items, sender) where sender is the site name,
    "forwarded", or None for a sender we do not read (then nothing is parsed and items is []).
    private: addresses never to publish (GMAIL_USER); they and the forwarders join the email's stop-list.

    A forwarder's email is read only when original_sender() names an alert site AND it has a real
    forward marker (or the alert attached); an ordinary reply quoting someone is not read. The HTML
    part is read first; the plain-text part only when the HTML part gives no listing."""
    message = email.message_from_bytes(raw, policy=email.policy.default)
    if len(message.get_all("From") or []) != 1:
        return [], None  # no sender, or two: which one Gmail checked cannot be told
    sender = allowed_sender(str(message.get("From", "")), forwarders)
    if sender is None or (sender != "forwarded" and from_a_person(str(message.get("From", "")))):
        return [], None
    today = as_date(today)
    html_parts, text_parts = _parts(message)
    texts = text_parts + [_text(_html_tree(part), {}) for part in html_parts]
    stop = stop_list(message, texts, tuple(private or ()) + tuple(forwarders or ()))
    if sender == "forwarded":
        source = original_sender(message, "\n".join(texts))
        if source is None:
            return [], sender
        original = _forwarded_original(message)
        if original is not None:  # forwarded as an attachment: read only the attached alert
            html_parts, text_parts = _parts(original)
            html_roots, text_roots = [_html_tree(p) for p in html_parts], [_text_tree(p) for p in text_parts]
        else:  # read only what is below the forward marker; nothing of the forwarder's own writing
            html_roots = [root for root in (_forwarded_root(part) for part in html_parts) if root is not None]
            text_roots = [_text_tree(text) for text in (forwarded_text(part) for part in text_parts) if text.strip()]
    else:
        source = sender
        html_roots, text_roots = [_html_tree(p) for p in html_parts], [_text_tree(p) for p in text_parts]
    forwarded = sender == "forwarded"
    return (_gather(html_roots, source, today, stop, forwarded) or _gather(text_roots, source, today, stop, forwarded),
            sender)
