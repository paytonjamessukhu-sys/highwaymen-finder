"""Chairish, against pages saved on 2026-12-08 (tests/fixtures/chairish/).

The fixtures are real pages, trimmed to stay small:
- product_*.html: the <head> keeps its meta tags (canonical, og:, product:) but its inline scripts and
  styles are cut, and the body is cut after the JSON-LD blocks. product_10231741_sold_redirected.html
  is what a sold listing's address returned (a 301 to /collection/paintings, followed).
- sitemap_products_p45.xml: 123 of its 1,484 <url> entries (the first 120, the Miami painting, a
  Moroccan rug and the last one).
None of the saved sitemaps held a live Highwaymen listing, so the sweep tests copy a real <url> entry
and give it a Highwaymen slug and title (see _entry).
"""
import pathlib
import re
import urllib.robotparser

from finder.fetch import USER_AGENT, Blocked
from finder.sources import Context, chairish

FIXTURES = pathlib.Path(__file__).parent / "fixtures" / "chairish"
P45 = "https://www.chairish.com/sitemap_products.xml?p=45"
P44 = "https://www.chairish.com/sitemap_products.xml?p=44"
P43 = "https://www.chairish.com/sitemap_products.xml?p=43"
MIAMI_TITLE = "1970s Jack C. Lehrer “Boca Grande Beach” Oil on Canvas Board Painting, Framed"


def page(name):
    return (FIXTURES / name).read_text(errors="replace")


def _entry(product_id, slug, title):
    """A real <url> entry (the Miami painting's) with another id, slug and title."""
    real = re.search(r"<url><loc>https://www\.chairish\.com/product/38448944/.*?</url>", page("sitemap_products_p45.xml")).group(0)
    return (real.replace("38448944/1970s-jack-c-lehrer-boca-grande-beach-oil-on-canvas-board-painting-framed",
                         f"{product_id}/{slug}")
            .replace(MIAMI_TITLE, title))


def _sitemap(*entries):
    return page("sitemap_products_p45.xml").replace("</urlset>", "".join(entries) + "</urlset>")


def _ctx(fetch, old=None):
    return Context(fetch=fetch, env={}, today="2026-12-09", old=old or {})


# -- slugs ------------------------------------------------------------------------------------------

def test_slugs_naming_highwaymen_or_an_artist_match():
    # real Chairish slugs found by the research (listings since sold), plus a few written the same way
    for slug in ["vintage-highwaymen-sam-newton-oil-painting-on-board",
                 "dusk-on-the-saint-lucie-painting-by-sam-newton-framed",
                 "1974-original-florida-highwayman-framed-sunset-painting-by-deiorio",
                 "al-black-indian-river-sunset-oil-on-board",
                 "original-florida-landscape-by-mary-ann-carroll",
                 "roy-mcclendon-poinciana-tree-painting"]:
        assert chairish.slug_match(slug) is not None, slug
    assert chairish.slug_match("vintage-highwaymen-sam-newton-oil-painting-on-board") == 0  # opened first
    assert chairish.slug_match("dusk-on-the-saint-lucie-painting-by-sam-newton-framed") == 1


def test_black_rugs_bags_and_jewelry_do_not_match_al_black():
    # real slugs from the saved sitemaps (p45 and p1) that contain "al-black" without hyphens around it
    for slug in ["charcoal-black-background-unique-vintage-moroccan-rug-in-red-and-yellow",
                 "2020s-judith-leiber-snakeskin-crystal-black-day-evening-shoulder-clutch-bag",
                 "natural-black-calf-hide",
                 "early-20th-century-pair-of-french-neoclassical-black-ground-porcelain-lamps-attributed-to-samson",
                 "original-black-and-colorful-artwork-by-r-hunt-space-junk-15",
                 "vintage-sterling-silver-and-natural-black-onyx-ring"]:  # written for the test
        assert chairish.slug_match(slug) is None, slug


