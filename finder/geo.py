"""Where a listing is, so every find gets a pin on the map.

Best first:
  pin     the seller's own map spot (most Craigslist listings show one), rounded to about 100 m
  town    the centre of the town named in the listing, from the US Census gazetteer
  zip     the centre of the listing's ZIP code
  area    the centre of a 3-digit ZIP area, when a site hides the rest of the ZIP ("329**")
  region  the home town of the Craigslist region it was posted in
Everything is offline: the gazetteer ships with the code (tools/build_places.py rebuilds it), so no
lookup ever goes to an outside service.
"""
import json
import math
import pathlib
import re

DATA = pathlib.Path(__file__).resolve().parent / "data"
PRECISION = ("pin", "town", "zip", "area", "region")

STATES = {
    "alabama": "al", "alaska": "ak", "arizona": "az", "arkansas": "ar", "california": "ca", "colorado": "co",
    "connecticut": "ct", "delaware": "de", "district of columbia": "dc", "florida": "fl", "georgia": "ga", "hawaii": "hi",
    "idaho": "id", "illinois": "il", "indiana": "in", "iowa": "ia", "kansas": "ks", "kentucky": "ky", "louisiana": "la",
    "maine": "me", "maryland": "md", "massachusetts": "ma", "michigan": "mi", "minnesota": "mn", "mississippi": "ms",
    "missouri": "mo", "montana": "mt", "nebraska": "ne", "nevada": "nv", "new hampshire": "nh", "new jersey": "nj",
    "new mexico": "nm", "new york": "ny", "north carolina": "nc", "north dakota": "nd", "ohio": "oh", "oklahoma": "ok",
    "oregon": "or", "pennsylvania": "pa", "rhode island": "ri", "south carolina": "sc", "south dakota": "sd",
    "tennessee": "tn", "texas": "tx", "utah": "ut", "vermont": "vt", "virginia": "va", "washington": "wa",
    "west virginia": "wv", "wisconsin": "wi", "wyoming": "wy", "puerto rico": "pr",
}
_CODES = set(STATES.values())
# the kind-of-place word the Census puts after every name ("Palm City CDP", "Fort Pierce city")
_CENSUS_SUFFIX = re.compile(r"\s+(city|town|village|cdp|borough|municipality|city and borough|metropolitan government|"
                            r"unified government|consolidated government|urban county|comunidad|zona urbana)$")
_WORDS = {"st": "saint", "ste": "sainte", "ft": "fort", "mt": "mount", "pt": "port", "n": "north", "s": "south",
          "e": "east", "w": "west"}
# what people write for some Florida places, mapped to the Census name
ALIASES = {"psl": "port saint lucie", "west palm": "west palm beach", "daytona": "daytona beach",
           "ormond": "ormond beach", "vero": "vero beach", "st pete": "saint petersburg", "nsb": "new smyrna beach",
           "ft laud": "fort lauderdale", "fll": "fort lauderdale", "jax": "jacksonville", "jax beach": "jacksonville beach"}
_SPLIT = re.compile(r"\s*(?:/|,|;|\||\(|\)|&|\+|\bnear\b|\barea\b|\bor\b)\s*")

_cache = {}


def norm_place(text, census=False):
    """'Port St. Lucie city' (census=True) and 'port st lucie' both -> 'port saint lucie'."""
    text = (text or "").lower().replace("'", "").replace(".", " ").replace("-", " ").replace("(balance)", " ")
    text = re.sub(r"[^a-z0-9 ]+", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    if census:
        text = _CENSUS_SUFFIX.sub("", text)
    words = [_WORDS.get(word, word) for word in text.split()]
    return " ".join(words)


def _load(name):
    if name not in _cache:
        path = DATA / f"{name}.json"
        _cache[name] = json.loads(path.read_text()) if path.exists() else {}
    return _cache[name]


def _zip3():
    if "zip3" not in _cache:
        sums = {}
        for code, (lat, lon) in _load("zips").items():
            total = sums.setdefault(code[:3], [0.0, 0.0, 0])
            total[0] += lat
            total[1] += lon
            total[2] += 1
        _cache["zip3"] = {key: [round(lat / n, 4), round(lon / n, 4)] for key, (lat, lon, n) in sums.items()}
    return _cache["zip3"]


def candidates(town):
    """The town names a free-text location might mean, best first, plus any state it names."""
    state, names = None, []
    for part in _SPLIT.split(town or ""):
        words = norm_place(part).split()
        while words and (words[-1] in _CODES or " ".join(words[-2:]) in STATES or words[-1] in STATES):
            tail = " ".join(words[-2:]) if " ".join(words[-2:]) in STATES else words[-1]
            state = state or STATES.get(tail, tail)
            words = words[: -len(tail.split())]
        name = " ".join(words)
        name = ALIASES.get(name, name)
        if name and name not in names:
            names.append(name)
    return names, state


def find_town(town, state="fl"):
    """[lat, lon] of a named town, or None."""
    names, named_state = candidates(town)
    places = _load("places")
    for name in names:
        for st in [named_state or state, state]:
            spot = places.get(f"{(st or '').lower()}|{name}")
            if spot:
                return spot
    return None


def is_place(name, state=None):
    """Is this one name, as candidates() gives it ("port saint lucie"), a Census place in the state (in any
    state when state is None)?"""
    if state:
        return f"{state.lower()}|{name}" in _load("places")
    if "names" not in _cache:
        _cache["names"] = {key.split("|", 1)[1] for key in _load("places")}
    return name in _cache["names"]


def nearest_town(lat, lon, state="fl", within_km=25):
    """The name of the Census place nearest a point in the given state, or None if none is close."""
    best, best_d = None, within_km
    scale = math.cos(math.radians(lat))
    for key, (plat, plon) in _load("places").items():
        st, name = key.split("|", 1)
        if state and st != state.lower():
            continue
        d = 111.2 * math.hypot(plat - lat, (plon - lon) * scale)
        if d < best_d:
            best, best_d = name, d
    return " ".join(word.capitalize() for word in best.split()) if best else None


def locate(item, state="fl", home=None):
    """Return {"lat", "lon", "geo"} for a listing, or None when nothing places it.

    item may carry lat/lon (the seller's map spot), town, postal_code. home: a fallback town name.
    """
    lat, lon = item.get("lat"), item.get("lon")
    if isinstance(lat, (int, float)) and isinstance(lon, (int, float)) and (lat or lon):
        # 2 decimals is about a kilometre: near enough to plan a drive, never a seller's own house
        return {"lat": round(lat, 2), "lon": round(lon, 2), "geo": "pin"}
    state = (item.get("state") or state or "").lower()
    state = STATES.get(state, state)
    spot = find_town(item.get("town"), state)
    if spot:
        return {"lat": spot[0], "lon": spot[1], "geo": "town"}
    code = re.sub(r"[^0-9*]", "", str(item.get("postal_code") or ""))
    if len(code) == 5 and code.isdigit() and code in _load("zips"):
        spot = _load("zips")[code]
        return {"lat": spot[0], "lon": spot[1], "geo": "zip"}
    if len(code) >= 3 and code[:3].isdigit() and code[:3] in _zip3():
        spot = _zip3()[code[:3]]
        return {"lat": spot[0], "lon": spot[1], "geo": "area"}
    spot = find_town(home, state) if home else None
    if spot:
        return {"lat": spot[0], "lon": spot[1], "geo": "region"}
    return None
