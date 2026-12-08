from finder import geo


def test_census_and_everyday_spellings_meet():
    assert geo.norm_place("Port St. Lucie city", census=True) == geo.norm_place("port st lucie") == "port saint lucie"
    assert geo.norm_place("Palm City CDP", census=True) == geo.norm_place("Palm City") == "palm city"
    assert geo.norm_place("Ft. Pierce") == "fort pierce"


def test_free_text_towns():
    assert geo.candidates("Palm City / Stuart") == (["palm city", "stuart"], None)
    assert geo.candidates("Stuart, FL") == (["stuart"], "fl")
    assert geo.candidates("Port Saint Lucie, Florida") == (["port saint lucie"], "fl")
    assert geo.candidates("PSL")[0] == ["port saint lucie"]


def test_sellers_own_map_spot_wins_and_is_rounded():
    spot = geo.locate({"lat": 27.315669, "lon": -80.225662, "town": "Jensen Beach"})
    assert spot == {"lat": 27.32, "lon": -80.23, "geo": "pin"}  # about a kilometre: never the seller's own house


def test_town_then_zip_then_area_then_region():
    assert geo.locate({"town": "Jensen Beach"})["geo"] == "town"
    assert geo.locate({"town": "Treasure Coast", "postal_code": "34957"})["geo"] == "zip"
    area = geo.locate({"postal_code": "329**"})
    assert area["geo"] == "area" and 27.5 < area["lat"] < 28.6
    assert geo.locate({"town": "Treasure Coast"}, home="fort pierce")["geo"] == "region"
    assert geo.locate({"town": "somewhere"}) is None


def test_state_comes_from_the_listing():
    savannah = geo.locate({"town": "Savannah", "state": "Georgia"})
    assert savannah["geo"] == "town" and 31.9 < savannah["lat"] < 32.2


def test_nearest_town_to_a_pin():
    assert geo.nearest_town(27.244, -80.241) == "Jensen Beach"  # at its centre
    assert geo.nearest_town(25.0, -70.0) is None  # out at sea