def test_no_saved_sitemap_entry_matches():
    entries = chairish.parse_sitemap(page("sitemap_products_p45.xml"))
    assert not [e["slug"] for e in entries if chairish.slug_match(e["slug"]) is not None]


# -- sitemaps ---------------------------------------------------------------------------------------

def test_newest_three_product_sitemaps_are_picked_from_the_index():
    assert chairish.newest_pages(page("sitemap.xml")) == [P45, P44, P43]
    # page 1 has no ?p=; new_products and collection sitemaps are not product sitemaps
    one = '<sitemap><loc>https://www.chairish.com/sitemap_products.xml</loc></sitemap>'
    assert chairish.newest_pages(one) == ["https://www.chairish.com/sitemap_products.xml"]


def test_product_sitemap_gives_title_place_and_image():
    entries = chairish.parse_sitemap(page("sitemap_products_p45.xml"))
    assert len(entries) == 123
    by_id = {e["product_id"]: e for e in entries}
    miami = by_id["38448944"]
    assert miami["title"] == MIAMI_TITLE and (miami["town"], miami["state"]) == ("Miami", "fl")
    assert miami["lastmod"] == "2026-12-07" and "&amp;" not in miami["image_url"]
    assert miami["url"] == "https://www.chairish.com/product/38448944/" + miami["slug"]
    # "Langweer, None" (the Netherlands): no US state, so no town either
    assert (by_id["38448469"]["town"], by_id["38448469"]["state"]) == ("", "")


# -- product pages ----------------------------------------------------------------------------------

def test_product_json_ld_is_read():
    whale = chairish.parse_product(page("product_38411871_live.html"), "38411871")
    assert whale["gone"] is False and whale["available"] is True
    assert whale["title"] == "Original Hand-Painted Whimsical Whale Painting in a Vintage Frame"
    assert whale["price"] == 325 and whale["seller"] == "Two Pink Parrots"
    assert (whale["town"], whale["state"]) == ("Chicago", "")  # addressRegion is "LFP": not a state
    assert whale["image_url"].startswith("https://chairish-prod.freetls.fastly.net/image/product/sized/")
    assert whale["body"].startswith("Hand-painted by master artists")
    miami = chairish.parse_product(page("product_38448944_miami.html"), "38448944")
    assert (miami["price"], miami["seller"], miami["town"]) == (250, "Miami Vintage Decor", "Miami")


def test_sold_listing_redirected_to_the_collection_is_gone():
    sold = page("product_10231741_sold_redirected.html")
    assert chairish.parse_product(sold, "10231741") == {"gone": True}
    # the collection page lists other products as JSON-LD; none of them is taken for this one
    without_canonical = re.sub(r'<link rel="canonical"[^>]*>', "", sold)
    assert chairish.parse_product(without_canonical, "38448944") is None


def test_placeholder_prices_are_dropped():
    assert chairish._price("1") is None and chairish._price("0") is None and chairish._price(None) is None
    assert chairish._price("1250.00") == 1250


def test_unknown_page_is_none():
    assert chairish.parse_product("<html>new look</html>", "1") is None


# -- the sweep --------------------------------------------------------------------------------------

class Site:
    """A fake chairish.com that counts requests."""

    def __init__(self, sitemap, products=None, index=None):
        self.sitemap, self.products, self.index, self.asked = sitemap, products or {}, index, []

    def __call__(self, url):
        self.asked.append(url)
        if url == chairish.INDEX:
            return self.index if self.index is not None else page("sitemap.xml")
        if "sitemap_products" in url:
            return self.sitemap if url == P45 else page("sitemap_products_p45.xml")  # older pages: no matches
        product_id = re.search(r"/product/(\d+)/", url).group(1)
        return self.products.get(product_id, page("product_10231741_sold_redirected.html"))


