"""The hourly quick check (finder/fast.py) and the push channels (finder/push.py), with a fake eBay
lane, a fake ntfy transport and a fake SMTP server. Nothing here touches the network."""
import datetime
import json

from finder import fast, push
from finder.value import typical

UTC = datetime.timezone.utc
NOW = datetime.datetime(2026, 12, 8, 15, 13, tzinfo=UTC)  # 10:13am Eastern, an ordinary hourly run
FIRST = datetime.datetime(2026, 12, 8, 12, 13, tzinfo=UTC)  # 7:13am EST, the day's first run
FRESH = NOW - datetime.timedelta(minutes=20)  # inside this run's new-deal window (14:03-15:03 UTC)
NEWTON = typical("Harold Newton")["typical"]
TOPIC = "dad-highwaymen-k3j9x7q2w"
KEYS = {"EBAY_APP_ID": "a", "EBAY_CERT_ID": "c"}
GMAIL = {"GMAIL_USER": "finder@example.com", "GMAIL_APP_PASSWORD": "pw-secret-123", "DAD_EMAIL": "dad@example.com"}


def _stamp(moment):
    return moment.strftime("%Y-%m-%dT%H:%M:%S.000Z")


def _bin(n, price, listed, title="Harold Newton Florida Highwaymen original oil painting", buying=("fixed",), **extra):
    item = {"id": f"ebay:25600000{n:04d}", "source": "ebay", "url": f"https://www.ebay.com/itm/25600000{n:04d}",
            "title": title, "price": price, "town": "Vero Beach", "state": "fl", "query_kind": "direct",
            "image_url": "https://i.ebayimg.com/images/g/x/s-l1600.jpg", "posted": listed.date().isoformat(),
            "listed_at": _stamp(listed), "buying": list(buying)}
    item.update(extra)
    return item


def _auction(n, bid, ends, title="Harold Newton Florida Highwaymen original oil painting", bids=3):
    return {"id": f"ebay:25700000{n:04d}", "source": "ebay", "url": f"https://www.ebay.com/itm/25700000{n:04d}",
            "title": title, "price": bid, "current_bid": bid, "bids": bids, "auction_ends": _stamp(ends),
            "buying": ["auction"], "town": "", "state": "ga", "query_kind": "direct", "posted": "2026-12-01"}


class Lane:
    """A fake eBay lane: returns the given items and records how it was called."""

    def __init__(self, items, stats=None):
        self.items, self.stats, self.calls = items, stats or {"state": "online", "read": len(items), "calls": 6}, []

    def __call__(self, ctx, now):
        self.calls.append((ctx, now))
        return [dict(item) for item in self.items], dict(self.stats)


class Transport:
    def __init__(self, fail=None):
        self.posts, self.fail = [], fail

    def __call__(self, url, data, headers):
        if self.fail:
            raise self.fail
        self.posts.append((url, data.decode("utf-8"), headers))
        return 200


class Smtp:
    sent = []

    def __init__(self, host, port, timeout=None):
        self.host = host

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def login(self, user, password):
        self.user = user

    def send_message(self, message):
        Smtp.sent.append(message)


def _check(items, env=None, now=NOW, transport=None, **kwargs):
    transport = transport if transport is not None else Transport()
    env = dict(KEYS, NTFY_TOPIC=TOPIC) if env is None else env
    return fast.check(env, now=now, lane=Lane(items), transport=transport, smtp=Smtp, known={}, **kwargs), transport


# --- hot rules -------------------------------------------------------------------------------------

def test_new_buy_it_now_under_market_is_pushed_once_with_a_click_through():
    item = _bin(1, int(NEWTON * 0.6), NOW - datetime.timedelta(minutes=25), original_price=NEWTON)
    summary, transport = _check([item])
    assert [hot["why"] for hot in summary["hot"]] == ["new_deal"]
    assert summary["push"]["via"] == "ntfy" and summary["push"]["sent"] == 1
    (url, body, headers), = transport.posts
    assert url == f"https://ntfy.sh/{TOPIC}"
    assert headers["Click"] == item["url"]
    assert headers["Title"].startswith("Harold Newton: $") and "60% of usual" in headers["Title"]
    assert headers["Tags"] == "moneybag,art" and headers["Attach"] == item["image_url"]
    assert "Marked down from" in body and "Vero Beach, FL" in body


