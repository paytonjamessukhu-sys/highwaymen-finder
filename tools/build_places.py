"""Rebuild finder/data/places.json and finder/data/zips.json from the US Census gazetteer files.

The Census publishes the centre point of every incorporated place, census-designated place and ZIP
code area, free to use. Download and unzip these, then run this once:
  https://www2.census.gov/geo/docs/maps-data/data/gazetteer/2024_Gazetteer/2024_Gaz_place_national.zip
  https://www2.census.gov/geo/docs/maps-data/data/gazetteer/2024_Gazetteer/2024_Gaz_zcta_national.zip

Usage: python tools/build_places.py PLACE_FILE.txt ZCTA_FILE.txt
"""
import csv
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from finder.geo import DATA, norm_place  # noqa: E402


def _rows(path):
    with open(path, newline="", encoding="utf-8") as handle:
        reader = csv.reader(handle, delimiter="\t")
        header = [name.strip() for name in next(reader)]
        for row in reader:
            yield dict(zip(header, (cell.strip() for cell in row)))


def build(place_file, zcta_file):
    places, land = {}, {}
    for row in _rows(place_file):
        key = f"{row['USPS'].lower()}|{norm_place(row['NAME'], census=True)}"
        area = int(row["ALAND"] or 0)
        if key not in places or area > land[key]:  # two places with one name in a state: keep the bigger
            places[key] = [round(float(row["INTPTLAT"]), 4), round(float(row["INTPTLONG"]), 4)]
            land[key] = area
    zips = {row["GEOID"]: [round(float(row["INTPTLAT"]), 4), round(float(row["INTPTLONG"]), 4)] for row in _rows(zcta_file)}
    DATA.mkdir(exist_ok=True)
    (DATA / "places.json").write_text(json.dumps(places, separators=(",", ":"), sort_keys=True))
    (DATA / "zips.json").write_text(json.dumps(zips, separators=(",", ":"), sort_keys=True))
    return len(places), len(zips)


if __name__ == "__main__":
    print("places, zips:", build(sys.argv[1], sys.argv[2]))
