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
    if mentions_highwaymen(text) or (query_kind == "vague" and _PAINTING.search(title) and not flags):
        return _result("maybe", None, flags, "only a loose match")
    return _result("junk", None, [], "no highwaymen mention")


def _result(group, artist, flags, reason):
    return {"group": group, "artist": artist, "flags": flags, "reason": reason}
