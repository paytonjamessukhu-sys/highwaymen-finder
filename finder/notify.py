"""The morning email. Sent only for new named-artist originals, and only when credentials are set.

NOT YET SENT FOR REAL: needs GMAIL_USER, GMAIL_APP_PASSWORD and DAD_EMAIL.
"""
import html
import smtplib
from email.message import EmailMessage


def worth_emailing(new_listings):
    return [item for item in new_listings if item.get("artist") and "print" not in item.get("flags", [])
            and "unknown" not in item["artist"]]


def build(listings, briefing_lines, sender, to, site_url=""):
    message = EmailMessage()
    count = len(listings)
    message["Subject"] = f"{count} new Highwaymen painting{'s' if count != 1 else ''} in Florida"
    message["From"], message["To"] = sender, to
    plain = [" ".join(briefing_lines), ""]
    rows = []
    for item in listings:
        price = f"${item['price']:,}" if item.get("price") else "price not listed"
        plain.append(f"{item['artist']} - {item['title']} - {price} - {item.get('town', '')}\n{item['url']}\n")
        picture = f'<img src="{html.escape(item["image_url"])}" width="320" alt=""><br>' if item.get("image_url") else ""
        rows.append(f'<p>{picture}<b>{html.escape(item["artist"])}</b>, {html.escape(item["title"])}<br>'
                    f'{price}, {html.escape(item.get("town", ""))}<br><a href="{html.escape(item["url"])}">Open the listing</a></p>')
    if site_url:
        plain.append(f"Everything for sale: {site_url}")
        rows.append(f'<p><a href="{html.escape(site_url)}">See everything for sale</a></p>')
    message.set_content("\n".join(plain))
    message.add_alternative(f"<p>{html.escape(' '.join(briefing_lines))}</p>{''.join(rows)}", subtype="html")
    return message


def send_if_new(new_listings, briefing_lines, env, smtp=smtplib.SMTP_SSL):
    """Returns "sent", "nothing new", or "no credentials"."""
    listings = worth_emailing(new_listings)
    if not listings:
        return "nothing new"
    user, password, to = env.get("GMAIL_USER"), env.get("GMAIL_APP_PASSWORD"), env.get("DAD_EMAIL")
    if not (user and password and to):
        return "no credentials"
    message = build(listings, briefing_lines, user, to, env.get("SITE_URL", ""))
    with smtp("smtp.gmail.com", 465, timeout=30) as server:
        server.login(user, password)
        server.send_message(message)
    return "sent"
