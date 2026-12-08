"""Email alerts: read the marketplaces' own saved-search and follow emails from the finder's Gmail.

This is the honest way into the sites that forbid or block automated reading (Craigslist, eBay saved
searches, LiveAuctioneers, Invaluable, HiBid, AuctionZip, Proxibid, Lot-Art, 1stDibs, Artsy,
Chairish, EstateSales.NET, Bonanza): the owner sets up free alerts on each site, sent to the
finder's Gmail account, and this lane reads them once a day.

How it reads, and what it never does:
- IMAP over SSL to imap.gmail.com with GMAIL_USER and GMAIL_APP_PASSWORD (a Google app password).
- The mailbox is opened READ-ONLY ("[Gmail]/All Mail" if there is one, else INBOX), and bodies are
  read with BODY.PEEK, so nothing is marked read, moved or deleted.
- Only mail from the last 3 days sent straight from a known alert sender (alert_formats.SITES) is
  opened, at most CAP messages a run. Forwarded mail is never read, even from ALERT_FORWARDERS: a
  forward mixes a family member's own typed notes (where they live, when they can pick up, names) with
  the alert, and no parser can reliably tell the two apart. Alerts go straight to the finder's inbox. Every other message's body is never fetched:
  the sender is checked on the From header first. A body is fetched only when Gmail's own
  Authentication-Results header (the topmost, from mx.google.com) has one dmarc clause, and it says pass
  for the From address's domain, and never for a person writing through a site (any site address that is
  not one of its known machine mailboxes: a relay, a member, "<jane.doe@ebay.com>": see
  alert_formats.from_a_person). Mail that fails DMARC is counted as "forged"; mail with no such pass (no
  header, a header the sender wrote, dmarc=none, "dmarc=pass" inside an address or a comment, a pass for
  another domain, two From headers) as "unverified".
- From each email only the listing fields are kept. Bodies are never logged or stored.
- No link, page, tracker or picture in an email is ever requested. This lane makes no web requests.
- Email text is private. Every item carries snippet "" (nothing of an email is published), a card
  never takes in text from outside its listing, a forward is read only below its forward marker,
  and a link a tracker hides is published only as the site's front page (see alert_formats.py).
- Error notes (public in status.json) are scrubbed of GMAIL_USER, the app password (any spacing, case or
  base64 form), the forwarders' addresses and every other email address, and capped. A refused login's
  note keeps only Gmail's response code ("[AUTHENTICATIONFAILED]"), never the rest of its words (they
  may echo the account or its holder's name). Nothing is printed.
- GMAIL_USER is handed to the parser as private: a line naming it is never read from any email.
- The lane's notes (ctx.notes, public in status.json) hold only site names and dates: the last day
  each sender's alerts held listings. A sender's emails coming back with no listings is called a
  layout change only if that sender's alerts held listings within the last LAYOUT_DAYS days, so
  confirmations, welcome mail and newsletters from a new sender never trip it.

NOT YET RUN AGAINST REAL GMAIL, and no real alert email has been seen yet (see alert_formats.py).
Gmail's X-GM-RAW search is used when offered; a plain IMAP SINCE + FROM search is the fallback.
"""
import base64
import binascii
import datetime
import imaplib
import re
from email.parser import BytesHeaderParser
from urllib.parse import unquote

from .. import alert_formats, scrub

NAME = "alerts"
LABEL = "Email alerts"
CONFIRMS_ABSENCE = False  # an alert mentions a listing once; silence does not mean it sold
HOST, PORT, TIMEOUT = "imap.gmail.com", 993, 60
DAYS = 3
CAP = 200                  # messages read per run, newest first
MAX_BYTES = 3_000_000      # alert emails are small; skip anything huge
HEADER_BATCH = 50
LAYOUT_DAYS = 30           # how long a sender's last good alert is remembered for the layout check
LAYOUT_EMPTY = 2           # emails from one sender without listings, on a day it gave none, to call a layout change
_HEADERS = "(RFC822.SIZE BODY.PEEK[HEADER.FIELDS (FROM AUTHENTICATION-RESULTS)])"
_MONTH_NAMES = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


class _Stop(Exception):
    def __init__(self, state, note):
        super().__init__(note)
        self.state, self.note = state, note


def connect():
    return imaplib.IMAP4_SSL(HOST, PORT, timeout=TIMEOUT)


def _quote(text):
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def gmail_query(senders, days=DAYS):
    return f"from:({' OR '.join(senders)}) newer_than:{days}d"


def imap_date(day):
    return f"{day.day:02d}-{_MONTH_NAMES[day.month - 1]}-{day.year}"  # IMAP wants English month names


NOTE_MAX = 160
_ADDRESS = re.compile(r"[\w.+%'-]+@[\w-]+(?:\.[\w-]+)+")


