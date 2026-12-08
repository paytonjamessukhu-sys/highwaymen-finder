"""Decide what a listing is: a confirmed find, a maybe, or junk to toss."""
import re

from .artists import match_artist, mentions_highwaymen

_WANTED = re.compile(r"\b(buying|wanted|we buy|i buy|cash paid|cash for|looking to buy|wtb)\b", re.I)
_STYLE = re.compile(r"\b(style|in the manner of|inspired|after)\b", re.I)
_STYLE_NEAR = re.compile(r"high\s?way\s?m[ae]n[\s\-']{0,3}(style|inspired|type|like)|(style|manner) of", re.I)
_PRINT = re.compile(r"\b(lithograph|litho|giclee|giclée|print|prints|poster|reproduction|repro|canvas transfer)\b", re.I)
_PAINTING = re.compile(r"\b(painting|paintings|landscape|oil on|upson)\b", re.I)
# words that say a listing is about art at all; a bare person's name ("Robert Butler") is not enough
_ARTY = re.compile(r"\b(paint\w*|oil|oils|canvas|board|art|artist|artwork|signed|original|framed|frame|landscape|"
                   r"seascape|sunset|sunrise|river|beach|palm|palms|poinciana|marsh|dunes?|everglades|florida)\b", re.I)
_NOT_ART = re.compile(r"\b(book|books|dvd|calendar|puzzle|magazine|t-?shirt|mug)\b", re.I)
# an ad for an auction or sale on a set day, not one painting for sale
_EVENT = re.compile(r"\b(auction|estate sale|art show)\b", re.I)
_WHEN = re.compile(r"\b(mon|tues?|wed|thu|thurs|fri|sat|sun)(day)?\b\.?|\b\d{1,2}/\d{1,2}\b|\b\d{1,2}\s?(am|pm)\b", re.I)

# Highwaymen "tells": words that, two or more together, make a loose-search hit with no artist name and no
# "highwaymen" worth a look. They rank, they do not authenticate (the Revere and Specialists guides say a
# frame or a board alone proves nothing). Sources, as gathered in research/edge/photo-matching.md
# ("Tells with sources"; re-checked by its verifier, edge_result.json "results"[3]):
#   upson          Wikipedia "Florida Highwaymen" ("painted on inexpensive upson board or masonite"); Revere
#                  Auctions guide ("most 1950s-60s Highwaymen paintings were done on inexpensive Upson
#                  construction board"); dealer listings ("24 x 36 on Upson", "Old Upson").
#   board          Masonite / "oil on board": Wikipedia (above); highwaymen.com's for-sale list ("Masonite").
#   crown molding  Wikipedia ("framed their paintings with crown molding"); City of Fort Pierce festival page.
#   poinciana      Revere ("vivid Florida landscapes of royal poinciana trees"); Wikipedia (Carroll's
#                  poinciana painting for the First Lady); dealer titles ("Royal Poinciana Masterpiece").
#   place          Fort Pierce: Wikipedia ("26 African American landscape artists from the area of Fort Pierce").
#                  Indian River and St. Lucie: suggested as search words in research/edge/marketplaces-price.md
#                  and thrift-estate.md (not quoted from a primary source). The three are one tell, so a
#                  seller's pickup town alone ("Port St. Lucie, Fort Pierce area") never makes two.
#   era            1950s / 1960s: Wikipedia ("paintings from the 1950s and early 60s era are more sought
#                  after"); Revere (above).
#   palette knife  a Craigslist McLendon listing ("Executed with brush and palette knife").
#   wet on wet     Revere ("Fast, wet-on-wet paint handling").
#   florida scene  "Florida landscape / backwaters / sunset": Wikipedia ("burnt-orange Florida skies",
#                  "Everglades scenes"); Revere ("backcountry marshes"); dealer titles ("backwater").
TELLS = [
    ("upson", re.compile(r"\bupson(?:\s?board)?\b", re.I)),
    ("board", re.compile(r"\bmasonite\b|\boil on board\b", re.I)),
    ("crown molding", re.compile(r"\bcrown\s?mou?lding\b", re.I)),
    ("poinciana", re.compile(r"\b(?:royal\s)?poincianas?\b", re.I)),
    ("place", re.compile(r"\bindian river\b|\b(?:fort|ft\.?)\s?pierce\b|\b(?:st\.?|saint)\s?lucie\b", re.I)),
    ("era", re.compile(r"\b(?:19)?[56]0'?s\b", re.I)),
    ("palette knife", re.compile(r"\bpalette\s?knife\b", re.I)),
    ("wet on wet", re.compile(r"\bwet[\s-]on[\s-]wet\b", re.I)),
    ("florida scene", re.compile(r"\bflorida (?:landscapes?|backwaters?|sunsets?)\b", re.I)),
]
MIN_TELLS = 2
# words that rule a tells-only hit out: copies, decor and job lots. The weak ones are read in the title only
# ("after" and "style" turn up in any long description).
_VETO = re.compile(r"\b(?:prints?|giclee|giclée|lithograph|litho|poster|reproductions?|repro|canvas transfer|"
                   r"hand[\s-]painted copy|wall decor|canvas art set)\b", re.I)
