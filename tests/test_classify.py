"""Titles are real ones from the 2026-12-08 Craigslist test sweep."""
import pytest

from finder.artists import ARTISTS, match_artist
from finder.classify import classify


def test_there_are_26_artists():
    assert len(ARTISTS) == 26


@pytest.mark.parametrize("title,artist", [
    ("Beautiful Original Highwaymen Al Black 24x36", "Al Black"),
    ("Original Highway Al Black 24x30", "Al Black"),
    ("HIGHWAYMEN PAINTING BY JAMES GIBSON", "James Gibson"),
    ("Highwaymen Original Sam Newton-Tangerine Treasure 24x48", "Sam Newton"),
    ("Florida Highwaymen Roy McClendon river scene", "Roy McLendon"),
    ("Highwaymen A. Hair moonlit river", "Alfred Hair"),
])
def test_named_artists_are_confirmed(title, artist):
    got = classify(title)
    assert (got["group"], got["artist"]) == ("confirmed", artist)


def test_shared_surname_without_first_name_is_not_guessed():
    assert match_artist("Highwaymen painting signed Newton") == "Newton (which one unknown)"


def test_common_surname_alone_is_not_an_artist():
    assert match_artist("Black framed mirror") is None
    assert match_artist("painting by John Smith") is None
    assert match_artist("vintage A. Hair salon chair") is None


@pytest.mark.parametrize("title", [
    "Highwaymen Paintings - A.E. Backus - Buying Now",
    "Buying Highwaymen Paintings, Backus, Hutchinson & other Fine art",
    "BUYING HIGHWAYMEN PAINTINGS",
    "*WANTED* Florida Highwaymen Paintings",
    "Highwaymen Style Painting by Philip Wilchynski",
    "Florida landscape painting in Highwaymen style by G. Hyatt",
    "UNUSUAL FLORIDA & 'FLA. HIGHWAYMEN STYLE' PAINTINGS!!",
    "Florida Highwaymen book signed",
])
def test_junk_is_tossed(title):
    assert classify(title)["group"] == "junk"


def test_print_is_kept_and_flagged():
    got = classify("Florida Highwayman Lithograph by Robert Butler entitled “Mallards in t")
    assert got["group"] == "confirmed" and got["artist"] == "Robert Butler" and got["flags"] == ["print"]


def test_body_only_mention_is_a_maybe():
    got = classify("Florida Landscape and Wildlife Scenic Paintings", body="Old Florida scenes like the highwaymen painted")
    assert got["group"] == "maybe" and got["artist"] is None


def test_vague_query_hit_is_a_maybe():
    assert classify("Old Florida painting signed, Upson board", query_kind="vague")["group"] == "maybe"


def test_unrelated_listing_from_direct_query_is_junk():
    assert classify("ART MASTERPIECES")["group"] == "junk"


def test_auction_announcement_is_kept_and_flagged_as_an_event():
    got = classify("HIGHWAYMEN & A.E. BACKUS ART AUCTION - Sat. 9/26 at 1pm")
    assert got["group"] == "confirmed" and got["flags"] == ["event"]


def test_a_painting_sold_by_auction_is_not_an_event():
    assert classify("Highwaymen Al Black painting, no reserve auction")["flags"] == []


def test_vague_hit_that_is_not_a_painting_is_junk():
    assert classify("Woody Woodpecker signed animation cel;art prints;other mediums", query_kind="vague")["group"] == "junk"


def test_a_bare_name_without_any_art_word_is_only_a_maybe():
    got = classify("Robert Butler")
    assert (got["group"], got["artist"]) == ("maybe", "Robert Butler")
    assert classify("Robert Butler signed oil")["group"] == "confirmed"
    assert classify("Isaac Knight river scene")["group"] == "confirmed"
