"""Take people's contact details out of what the site publishes.

Every lane's listings pass through scrub_listing before they are published (run.sort_finds and run.run call
it). In title, snippet and seller it removes the STANDARD ways of writing:
- a phone number: 10 digits as 3-3-4 ("772-555-1234", "(772) 555-1234", "772.555.1234", "772 555 1234",
  "7725551234", with or without a leading +1), or a local 3-4 number with a dash or dot ("555-1234");
- an email address ("bob.smith@gmail.com"), and the common spelled-out forms with a real ending or a known
  mail provider ("bob at gmail dot com", "bob(at)gmail.com", "bob [at] yahoo");
- a street address: a house number, up to three street words and a suffix such as St, Ave, Road, Drive or Way
  ("pickup at 1234 SE Elm Street"); a PO box;
- a ZIP code next to "FL", "Florida" or "zip" ("Stuart, FL 34994").

It is deliberately conservative: a normal painting title must never be damaged, so sizes ("24 x 36"), years,
prices without a "$" ("1,500"), lot and COA numbers, "St Lucie" (Saint, not Street) and "Sunset @ Indian River"
are left alone, and contrived spellings ("772 five five five 1234") are not chased. Sellers put these details
in their own public listings; the family's own details never reach a lane (the alerts lane reads only machine
mail sent straight from a site).

A title that holds a detail loses the part of it (between dashes, bars or commas) that held it, or just the
detail when it has no such parts; one left too short to read becomes "Highwaymen painting". A seller that holds
a detail, or does not read as a business's name, is not published; nor is a town that is not a known place,
a ZIP code from anywhere but a dealer's business address or an EstateSales link, or a Craigslist link's slug.
"""
import re
import unicodedata
from urllib.parse import unquote, urlsplit

from . import geo

FALLBACK_TITLE = "Highwaymen painting"
_CUT = "\x00"  # stands in for a removed detail until the text is tidied
_SEEN = "\x01"  # where a detail was, while the text around it is tidied

# -- phones ------------------------------------------------------------------------------------------
_PHONE_SEP = r"[ .\-\u2013\u2014/]?"
_PHONE_10 = re.compile(r"(?<![\w$#.,/])(?:\+?1[ .\-]?)?(?:\(\d{3}\)\s?|\d{3}" + _PHONE_SEP + r")\d{3}" + _PHONE_SEP
                       + r"\d{4}(?!\w|[.,]\d)")
_PHONE_7 = re.compile(r"(?<![\w$#.,/-])\d{3}[\-.]\d{4}(?![\w\-]|[.,]\d)")


_PHONE_GLUED = re.compile(r"(?i:(?<=\bcall)|(?<=\btext)|(?<=\bcell)|(?<=\bphone))(?:\+?1)?\d{10}(?!\w)")
_LABELLED = re.compile(r"(?i:\b(?:lot|item|no|number|sku|ref|inv|id|coa|cert|certificate|order|stock|#))\.?\s*[:#]?\s*$")


def _mark_phones(text):
    def cut(match):  # "Item 1234567890", "Lot #555-1234": a label's number, not a phone
        return match.group(0) if _LABELLED.search(text[max(0, match.start() - 14):match.start()]) else _CUT
    text = _PHONE_GLUED.sub(_CUT, text)
    return _PHONE_7.sub(cut, _PHONE_10.sub(cut, text))


# -- emails ------------------------------------------------------------------------------------------
_PROVIDERS = r"(?:gmail|googlemail|yahoo|ymail|hotmail|outlook|live|msn|aol|icloud|me|comcast|bellsouth|att|" \
             r"earthlink|verizon|cox|charter|spectrum|protonmail|proton)"