def test_sweep_returns_a_live_match_with_its_place_and_seller():
    miami = _entry("38448944", "florida-highwaymen-boca-grande-beach-oil-painting",
                   "Florida Highwaymen Boca Grande Beach Oil Painting")
    sold = _entry("10231741", "vintage-highwaymen-sam-newton-oil-painting-on-board",
                  "Vintage Highwaymen Sam Newton Oil Painting on Board")
    site = Site(_sitemap(miami, sold), {"38448944": page("product_38448944_miami.html")})
    items, stats = chairish.sweep(_ctx(site))
    assert stats["state"] == "online" and stats["matches"] == 2 and stats["gone"] == 1
    assert len(items) == stats["read"] == 1
    item = items[0]
    assert item["id"] == "chairish:38448944" and item["source"] == "chairish" and item["query_kind"] == "direct"
    assert item["url"] == "https://www.chairish.com/product/38448944/florida-highwaymen-boca-grande-beach-oil-painting"
    assert (item["price"], item["seller"], item["town"], item["state"]) == (250, "Miami Vintage Decor", "Miami", "fl")
    assert item["title"] == MIAMI_TITLE  # the product page's own title wins
    assert item["body"] and item["image_url"].startswith("https://")


def test_not_for_sale_is_skipped():
    miami = _entry("38448944", "highwaymen-painting", "Highwaymen Painting")
    out = page("product_38448944_miami.html").replace("http://schema.org/InStock", "http://schema.org/OutOfStock")
    items, stats = chairish.sweep(_ctx(Site(_sitemap(miami), {"38448944": out})))
    assert items == [] and stats["not_for_sale"] == 1


def test_request_budget_and_robots_are_respected():
    many = [_entry(str(39000000 + n), f"florida-highwaymen-painting-{n}", f"Florida Highwaymen Painting {n}")
            for n in range(15)]
    old_id = "39000003"
    old = {f"chairish:{old_id}": {"title": "Stored Highwaymen Title", "price": 900, "snippet": "stored words"}}
    site = Site(_sitemap(*many), {str(39000000 + n): page("product_38448944_miami.html").replace("38448944", str(39000000 + n))
                                  for n in range(15)})
    items, stats = chairish.sweep(_ctx(site, old))
    products = [url for url in site.asked if "/product/" in url]
    assert site.asked[0] == chairish.INDEX
    assert [url for url in site.asked if "sitemap_products" in url] == [P45, P44, P43]
    assert len(products) == stats["opened"] == chairish.MAX_PRODUCTS and len(site.asked) == 14
    assert len(products) == len(set(products))
    assert not any(f"/product/{old_id}/" in url for url in products)  # stored: never reopened
    assert stats["waiting"] == 4
    stored = next(item for item in items if item["id"] == f"chairish:{old_id}")
    assert (stored["title"], stored["price"], stored["body"]) == ("Stored Highwaymen Title", 900, "stored words")
    # newest first: the highest ids are the ones opened today
    assert f"/product/{39000014}/" in products[0]
    # every request is one the saved robots.txt allows
    rules = urllib.robotparser.RobotFileParser()
    rules.parse(page("robots.txt").splitlines())
    assert all(rules.can_fetch(USER_AGENT, url) for url in site.asked)
    assert not any("/search" in url for url in site.asked)


def test_junk_titles_are_not_opened():
    style = _entry("39000001", "florida-highwaymen-style-palm-painting", "Florida Highwaymen Style Palm Painting")
    site = Site(_sitemap(style))
    items, stats = chairish.sweep(_ctx(site))
    assert stats["matches"] == 1 and stats["opened"] == 0 and items == []


def test_sitemap_without_url_entries_is_a_layout_change():
    empty = page("sitemap_products_p45.xml").split("<url>")[0] + "</urlset>"
    items, stats = chairish.sweep(_ctx(lambda url: page("sitemap.xml") if url == chairish.INDEX else empty))
    assert items == [] and stats["state"] == "layout_changed"
    items, stats = chairish.sweep(_ctx(Site(empty, index="<sitemapindex></sitemapindex>")))
    assert items == [] and stats["state"] == "layout_changed" and "index" in stats["note"]


