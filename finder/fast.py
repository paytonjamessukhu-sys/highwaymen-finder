"""The hourly quick check: eBay only, push only what is hot. Run with:  python -m finder.fast

It reads site/data/listings.json (read-only, for the lane's context) and never writes anything: no
listings, no status, no commit. The daily sweep (finder/run.py) stays the record of everything.

Each run asks the eBay lane for its cheap kinds only (newest listings and ending-soon auctions, first
page each: 6 API calls with the token), sorts the finds with run.sort_finds, values them with
run.appraise (the same typical price, deal ratio and flags as the daily sweep), and pushes HOT finds
through finder/push.py. HOT means a confirmed, named original (run.eligible) that is either

  (a) "new_deal": Buy It Now or Best Offer (not an auction), listed in this run's new-deal window
      (below: the hour before this run, or the night before the 7am run), with deal <= 0.75
      (run.UNDER_MARKET);
  (b) "underbid": an auction flagged underbid (bid at or under half the typical price, ending within
      24 hours) whose end falls in this run's slot of the ending window, below.

Schedule. Dad gets pushes from 7am to 11pm Eastern only (LOCAL_HOURS). Cron runs in UTC and knows
nothing of daylight saving, so .github/workflows/fast.yml fires at minute CRON_MINUTE of every UTC
hour that is 7am-11pm Eastern in either EST or EDT (CRON_UTC_HOURS): one firing a day lands outside
(6:13am EST in winter, 0:13am EDT in summer). That run sees it is outside the Eastern hours and
exits without calling eBay or pushing.

No state is kept between runs, so "push each find about once" comes from windows tied to the
SCHEDULED time, never to the time a run actually starts:

- A run's slot is its scheduled cron time: the latest hh:13 at or before it started. PREV is the
  scheduled slot before it, both picked on the Eastern clock: an hour back by day, 11:13pm the night
  before for the 7am run (8 hours; 7 or 9 on the nights the clocks change). All times are compared as
  absolute UTC instants, so the windows tile across daylight-saving changes too.
- (a) New deals listed in (PREV - INDEX_LAG_MIN, SLOT - INDEX_LAG_MIN]: hh:03 to hh:03 by day. The
  lag leaves eBay's search index at least 10 minutes to show a listing before its run looks.
  (This replaces the brief's sliding FAST_WINDOW_MIN = 70 window, which was keyed to each run's start
  time: a late run followed an on-time one left a gap no run saw, and the reverse pushed twice.)
- (b) Underbid auctions ending in (PREV + 24h, SLOT + 24h]: about a day's notice by day, and the 7am
  run also takes the auctions ending in the small hours of the next night.
Consecutive scheduled runs share an edge, so every listing time and every end time belongs to
exactly one run, however late each run starts (tests/test_fast.py simulates 0-45 minute delays and
both daylight-saving changes).

Trade-offs (no stored state): a run that starts 60 minutes or more late counts as the next hour's run,
so that slot is pushed twice and its own slot never; GitHub sometimes drops a scheduled run outright,
and its slot is then missed. Missed underbid auctions still appear in the morning email. A listing
eBay takes longer than ~10 minutes (plus the run's own delay) to index is missed here too. A manual
run (workflow_dispatch) repeats its hour's slot, so it can push a find twice.
Listing times are eBay's itemCreationDate (or itemOriginDate), taken from the raw API answer because
the lane stores only the day; a find without one is never a new deal here. Eastern time comes from
briefing.FLORIDA_TIME (zoneinfo America/New_York; a fixed UTC-5 only if the system has no tz data).
"""
import datetime
import json
import os
import pathlib

from . import push, run
from .briefing import FLORIDA_TIME
from .ebay_shared import listing_id
from .sources import Context, ebay

DATA = pathlib.Path(__file__).resolve().parent.parent / "site" / "data"
LOCAL_HOURS = range(7, 24)  # 7am to 11pm Eastern: the hours a run may push
CRON_MINUTE = 13  # keep in step with fast.yml (minute 13, not :00, when GitHub's queue is busiest)
# 7am-11pm Eastern in both EST (UTC-5: 12-04 UTC) and EDT (UTC-4: 11-03 UTC). Keep in step with fast.yml.
CRON_UTC_HOURS = frozenset(list(range(11, 24)) + list(range(0, 5)))
INDEX_LAG_MIN = 10  # new-deal windows end this long before the slot: time for eBay to index a listing
UTC = datetime.timezone.utc
FAST_KINDS = getattr(ebay, "FAST_KINDS", ("newest", "ending"))


def load_known(path=None):
    """The daily sweep's listings by id; {} when there are none yet. Read only."""
    path = pathlib.Path(path) if path else DATA / "listings.json"
    try:
        return {item["id"]: item for item in json.loads(path.read_text()).get("listings", [])}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def ebay_lane(ctx, now, http=None):
    """The eBay lane's cheap kinds, one page each. Each item gets "listed_at" (full UTC time) from the
    raw answer: the lane keeps only the day in "posted"."""
    stamps = {}
    inner = http or ebay._http

    def recording(method, url, headers, data=None):
        answer = inner(method, url, headers, data)
        if method == "GET" and isinstance(answer, dict):
            for summary in answer.get("itemSummaries") or []:
                stamp = summary.get("itemCreationDate") or summary.get("itemOriginDate")
                if stamp:
                    stamps[listing_id(summary.get("legacyItemId") or summary.get("itemId"))] = stamp
        return answer

    items, stats = ebay.sweep(ctx, http=recording, kinds=FAST_KINDS, pages=1, now=now)
    for item in items:
        if item["id"] in stamps:
            item["listed_at"] = stamps[item["id"]]
    return items, stats