def test_bargain_is_high_priority_and_comes_first():
    under = _bin(1, int(NEWTON * 0.7), NOW - datetime.timedelta(minutes=10))
    bargain = _bin(2, int(NEWTON * 0.45), NOW - datetime.timedelta(minutes=50))
    summary, transport = _check([under, bargain])
    assert [hot["id"] for hot in summary["hot"]] == [bargain["id"], under["id"]]
    assert [headers["Priority"] for _, _, headers in transport.posts] == ["high", "default"]


def test_not_hot_priced_near_typical_or_unnamed_or_print_or_maybe():
    listed = NOW - datetime.timedelta(minutes=20)
    items = [_bin(1, int(NEWTON * 0.8), listed),                                      # deal 0.8 > 0.75
             _bin(2, 300, listed, title="Florida Highwaymen original oil painting sunset"),  # no artist named
             _bin(3, 300, listed, title="Harold Newton Highwaymen giclee print on canvas"),  # a print
             _bin(4, 300, listed, title="Harold Newton"),                              # a maybe: nothing says art
             _bin(5, None, listed)]                                                    # no price
    summary, transport = _check(items)
    assert summary["hot"] == [] and transport.posts == []
    assert summary["push"] == {"via": None, "sent": 0, "note": "nothing hot"}


def test_auction_with_buy_it_now_option_is_judged_as_an_auction_only():
    item = _bin(1, int(NEWTON * 0.3), FRESH, buying=("auction", "fixed"),
                auction_ends=_stamp(NOW + datetime.timedelta(days=5)), current_bid=int(NEWTON * 0.3))
    summary, _ = _check([item])
    assert summary["hot"] == []


# --- the new-listing window ------------------------------------------------------------------------

def test_new_deal_window_is_the_hour_before_the_slot_less_the_index_lag():
    cheap = int(NEWTON * 0.5)
    inside = _bin(1, cheap, NOW - datetime.timedelta(minutes=69))   # 14:04: after the last run's cut
    outside = _bin(2, cheap, NOW - datetime.timedelta(minutes=71))  # 14:02: the 14:13 run's
    too_new = _bin(3, cheap, NOW - datetime.timedelta(minutes=5))   # 15:08: left to the 16:13 run
    no_time = dict(_bin(4, cheap, NOW), listed_at=None)  # only the day is known: never a new deal
    summary, _ = _check([inside, outside, too_new, no_time])
    assert [hot["id"] for hot in summary["hot"]] == [inside["id"]]
    summary, _ = _check([too_new], now=NOW + datetime.timedelta(hours=1))
    assert [hot["id"] for hot in summary["hot"]] == [too_new["id"]]


def test_a_late_run_keeps_its_scheduled_window():
    item = _bin(1, int(NEWTON * 0.5), NOW - datetime.timedelta(minutes=69))
    for delay in (0, 30, 59):
        summary, _ = _check([item], now=NOW + datetime.timedelta(minutes=delay))
        assert len(summary["hot"]) == 1, delay
        assert summary["window"]["listed"] == ["2026-12-08T14:03+00:00", "2026-12-08T15:03+00:00"]


def test_first_run_of_the_day_also_sees_what_was_listed_overnight():
    overnight = _bin(1, int(NEWTON * 0.5), FIRST - datetime.timedelta(hours=6))  # 1:13am Eastern
    summary, _ = _check([overnight], now=FIRST)
    assert len(summary["hot"]) == 1
    summary, _ = _check([overnight], now=FIRST + datetime.timedelta(hours=1))
    assert summary["hot"] == []


# --- the auction window ----------------------------------------------------------------------------

def test_underbid_auction_is_pushed_in_its_one_slot():
    low = int(NEWTON * 0.2)
    slot = NOW.replace(minute=0)
    in_slot = _auction(1, low, slot + datetime.timedelta(hours=23, minutes=30))
    earlier = _auction(2, low, slot + datetime.timedelta(hours=22, minutes=30))  # the previous run's slot
    later = _auction(3, low, slot + datetime.timedelta(hours=24, minutes=30))    # over 24h: not underbid yet
    high_bid = _auction(4, int(NEWTON * 0.6), slot + datetime.timedelta(hours=23, minutes=40))
    summary, transport = _check([in_slot, earlier, later, high_bid])
    assert [(hot["id"], hot["why"]) for hot in summary["hot"]] == [(in_slot["id"], "underbid")]
    (_, body, headers), = transport.posts
    assert headers["Title"].startswith("Harold Newton auction ends ") and headers["Tags"] == "hourglass,art"
    assert headers["Priority"] == "high" and "(3 bids)" in body and "Eastern" in body