_EMAIL_PLAIN = re.compile(r"(?<![\w.+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,12}\b")
_AT = r"(?:\s*(?:@|\(\s*at\s*\)|\[\s*at\s*\]|\{\s*at\s*\})\s*|\s+at\s+)"
_DOT = r"(?:\s*(?:\.|\(\s*dot\s*\)|\[\s*dot\s*\])\s*|\s+dot\s+)"
_EMAIL_SPELLED = re.compile(r"(?<![\w.+-])[A-Za-z0-9._%+-]{1,64}(?:\s+dot\s+[A-Za-z0-9_%+-]{1,64}){0,3}" + _AT + r"(?:" + _PROVIDERS + r"(?:" + _DOT
                            + r"(?:com|net|org))?|[A-Za-z0-9-]+" + _DOT + r"(?:com|net|org|edu|us))\b", re.I)


def _mark_emails(text):
    return _EMAIL_SPELLED.sub(_CUT, _EMAIL_PLAIN.sub(_CUT, text))


# -- street addresses --------------------------------------------------------------------------------
_SUFFIXES = ("Street", "Avenue", "Ave", "Road", "Rd", "Boulevard", "Blvd", "Drive", "Dr", "Lane", "Ln", "Court",
             "Ct", "Way", "Terrace", "Ter", "Place", "Pl", "Circle", "Cir", "Parkway", "Pkwy", "Highway", "Hwy",
             "Trail", "Trl", "Trace", "Loop", "Cove", "Run", "Square", "Sq", "Point", "Pt", "Path")
# "St" before a saint's name is Saint, not Street ("St Lucie", "St. Augustine")
_SAINTS = r"(?:Lucie|Lucia|Johns?|Augustine|Petersburg|Pete|Cloud|Marys?|Simons|James|Andrews|Armands|George|Joseph)"
_SUFFIX = r"(?:(?i:" + "|".join(_SUFFIXES) + r")\b\.?|(?i:st)\b\.?(?!\s*(?i:" + _SAINTS + r")\b))"
_DIRECTION = r"(?:[NSEW]\.?\s?[NSEW]?\.?|North|South|East|West)"
_HOUSE_STREET = re.compile(r"(?<![\w$#./,])(?<![xX\u00d7] )(?<!by )(?<!of )(?P<num>\d{1,5})(?:-?[A-Za-z])?\s+(?:"
                           + _DIRECTION + r"\s+)?(?:(?!(?i:by|of|x|and|or|the|a|an)\b)[A-Za-z0-9][A-Za-z0-9']*\.?\s+){1,4}" + _SUFFIX)
_ADDRESS_CUE = re.compile(r"(?i:\b(?:at|pick\s*-?\s*up(?:\s+at)?|located(?:\s+at)?|address(?:\s+is)?)\s*)$")
_ART_AFTER = re.compile(r"\s+(?i:scenes?|paintings?|prints?|series|studies|study|views?|oils?|canvas)\b")
# Florida's numbered roads: "1234 A1A", "1234 US 1", "1234 US Highway 1", "1234 SR 70", "1234 CR 512"
_ROAD = re.compile(r"(?<![\w$#./,])(?P<num>\d{1,5})\s+(?:" + _DIRECTION + r"\s+)?(?:A1A\b|(?:US|U\.S\.|SR|S\.R\.|CR|C\.R\.)"
                   r"\s*(?:Highway|Hwy|Route|Rte)?\s*-?\s*\d{1,3}\b|State\s+(?:Road|Rd)\s+\d{1,3}\b)")
_PO_BOX = re.compile(r"\bP\.?\s?O\.?\s?Box\s*#?\s*\d+\b", re.I)


def _mark_streets(text):
    def cut(match):
        number = int(match.group("num"))
        year_like = len(match.group("num")) == 4 and 1900 <= number <= 2039
        cued = _ADDRESS_CUE.search(text[max(0, match.start() - 20):match.start()])
        if year_like and not cued:
            return match.group(0)  # "Harold Newton 1962 Moonlight Bay Road": a year, not a house
        if len(match.group("num")) <= 2 and not cued and _ART_AFTER.match(text, match.end()):
            return match.group(0)  # "Al Black 2 Dirt Road paintings": a count, not a house
        return _CUT
    return _PO_BOX.sub(_CUT, _ROAD.sub(cut, _HOUSE_STREET.sub(cut, text)))


