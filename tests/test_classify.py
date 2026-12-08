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


@pytest.mark.parametrize("text, artist", [
    ("Highwaymen painting by a Newton", "Newton (which one unknown)"),
    ("Highwaymen oil, a Buckner", "Buckner (which one unknown)"),
    ("Highwaymen painting attributed to a Daniels", "Daniels (which one unknown)"),
    ("Highwaymen painting. A Newton original", "Newton (which one unknown)"),
    ("Highwaymen painting, it is a H. Newton", "Harold Newton"),
    ("Highwaymen painting, a hair", "Alfred Hair"),
    ("Highwaymen R A McLendon", "Roy McLendon"),
    ("Highwaymen E. Hair", None),
    ("highwaymen e hair", None),
])
def test_the_article_a_before_a_surname_is_not_an_initial(text, artist):
    assert match_artist(text) == artist


def test_a_body_naming_a_newton_beside_highwaymen_stays_confirmed():
    got = classify("Vintage Florida river painting", "Bought from one of the Highwaymen, it is a Newton, oil on board")
    assert (got["group"], got["artist"]) == ("confirmed", "Newton (which one unknown)")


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


def test_vague_query_hit_with_two_tells_is_a_maybe():
    got = classify("Old Florida painting signed, Upson board, crown molding frame", query_kind="vague")
    assert got["group"] == "maybe" and got["artist"] is None
    assert got["reason"] == "2 Highwaymen tells: Upson board, crown molding"


def test_vague_query_hit_with_one_tell_is_no_longer_enough():
    # was a maybe while any loose-search painting was one; a single tell now is not
    assert classify("Old Florida painting signed, Upson board", query_kind="vague")["group"] == "junk"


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


# -- tells: loose-search hits with no artist and no "highwaymen" ------------------------------------
@pytest.mark.parametrize("title, body, count", [
    ("Vintage oil painting", "Oil on Masonite, royal poinciana tree, 1960s", 3),
    ("Florida sunset painting", "Bought in Fort Pierce in the 60s. Palette knife work.", 4),
    ("Old Florida backwaters oil", "wet-on-wet, Indian River", 3),
    ("Poinciana painting on upson", "", 2),
])
def test_two_or_more_tells_make_a_vague_hit_a_maybe(title, body, count):
    got = classify(title, body, query_kind="vague")
    assert got["group"] == "maybe" and got["artist"] is None and got["flags"] == []
    assert got["reason"].startswith(f"{count} Highwaymen tells: ")


def test_the_place_tells_count_once():
    # a seller's pickup town is not two tells
    got = classify("Landscape painting", "Pickup in Port St. Lucie, near Fort Pierce and the Indian River",
                   query_kind="vague")
    assert got["group"] == "junk"


@pytest.mark.parametrize("title, body", [
    ("Florida landscape painting, Highwaymen inspired", "upson board, 1960s"),   # caught earlier as style
    ("Florida sunset painting inspired by the old masters", "upson board, 1960s"),
    ("Florida landscape after Harold", "upson board, 1960s"),
    ("Lot of 5 Florida landscape paintings", "upson board, 1960s"),
    ("Florida landscape painting", "Giclee on canvas, royal poinciana, 1960s look"),
    ("Royal poinciana painting", "Hand painted copy of a 1960s upson board original"),
    ("Florida sunset canvas art set", "poinciana, 1960s"),
    ("Florida backwaters wall decor", "poinciana, masonite"),
    ("Florida landscape painting", "reproduction of a 1950s upson painting"),
])
def test_a_veto_beats_any_number_of_tells(title, body):
    assert classify(title, body, query_kind="vague")["group"] == "junk"


def test_tells_only_count_for_vague_searches():
    assert classify("Royal poinciana on upson board", query_kind="direct")["group"] == "junk"


def test_a_tell_does_not_change_a_confirmed_or_tossed_listing():
    assert classify("Harold Newton royal poinciana on upson", query_kind="vague")["group"] == "confirmed"
    assert classify("WANTED upson board poinciana paintings", query_kind="vague")["group"] == "junk"


def test_tells_reports_what_was_written():
    from finder.classify import tells
    assert tells("Oil on board, Ft. Pierce, 1950's, crown moulding") == ["Oil on board", "crown moulding", "Ft. Pierce", "1950's"]
    assert tells("a plain painting") == []


def test_worth_opening_keeps_reading_loose_paintings_whose_tells_may_be_in_the_text():
    from finder.classify import worth_opening
    assert worth_opening("Old Florida painting signed", "vague")
    assert worth_opening("HIGHWAYMEN PAINTING BY JAMES GIBSON", "direct")
    assert not worth_opening("Old Florida painting signed", "direct")
    assert not worth_opening("Florida giclee painting", "vague")
    assert not worth_opening("Buying Florida paintings", "vague")
    assert not worth_opening("Patio furniture", "vague")


# -- initials, as dealers and eBay sellers write the names -------------------------------------------
@pytest.mark.parametrize("title, artist", [
    ("H. Newton oil on board 24x36", "Harold Newton"),
    ("A.Hair river scene", "Alfred Hair"),
    ("R.A. McLendon Florida landscape", "Roy McLendon"),
    ("RA McLendon oil painting", "Roy McLendon"),
    ("M.A. Carroll poinciana painting", "Mary Ann Carroll"),
    ("L. Roberts original painting", "Livingston Roberts"),
    ("S. Newton signed oil", "Sam Newton"),
    ("W. Daniels beach scene painting", "Willie Daniels"),
    ("J. Gibson framed painting", "James Gibson"),
    ("Original painting by J. Gipson", "James Gibson"),
    ("James Gipson sunset", "James Gibson"),
])
def test_initials_beside_an_art_word_name_the_artist(title, artist):
    got = classify(title)
    assert (got["group"], got["artist"]) == ("confirmed", artist)


@pytest.mark.parametrize("text", [
    "E. Hair painting",                  # no Highwayman Hair starts with E
    "A. Hair salon chair, framed",       # a salon, not Alfred Hair
    "painting of a hair salon",          # lower case "a" is a word, not an initial
    "H. Newton",                         # no art word, no "highwaymen"
    "H. Newton physics textbook",
    "C. Smith oil painting",             # a common surname: initials alone are not enough
    "A. Black painting",
    "J. Smith landscape",
])
def test_initials_that_do_not_name_a_highwayman(text):
    assert match_artist(text) is None


def test_initials_that_name_nobody_are_not_guessed_from_the_surname():
    assert match_artist("Highwaymen E. Hair river scene") is None
    assert match_artist("E. Hair highwaymen") is None
    assert match_artist("Highwaymen river scene, signed Hair") == "Alfred Hair"


def test_initials_beside_highwaymen_still_count_for_any_surname():
    assert match_artist("Highwaymen C. Smith river") == "Cornell Smith"
    assert match_artist("Highwaymen painting, Gipson") == "James Gibson"
