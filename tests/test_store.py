"""store.merge: a painting put up again under a new id ("relisted", "relist_of")."""
from finder.store import RELIST_DAYS, merge

TODAY = "2026-12-08"


def _item(key, title="Harold Newton Royal Poinciana 24x36", price=3500, image_url="https://i.ebayimg.com/a.jpg",
          artist="Harold Newton", source="ebay"):
    return {"id": key, "source": source, "title": title, "artist": artist, "group": "confirmed", "flags": [],
            "price": price, "image_url": image_url, "url": "u"}


def _gone(key="ebay:1", gone_on="2026-12-01", **fields):
    item = _item(key, **fields)
    return {key: dict(item, lanes=["ebay"], status="gone", gone_on=gone_on, first_seen="2026-11-01",
                      last_seen=gone_on, price_history=[{"date": "2026-11-01", "price": item["price"]}])}


def test_a_new_id_with_the_same_title_and_price_is_a_relist():
    merged = merge(_gone(image_url="https://i.ebayimg.com/old.jpg"), [_item("ebay:2")], TODAY, {"ebay"})
    new = merged["ebay:2"]
    assert new["relist_of"] == "ebay:1" and "relisted" in new["flags"] and new["status"] == "live"
    assert merged["ebay:1"]["status"] == "gone" and "relist_of" not in merged["ebay:1"]


def test_the_same_title_and_photo_at_a_new_price_is_a_relist():
    merged = merge(_gone(price=4000), [_item("ebay:2", price=3200)], TODAY, {"ebay"})
    assert merged["ebay:2"]["relist_of"] == "ebay:1"


def test_titles_are_compared_without_case_or_punctuation():
    old = _gone(title="Harold Newton - Royal Poinciana, 24x36!", image_url=None)
    merged = merge(old, [_item("ebay:2", title="HAROLD NEWTON Royal Poinciana 24x36", image_url=None)], TODAY, {"ebay"})
    assert merged["ebay:2"]["relist_of"] == "ebay:1"


def test_a_new_price_and_a_new_photo_is_not_a_relist():
    merged = merge(_gone(), [_item("ebay:2", price=3000, image_url="https://i.ebayimg.com/b.jpg")], TODAY, {"ebay"})
    assert "relist_of" not in merged["ebay:2"] and "relisted" not in merged["ebay:2"]["flags"]


def test_a_different_title_is_not_a_relist():
    merged = merge(_gone(), [_item("ebay:2", title="Harold Newton river scene 24x36")], TODAY, {"ebay"})
    assert "relist_of" not in merged["ebay:2"]


def test_no_price_and_no_photo_on_both_is_not_a_match():
    merged = merge(_gone(price=None, image_url=None), [_item("ebay:2", price=None, image_url=None)], TODAY, {"ebay"})
    assert "relist_of" not in merged["ebay:2"]


def test_a_different_artist_under_the_same_title_is_not_a_relist():
    merged = merge(_gone(title="Highwaymen painting"), [_item("ebay:2", title="Highwaymen painting", artist="Al Black")],
                   TODAY, {"ebay"})
    assert "relist_of" not in merged["ebay:2"]


def test_only_listings_gone_within_60_days_count():
    assert RELIST_DAYS == 60
    within = merge(_gone(gone_on="2026-10-09"), [_item("ebay:2")], TODAY, {"ebay"})  # 60 days
    too_old = merge(_gone(gone_on="2026-10-08"), [_item("ebay:2")], TODAY, {"ebay"})  # 61 days
    assert within["ebay:2"]["relist_of"] == "ebay:1" and "relist_of" not in too_old["ebay:2"]


def test_a_listing_still_live_is_not_relisted_by_its_twin():
    old = merge({}, [_item("ebay:1")], "2026-12-07", {"ebay"})
    merged = merge(old, [_item("ebay:1"), _item("ebay:2")], TODAY, {"ebay"})
    assert "relist_of" not in merged["ebay:2"]


def test_a_listing_that_ends_today_and_comes_back_today_under_a_new_id_is_a_relist():
    old = merge({}, [_item("ebay:1")], "2026-12-07", {"ebay"})
    merged = merge(old, [_item("ebay:2")], TODAY, {"ebay"})
    assert merged["ebay:1"]["status"] == "gone" and merged["ebay:2"]["relist_of"] == "ebay:1"


def test_a_listing_kept_by_a_failed_lane_is_not_taken_as_gone_or_relisted():
    old = merge({}, [_item("ebay:1")], "2026-12-07", {"ebay"})
    merged = merge(old, [_item("ebay:2")], TODAY, set())  # eBay failed today: ebay:1 is still live
    assert merged["ebay:1"]["status"] == "live" and "relist_of" not in merged["ebay:2"]


def test_each_gone_listing_is_claimed_once_and_the_latest_gone_wins():
    old = {**_gone("ebay:1", gone_on="2026-11-20"), **_gone("ebay:9", gone_on="2026-12-05")}
    merged = merge(old, [_item("ebay:2"), _item("ebay:3")], TODAY, {"ebay"})
    assert merged["ebay:2"]["relist_of"] == "ebay:9" and merged["ebay:3"]["relist_of"] == "ebay:1"
    merged = merge(_gone(), [_item("ebay:2"), _item("ebay:3")], TODAY, {"ebay"})
    assert [merged[key].get("relist_of") for key in ("ebay:2", "ebay:3")] == ["ebay:1", None]


def test_relist_of_and_the_flag_stay_on_later_days_and_the_old_one_is_not_claimed_again():
    day1 = merge(_gone(), [_item("ebay:2")], TODAY, {"ebay"})
    day2 = merge(day1, [_item("ebay:2"), _item("ebay:3")], "2026-12-09", {"ebay"})
    assert day2["ebay:2"]["relist_of"] == "ebay:1" and "relisted" in day2["ebay:2"]["flags"]
    assert "relist_of" not in day2["ebay:3"]


def test_the_same_id_coming_back_is_still_relisted_without_relist_of():
    merged = merge(_gone(), [_item("ebay:1")], TODAY, {"ebay"})
    assert "relisted" in merged["ebay:1"]["flags"] and "relist_of" not in merged["ebay:1"]
    assert merged["ebay:1"]["status"] == "live" and "gone_on" not in merged["ebay:1"]