def test_product_pages_without_json_ld_are_a_layout_change():
    one = _entry("39000001", "highwaymen-painting", "Highwaymen Painting")
    items, stats = chairish.sweep(_ctx(Site(_sitemap(one), {"39000001": "<html>new look</html>"})))
    assert items == [] and stats["state"] == "layout_changed" and stats["unreadable"] == 1


def test_a_block_is_reported_and_never_retried():
    def refused(url):
        raise Blocked("www.chairish.com: answered 403")
    items, stats = chairish.sweep(_ctx(refused))
    assert items == [] and stats["state"] == "blocked" and "403" in stats["note"]

    # blocked on a product page: stop opening pages, keep what the sitemaps gave
    entries = [_entry(str(39000000 + n), f"highwaymen-painting-{n}", f"Highwaymen Painting {n}") for n in range(3)]
    site = Site(_sitemap(*entries))
    calls = []

    def fetch(url):
        calls.append(url)
        if "/product/" in url:
            raise Blocked("www.chairish.com: showed a bot check")
        return site(url)
    old = {"chairish:39000000": {"title": "Highwaymen Painting 0", "price": 500}}
    items, stats = chairish.sweep(_ctx(fetch, old))
    assert len([url for url in calls if "/product/" in url]) == 1
    assert stats["state"] == "online" and "bot check" in stats["note"]
    assert [item["id"] for item in items] == ["chairish:39000000"]


def test_other_errors_are_failed_not_raised():
    def broken(url):
        raise OSError("refused")
    items, stats = chairish.sweep(_ctx(broken))
    assert items == [] and stats["state"] == "failed"

    def pages_fail(url):
        if url == chairish.INDEX:
            return page("sitemap.xml")
        raise OSError("refused")
    assert chairish.sweep(_ctx(pages_fail))[1]["state"] == "failed"


# -- review fixes -----------------------------------------------------------------------------------

def _with_product(change, name="product_38448944_miami.html"):
    """The saved product page with its Product JSON-LD changed by change(product_dict)."""
    import json
    text = page(name)
    for block in re.findall(r'<script[^>]*type="application/ld\+json"[^>]*>(.*?)</script>', text, re.S):
        data = json.loads(block)
        if data.get("@type") == "Product":
            change(data)
            return text.replace(block, json.dumps(data))
    raise AssertionError("no Product JSON-LD")


def _set(path, value):
    def change(product):
        target = product
        for key in path[:-1]:
            target = target[key]
        target[path[-1]] = value
    return change


ODD_SHAPES = [_set(["offers", "seller"], "Miami Vintage Decor"), _set(["offers"], "250"), _set(["offers"], ["x"]),
              _set(["offers"], [None]), _set(["offers", "seller", "address"], "Miami, FL"),
              _set(["offers", "seller", "address", "addressRegion"], 5),
              _set(["offers", "seller", "address", "addressLocality"], ["Miami"]),
              _set(["offers", "seller", "name"], {"x": 1}), _set(["offers", "price"], "1e999"),
              _set(["offers", "price"], float("inf")), _set(["offers", "price"], [250]),
              _set(["name"], ["a", "b"]), _set(["description"], {"text": "x"}), _set(["image"], [5]),
              _set(["image"], [{"thumbnailUrl": 7}]), _set(["offers", "availability"], None)]


def test_odd_but_valid_json_ld_shapes_never_raise():
    for change in ODD_SHAPES:
        detail = chairish.parse_product(_with_product(change), "38448944")
        assert detail is None or isinstance(detail, dict)
        if detail:
            assert all(isinstance(detail[key], str) for key in ("title", "seller", "town", "state", "body"))
            assert detail["image_url"] is None or isinstance(detail["image_url"], str)
    assert chairish._price("1e999") is None and chairish._price(float("nan")) is None