def _when(stamp):
    try:
        moment = datetime.datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=datetime.timezone.utc)


def slot_of(now):
    """The scheduled cron time this run belongs to: the latest hh:CRON_MINUTE at or before `now`."""
    now = now.astimezone(UTC)
    shifted = now - datetime.timedelta(minutes=CRON_MINUTE)
    return shifted.replace(minute=0, second=0, microsecond=0) + datetime.timedelta(minutes=CRON_MINUTE)


def scheduled(slot):
    """True when a slot is one Dad gets pushes in: 7am-11pm on the Eastern clock."""
    return slot.astimezone(FLORIDA_TIME).hour in LOCAL_HOURS


def windows(now, lag_min=INDEX_LAG_MIN):
    """The windows for a run starting at `now` (aware): {"slot", "prev", "gap", "local", "scheduled",
    "listed_after", "listed_by", "ends_after", "ends_by"}, all aware UTC except "local" (Eastern)."""
    slot = slot_of(now)
    prev = slot - datetime.timedelta(hours=1)
    for _ in range(48):
        if scheduled(prev):
            break
        prev -= datetime.timedelta(hours=1)
    lag = datetime.timedelta(minutes=lag_min)
    return {"slot": slot, "prev": prev, "gap": round((slot - prev) / datetime.timedelta(hours=1)),
            "local": slot.astimezone(FLORIDA_TIME), "scheduled": scheduled(slot),
            "listed_after": prev - lag, "listed_by": slot - lag,
            "ends_after": prev + datetime.timedelta(hours=24), "ends_by": slot + datetime.timedelta(hours=24)}


def _listed_at(listing):
    stamp = listing.get("listed_at") or (listing.get("posted") if "T" in str(listing.get("posted") or "") else None)
    return _when(stamp)


def hot_reason(listing, now, window):
    """"new_deal", "underbid" or None, for a listing already valued by run.appraise."""
    if not run.eligible(listing):
        return None
    flags = set(listing.get("flags") or [])
    if run.is_auction(listing):
        ends = _when(listing.get("auction_ends"))
        if "underbid" in flags and ends and now < ends and window["ends_after"] < ends <= window["ends_by"]:
            return "underbid"
        return None
    listed, deal = _listed_at(listing), listing.get("deal")
    if (listed and window["listed_after"] < listed <= window["listed_by"]
            and deal is not None and deal <= run.UNDER_MARKET):
        return "new_deal"
    return None


def _rank(listing):
    """Best first: bargains, then by how far under the typical price."""
    typical = (listing.get("value") or {}).get("typical") or 1
    amount = listing.get("current_bid") if listing["hot"] == "underbid" else listing.get("price")
    return ("bargain" not in listing.get("flags", []) and listing["hot"] == "new_deal",
            (amount or 0) / typical)


def pick_hot(items, now, window=None, seed=None):
    """Raw lane items -> hot listings, best first, each with "hot" set. Changes nothing outside."""
    kept, _ = run.sort_finds(items)
    for listing in kept:
        listing["status"] = "live"  # the lane just saw it for sale
    run.appraise(kept, now.date().isoformat(), now, seed)
    window = window or windows(now)
    hot = []
    for listing in kept:
        reason = hot_reason(listing, now, window)
        if reason:
            listing["hot"] = reason
            hot.append(listing)
    return sorted(hot, key=_rank)


def _iso(moment):
    return moment.isoformat(timespec="minutes")


def check(env=None, now=None, lane=None, transport=None, smtp=None, known=None, seed=None):
    """One quick check. Returns a summary safe to print (no secrets)."""
    env = os.environ if env is None else env
    now = now or datetime.datetime.now(UTC)
    window = windows(now)
    summary = {"checked_at": _iso(now), "slot_eastern": window["local"].strftime("%Y-%m-%d %H:%M %Z"),
               "channel": push.channel(env) or "none"}
    if not window["scheduled"]:
        summary["skipped"] = "outside 7am-11pm Eastern: nothing checked, nothing pushed"
        summary["push"] = {"via": None, "sent": 0, "note": "outside push hours"}
        return summary
    known = load_known() if known is None else known
    ctx = Context(fetch=None, env=env, today=now.date().isoformat(), old=known)
    try:
        items, stats = (lane or ebay_lane)(ctx, now)
    except Exception as error:  # a lane bug must not crash the hourly job
        items, stats = [], {"state": "failed", "read": 0, "note": f"{type(error).__name__}"}
    summary["ebay"] = {key: stats[key] for key in ("state", "read", "calls", "note") if key in stats}
    summary["window"] = {"gap_hours": window["gap"],
                         "listed": [_iso(window["listed_after"]), _iso(window["listed_by"])],
                         "auctions_ending": [_iso(window["ends_after"]), _iso(window["ends_by"])]}
    if stats.get("state") == "needs_key":
        summary["note"] = "eBay key not set (EBAY_APP_ID, EBAY_CERT_ID): nothing checked"
    hot = pick_hot(items, now, window, seed=seed) if items else []
    summary["hot"] = [{"id": item["id"], "why": item["hot"], "artist": item["artist"],
                       "price": item.get("price"), "deal": item.get("deal"), "url": item.get("url")} for item in hot]
    if hot:
        summary["push"] = push.send(hot, env, transport=transport, smtp=smtp)
    else:
        summary["push"] = {"via": None, "sent": 0, "note": "nothing hot"}
    return summary


def main(env=None, **kwargs):
    summary = check(env, **kwargs)
    print(json.dumps(summary, indent=1))
    return summary


if __name__ == "__main__":
    main()
