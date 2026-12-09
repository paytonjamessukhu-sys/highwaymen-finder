"""A painting's size, read from the words of its listing.

Sellers write sizes many ways: "24x36", "24 x 36", "24 X 36 Inches", '24" x 36"', "24 by 36", "23.5x23.5 In".
Only inches are read: a size followed by cm or mm is skipped (in any letter case). A size that may be the
frame's ("framed 30x42", "frame 30 x 42", "30x42 framed") is passed over for another size in the same words
when there is one, since the canvas is what the auction figures are sorted by. When only such sizes are
given, the smallest is used if it is small (bucket S: the canvas can be no bigger than its frame) or if
there are two (the frame and, smaller, the canvas); otherwise none is used.

Buckets follow The Highwaymen Collector's 2025 tables (finder/data/realized_prices.json, "_sizes"):
S up to 320 square inches (16x20 and under), M 321 to 863, L 864 and up (24x36 and up), each edge with
BUCKET_SLACK (5%) of give: boards are often listed by their sight or trimmed size, and a 23x36 (828) or
23.5x35.5 is the 24x36 class, a 16.25x20.25 the 16x20 class. So S runs to 336 and L starts at about 821.
"""
import re

MIN_SIDE, MAX_SIDE = 4, 96        # inches: smaller is a stamp or a misread, larger is not an easel painting
SMALL_MAX, MEDIUM_MAX = 320, 863  # square inches
BUCKET_SLACK = 0.05

_NUMBER = r"(\d{1,2}(?:\.\d{1,2})?|\d{1,2}\s?1/2)"
_INCH = r"""(?:\s?(?:"|”|''|in\b\.?|inch(?:es)?\b))?"""
_SIZE = re.compile(_NUMBER + _INCH + r"\s?(?:x|X|×|by)\s?" + _NUMBER + _INCH
                   + r"""(?!\s?(?:\d|cm\b|mm\b|centimet|millimet|ft\b|feet\b|'(?!')))""", re.I)
_FRAME = re.compile(r"\b(?:framed|frame|framing|overall|o/a|with frame|in frame)\b[^.,;|]{0,12}$", re.I)
# "30x42 framed" or "30x42 overall", but not "30x24 w/frame 34x28", where the word starts the next size
_FRAME_AFTER = re.compile(r"\s?(?:framed|overall|o/a)\b(?![^.,;|]{0,12}\d)", re.I)
_BEFORE = re.compile(r"[\d./]$")  # part of a longer number, a date or a fraction: "1940-19x40", "1/24x36"


def _inches(text):
    text = text.replace(" ", "")
    if "1/2" in text:
        return float(text.replace("1/2", "")) + 0.5
    return float(text)


def bucket(area):
    return ("S" if area <= SMALL_MAX * (1 + BUCKET_SLACK)
            else "M" if area < (MEDIUM_MAX + 1) * (1 - BUCKET_SLACK) else "L")


def _label(number):
    return str(int(number)) if number == int(number) else f"{number:g}"


def read_size(*texts):
    """{"w", "h", "area", "bucket", "label"} for the first canvas size in the texts, or None.

    w is the smaller side. The texts are read in order (title first), and the first that gives a size wins.
    """
    frames = []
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
            if _FRAME.search(before) or _FRAME_AFTER.match(text, match.end()):
                frames.append(found)
                continue  # may be the frame's size: look for the canvas's
            return found
    if frames:
        smallest = min(frames, key=lambda size: size["area"])
        if smallest["bucket"] == "S" or len(frames) > 1:
            return smallest
    return None
