"""The same painting offered on two sites, when the listings' own words say so.

Two live listings are taken as one painting ("same_as") only when all of these hold:
- both name the same artist, and neither is a print, a sale day or an unconfirmed find;
- they are on different websites (each lane is one website, except dealers, told apart by host);
- and either they link the very same image file (rare: two sites seldom share one), or their titles share the words that describe the painting
  itself (not the artist's name, the size, or words every listing uses like "original" or "Florida"):
  at least MIN_SHARED such words, at least MIN_OVERLAP of the shorter title's such words, and at least
  one of them not a subject the Highwaymen painted again and again (COMMON: poinciana, palm, river...);
- and, when both give a size, the sizes agree to within SIZE_SLACK inches on each side.

This is deliberately strict: two different "Poinciana" paintings by one artist are common, so a shared
subject word alone is never enough. The page says "may be the same painting" and shows both photos,
so the person makes the call.

Limits: a dealer title that gives only the artist and size ("H. Newton 24x30") has no words to match, and
photos are compared by address only, not by what they show; comparing the pictures themselves would need
an image library this stdlib-only finder does not carry. So many real cross-listings are not caught.
"""
import re
import urllib.parse

from .artists import ARTISTS

MIN_SHARED = 2
MIN_OVERLAP = 0.6
SIZE_SLACK = 1.0

# words that say nothing about which painting it is
GENERIC = set("""
a an and the of on in at by with from for to or is it its this that
original originals orig authentic genuine real rare vintage antique old signed signature hand painted
painting paintings painter art artist artwork piece work fine oil oils acrylic acrylics canvas board
upson masonite stretched panel o b ob o/b frame framed unframed frameless coa certificate hof hall fame
florida fl highwaymen highwayman highway man men legend legendary famous african american black
landscape scene beautiful lovely gorgeous stunning large small big medium jumbo huge mini unusual
inches inch in x by new listing lot estate collection collector sale price reduced obo free shipping
mr ms d deceased sketch study early late mid century circa period era member members
""".split())
# every artist's names and nicknames, and common misspellings: a name says who, not which painting
NAMES = {word for display, firsts, surname in ARTISTS
         for word in re.findall(r"[a-z]+", " ".join([display.lower(), surname, *firsts]))}
# subjects the Highwaymen painted again and again: shared alone, they say nothing about which painting
COMMON = set("""
royal poinciana tree palm river sunset sunrise beach ocean sea seascape surf wave marsh lagoon lake moon
moonlight backcountry everglade glade sky cloud bay inlet dune shore coast coastal water island cove
morning evening dusk dawn night day tropical scene view oak live cypress pine sabal coconut boat bird
heron egret wetland swamp creek indian banana lucie fort pierce vero
red pink orange purple yellow blue green gold golden white back country fire firesky hibiscus moss lily
""".split())
NAMES |= {"chico", "issac", "rl", "castro", "hezikiah", "mcclendon", "mclendon", "jr", "sr"}


def _stem(word):
    """palms -> palm, skies -> sky, beaches -> beach; never cypress -> cypres."""
    if word in COMMON or len(word) <= 4:
        return word
    if word.endswith("ies"):
        return word[:-3] + "y"
    if word.endswith(("ches", "shes", "sses", "xes")):
        return word[:-2]
    if word.endswith("s") and not word.endswith(("ss", "us")):
        return word[:-1]
    return word


def _host(listing):
    try:
        return urllib.parse.urlsplit(listing.get("url") or "").hostname or listing.get("source") or ""
    except ValueError:
        return listing.get("source") or ""


def _site(listing):
    source = listing.get("source")
    if source and source != "dealers":  # one lane is one website (craigslist regions, www and regional hosts)
        return source
    host = _host(listing).lower()
    return host[4:] if host.startswith("www.") else host


def words(listing):
    """The words of a listing's title that describe the painting itself."""
    title = (listing.get("title") or "").lower().replace("ponciana", "poinciana")
    name = NAMES | set(re.findall(r"[a-z]+", (listing.get("artist") or "").lower()))
    found = set()
    for word in re.findall(r"[a-z]+", title):
        if len(word) < 3 or word in GENERIC or word in name:
            continue
        found.add(_stem(word))
    return found


def _eligible(listing):
    flags = set(listing.get("flags") or [])
    artist = listing.get("artist") or ""
    return (listing.get("status") == "live" and listing.get("group") == "confirmed" and artist
            and "unknown" not in artist and not {"print", "event"} & flags)


def _sizes_agree(a, b):
    sa, sb = a.get("size"), b.get("size")
    if not sa or not sb:
        return True
    return abs(sa["w"] - sb["w"]) <= SIZE_SLACK and abs(sa["h"] - sb["h"]) <= SIZE_SLACK


def same_painting(a, b):
    if a.get("artist") != b.get("artist") or _site(a) == _site(b) or not _sizes_agree(a, b):
        return False
    if a.get("image_url") and a.get("image_url") == b.get("image_url"):
        return True
    wa, wb = words(a), words(b)
    shared = wa & wb
    shorter = min(len(wa), len(wb))
    return (len(shared) >= MIN_SHARED and bool(shared - COMMON) and shorter > 0
            and len(shared) / shorter >= MIN_OVERLAP)


def link(listings):
    """Set "same_as" (sorted ids) on each live listing that matches one on another site; clear it on the rest."""
    listings = list(listings)
    for listing in listings:
        listing.pop("same_as", None)
    by_artist = {}
    for listing in listings:
        if _eligible(listing):
            by_artist.setdefault(listing["artist"], []).append(listing)
    for group in by_artist.values():
        for i, a in enumerate(group):
            for b in group[i + 1:]:
                if same_painting(a, b):
                    a.setdefault("same_as", []).append(b["id"])
                    b.setdefault("same_as", []).append(a["id"])
    for listing in listings:
        if "same_as" in listing:
            listing["same_as"] = sorted(set(listing["same_as"]))
