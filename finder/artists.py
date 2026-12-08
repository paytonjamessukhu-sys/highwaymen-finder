"""The 26 Florida Highwaymen (Florida Artists Hall of Fame, 2004) and name matching."""
import re

# (display name, first names / nicknames / initials that identify them, surname)
ARTISTS = [
    ("Curtis Arnett", ["curtis"], "arnett"),
    ("Hezekiah Baker", ["hezekiah"], "baker"),
    ("Al Black", ["al", "albert", "blood"], "black"),
    ("Ellis Buckner", ["ellis"], "buckner"),
    ("George Buckner", ["george"], "buckner"),
    ("Robert Butler", ["robert", "r"], "butler"),
    ("Mary Ann Carroll", ["mary ann", "maryann", "mary", "m a"], "carroll"),
    ("Johnny Daniels", ["johnny", "john"], "daniels"),
    ("Willie Daniels", ["willie"], "daniels"),
    ("Rodney Demps", ["rodney"], "demps"),
    ("James Gibson", ["james", "j"], "gibson"),
    ("Alfred Hair", ["alfred", "a"], "hair"),
    ("Isaac Knight", ["isaac"], "knight"),
    ("Robert Lewis", ["robert", "r l", "r"], "lewis"),
    ("John Maynor", ["john"], "maynor"),
    ("Roy McLendon", ["roy", "r a", "r"], "mclendon"),
    ("Alfonso Moran", ["alfonso", "pancho"], "moran"),
    ("Harold Newton", ["harold", "h"], "newton"),
    ("Lemuel Newton", ["lemuel", "lem"], "newton"),
    ("Sam Newton", ["sam", "samuel", "s"], "newton"),
    ("Willie Reagan", ["willie"], "reagan"),
    ("Livingston Roberts", ["livingston", "castro"], "roberts"),
    ("Cornell Smith", ["cornell", "pete"], "smith"),
    ("Charles Walker", ["charles"], "walker"),
    ("Sylvester Wells", ["sylvester"], "wells"),
    ("Charles Wheeler", ["charles", "chico"], "wheeler"),
]

# Surnames rare enough that, next to the word "highwaymen", they identify the artist alone.
DISTINCT_SURNAMES = {"arnett", "demps", "maynor", "mclendon", "buckner", "daniels", "newton", "hair",
                     "gibson", "carroll", "reagan", "moran", "wheeler", "knight", "butler"}

_SPELLINGS = {"mcclendon": "mclendon", "mc lendon": "mclendon", "carrol": "carroll", "mary-ann": "mary ann"}


def _norm(text):
    text = re.sub(r"[^a-z0-9 ]+", " ", (text or "").lower())
    for wrong, right in _SPELLINGS.items():
        text = re.sub(rf"\b{wrong}\b", right, text)
    return re.sub(r"\s+", " ", text).strip()


def mentions_highwaymen(text):
    return bool(re.search(r"\bhigh\s?way\s?m[ae]n\b|\bhiwaym[ae]n\b", _norm(text)))


def match_artist(text):
    """Return the artist's display name, "<Surname> (which one unknown)", or None.

    A full name (first name, nickname or initial + surname) always matches.
    A surname alone matches only beside the word "highwaymen", and only for distinctive surnames.
    """
    t = _norm(text)
    for name, firsts, surname in ARTISTS:
        for first in firsts:
            # a bare initial only counts when written directly before the surname
            initial = all(len(part) == 1 for part in first.split())
            if re.search(rf"\b{first} {surname}\b" if initial else rf"\b{first} (?:\w+ )?{surname}\b", t):
                if initial and not mentions_highwaymen(t):
                    continue  # "A. Hair" alone is too weak without "highwaymen"
                return name
    if mentions_highwaymen(t):
        for surname in sorted(DISTINCT_SURNAMES):
            if re.search(rf"\b{surname}\b", t):
                owners = [n for n, _, s in ARTISTS if s == surname]
                return owners[0] if len(owners) == 1 else f"{surname.capitalize()} (which one unknown)"
    return None
