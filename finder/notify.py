"""The morning email. Sent for new named-artist originals, or for a deal (an underbid auction ending
soon, or a bargain) even on a day with nothing new, and only when credentials are set.

NOT YET SENT FOR REAL: needs GMAIL_USER, GMAIL_APP_PASSWORD and DAD_EMAIL.
"""
import html
import smtplib
from email.message import EmailMessage


DEAL_CAVEAT = ("Deals compare the price with what the artist's paintings usually sell for at auction, at the painting's "
               "size when the listing gives one. That isn't a value for the painting itself: subject, condition and "
               "whether it's genuine all change what it's worth.")


def worth_emailing(new_listings):
    return [item for item in new_listings if item.get("artist") and "print" not in item.get("flags", [])
            and "unknown" not in item["artist"]]


def subject(listings, deals=()):
    count = len(listings)
    if count:
        return f"{count} new Highwaymen painting{'s' if count != 1 else ''} in Florida"
    bids = sum(1 for item in deals if "underbid" in (item.get("flags") or []))
    if bids:
        return f"Highwaymen auction{'s' if bids != 1 else ''} ending soon with low bids"
    return f"Highwaymen painting{'s' if len(deals) != 1 else ''} priced well under the usual"


def build(listings, briefing_lines, sender, to, site_url="", deals=()):
    message = EmailMessage()
    message["Subject"] = subject(listings, deals)
    message["From"], message["To"] = sender, to
    plain = [" ".join(briefing_lines), ""]
    rows = []
    shown = {item["id"] for item in listings}
    for item in list(listings) + [item for item in deals if item["id"] not in shown]:
        price = f"${item['price']:,}" if item.get("price") else "price not listed"
        plain.append(f"{item['artist']} - {item['title']} - {price} - {item.get('town', '')}\n{item['url']}\n")
        picture = f'<img src="{html.escape(item["image_url"])}" width="320" alt=""><br>' if item.get("image_url") else ""
        rows.append(f'<p>{picture}<b>{html.escape(item["artist"])}</b>, {html.escape(item["title"])}<br>'
                    f'{price}, {html.escape(item.get("town", ""))}<br><a href="{html.escape(item["url"])}">Open the listing</a></p>')
    if deals:
        plain.append(DEAL_CAVEAT + "\n")
        rows.append(f"<p><small>{html.escape(DEAL_CAVEAT)}</small></p>")
    if site_url:
        plain.append(f"Everything for sale: {site_url}")
        rows.append(f'<p><a href="{html.escape(site_url)}">See everything for sale</a></p>')
    message.set_content("\n".join(plain))
    message.add_alternative(f"<p>{html.escape(' '.join(briefing_lines))}</p>{''.join(rows)}", subtype="html")
    return message


def send_if_new(new_listings, briefing_lines, env, smtp=smtplib.SMTP_SSL, deals=()):
    """deals: listings worth an email on their own (finder/run.py passes underbid auctions and
    listings that became bargains today). Returns "sent", "nothing new", or "no credentials"."""
    listings, deals = worth_emailing(new_listings), worth_emailing(deals)
    if not (listings or deals):
        return "nothing new"
    user, password, to = env.get("GMAIL_USER"), env.get("GMAIL_APP_PASSWORD"), env.get("DAD_EMAIL")
    if not (user and password and to):
        return "no credentials"
    message = build(listings, briefing_lines, user, to, env.get("SITE_URL", ""), deals)
    with smtp("smtp.gmail.com", 465, timeout=30) as server:
        server.login(user, password)
        server.send_message(message)
    return "sent"