def test_first_run_takes_the_auctions_ending_in_the_small_hours():
    ends = FIRST + datetime.timedelta(hours=18)  # 6:13am UTC next day, 1:13am Eastern
    summary, _ = _check([_auction(1, int(NEWTON * 0.2), ends)], now=FIRST)
    assert [hot["why"] for hot in summary["hot"]] == ["underbid"]


def test_windows_and_gaps():
    window = fast.windows(FIRST)
    assert window["gap"] == 8 and window["slot"] == FIRST
    assert window["listed_after"] == FIRST - datetime.timedelta(hours=8, minutes=10)
    assert window["listed_by"] == FIRST - datetime.timedelta(minutes=10)
    assert window["ends_after"] == datetime.datetime(2026, 12, 9, 4, 13, tzinfo=UTC)
    assert window["ends_by"] == datetime.datetime(2026, 12, 9, 12, 13, tzinfo=UTC)


# --- push channels, config and the cap -------------------------------------------------------------

def test_no_channel_configured_sends_nothing_and_says_so():
    item = _bin(1, int(NEWTON * 0.5), FRESH)
    summary, transport = _check([item], env=dict(KEYS))
    assert len(summary["hot"]) == 1 and transport.posts == []
    assert summary["channel"] == "none"
    assert summary["push"]["via"] is None and summary["push"]["sent"] == 0 and summary["push"]["failed"] == 1
    assert "NTFY_TOPIC" in summary["push"]["note"]


def test_email_when_only_gmail_is_set():
    Smtp.sent.clear()
    items = [_bin(1, int(NEWTON * 0.5), FRESH),
             _bin(2, int(NEWTON * 0.6), FRESH - datetime.timedelta(minutes=3))]
    summary, transport = _check(items, env=dict(KEYS, **GMAIL))
    assert transport.posts == [] and summary["push"]["via"] == "email" and summary["push"]["sent"] == 2
    (message,), = [Smtp.sent]
    assert message["To"] == "dad@example.com" and message["Subject"] == "2 Highwaymen finds on eBay right now"
    assert items[0]["url"] in message.get_body(("plain",)).get_content()


def test_ntfy_failure_falls_back_to_email_and_never_logs_the_topic(capsys):
    import urllib.error
    Smtp.sent.clear()
    item = _bin(1, int(NEWTON * 0.5), FRESH)
    error = urllib.error.HTTPError(f"https://ntfy.sh/{TOPIC}", 429, f"too many for {TOPIC}", {}, None)
    env = dict(KEYS, NTFY_TOPIC=TOPIC, **GMAIL)
    summary = fast.main(env, now=NOW, lane=Lane([item]), transport=Transport(fail=error), smtp=Smtp, known={})
    assert summary["push"]["via"] == "ntfy+email" and summary["push"]["sent"] == 1
    assert summary["push"]["note"] == "ntfy failed: HTTP 429" and len(Smtp.sent) == 1
    printed = capsys.readouterr().out
    assert json.loads(printed)["push"]["sent"] == 1
    for secret in (TOPIC, GMAIL["GMAIL_APP_PASSWORD"]):
        assert secret not in printed


def test_invalid_topic_is_not_used():
    item = _bin(1, int(NEWTON * 0.5), FRESH)
    summary, transport = _check([item], env=dict(KEYS, NTFY_TOPIC="has spaces/and slash"))
    assert transport.posts == [] and summary["push"]["sent"] == 0
    assert "not a valid ntfy topic" in summary["push"]["note"] and "slash" not in summary["push"]["note"]


def test_at_most_five_pushes_a_run():
    items = [_bin(n, int(NEWTON * 0.5) + n, FRESH - datetime.timedelta(minutes=n)) for n in range(1, 9)]
    summary, transport = _check(items)
    assert len(summary["hot"]) == 8
    assert len(transport.posts) == push.MAX_PUSHES == 5
    assert summary["push"]["skipped"] == 3 and summary["push"]["sent"] == 5


def test_headers_are_plain_ascii():
    item = _bin(1, int(NEWTON * 0.5), FRESH)
    note = push.describe(dict(item, artist="Harold Newton — Café", hot="new_deal",
                              value={"typical": NEWTON}))
    assert note["title"].isascii() and "Cafe" in note["title"]


# --- the eBay lane, the key and the stored data ----------------------------------------------------

def test_missing_ebay_key_checks_nothing_and_says_so():
    summary = fast.check(dict(NTFY_TOPIC=TOPIC), now=NOW, transport=Transport(), known={})
    assert summary["ebay"]["state"] == "needs_key" and "EBAY_APP_ID" in summary["note"]
    assert summary["hot"] == [] and summary["push"]["sent"] == 0


