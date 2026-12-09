"""Push a hot find to Dad's phone, right away. Used by the hourly quick check (finder/fast.py).

Channels, first one configured wins:
1. ntfy (https://ntfy.sh): POST https://ntfy.sh/<NTFY_TOPIC> with the message as the body and
   Title, Click (the listing), Tags, Priority and Attach (the photo) headers. Dad installs the ntfy
   app and subscribes to the topic. ntfy.sh topics are public to anyone who knows the name, so the
   topic must be long and random (it is a secret: kept in GitHub secrets, never logged).
2. The Gmail account the morning email uses (finder/notify.py): GMAIL_USER, GMAIL_APP_PASSWORD and
   DAD_EMAIL, one email for all of this run's finds. Also used for finds ntfy failed to deliver.
3. Neither set: nothing is sent, and the result says so.

At most MAX_PUSHES finds a run; the rest are counted as "skipped". Logs and results never hold the
topic, the push URL or any password: errors are reported by kind only ("HTTP 429", "URLError").

NOT YET SENT FOR REAL: written from ntfy's publishing docs (headers Title, Click, Tags, Priority,
Attach); tested with a fake transport.
"""
import datetime
import re
import smtplib
import unicodedata
import urllib.error
import urllib.parse
import urllib.request

from . import notify
from .briefing import FLORIDA_TIME

NTFY_SERVER = "https://ntfy.sh"
MAX_PUSHES = 5
TOPIC_RULE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")  # ntfy topic names
NO_CHANNEL = "no push channel set: add NTFY_TOPIC, or GMAIL_USER, GMAIL_APP_PASSWORD and DAD_EMAIL"


def _money(amount):
    return f"${amount:,}"


def _ascii(text, limit):
    """HTTP headers must be plain ASCII: 'Café' -> 'Cafe'."""
    text = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode()
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit - 3].rstrip() + "..."


def _when(stamp):
    try:
        moment = datetime.datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=datetime.timezone.utc)


def _eastern(moment):
    local = moment.astimezone(FLORIDA_TIME)
    hour = local.strftime("%I").lstrip("0")
    return f"{local.strftime('%a')} {hour}:{local.strftime('%M %p')}"


def _percent(amount, typical):
    return round(100 * amount / typical)


def describe(listing):
    """A hot listing (with "hot": "new_deal" or "underbid") -> {"title", "message", "url", "tags", "priority", "image"}."""
    artist = listing.get("artist") or "Highwaymen painting"
    typical = (listing.get("value") or {}).get("typical")
    usual = "the usual " if not (listing.get("value") or {}).get("size") else "the usual for this size, "
    lines = [listing.get("title") or ""]
    if listing.get("hot") == "underbid":
        bid, ends = listing.get("current_bid") or 0, _when(listing.get("auction_ends"))
        when = f" ends {_eastern(ends)}" if ends else ""
        title = f"{artist} auction{when}: bid {_money(bid)}"
        bids = listing.get("bids")
        count = f" ({bids} bid{'s' if bids != 1 else ''})" if bids is not None else ""
        lines.append(f"Current bid {_money(bid)}{count}" +
                     (f", about {_percent(bid, typical)}% of {usual}{_money(typical)} at auction." if typical else "."))
        if ends:
            lines.append(f"Auction ends {ends.astimezone(FLORIDA_TIME).strftime('%A %b %d')}, {_eastern(ends).split(' ', 1)[1]} Eastern.")
        tags, priority = ["hourglass", "art"], "high"
    else:
        price = listing.get("price") or 0
        share = f" ({_percent(price, typical)}% of usual)" if typical else ""
        title = f"{artist}: {_money(price)}{share}"
        how = "Buy It Now or Best Offer" if "best_offer" in (listing.get("buying") or []) else "Buy It Now"
        lines.append(f"{how} {_money(price)}" +
                     (f", about {_percent(price, typical)}% of {usual}{_money(typical)} at auction." if typical else "."))
        lines.append("Just listed on eBay.")
        bargain = "bargain" in (listing.get("flags") or [])
        tags, priority = (["moneybag", "art"], "high" if bargain else "default")
    if listing.get("original_price") and listing.get("price") and listing["original_price"] > listing["price"]:
        lines.append(f"Marked down from {_money(listing['original_price'])}.")
    where = ", ".join(part for part in (listing.get("town"), (listing.get("state") or "").upper()) if part)
    if where:
        lines.append(f"In {where}.")
    image = listing.get("image_url") or ""
    return {"title": _ascii(title, 120), "message": "\n".join(line for line in lines if line)[:1000],
            "url": listing.get("url") or "", "tags": tags, "priority": priority,
            "image": image if image.startswith("https://") else ""}