# -- ZIP codes ---------------------------------------------------------------------------------------
_ZIP = re.compile(r"(?<=\b(?:FL|Fl|fl)\s)\d{5}(?:-\d{4})?\b|(?<=\bFL)\d{5}\b|"
                  r"(?<=\bFlorida\s)\d{5}(?:-\d{4})?\b|(?i:(?<=\bzip\s)|(?<=\bzip:\s)|(?<=\bzip code\s)|"
                  r"(?<=\bzipcode\s)|(?<=\bzip:)|(?<=\bzip))\d{5}(?:-\d{4})?\b|(?<=,\s)(?:FL|Florida)?\s?\d{5}-\d{4}\b")


_ZIP_AFTER_ADDRESS = re.compile(_CUT + r"(?:\s*,?\s*[A-Z][a-z]+(?:\s[A-Z][a-z]+)?,?)?\s*,?\s*(?:FL\s?)?\d{5}(?:-\d{4})?\b")


def _mark_zips(text):
    text = _ZIP_AFTER_ADDRESS.sub(lambda m: m.group(0)[:len(_CUT)] + m.group(0)[len(_CUT):].rstrip("0123456789-")
                                  .rstrip() + " " + _CUT, text)  # "1234 Elm St 34994", "1234 Elm St, Stuart 34994"
    return _ZIP.sub(_CUT, text)


def _mark(text, streets=True):
    """The text with every contact detail replaced by _CUT (emails first: they hold dots and digits). Without
    streets, a street address stays (a museum's or gallery's own public address)."""
    for marker in (_mark_emails, _mark_phones) + ((_mark_streets, _mark_zips) if streets else ()):
        text = marker(text)
    return text


def _normal(text):
    """Full-width and other compatibility forms as plain ones ("７７２", "bob＠gmail.com")."""
    return unicodedata.normalize("NFKC", str(text or "")).replace(_CUT, "").replace(_SEEN, "")


class Finder:
    """One kind of contact detail, asked like a regex: search() (or match(), the same: anywhere in the text)
    and sub(replacement, text)."""

    def __init__(self, marker):
        self._marker = marker

    def search(self, text):
        return True if _CUT in self._marker(_normal(text)) else None

    match = search

    def sub(self, replacement, text):
        return self._marker(_normal(text)).replace(_CUT, replacement)


PHONE, EMAIL, STREET, ZIP = Finder(_mark_phones), Finder(_mark_emails), Finder(_mark_streets), Finder(_mark_zips)

# -- tidying what is left ----------------------------------------------------------------------------
# words that lead into a removed detail ("call", "pickup at", "zip"): they go with it
_LEAD_IN = re.compile(r"(?:\b(?:call|calls|text|txt|phone|ph|tel|cell|mobile|contact|e-?mail|zip(?:\s?code)?|"
                      r"pick\s?-?\s?up\s+at|located\s+at|at|or|me|to)\b[\s:.#-]*)*#?\s*" + _CUT, re.I)
_PART_BREAK = re.compile(r"\s+[-–—|·•]+\s+|,\s+|;\s+")


def _close_gap(match):
    left, right = match.group(1).strip(), match.group(2).strip()
    end = re.search(r"[.!?]", right)
    if end:
        ended = match.string[:match.start()].rstrip().endswith((".", "!", "?"))
        return " " if ended else end.group(0) + " "
    if left and right:
        return left[:1] + " "
    return " "


def _tidy(text):
    """Close up the text where details were cut, leaving the rest of its punctuation as it was."""
    text = re.sub(r"[(\[]\s*" + _SEEN + r"(?:\s*" + _SEEN + r")*\s*[)\]]", _SEEN, text)
    text = re.sub(r"\s*([,;:/|·•–—-]*)\s*" + _SEEN + r"(?:\s*" + _SEEN + r")*\s*([,;:.!?/|·•–—-]*)", _close_gap, text)
    text = re.sub(r"[ \t]{2,}", " ", text).replace(" .", ".")
    return text.strip(" -–—|·•,;:#/\n")