def test_lane_asks_only_the_cheap_kinds_and_keeps_the_listing_time():
    from finder.sources import Context, ebay
    listed = NOW - datetime.timedelta(minutes=12)
    summary_item = {"itemId": "v1|256000009999|0", "legacyItemId": "256000009999",
                    "title": "Harold Newton Highwaymen original oil painting", "buyingOptions": ["FIXED_PRICE"],
                    "price": {"value": "900.00", "currency": "USD"}, "itemWebUrl": "https://www.ebay.com/itm/256000009999",
                    "itemLocation": {"postalCode": "329**", "country": "US"},
                    "itemOriginDate": "2026-11-01T00:00:00.000Z", "itemCreationDate": _stamp(listed),
                    "seller": {"username": "someone"}}
    urls = []

    def http(method, url, headers, data=None):
        if method == "POST":
            return {"access_token": "t"}
        urls.append(url)
        return {"itemSummaries": [summary_item] if "newlyListed" in url else []}

    items, stats = fast.ebay_lane(Context(fetch=None, env=KEYS), NOW, http=http)
    assert stats["calls"] <= 6 and len(urls) == 5
    assert all("searchInDescription" not in url and "charity_ids" not in url and "deliveryOptions" not in url
               for url in urls)
    (item,) = items
    assert item["listed_at"] == _stamp(listed) and "seller" not in item
    assert ebay.planned_calls(fast.FAST_KINDS, pages=1) == 6


def test_reads_stored_listings_but_never_writes(tmp_path, monkeypatch):
    stored = {"updated": "2026-12-08", "listings": [{"id": "ebay:1", "title": "x", "status": "live"}]}
    (tmp_path / "listings.json").write_text(json.dumps(stored))
    monkeypatch.setattr(fast, "DATA", tmp_path)
    before = {path.name: path.read_bytes() for path in tmp_path.iterdir()}
    lane = Lane([_bin(1, int(NEWTON * 0.5), FRESH)])
    fast.check(dict(KEYS, NTFY_TOPIC=TOPIC), now=NOW, lane=lane, transport=Transport())
    assert set(lane.calls[0][0].old) == {"ebay:1"}
    assert {path.name: path.read_bytes() for path in tmp_path.iterdir()} == before
    assert fast.load_known(tmp_path / "missing.json") == {}


# --- review fixes: start-time jitter and the Eastern clock (written failing first) ---------------

import random
import pathlib
from finder.briefing import FLORIDA_TIME


def _cron_runs(first_day, days, seed, max_delay=45):
    """Every cron firing (minute 13 of each UTC hour fast.yml lists) over `days` days, each started a
    random 0-max_delay minutes late, as GitHub does."""
    rng = random.Random(seed)
    start = datetime.datetime(*first_day, 0, 13, tzinfo=UTC)
    runs = []
    for h in range(days * 24):
        moment = start + datetime.timedelta(hours=h)
        if moment.hour in fast.CRON_UTC_HOURS:
            runs.append(moment + datetime.timedelta(minutes=rng.randint(0, max_delay)))
    return runs


SPANS = [((2026, 12, 6), 4), ((2026, 3, 6), 5), ((2026, 10, 30), 5)]  # plain winter, spring forward, fall back


def test_new_deal_windows_tile_whatever_the_start_delay_and_across_dst():
    """Runs start 0-45 minutes late: every creation minute (away from the ends of the span) is in
    exactly one scheduled run's new-deal window, and that run starts after the listing."""
    for (first_day, days) in SPANS:
        for seed in range(3):
            runs = [(now, fast.windows(now)) for now in _cron_runs(first_day, days, seed)]
            runs = [(now, w) for now, w in runs if w["scheduled"]]
            begin = datetime.datetime(*first_day, tzinfo=UTC) + datetime.timedelta(days=1)
            for step in range(0, (days - 2) * 24 * 60, 7):
                listed = begin + datetime.timedelta(minutes=step)
                hits = [now for now, w in runs if w["listed_after"] < listed <= w["listed_by"]]
                assert len(hits) == 1, (first_day, seed, listed, hits)
                assert hits[0] > listed