def test_sweep_survives_a_seller_or_offers_given_as_text():
    entries = [_entry("38448944", "highwaymen-painting-a", "Highwaymen Painting A"),
               _entry("38448945", "highwaymen-painting-b", "Highwaymen Painting B")]
    pages = {"38448944": _with_product(_set(["offers", "seller"], "Miami Vintage Decor")),
             "38448945": _with_product(_set(["offers"], "250")).replace("38448944", "38448945")}
    items, stats = chairish.sweep(_ctx(Site(_sitemap(*entries), pages)))
    assert stats["opened"] == 2 and stats["state"] == "online"
    # a seller given as text has no address, so the place comes from the sitemap
    first = next(item for item in items if item["id"] == "chairish:38448944")
    assert (first["town"], first["state"], first["price"]) == ("Miami", "fl", 250)


def test_a_page_the_reader_trips_on_is_counted_unreadable(monkeypatch):
    def broken(page_text, product_id):
        raise KeyError("surprise")
    monkeypatch.setattr(chairish, "parse_product", broken)
    entries = [_entry("39000001", "highwaymen-painting", "Highwaymen Painting")]
    items, stats = chairish.sweep(_ctx(Site(_sitemap(*entries), {"39000001": "<html></html>"})))
    assert items == [] and stats["unreadable"] == 1 and stats["state"] == "layout_changed"


def _days(site, days, memory, old=None):
    results = []
    for day in days:
        results.append(chairish.sweep(Context(fetch=site, env={}, today=day, old=old or {}, memory=memory)))
    return results


def _opened(site):
    return [re.search(r"/product/(\d+)/", url).group(1) for url in site.asked if "/product/" in url]


def test_pages_opened_and_turned_down_are_not_opened_again():
    import urllib.error
    ids = {"39000001": "out of stock", "39000002": "sold", "39000003": "unreadable", "39000004": "removed (404)",
           "39000005": "junk once read", "39000006": "kept", "39000007": "network error"}
    miami = page("product_38448944_miami.html")
    pages = {
        "39000001": miami.replace("38448944", "39000001").replace("schema.org/InStock", "schema.org/OutOfStock"),
        "39000002": page("product_10231741_sold_redirected.html"),
        "39000003": "<html>new look</html>",
        "39000005": _with_product(_set(["description"], "A painting in the style of the Florida Highwaymen."))
        .replace("38448944", "39000005"),
        "39000006": _with_product(_set(["name"], "Highwaymen Painting by Harold Newton")).replace("38448944", "39000006"),
    }
    site = Site(_sitemap(*[_entry(pid, f"highwaymen-painting-{pid}", f"Highwaymen Painting {pid}") for pid in ids]),
                pages)

    def fetch(url):
        if "/product/39000004/" in url:
            site.asked.append(url)
            raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
        if "/product/39000007/" in url:
            site.asked.append(url)
            raise OSError("connection reset")
        return site(url)
    memory = {}
    (items, stats), = _days(fetch, ["2026-12-09"], memory)
    assert sorted(_opened(site)) == sorted(ids)  # the 404 and the network error were asked for too
    # the junk one is still handed over (run.py decides what is kept and tosses it) but is remembered
    assert sorted(item["id"] for item in items) == ["chairish:39000005", "chairish:39000006"]
    assert stats["junk"] == 1 and stats["fetch_errors"] == 2
    turned_down = {"39000001", "39000002", "39000003", "39000004", "39000005"}
    assert memory["chairish"]["turned_down"] == {pid: "2026-12-09" for pid in turned_down}

    # the next day: the kept one is stored, the turned-down ones are skipped, the network error is retried
    site.asked.clear()
    old = {"chairish:39000006": {"title": "Highwaymen Painting 39000006", "price": 250}}
    (items, stats), = _days(fetch, ["2026-12-10"], memory, old)
    assert _opened(site) == ["39000007"]
    assert stats["turned_down_before"] == 5
    assert memory["chairish"]["turned_down"] == {pid: "2026-12-09" for pid in turned_down}  # not re-dated

    # 21 days on they are still skipped; 22 days on they are forgotten and looked at once more
    site.asked.clear()
    _days(fetch, ["2026-12-30"], memory, old)
    assert _opened(site) == ["39000007"]
    site.asked.clear()
    _days(fetch, ["2026-12-31"], memory, old)
    assert sorted(_opened(site)) == sorted(turned_down | {"39000007"})
    assert set(memory["chairish"]["turned_down"].values()) == {"2026-12-31"}