def _drop_parts(marked):
    """Drop each part (between dashes, bars, commas) that held a detail, as long as another part is left."""
    pieces = re.split("(" + _PART_BREAK.pattern + ")", marked)  # part, break, part, break, ...
    parts = pieces[0::2]
    if all(_CUT in part or not part.strip() for part in parts) or not any(_CUT in part for part in parts):
        return marked
    out = ""
    for index in range(0, len(pieces), 2):
        if _CUT in pieces[index] or not pieces[index].strip():
            continue
        out += (pieces[index - 1] if out else "") + pieces[index]
    return out


def scrub_text(text, drop_parts=True, streets=True):
    """The text without phone numbers, email addresses, street addresses or ZIP codes. With drop_parts, a
    detail in one part of a text split by dashes, bars or commas takes that whole part with it, as long as
    another part is left ("Harold Newton painting - Bob 772 555 1234" -> "Harold Newton painting")."""
    if not text:
        return text
    marked = _mark(_normal(text), streets)
    if _CUT not in marked:
        return text
    if drop_parts:
        marked = _drop_parts(marked)
    return _tidy(_LEAD_IN.sub(_SEEN, marked).replace(_CUT, _SEEN))


def has_contact(text):
    return bool(text) and _CUT in _mark(_normal(text))


def _title_like(text):
    return len(text or "") >= 4 and bool(re.search(r"[A-Za-z]{3}", text or ""))


def scrub_title(title):
    clean = scrub_text(title)
    if clean == title:
        return title
    if not _title_like(clean):  # the part that held the detail was the title: keep it, less the detail
        clean = scrub_text(title, drop_parts=False)
    return clean if _title_like(clean) else FALLBACK_TITLE


def snippet_of(body, limit=220):
    """The first `limit` characters of a body, scrubbed BEFORE it is cut short: a detail cut in half
    ("Call 772-555-123") is no longer one the scrubber can find."""
    return (scrub_text(body or "", drop_parts=False) or "")[:limit]


# -- the other published fields ----------------------------------------------------------------------
# a seller is published only when it reads as a business or venue, never a person's or member's name
_BUSINESS = re.compile(r"\b(?:galler(?:y|ies)|antiques?|arts?|fine\s+art|auctions?|auctioneers?|estate|estates|"
                       r"vintage|decor|designs?|interiors?|home|homes|studios?|shop|shoppe|store|boutique|company|co|"
                       r"llc|inc|ltd|corp|collections?|collectibles|treasures|emporium|trading|museum|center|centre|"
                       r"library|theat(?:er|re)|society|foundation|club|market|marketplace|furniture|consignments?|"
                       r"modern|finds|goods|outlet|exchange|mall|hall|church|college|university|hotel|inn|park|"
                       r"festival|fair|association|gardens?|lodge|framing|frames|supply|enterprises|group|house|"
                       r"warehouse|resale|thrift|bazaar|highwaymen|florida)\b\.?", re.I)
# the lanes that set a seller themselves, from a fixed list of businesses
_PUBLIC_ADDRESS_LANES = {"events", "dealers"}
_SELLER_LANES = {"dealers", "events", "chairish"}  # galleries, venues and Chairish shop names: all public
# a ZIP code is published only from a dealer's business address or an EstateSales link's own path
_POSTAL_LANES = {"dealers"}
_CRAIGSLIST_STATEWIDE = re.compile(r"/view/d/[^/?#]+/(?P<key>[A-Za-z0-9]+)/?$")
_CRAIGSLIST_REGIONAL = re.compile(r"^/(?:(?P<cat>[a-z]{3,4})/)?(?:d/[^/?#]+/)?(?P<key>\d+)\.html$")
_CHAIRISH = re.compile(r"^/product/(?P<key>\d+)(?:/[^?#]*)?$")


_PERSON_NAME = re.compile(r"[A-Z][a-z'-]+\s+(?:[A-Z]\.?\s+)?[A-Z][a-z'-]+")