def _decoded(text):
    """Percent-escapes ("%40", "%20") and "\\x2e"-style escapes undone, so a secret written that way is found."""
    for _ in range(2):
        text = unquote(text)
    return re.sub(r"\\x([0-9A-Fa-f]{2})", lambda m: chr(int(m.group(1), 16)), text)


_B64_TOKEN = re.compile(r"[A-Za-z0-9+/_-]{6,}={0,2}")


def _b64_forms(secret):
    """How a secret looks inside base64 text at each of the three byte alignments (standard and url-safe):
    only the characters that come from the secret's bytes alone."""
    raw, forms = secret.encode("utf-8", "replace"), set()
    for shift in range(3):
        coded = base64.b64encode(b"\0" * shift + raw).decode("ascii").rstrip("=")
        piece = coded[-(-4 * shift // 3):(4 * (shift + len(raw))) // 3]
        if len(piece) >= 6:
            forms |= {piece, piece.replace("+", "-").replace("/", "_")}
    return forms


def _decodes_to(token, needles):
    """Does this base64 token decode to text holding any of the needles (letters and digits only, lower case)?"""
    token = token.replace("-", "+").replace("_", "/").rstrip("=")
    try:
        decoded = base64.b64decode(token + "=" * (-len(token) % 4)).decode("utf-8", "ignore")
    except (binascii.Error, ValueError):
        return False
    return any(needle in _flat(decoded) for needle in needles)


def _flat(text):
    return re.sub(r"[\W_]+", "", text).lower()


def _scrub_base64(text, secrets):
    """Base64 forms of the secrets removed: any token that decodes to one (a whole secret, an address's local
    part, a 4-letter group of a password), and a secret's encoding inside a longer token (SASL's
    base64("\0user\0password"))."""
    needles, forms = set(), set()
    for secret in (str(secret or "") for secret in secrets):
        if len(_flat(secret)) < 3:
            continue
        pieces = [secret, re.sub(r"\s+", "", secret), secret.lower(), secret.upper()]
        if "@" in secret:  # an address: its local part too
            pieces.append(secret.split("@", 1)[0])
            needles |= {_flat(secret), _flat(secret.split("@", 1)[0])}
        else:  # a password: each group of four too
            needles |= {_flat(secret)} | {_flat(secret)[i:i + 4] for i in range(0, len(_flat(secret)) - 3, 4)}
        for piece in pieces:
            forms |= _b64_forms(piece)
    needles.discard("")
    text = _B64_TOKEN.sub(lambda m: "***" if _decodes_to(m.group(0), needles) else m.group(0), text)
    for form in sorted(forms, key=len, reverse=True):
        text = text.replace(form, "***")
    return text


def _scrub(text, *secrets):
    """Server words fit for the public notes: every secret removed whatever its case, spacing,
    punctuation or escaping ("ABCD-EFGH-IJKL-MNOP", "abcd%20efgh", "Highwaymen.Finder%40example.com"), an
    address's local part too, each 4-letter group of a password even when split apart ("b'abcdefgh'
    b'ijklmnop'"), their base64 forms ("YWJjZCBlZmdo..."), every email address and every "@domain" left over,
    then capped. secrets: GMAIL_USER,
    GMAIL_APP_PASSWORD, the forwarders."""
    text = text.decode("utf-8", "replace") if isinstance(text, bytes) else str(text)
    text = _scrub_base64(_decoded(text), secrets)
    for secret in secrets:
        secret = re.sub(r"\s+", "", str(secret or ""))
        if len(secret) < 3:
            continue
        if "@" in secret:
            local = secret.split("@", 1)[0]
            pieces = [secret] + ([local] if len(local) >= 3 else [])
        else:  # a password: whole, then each group of four (an app password is four groups of four letters)
            pieces = [secret] + [secret[i:i + 4] for i in range(0, len(secret), 4) if len(secret[i:i + 4]) == 4]
        for piece in pieces:  # any case, with any spacing or punctuation between (or for) its characters
            chars = [ch for ch in piece if ch.isalnum()] or list(piece)
            text = re.sub(r"[\W_]*".join(re.escape(ch) for ch in chars), "***", text, flags=re.I)
    text = scrub.EMAIL.sub("***", _ADDRESS.sub("***", text))  # spelled-out ones too ("bob at gmail dot com")
    text = re.sub(r"@[\w-]+(?:\.[\w-]+)+", "***", text)
    return re.sub(r"\s+", " ", text).strip()[:NOTE_MAX]


def _uids(data):
    found = []
    for chunk in data or []:
        if isinstance(chunk, bytes):
            found.extend(int(n) for n in chunk.split() if n.isdigit())
    return found


def _mailbox(imap):
    """Gmail's All Mail folder (found by its \\All flag, whatever the account's language), else INBOX."""
    try:
        typ, data = imap.list()
    except Exception:
        return "INBOX"
    if typ != "OK":
        return "INBOX"
    for line in data or []:
        if not isinstance(line, bytes):
            continue
        m = re.match(rb'\((?P<flags>[^)]*)\)\s+(?:"[^"]*"|NIL)\s+(?P<name>.+)$', line.strip())
        if m and b"\\all" in m.group("flags").lower():
            name = m.group("name").decode("utf-8", "replace")
            return name if name.startswith('"') else _quote(name)
    return "INBOX"


def _search(imap, senders, today):
    """UIDs of matching messages and which search found them ("gmail" or "imap")."""
    capabilities = {str(c).upper() for c in (getattr(imap, "capabilities", None) or ())}
    if hasattr(imap, "capability"):  # imaplib only asked before login; ask again now
        try:
            typ, data = imap.capability()
            if typ == "OK" and data and isinstance(data[0], bytes):
                capabilities |= set(data[0].decode("ascii", "replace").upper().split())
        except Exception:
            pass
    if "X-GM-EXT-1" in capabilities:
        try:
            typ, data = imap.uid("SEARCH", "X-GM-RAW", _quote(gmail_query(senders)))
            if typ == "OK":
                return sorted(set(_uids(data))), "gmail"
        except imaplib.IMAP4.error:
            pass
    since = imap_date(today - datetime.timedelta(days=DAYS))
    found = set()
    for sender in senders:
        typ, data = imap.uid("SEARCH", "SINCE", since, "FROM", _quote(sender))
        if typ == "OK":
            found.update(_uids(data))
    return sorted(found), "imap"


def _headers(imap, uids):
    """{uid: (size, [From values], [Authentication-Results values, topmost first])} without opening any body."""
    found = {}
    parser = BytesHeaderParser()
    for start in range(0, len(uids), HEADER_BATCH):
        chunk = uids[start:start + HEADER_BATCH]
        typ, data = imap.uid("FETCH", ",".join(str(uid) for uid in chunk), _HEADERS)
        if typ != "OK":
            continue
        for entry in data or []:
            if not isinstance(entry, tuple) or len(entry) < 2:
                continue
            uid = re.search(rb"UID (\d+)", entry[0])
            size = re.search(rb"RFC822\.SIZE (\d+)", entry[0])
            if not uid:
                continue
            header = parser.parsebytes(entry[1] or b"")
            found[int(uid.group(1))] = (int(size.group(1)) if size else 0,
                                        [str(v) for v in header.get_all("From", [])],
                                        [str(v) for v in header.get_all("Authentication-Results", [])])
    return found


def _body(imap, uid):
    typ, data = imap.uid("FETCH", str(uid), "(BODY.PEEK[])")
    if typ != "OK":
        return None
    for entry in data or []:
        if isinstance(entry, tuple) and len(entry) >= 2 and isinstance(entry[1], bytes):
            return entry[1]
    return None


def _read(imap, user, password, forwarders, today):
    try:
        imap.login(user, password)
    except Exception as error:
        codes = " ".join(re.findall(r"\[[A-Z-]{3,30}\]", _scrub(error, password, user, *forwarders))) or "nothing more"
        raise _Stop("failed", "Gmail refused the login: check GMAIL_USER and GMAIL_APP_PASSWORD (a Google app "
                              f"password, with IMAP on). Gmail said: {codes}")
    mailbox = _mailbox(imap)
    typ, _ = imap.select(mailbox, readonly=True)
    if typ != "OK" and mailbox != "INBOX":
        mailbox = "INBOX"
        typ, _ = imap.select(mailbox, readonly=True)
    if typ != "OK":
        raise _Stop("failed", "could not open the mailbox")
    senders = list(alert_formats.SENDER_DOMAINS) + list(forwarders)
    uids, how = _search(imap, senders, today)
    capped = len(uids) > CAP
    uids = uids[-CAP:][::-1]  # the newest CAP, newest first
    stats = {"mailbox": mailbox.strip('"'), "search": how, "found": len(uids), "capped": capped, "messages": 0,
             "ignored": 0, "forged": 0, "unverified": 0, "too_big": 0, "unreadable": 0, "without_listings": 0, "by_sender": {},
             "empty_by_sender": {}, "skipped_by_site": {}}
    by_id = {}
    headers = _headers(imap, uids)
    for uid in uids:
        if uid not in headers:
            continue
        size, froms, auth = headers[uid]
        sender_header = froms[0] if froms else ""
        site = alert_formats.allowed_sender(sender_header, forwarders)
        if site is None or (site != "forwarded" and alert_formats.from_a_person(sender_header)):
            stats["ignored"] += 1  # not an alert sender (or a person writing through one): its body is never fetched
            if site not in (None, "forwarded"):  # the site's name only: the mailbox may be a person's
                stats["skipped_by_site"][site] = stats["skipped_by_site"].get(site, 0) + 1
            continue
        if alert_formats.spoofed(" ".join(auth)):
            stats["forged"] += 1
            continue
        if len(froms) != 1 or not alert_formats.dmarc_verified(sender_header, auth):
            stats["unverified"] += 1  # Gmail did not vouch for the sender: its body is never fetched
            continue
        if size > MAX_BYTES:
            stats["too_big"] += 1
            continue
        raw = _body(imap, uid)
        if raw is None:
            stats["unreadable"] += 1
            continue
        try:
            items, sender = alert_formats.parse_message(raw, forwarders, today, private=(user,))
        except Exception:
            stats["unreadable"] += 1
            continue
        finally:
            raw = None  # keep nothing of the email itself
        if sender is None:
            stats["ignored"] += 1
            continue
        stats["messages"] += 1
        stats["by_sender"][sender] = stats["by_sender"].get(sender, 0) + 1
        if not items:
            stats["without_listings"] += 1
            stats["empty_by_sender"][sender] = stats["empty_by_sender"].get(sender, 0) + 1
        for item in items:  # newest email first: its details win; older ones only fill gaps
            first = by_id.setdefault(item["id"], item)
            for key, value in item.items():
                if first.get(key) in (None, "") and value not in (None, ""):
                    first[key] = value
    return list(by_id.values()), stats


def sweep(ctx, connect=connect):
    """Read recent alert emails. Returns (items, stats). connect() -> an imaplib-like connection
    (swappable for tests). Never raises."""
    env = ctx.env or {}
    user = (env.get("GMAIL_USER") or "").strip()
    password = env.get("GMAIL_APP_PASSWORD") or ""
    if not (user and password):
        return [], {"state": "needs_key", "read": 0,
                    "note": "set GMAIL_USER and GMAIL_APP_PASSWORD to read the sites' alert emails"}
    forwarders = alert_formats.forwarders_from(env.get("ALERT_FORWARDERS"), user)  # only scrubbed from notes
    today = alert_formats.as_date(ctx.today)
    try:
        imap = connect()
    except Exception as error:
        return [], {"state": "failed", "read": 0, "note": f"could not reach {HOST} ({type(error).__name__})"}
    try:
        items, stats = _read(imap, user, password, (), today)  # forwards are never read (see above)
    except _Stop as stop:
        return [], {"state": stop.state, "read": 0, "note": stop.note}
    except Exception as error:
        return [], {"state": "failed", "read": 0,
                    "note": f"reading Gmail failed: {type(error).__name__}: {_scrub(error, password, user, *forwarders)}"}
    finally:
        try:
            imap.logout()
        except Exception:
            pass
    stats["read"] = len(items)
    changed = _layout_check(ctx.notes(NAME), stats, today)
    if changed:
        stats.update(state="layout_changed", note=f"alert emails from {', '.join(changed)} held no listing links we "
                                                  "could read, though they did before: their format may have changed")
    else:
        stats["state"] = "online"
        if not stats["found"]:
            stats["note"] = f"no alert emails in the last {DAYS} days"
        elif stats["capped"]:
            stats["note"] = f"more than {CAP} alert emails; read the newest {CAP}"
        elif stats["without_listings"]:
            stats["note"] = f"{stats['without_listings']} email(s) from alert senders held no listings (confirmations, " \
                            "newsletters or a new format)"
        elif stats["skipped_by_site"] and not stats["messages"]:
            stats["note"] = (f"mail from {', '.join(sorted(stats['skipped_by_site']))} was skipped: it came from a "
                             "mailbox not known to send alerts (a person, or an alert mailbox to add to "
                             "alert_formats._AUTOMATED)")
    del stats["empty_by_sender"]
    return items, stats


def _layout_check(notes, stats, today):
    """Senders whose alerts held listings before but whose emails today hold none. Updates notes
    ({"listings_seen": {sender: last day its alerts held listings}}), pruned to LAYOUT_DAYS."""
    seen = notes.setdefault("listings_seen", {})
    oldest = (today - datetime.timedelta(days=LAYOUT_DAYS)).isoformat()
    for sender in [s for s, day in seen.items() if not isinstance(day, str) or day < oldest]:
        del seen[sender]
    empty = stats["empty_by_sender"]
    changed = sorted(sender for sender, count in empty.items()
                     if count >= LAYOUT_EMPTY and count == stats["by_sender"].get(sender) and sender in seen)
    for sender, count in stats["by_sender"].items():
        if count > empty.get(sender, 0):
            seen[sender] = today.isoformat()
    return changed
