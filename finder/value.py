"""Estimated market value per artist, from the asking prices we have recorded (not confirmed sales)."""
from statistics import median

MIN_HISTORY = 5


def estimate(artist, listings):
    """Return {"value", "n", "low", "high"} for an artist, or None until MIN_HISTORY priced originals exist.

    Uses each listing's latest asking price, live or gone. Prints, unpriced and unnamed listings are left out.
    """
    if not artist or "unknown" in artist:
        return None
    prices = [item["price"] for item in listings
              if item.get("artist") == artist and item.get("price") and "print" not in item.get("flags", [])
              and item.get("group") == "confirmed"]
    if len(prices) < MIN_HISTORY:
        return None
    return {"value": int(median(prices)), "n": len(prices), "low": min(prices), "high": max(prices)}
