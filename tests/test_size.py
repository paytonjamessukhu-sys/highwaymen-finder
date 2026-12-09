"""Reading a painting's size from its listing words."""
import pytest

from finder.size import read_size


@pytest.mark.parametrize("text, w, h", [
    ("H. Newton 24x36", 24, 36),
    ("Florida Highwaymen *original* Issac Knight 16 X 20", 16, 20),
    ('Al Black painting 24" x 36" on Upson', 24, 36),
    ("Al Black O/b Painting The Blue Scene 23.5x23.5 In", 23.5, 23.5),
    ("Mary Ann Carroll On Upson 24x36 Inches Original Frame", 24, 36),
    ("Al Black Original Oil Painting 53x35 Jumbo River Palm", 35, 53),
    ("Harold Newton 30 by 24 beach", 24, 30),
    ("Sam Newton 18 x 24 1/2 marsh", 18, 24.5),
    ("framed 30x42, canvas 24x36", 24, 36),
])
def test_sizes_are_read(text, w, h):
    size = read_size(text)
    assert (size["w"], size["h"]) == (w, h)


@pytest.mark.parametrize("text", [
    "Johnny Daniels (1954–2009) seascape",
    "Mary Ann Carroll (1940-2019) Oil On Canvas",
    "Painting 60 x 90 cm",
    "Lot 12345x20 river",
    "Chico Wheeler Signed Oil Painting X 2 Canvas",
    "framed 30x42",            # only the frame's size: not the painting's
    "Original 2x3 ft painting",
    "",
])
def test_non_sizes_are_not_read(text):
    assert read_size(text) is None


def test_buckets_follow_the_auction_tables():
    assert read_size("16x20")["bucket"] == "S"
    assert read_size("18x24")["bucket"] == "M"
    assert read_size("24x30")["bucket"] == "M"
    assert read_size("24x36")["bucket"] == "L"


def test_title_wins_over_snippet():
    assert read_size("Newton 24x36", "Also 12x16 study")["label"] == "24 x 36 in"
    assert read_size("Newton", "18x24 Upson")["label"] == "18 x 24 in"