def public_seller(listing):
    seller = str(listing.get("seller") or "")
    if not seller or has_contact(seller):
        return None
    if listing.get("source") == "dealers" or _BUSINESS.search(seller):
        return seller
    if listing.get("source") in _SELLER_LANES and not _PERSON_NAME.fullmatch(seller.strip()):
        return seller  # a shop or venue name ("Two Pink Parrots", "OLLI at FAU Jupiter"), not "Jane Doe"
    return None


def public_town(town, state):
    """A town only when it is a known place: the whole text when every part of it is one ("Stuart, FL",
    "Ocala / Gainesville"), else the first known place in it, else nothing (a seller's own words: "PSL
    Sandpiper", "pickup 1234 se elm st")."""
    town = str(town or "").strip()
    if not town or has_contact(town):
        return ""
    names, named = geo.candidates(town.lower())
    if named and not names and len(town) <= 30:
        return town  # a state's name alone ("New York", "Florida")
    state = named or geo.STATES.get(str(state or "").lower(), state)
    known = [name for name in names if geo.is_place(name, state if state and len(state) == 2 else None)]
    if names and len(known) == len(names) and len(town) <= 60:
        return town
    return " ".join(word.capitalize() for word in known[0].split()) if known else ""


def _postal_from_url(listing, code):
    url = str(listing.get("url") or "")
    host = (urlsplit(url).hostname or "").lower()
    return (host == "estatesales.net" or host.endswith(".estatesales.net")) and f"/{code}/" in urlsplit(url).path


def public_url(url):
    """A link with no contact detail a seller typed in it: a Craigslist or Chairish link's title slug is
    dropped when it holds one."""
    url = str(url or "")
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    slug_words = unquote(parts.path).replace("-", " ").replace("/", " ")
    if (host == "craigslist.org" or host.endswith(".craigslist.org")) and has_contact(slug_words):
        # the slug is the seller's title; it goes only when it holds a contact detail (the slug-free shape
        # is not yet confirmed to open on Craigslist, so an ordinary link is left as it is)
        statewide = _CRAIGSLIST_STATEWIDE.search(parts.path)
        if statewide:
            return f"https://www.craigslist.org/view/d/listing/{statewide.group('key')}"
        regional = _CRAIGSLIST_REGIONAL.match(parts.path)
        if regional:
            category = f"{regional.group('cat')}/" if regional.group("cat") else ""
            return f"https://{host}/{category}{regional.group('key')}.html"
        return f"https://{host}/"
    if host.endswith("chairish.com"):
        product = _CHAIRISH.match(parts.path)
        slug = parts.path.rsplit("/", 1)[-1].replace("-", " ")
        if product and has_contact(slug):
            return f"https://www.chairish.com/product/{product.group('key')}"
    return url


def scrub_listing(listing):
    """Scrub a listing's published fields in place: title, snippet, seller, town, postal code and link.
    A postal code that may not be published is kept as _postal_code (not a published field) for the map."""
    if listing.get("title"):
        listing["title"] = scrub_title(listing["title"])
    if listing.get("snippet"):  # a venue's or gallery's street address is public, and where Dad has to go
        listing["snippet"] = scrub_text(listing["snippet"], drop_parts=False,
                                        streets=listing.get("source") not in _PUBLIC_ADDRESS_LANES)
    if "seller" in listing:
        seller = public_seller(listing)
        if seller:
            listing["seller"] = seller
        else:
            listing.pop("seller")
    if listing.get("town"):
        listing["town"] = public_town(listing["town"], listing.get("state"))
    code = listing.get("postal_code")
    if code and listing.get("source") not in _POSTAL_LANES and not _postal_from_url(listing, code):
        listing["_postal_code"] = listing.pop("postal_code")
    if listing.get("url"):
        listing["url"] = public_url(listing["url"])
    image = str(listing.get("image_url") or "")
    if image and has_contact(re.sub(r"[-_/+]+", " ", unquote(urlsplit(image).path))):
        listing.pop("image_url")  # a photo named after a title that held a phone number or address
    return listing
