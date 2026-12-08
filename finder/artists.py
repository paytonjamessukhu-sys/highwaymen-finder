"""The 26 Florida Highwaymen (Florida Artists Hall of Fame, 2004) and name matching."""
import re

# (display name, first names / nicknames that identify them, surname). Initials ("H. Newton") are
# worked out from the display name: see initials_artist.
ARTISTS = [
    ("Curtis Arnett", ["curtis"], "arnett"),
    ("Hezekiah Baker", ["hezekiah"], "baker"),
    ("Al Black", ["al", "albert", "blood"], "black"),
    ("Ellis Buckner", ["ellis"], "buckner"),
    ("George Buckner", ["george"], "buckner"),
    ("Robert Butler", ["robert"], "butler"),
    ("Mary Ann Carroll", ["mary ann", "maryann", "mary"], "carroll"),
    ("Johnny Daniels", ["johnny", "john"], "daniels"),
    ("Willie Daniels", ["willie"], "daniels"),
    ("Rodney Demps", ["rodney"], "demps"),
    ("James Gibson", ["james"], "gibson"),
    ("Alfred Hair", ["alfred"], "hair"),
    ("Isaac Knight", ["isaac"], "knight"),
    ("Robert Lewis", ["robert"], "lewis"),
    ("John Maynor", ["john"], "maynor"),
    ("Roy McLendon", ["roy"], "mclendon"),
    ("Alfonso Moran", ["alfonso", "pancho"], "moran"),
    ("Harold Newton", ["harold"], "newton"),
    ("Lemuel Newton", ["lemuel", "lem"], "newton"),
    ("Sam Newton", ["sam", "samuel"], "newton"),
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

_SPELLINGS = {"mcclendon": "mclendon", "mc lendon": "mclendon", "carrol": "carroll", "mary-ann": "mary ann",
              "gipson": "gibson"}

# Surnames whose initials form ("J. Gibson") names the artist beside an art word alone, without the word
# "highwaymen": the distinctive ones, plus Roberts, which dealers and eBay sellers write as "L. Roberts".
INITIAL_SURNAMES = DISTINCT_SURNAMES | {"roberts"}
# words that, within a few words of an initials name, say the listing is about a painting
_ART_WORD = re.compile(r"\b(paint\w*|oils?|canvas|board|upson|masonite|art|artist|artwork|signed|original|framed|"
                       r"frame|landscape|seascape|sunset|sunrise|river|beach|palms?|poinciana|marsh|everglades|"
                       r"backwaters?)\b")
_NEAR_WORDS = 5
# "A. Hair salon chair" is not Alfred Hair (read after the surname "hair" only)
_NOT_A_NAME = re.compile(r"^\s*(salon|dryer|clip|clips|brush|cut|cuts|stylist|care|extension|extensions|bow|tie|ties|"
                         r"band|bands|pin|pins|piece|spray|color|colour)\b", re.I)


def _norm(text):
    text = re.sub(r"[^a-z0-9 ]+", " ", (text or "").lower())
    for wrong, right in _SPELLINGS.items():
        text = re.sub(rf"\b{wrong}\b", right, text)
    return re.sub(r"\s+", " ", text).strip()


def mentions_highwaymen(text):
    return bool(re.search(r"\bhigh\s?way\s?m[ae]n\b|\bhiwaym[ae]n\b", _norm(text)))


def _tokens(text):
    """The words of text as _norm gives them, each with whether a full stop follows it in the text."""
    spelled = text or ""
    for wrong, right in _SPELLINGS.items():
        spelled = re.sub(rf"\b{wrong}\b", right, spelled, flags=re.I)
    spelled = re.sub(r"\b([A-Z])([A-Z])\b(?=\s+[A-Z])", r"\1 \2", spelled)  # "RA McLendon"
    return [(m.group().lower(), spelled[m.end():m.end() + 1] == ".") for m in re.finditer(r"[A-Za-z0-9]+", spelled)]


def _leads(text):
    """(initials, word, next word) for each word: the up to three one-letter words just before it.

    "a" or "i" without a full stop is the article or the pronoun, not an initial, when an initial follows
    it ("it is a H. Newton"); alone before a surname it is kept here, and match_artist drops it when it
    names nobody ("a Newton").
    """
    words = _tokens(text)
    for i, (word, _) in enumerate(words):
        lead = []
        for before, dotted in reversed(words[:i]):
            if len(before) != 1 or not before.isalpha() or len(lead) == 3:
                break
            if lead and before in ("a", "i") and not dotted:
                break
            lead.insert(0, (before, dotted))
        yield lead, word, words[i + 1][0] if i + 1 < len(words) else ""


def _is_article(lead):
    return len(lead) == 1 and lead[0][0] in ("a", "i") and not lead[0][1]


def _by_initial(letter, surname):
    """The one Highwayman with this surname whose first name starts with this letter, or None."""
    hits = [name for name, _, last in ARTISTS if last == surname and name[0].lower() == letter.lower()]
    return hits[0] if len(hits) == 1 else None


def initials_artist(text, highwaymen=None):
    """The artist an initials form names ("H. Newton", "A.Hair", "R.A. McLendon", "RA McLendon", "S M Wells"),
    or None.

    The first initial must be the first letter of exactly one Highwayman with that surname ("E. Hair" is
    nobody). Beside the word "highwaymen" (or with highwaymen=True, for text known to be about them, such
    as a Highwaymen dealer's stock) any such form counts. Otherwise it counts only when written the way
    dealers and eBay sellers write it, a capital initial with a full stop ("H. Newton", "A.Hair", "M.A.
    Carroll") or capitals run together ("RA McLendon"), with an art word within a few words, and only for
    INITIAL_SURNAMES ("C. Smith" or "A. Black" beside "painting" is too common a name to trust).
    """
    text = text or ""
    if highwaymen is None:
        highwaymen = mentions_highwaymen(text)
    if highwaymen:
        for lead, word, after in _leads(text):
            artist = lead and _by_initial(lead[0][0], word)
            if artist and not (word == "hair" and _NOT_A_NAME.match(after)):
                return artist
        return None
    spelled = text
    for wrong, right in _SPELLINGS.items():
        if " " not in wrong and "-" not in wrong:
            spelled = re.sub(rf"\b{wrong}\b", right, spelled, flags=re.I)
    pattern = rf"(?<![\w.])(?:([A-Z])\.\s?(?:[A-Z]\.\s?){{0,2}}|([A-Z])[A-Z]\s)((?i:{'|'.join(sorted(INITIAL_SURNAMES))}))\b"
    for match in re.finditer(pattern, spelled):
        letter = match.group(1) or match.group(2)
        artist = _by_initial(letter, match.group(3).lower())
        after = spelled[match.end():]
        if not artist or (artist == "Alfred Hair" and _NOT_A_NAME.match(after)):
            continue
        near = spelled[:match.start()].split()[-_NEAR_WORDS:] + after.split()[:_NEAR_WORDS]
        if _ART_WORD.search(_norm(" ".join(near))):
            return artist
    return None


def match_artist(text):
    """Return the artist's display name, "<Surname> (which one unknown)", or None.

    A full name (first name or nickname + surname) always matches. An initials form ("H. Newton") matches
    as initials_artist() says. A surname alone matches only beside the word "highwaymen", and only for
    distinctive surnames.
    """
    t = _norm(text)
    for name, firsts, surname in ARTISTS:
        for first in firsts:
            if all(len(part) == 1 for part in first.split()):
                continue  # initials: see initials_artist
            if re.search(rf"\b{first} (?:\w+ )?{surname}\b", t):
                return name
    artist = initials_artist(text)
    if artist:
        return artist
    if mentions_highwaymen(t):
        # initials that name nobody ("E. Hair": no Highwayman Hair starts with E) say it is someone else;
        # the article "a" is no initial ("a Newton" is one of the Newtons)
        bare = {word for lead, word, _ in _leads(text) if not lead or _is_article(lead)}
        for surname in sorted(DISTINCT_SURNAMES):
            if surname in bare:
                owners = [n for n, _, s in ARTISTS if s == surname]
                return owners[0] if len(owners) == 1 else f"{surname.capitalize()} (which one unknown)"
    return None