def test_auction_windows_tile_whatever_the_start_delay_and_across_dst():
    for (first_day, days) in SPANS:
        for seed in range(3):
            runs = [(now, fast.windows(now)) for now in _cron_runs(first_day, days, seed)]
            runs = [(now, w) for now, w in runs if w["scheduled"]]
            begin = datetime.datetime(*first_day, tzinfo=UTC) + datetime.timedelta(days=2)
            for step in range(0, (days - 3) * 24 * 60, 7):
                ends = begin + datetime.timedelta(minutes=step)
                hits = [now for now, w in runs if w["ends_after"] < ends <= w["ends_by"]]
                assert len(hits) == 1, (first_day, seed, ends, hits)
                assert hits[0] < ends <= hits[0] + datetime.timedelta(hours=24)  # underbid needs <= 24h to go


def test_simulated_late_runs_push_each_new_deal_exactly_once():
    """End to end through fast.check: the reviewer's case (on time at 14:13, next run 25 min late)."""
    listed = datetime.datetime(2026, 12, 8, 14, 22, tzinfo=UTC)
    item = _bin(1, int(NEWTON * 0.5), listed)
    pushed = 0
    for now in (datetime.datetime(2026, 12, 8, 14, 13, tzinfo=UTC), datetime.datetime(2026, 12, 8, 15, 38, tzinfo=UTC),
                datetime.datetime(2026, 12, 8, 16, 13, tzinfo=UTC)):
        visible = [item] if now > listed else []
        summary, _ = _check(visible, now=now)
        pushed += summary["push"]["sent"]
    assert pushed == 1


def test_runs_outside_7am_to_11pm_eastern_neither_check_nor_push():
    item = _bin(1, int(NEWTON * 0.4), datetime.datetime(2026, 12, 8, 11, 0, tzinfo=UTC))
    for now in (datetime.datetime(2026, 12, 8, 11, 13, tzinfo=UTC),   # 6:13am EST
                datetime.datetime(2026, 12, 8, 11, 50, tzinfo=UTC),   # the same run, late
                datetime.datetime(2026, 7, 1, 4, 13, tzinfo=UTC),     # 0:13am EDT
                datetime.datetime(2026, 7, 1, 3, 13, tzinfo=UTC)):    # 11:13pm EDT: runs
        lane, transport = Lane([item]), Transport()  # the item would be hot in any run that looked
        summary = fast.check(dict(KEYS, NTFY_TOPIC=TOPIC), now=now, lane=lane, transport=transport, known={})
        local_hour = (now - datetime.timedelta(minutes=13)).astimezone(FLORIDA_TIME).hour
        if 7 <= local_hour <= 23:
            assert lane.calls and "skipped" not in summary
        else:
            assert lane.calls == [] and transport.posts == [] and summary["push"]["sent"] == 0
            assert "7am" in summary["skipped"]


def test_first_run_is_7am_eastern_with_the_night_as_its_gap():
    winter = fast.windows(datetime.datetime(2026, 12, 8, 12, 13, tzinfo=UTC))    # 7:13am EST
    summer = fast.windows(datetime.datetime(2026, 7, 1, 11, 13, tzinfo=UTC))     # 7:13am EDT
    spring = fast.windows(datetime.datetime(2026, 3, 8, 11, 13, tzinfo=UTC))     # 7:13am EDT, the night lost an hour
    fall = fast.windows(datetime.datetime(2026, 11, 1, 12, 13, tzinfo=UTC))      # 7:13am EST, the night gained one
    assert [w["gap"] for w in (winter, summer, spring, fall)] == [8, 8, 7, 9]
    assert all(w["scheduled"] and w["local"].hour == 7 for w in (winter, summer, spring, fall))
    assert winter["prev"] == datetime.datetime(2026, 12, 8, 4, 13, tzinfo=UTC)   # 11:13pm EST the night before
    assert fast.windows(datetime.datetime(2026, 12, 8, 15, 13, tzinfo=UTC))["gap"] == 1


def test_cron_in_the_workflow_matches_fast_py_and_covers_7am_to_11pm_eastern_all_year():
    text = (pathlib.Path(fast.__file__).resolve().parent.parent / ".github" / "workflows" / "fast.yml").read_text()
    (cron,) = [line.split('"')[1] for line in text.splitlines() if "cron:" in line]
    minute, hours = cron.split()[:2]
    assert int(minute) == fast.CRON_MINUTE
    listed = set()
    for part in hours.split(","):
        low, _, high = part.partition("-")
        listed |= set(range(int(low), int(high or low) + 1))
    assert listed == set(fast.CRON_UTC_HOURS)
    for day in (datetime.date(2026, 1, 15), datetime.date(2026, 7, 15)):
        local_hours = {datetime.datetime(day.year, day.month, day.day, h, 13, tzinfo=UTC).astimezone(FLORIDA_TIME).hour
                       for h in listed}
        assert set(range(7, 24)) <= local_hours
