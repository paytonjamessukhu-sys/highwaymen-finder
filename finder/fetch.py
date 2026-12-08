"""The one way the finder reads the web: politely.

- Says who it is (USER_AGENT) on every request.
- Reads each site's robots.txt once per run and never asks for a path it disallows.
- Waits between requests to the same site: GAP seconds, or the site's Crawl-delay if longer.
- Stops asking a site for the rest of the run the moment it answers 401, 403 or 429, or shows a
  bot challenge. It never retries around a block.
- Retries once, after a pause, on a passing server error (500, 502, 503 without a challenge, 504) or
  a dropped connection.
"""
import gzip
import time
import urllib.error
import urllib.request
import urllib.robotparser
import zlib
from urllib.parse import urlsplit

USER_AGENT = "highwaymen-finder/1.0 (personal art search, one visit a day)"
GAP = 2.5            # seconds between requests to one site
MAX_CRAWL_DELAY = 30  # a Crawl-delay longer than this is honoured by skipping the site instead
TIMEOUT = 30
# signs that a page is a bot check rather than the page asked for
CHALLENGE_MARKS = ("_cf_chl_opt", "<title>Just a moment...</title>", "captcha-delivery.com", "px-captcha",
                   "_Incapsula_Resource", "synthetic client challenge", 'class="fastly-challenge"')


class Blocked(Exception):
    """The site refused us (or showed a bot check). We do not try again this run."""


class NotAllowed(Exception):
    """robots.txt disallows this path for us."""


def _decode(raw, encoding):
    if encoding == "gzip" or raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    elif encoding == "deflate":
        raw = zlib.decompress(raw)
    return raw


def _urlopen(request, timeout):
    return urllib.request.urlopen(request, timeout=timeout)


class Fetcher:
    """fetch(url) -> text. Raises Blocked, NotAllowed, or the underlying error.

    opener, sleep and clock are swappable for tests.
    """

    def __init__(self, gap=GAP, opener=_urlopen, sleep=time.sleep, clock=time.monotonic, user_agent=USER_AGENT):
        self.gap, self.opener, self.sleep, self.clock, self.user_agent = gap, opener, sleep, clock, user_agent
        self.robots, self.last, self.blocked, self.requests = {}, {}, {}, {}

    # -- bookkeeping --------------------------------------------------------------------------------
    def report(self):
        """{host: {"requests": n, "blocked": reason or None}} for this run."""
        hosts = set(self.requests) | set(self.blocked)
        return {host: {"requests": self.requests.get(host, 0), "blocked": self.blocked.get(host)} for host in sorted(hosts)}

    def _wait(self, host, delay):
        last = self.last.get(host)
        if last is not None:
            remaining = delay - (self.clock() - last)
            if remaining > 0:
                self.sleep(remaining)
        self.last[host] = self.clock()

    def _open(self, url, host, delay, accept):
        headers = {"User-Agent": self.user_agent, "Accept-Encoding": "gzip"}
        if accept:
            headers["Accept"] = accept
        self._wait(host, delay)
        self.requests[host] = self.requests.get(host, 0) + 1
        request = urllib.request.Request(url, headers=headers)
        with self.opener(request, TIMEOUT) as response:
            raw = _decode(response.read(), (response.headers.get("Content-Encoding") or "").lower())
            charset = response.headers.get_content_charset() or "utf-8"
            return raw.decode(charset, errors="replace"), dict(response.headers.items())

    # -- robots.txt ---------------------------------------------------------------------------------
    def _rules(self, scheme, host):
        if host not in self.robots:
            rules = urllib.robotparser.RobotFileParser()
            try:
                text, _ = self._open(f"{scheme}://{host}/robots.txt", host, self.gap, "text/plain")
                rules.parse(text.splitlines())
            except urllib.error.HTTPError as error:
                if error.code in (401, 403, 429):
                    self.blocked[host] = f"robots.txt answered {error.code}"
                    rules.disallow_all = True
                elif error.code >= 500:
                    rules.disallow_all = True  # cannot tell what is allowed: ask for nothing
                else:
                    rules.allow_all = True  # no robots.txt: everything is allowed
            except Exception as error:  # unreachable: treat as blocked for this run
                self.blocked[host] = f"robots.txt unreachable ({type(error).__name__})"
                rules.disallow_all = True
            self.robots[host] = rules
        return self.robots[host]

    # -- the call -----------------------------------------------------------------------------------
    def __call__(self, url, accept=None):
        parts = urlsplit(url)
        host = parts.netloc.lower()
        if host in self.blocked:
            raise Blocked(f"{host}: {self.blocked[host]}")
        rules = self._rules(parts.scheme, host)
        if host in self.blocked:
            raise Blocked(f"{host}: {self.blocked[host]}")
        if not rules.can_fetch(self.user_agent, url):
            raise NotAllowed(url)
        delay = self.gap
        crawl_delay = rules.crawl_delay(self.user_agent)
        if crawl_delay:
            if float(crawl_delay) > MAX_CRAWL_DELAY:
                raise NotAllowed(f"{host} asks for {crawl_delay}s between requests")
            delay = max(delay, float(crawl_delay))
        for attempt in (1, 2):
            try:
                text, headers = self._open(url, host, delay, accept)
            except urllib.error.HTTPError as error:
                body = ""
                try:
                    body = _decode(error.read() or b"", (error.headers.get("Content-Encoding") or "").lower()).decode(
                        "utf-8", errors="replace")[:4000]
                except Exception:
                    pass
                challenged = any(mark in body for mark in CHALLENGE_MARKS) or "datadome" in str(error.headers).lower()
                if error.code in (401, 403, 429) or challenged:
                    self.blocked[host] = f"answered {error.code}" + (" with a bot check" if challenged else "")
                    raise Blocked(f"{host}: {self.blocked[host]}") from None
                if error.code in (500, 502, 503, 504) and attempt == 1:
                    self.sleep(delay * 4)
                    continue
                raise
            except (urllib.error.URLError, TimeoutError, ConnectionError) as error:
                if attempt == 1:
                    self.sleep(delay * 4)
                    continue
                raise
            if len(text) < 20000 and any(mark in text for mark in CHALLENGE_MARKS):
                self.blocked[host] = "showed a bot check"
                raise Blocked(f"{host}: {self.blocked[host]}")
            return text
        raise RuntimeError("unreachable")
