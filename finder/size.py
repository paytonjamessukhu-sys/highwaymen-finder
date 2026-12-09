"""A painting's size, read from the words of its listing.

Sellers write sizes many ways: "24x36", "24 x 36", "24 X 36 Inches", '24" x 36"', "24 by 36", "23.5x23.5 In".
Only inches are read: a size followed by cm or mm is skipped. A size described as the frame's ("framed
30x42", "frame 30 x 42") is passed over for another size in the same words when there is one, since the
canvas is what the auction figures are sorted by; when the frame size is the only one given it is not used.

Buckets follow The Highwaymen Collector's 2025 tables (finder/data/realized_prices.json, "_sizes"):
S up to 320 square inches (16x20 and under), M 321 to 863, L 864 and up (24x36 and up).
"""
import re

MIN_SIDE, MAX_SIDE = 4, 96        # inches: smaller is a stamp or a misread, larger is not an easel painting
SMALL_MAX, MEDIUM_MAX = 320, 863  # square inches

_NUMBER = r"(\d{1,2}(?:\.\d{1,2})?|\d{1,2}\s?1/2)"
_INCH = r"""(?:\s?(?:"|”|''|in\b\.?|inch(?:es)?\b))?"""
_SIZE = re.compile(_NUMBER + _INCH + r"\s?(?:x|X|×|by)\s?" + _NUMBER + _INCH
                   + r"""(?!\s?(?:\d|cm\b|mm\b|centimet|millimet|ft\b|feet\b|'(?!')))""")
_FRAME = re.compile(r"\b(?:framed|frame|framing|overall|o/a|with frame|in frame)\b[^.,;|]{0,12}$", re.I)
_BEFORE = re.compile(r"[\d./]$")  # part of a longer number, a date or a fraction: "1940-19x40", "1/24x36"


def _inches(text):
    text = text.replace(" ", "")
    if "1/2" in text:
        return float(text.replace("1/2", "")) + 0.5
    return float(text)


def bucket(area):
    return "S" if area <= SMALL_MAX else "M" if area <= MEDIUM_MAX else "L"


def _label(number):
    return str(int(number)) if number == int(number) else f"{number:g}"


def read_size(*texts):
    """{"w", "h", "area", "bucket", "label"} for the first canvas size in the texts, or None.

    w is the smaller side. The texts are read in order (title first), and the first that gives a size wins.
    """
    for text in texts:
        if not text:
            continue
        for match in _SIZE.finditer(text):
            before = text[:match.start()]
            if _BEFORE.search(before.rstrip()) and not before.endswith(" "):
                continue
            try:
                a, b = _inches(match.group(1)), _inches(match.group(2))
            except ValueError:
                continue
            if not (MIN_SIDE <= a <= MAX_SIDE and MIN_SIDE <= b <= MAX_SIDE):
                continue
            w, h = sorted((a, b))
            found = {"w": w, "h": h, "area": int(round(w * h)), "bucket": bucket(w * h),
                     "label": f"{_label(w)} x {_label(h)} in"}
            if _FRAME.search(before):
                continue  # the frame's size: look for the canvas's
            return found
    return None