def _post(url, data, headers):
    request = urllib.request.Request(url, data=data, headers=headers, method="POST")
    with urllib.request.urlopen(request, timeout=15) as response:
        return response.status


def _error(error):
    """An error's kind, never its text (which can carry the URL, and so the topic)."""
    if isinstance(error, urllib.error.HTTPError):
        return f"HTTP {error.code}"
    return type(error).__name__


def _ntfy(note, topic, transport):
    headers = {"Title": note["title"], "Tags": ",".join(note["tags"]), "Priority": note["priority"]}
    url = note["url"]
    if url:
        headers["Click"] = url if url.isascii() else urllib.parse.quote(url, safe=":/?&=#%+~")
    if note["image"] and note["image"].isascii():
        headers["Attach"] = note["image"]
    transport(f"{NTFY_SERVER}/{urllib.parse.quote(topic, safe='')}", note["message"].encode("utf-8"), headers)


def _email_ready(env):
    return all(env.get(key) for key in ("GMAIL_USER", "GMAIL_APP_PASSWORD", "DAD_EMAIL"))


def _email(listings, env, smtp):
    """One email for all of them, through the morning email's builder."""
    user, password, to = env["GMAIL_USER"], env["GMAIL_APP_PASSWORD"], env["DAD_EMAIL"]
    rows = []
    for listing in listings:
        note = describe(listing)
        rows.append(dict(listing, title=f"{listing.get('title', '')} ({note['title']})"))
    count = len(rows)
    intro = (f"The hourly eBay check found {count} Highwaymen painting{'s' if count != 1 else ''} "
             "worth a look right now.")
    message = notify.build(rows, [intro], user, to, env.get("SITE_URL", ""))
    del message["Subject"]
    message["Subject"] = (describe(listings[0])["title"] if count == 1
                          else f"{count} Highwaymen finds on eBay right now")
    with smtp("smtp.gmail.com", 465, timeout=30) as server:
        server.login(user, password)
        server.send_message(message)


def channel(env):
    """Which channel a run would use: "ntfy", "email" or None."""
    if (env.get("NTFY_TOPIC") or "").strip():
        return "ntfy"
    return "email" if _email_ready(env) else None


def send(listings, env, transport=None, smtp=None):
    """Push up to MAX_PUSHES hot listings (already in order, best first).

    Returns {"via": "ntfy"|"email"|"ntfy+email"|None, "sent": n, "skipped": n, "failed": n, "note": text}.
    "sent" counts listings delivered (an email carrying three counts three)."""
    transport = transport or _post
    smtp = smtp or smtplib.SMTP_SSL
    chosen = list(listings)[:MAX_PUSHES]
    result = {"via": None, "sent": 0, "skipped": max(0, len(listings) - MAX_PUSHES), "failed": 0}
    if not chosen:
        result["note"] = "nothing to push"
        return result
    notes = []
    topic = (env.get("NTFY_TOPIC") or "").strip()
    if topic and not TOPIC_RULE.match(topic):
        notes.append("NTFY_TOPIC is not a valid ntfy topic name (letters, digits, - and _, up to 64)")
    elif topic:
        unsent, errors = [], []
        for listing in chosen:
            try:
                _ntfy(describe(listing), topic, transport)
                result["sent"] += 1
            except Exception as error:
                unsent.append(listing)
                errors.append(_error(error))
        result["via"] = "ntfy"
        if errors:
            notes.append("ntfy failed: " + ", ".join(sorted(set(errors))))
        chosen = unsent
    if chosen and _email_ready(env):
        try:
            _email(chosen, env, smtp)
            result["sent"] += len(chosen)
            result["via"] = "ntfy+email" if result["via"] else "email"
            chosen = []
        except Exception as error:
            notes.append(f"email failed: {_error(error)}")
    elif chosen and not topic:
        notes.append(NO_CHANNEL)
    result["failed"] = len(chosen)
    if notes:
        result["note"] = "; ".join(notes)
    return result