def test_notes_older_than_21_days_are_pruned():
    memory = {"chairish": {"turned_down": {"1": "2026-11-01", "2": "2026-12-01", "3": "not a date"}}}
    _days(Site(page("sitemap_products_p45.xml")), ["2026-12-09"], memory)
    assert memory["chairish"]["turned_down"] == {"2": "2026-12-01"}
    memory = {"chairish": {"turned_down": ["junk"]}}  # a damaged note is started afresh
    _days(Site(page("sitemap_products_p45.xml")), ["2026-12-09"], memory)
    assert memory["chairish"]["turned_down"] == {}


def test_pages_unreadable_because_the_layout_changed_are_not_remembered():
    entries = [_entry(str(39000000 + n), f"highwaymen-painting-{n}", f"Highwaymen Painting {n}") for n in range(2)]
    memory = {}
    (items, stats), = _days(Site(_sitemap(*entries), {"39000000": "<html>new</html>", "39000001": "<html>new</html>"}),
                            ["2026-12-09"], memory)
    assert stats["state"] == "layout_changed" and memory["chairish"]["turned_down"] == {}


def test_a_block_on_a_later_sitemap_stops_everything_and_says_where():
    match = _entry("39000001", "highwaymen-painting", "Highwaymen Painting")
    stored = _entry("39000002", "highwaymen-painting-two", "Highwaymen Painting Two")
    site = Site(_sitemap(match, stored))

    def fetch(url):
        if url == P44:
            site.asked.append(url)
            raise Blocked("www.chairish.com: answered 429")
        return site(url)
    old = {"chairish:39000002": {"title": "Highwaymen Painting Two", "price": 400}}
    items, stats = chairish.sweep(_ctx(fetch, old))
    assert site.asked == [chairish.INDEX, P45, P44]  # neither P43 nor any product page
    assert stats["state"] == "blocked" and stats["note"] == "blocked after 1 of 3 product sitemaps: www.chairish.com: answered 429"
    assert [item["id"] for item in items] == ["chairish:39000002"]  # what was already read is kept


def test_robots_refusing_the_index_or_a_product_page_is_a_block():
    def refused(url):
        raise chairish.NotAllowed(url)
    items, stats = chairish.sweep(_ctx(refused))
    assert items == [] and stats["state"] == "blocked" and "robots.txt" in stats["note"]

    entries = [_entry(str(39000000 + n), f"highwaymen-painting-{n}", f"Highwaymen Painting {n}") for n in range(3)]
    site = Site(_sitemap(*entries))

    def fetch(url):
        if "/product/" in url:
            site.asked.append(url)
            raise chairish.NotAllowed(url)
        return site(url)
    items, stats = chairish.sweep(_ctx(fetch))
    assert len(_opened(site)) == 1 and stats["state"] == "online" and "stopped opening product pages" in stats["note"]


def test_the_sitemaps_state_is_dropped_when_the_product_page_names_another_town():
    # the sitemap says "Miami, FL"; the product page says Chicago with a junk region ("LFP")
    whale = _entry("38411871", "highwaymen-whale-painting", "Highwaymen Whale Painting")
    items, stats = chairish.sweep(_ctx(Site(_sitemap(whale), {"38411871": page("product_38411871_live.html")})))
    assert [(item["town"], item["state"]) for item in items] == [("Chicago", "")]
    # the same town (any case) keeps the sitemap's state
    same = page("product_38411871_live.html").replace('"addressLocality": "Chicago"', '"addressLocality": "MIAMI"')
    assert '"MIAMI"' in same
    items, stats = chairish.sweep(_ctx(Site(_sitemap(whale), {"38411871": same})))
    assert [(item["town"], item["state"]) for item in items] == [("MIAMI", "fl")]