_VETO_TITLE = re.compile(r"\b(?:style|inspired|after|lot of)\b", re.I)


def classify(title, body="", query_kind="direct"):
    """Return {"group": "confirmed"|"maybe"|"junk", "artist": str|None, "flags": [...], "reason": str}.

    title: the listing's headline. body: its full text when the page has been read, else "".
    query_kind: "direct" if found by a highwaymen or artist-name search, "vague" if by a loose phrase.
    """
    title = title or ""
    text = f"{title} {body or ''}"
    if _WANTED.search(title):
        return _result("junk", None, [], "buying or wanted ad")
    if _STYLE_NEAR.search(title) or (_STYLE.search(title) and mentions_highwaymen(title)):
        return _result("junk", None, [], "style of, not attributed")
    if _NOT_ART.search(title):
        return _result("junk", None, [], "not a painting")
    if body and _STYLE_NEAR.search(body) and not match_artist(title):
        return _result("junk", None, [], "style of, not attributed")

    flags = ["print"] if _PRINT.search(title) or (body and _PRINT.search(body[:400])) else []
    if _EVENT.search(title) and _WHEN.search(title):
        flags = ["event"]
    artist = match_artist(title) or (match_artist(body) if body else None)
    if artist and not (mentions_highwaymen(text) or _ARTY.search(text)):
        return _result("maybe", artist, flags, "names a Highwaymen artist, but nothing says it is art")
    if artist:
        return _result("confirmed", artist, flags, "names a Highwaymen artist")
    if mentions_highwaymen(title):
        return _result("confirmed", None, flags, "title says highwaymen, no artist named")
    if mentions_highwaymen(text):
        return _result("maybe", None, flags, "only a loose match")
    if query_kind == "vague" and not flags and not vetoed(title, body):
        found = tells(text)
        if len(found) >= MIN_TELLS:
            return _result("maybe", None, flags, f"{len(found)} Highwaymen tells: {', '.join(found)}")
    return _result("junk", None, [], "no highwaymen mention")


def tells(text):
    """The Highwaymen tells in text, as the words that were written ("Upson board", "Fort Pierce"), one per
    kind of tell, in TELLS order."""
    found = []
    for _, pattern in TELLS:
        match = pattern.search(text or "")
        if match:
            found.append(re.sub(r"\s+", " ", match.group(0)))
    return found


def vetoed(title, body=""):
    """True when the words say copy, decor or job lot, which no number of tells outweighs."""
    return bool(_VETO.search(f"{title or ''} {body or ''}") or _VETO_TITLE.search(title or ""))


def worth_opening(title, query_kind="direct"):
    """Whether a search hit is worth reading in full: anything classify() keeps from the title alone, and a
    loose-search painting whose tells may be in the text (classify then needs MIN_TELLS of them)."""
    if classify(title, "", query_kind)["group"] != "junk":
        return True
    loose = classify(title, "", "direct")["reason"] == "no highwaymen mention"
    return query_kind == "vague" and loose and bool(_PAINTING.search(title)) and not vetoed(title)


def _result(group, artist, flags, reason):
    return {"group": group, "artist": artist, "flags": flags, "reason": reason}
