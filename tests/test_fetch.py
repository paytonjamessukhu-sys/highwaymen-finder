import io
import urllib.error
from email.message import Message

import pytest

from finder.fetch import Blocked, Fetcher, NotAllowed


class Reply(io.BytesIO):
    def __init__(self, body, headers=None):
        super().__init__(body.encode() if isinstance(body, str) else body)
        self.headers = Message()
        for key, value in (headers or {}).items():
            self.headers[key] = value
        if "Content-Type" not in self.headers:
            self.headers["Content-Type"] = "text/html; charset=utf-8"

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def http_error(url, code, body=""):
    return urllib.error.HTTPError(url, code, "x", Message(), io.BytesIO(body.encode()))


class Site:
    """A fake web: {url: body or exception or callable}. Records every request with its time."""

    def __init__(self, pages):
        self.pages, self.asked, self.now = pages, [], 0.0

    def opener(self, request, timeout):
        self.asked.append((request.full_url, self.now, request.get_header("User-agent")))
        page = self.pages.get(request.full_url, http_error(request.full_url, 404))
        if isinstance(page, Exception):
            raise page
        return Reply(page)

    def sleep(self, seconds):
        self.now += seconds

    def clock(self):
        return self.now

    def fetcher(self, gap=2.5):
        return Fetcher(gap=gap, opener=self.opener, sleep=self.sleep, clock=self.clock)


def test_says_who_it_is_reads_robots_once_and_waits_between_pages():
    site = Site({"https://a.test/robots.txt": "User-agent: *\nDisallow: /search\n",
                 "https://a.test/one": "1", "https://a.test/two": "2"})
    fetch = site.fetcher()
    assert fetch("https://a.test/one") == "1" and fetch("https://a.test/two") == "2"
    urls = [url for url, _, _ in site.asked]
    assert urls == ["https://a.test/robots.txt", "https://a.test/one", "https://a.test/two"]
    times = [at for _, at, _ in site.asked]
    assert all(later - earlier >= 2.5 for earlier, later in zip(times, times[1:]))
    assert all(agent.startswith("highwaymen-finder/") for _, _, agent in site.asked)


def test_disallowed_paths_are_never_requested():
    site = Site({"https://a.test/robots.txt": "User-agent: *\nDisallow: /search\n"})
    with pytest.raises(NotAllowed):
        site.fetcher()("https://a.test/search?q=highwaymen")
    assert [url for url, _, _ in site.asked] == ["https://a.test/robots.txt"]


def test_crawl_delay_is_honoured():
    site = Site({"https://a.test/robots.txt": "User-agent: *\nCrawl-delay: 10\n", "https://a.test/x": "x"})
    fetch = site.fetcher()
    fetch("https://a.test/x")
    fetch("https://a.test/x")
    assert site.asked[2][1] - site.asked[1][1] >= 10


def test_a_block_stops_that_site_for_the_rest_of_the_run_without_retrying():
    site = Site({"https://a.test/robots.txt": "", "https://a.test/x": http_error("https://a.test/x", 403),
                 "https://b.test/robots.txt": "", "https://b.test/y": "fine"})
    fetch = site.fetcher()
    with pytest.raises(Blocked):
        fetch("https://a.test/x")
    with pytest.raises(Blocked):
        fetch("https://a.test/other")
    assert fetch("https://b.test/y") == "fine"
    assert [url for url, _, _ in site.asked].count("https://a.test/x") == 1
    assert fetch.report()["a.test"]["blocked"] == "answered 403"


def test_a_bot_check_page_counts_as_a_block():
    site = Site({"https://a.test/robots.txt": "", "https://a.test/x": "<html><title>Just a moment...</title></html>"})
    with pytest.raises(Blocked):
        site.fetcher()("https://a.test/x")


def test_robots_refused_means_ask_for_nothing():
    site = Site({"https://a.test/robots.txt": http_error("https://a.test/robots.txt", 429)})
    with pytest.raises(Blocked):
        site.fetcher()("https://a.test/x")
    assert len(site.asked) == 1


def test_missing_robots_allows_everything():
    site = Site({"https://a.test/x": "x"})
    assert site.fetcher()("https://a.test/x") == "x"


def test_one_retry_on_a_passing_server_error():
    calls = []

    def flaky(request, timeout):
        if request.full_url.endswith("robots.txt"):
            raise http_error(request.full_url, 404)
        calls.append(1)
        if len(calls) == 1:
            raise http_error(request.full_url, 502)
        return Reply("ok")

    fetch = Fetcher(gap=0, opener=flaky, sleep=lambda s: None)
    assert fetch("https://a.test/x") == "ok" and len(calls) == 2


def test_gzip_is_unpacked():
    import gzip
    site = Site({"https://a.test/x": None})
    site.pages["https://a.test/x"] = gzip.compress(b"<xml>small</xml>")
    assert site.fetcher()("https://a.test/x") == "<xml>small</xml>"
