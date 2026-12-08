"""What a painting by each artist usually sells for, and how a listing's price compares.

Two kinds of figure, never mixed:

- basis "sales": what paintings actually SOLD for at auction, from the verified seed in
  finder/data/realized_prices.json. This is the only basis deal flags are judged against.
- basis "asking": the median of asking prices the finder has recorded itself (estimate() below).
  Used only for an artist the seed has no trustworthy sales figure for, and labelled as such.

How the sales figure is chosen (typical()):

1. Revere Auctions' median WITH buyer's premium, when Revere lists the artist (7 artists, 81 to 573
   results each over 3 years). That is what a buyer actually paid. It is used as published.
2. Otherwise The Highwaymen Collector's (THC) 2025 average hammer price x 0.8 (THC averages are means
   and run about 30% above medians, per the verifier) x 1.2 (a typical buyer's premium), rounded to
   the nearest $50.

Cut-offs for "too few sales to trust":
- Revere: at least MIN_REVERE_RESULTS results (every Revere artist has 81 or more today).
- THC publishes no per-artist sale counts, so a thin sample is recognised by its shape: when the
  2025 average is at least THIN_RATIO (70%) of the single top 2025 sale, almost every sale must have
  been near the top, which only happens with a handful of sales (with one sale, average = top).
  This drops Charles Walker (14,000 of 14,000), Alfonso Moran (15,875 of 21,000; THC itself says
  "there are very few sales of Moran paintings") and Ellis Buckner (3,065 of 3,300; THC says none of
  his top-quality paintings came to auction in 2025). Every other artist sits at 51% or below.
"""
import json
import pathlib
from statistics import median

SEED_FILE = pathlib.Path(__file__).resolve().parent / "data" / "realized_prices.json"
MIN_HISTORY = 5             # asking prices needed before the asking-price fallback says anything
MIN_REVERE_RESULTS = 30
THIN_RATIO = 0.7
MEAN_TO_MEDIAN = 0.8
BUYERS_PREMIUM = 1.2
REVERE_SOURCE = "Revere Auctions: median auction price incl. buyer's premium, {n} sales Jul 2023-Jun 2026"
THC_SOURCE = ("The Highwaymen Collector: 2025 average auction hammer price ${avg:,}, "
              "x0.8 to a median and x1.2 for buyer's premium (sale count not published)")

_seed_cache = {}


def load_seed(path=SEED_FILE):
    """The seed as {finder artist name: figures}. Seed names are mapped to the finder's own spellings."""
    path = pathlib.Path(path)
    if path not in _seed_cache:
        data = json.loads(path.read_text()) if path.exists() else {}
        names = data.get("_finder_names") or {}
        _seed_cache[path] = {names.get(name, name): figures for name, figures in (data.get("artists") or {}).items()}
    return _seed_cache[path]


def _round50(amount):
    return int(amount / 50 + 0.5) * 50


def typical(artist, seed=None):
    """{"typical": dollars, "basis": "sales", "n": int, "source": text} from real sales, or None when the
    seed does not have the artist or has too few sales to trust. n is 0 when the source does not publish
    a count (THC)."""
    if not artist or "unknown" in artist:
        return None
    figures = (load_seed() if seed is None else seed).get(artist)
    if not figures:
        return None
    revere, results = figures.get("revere_median_with_bp"), figures.get("revere_n_3yr") or 0
    if revere and results >= MIN_REVERE_RESULTS:
        return {"typical": int(revere), "basis": "sales", "n": int(results),
                "source": REVERE_SOURCE.format(n=results)}
    average, top = figures.get("thc_avg_hammer_2025"), figures.get("thc_top_hammer_2025")
    if not average or (top and average >= THIN_RATIO * top):
        return None
    return {"typical": _round50(average * MEAN_TO_MEDIAN * BUYERS_PREMIUM), "basis": "sales", "n": 0,
            "source": THC_SOURCE.format(avg=int(average))}


def estimate(artist, listings):
    """Return {"value", "n", "low", "high"} for an artist, or None until MIN_HISTORY priced originals exist.

    Uses each listing's latest asking price, live or gone. Prints, unpriced and unnamed listings are left out.
    These are ASKING prices, not sales.
    """
    if not artist or "unknown" in artist:
        return None
    prices = [item["price"] for item in listings
              if item.get("artist") == artist and item.get("price") and "print" not in item.get("flags", [])
              and item.get("group") == "confirmed"]
    if len(prices) < MIN_HISTORY:
        return None
    return {"value": int(median(prices)), "n": len(prices), "low": min(prices), "high": max(prices)}


def value_of(artist, listings, seed=None):
    """The sales figure when there is one; else the asking-price estimate, labelled basis "asking"; else None."""
    sales = typical(artist, seed)
    if sales:
        return sales
    asking = estimate(artist, listings)
    if not asking:
        return None
    return {"typical": asking["value"], "basis": "asking", "n": asking["n"],
            "source": f"median asking price of {asking['n']} listings the finder has seen (not sales)",
            "low": asking["low"], "high": asking["high"]}


def all_values(listings, seed=None):
    """Per artist: every artist with a trusted sales figure, plus artists in the listings with only an
    asking-price estimate. "value" repeats "typical" for pages written before the field was renamed."""
    seed = load_seed() if seed is None else seed
    artists = set(seed) | {item.get("artist") for item in listings if item.get("artist")}
    values = {}
    for artist in sorted(artists):
        found = value_of(artist, listings, seed)
        if found:
            values[artist] = dict(found, value=found["typical"])
    return values


def live_bid(listing):
    """An auction's current bid in whole dollars, or None when there is nothing to judge.

    A lane that reports a bid count but no bid is read as $1: the eBay lane once dropped every bid
    under $2 (0.99 truncated to 0, 1.50 to 1, then lost to the > $1 price rule), and reading those
    as "no bid" hid exactly the cheapest auctions from the underbid flag. An auction with neither a
    bid nor a bid count (an auction house lot with only an end time) stays None.
    """
    bid = listing.get("current_bid")
    if bid is not None:
        return bid
    auction = "auction" in listing["buying"] if listing.get("buying") else bool(listing.get("auction_ends"))
    if auction and isinstance(listing.get("bids"), int) and not listing.get("price"):
        return 1
    return None
