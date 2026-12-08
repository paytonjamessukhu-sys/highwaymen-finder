SYNTHETIC FIXTURES. EVERY .eml FILE IN THIS FOLDER IS MADE UP.

No real alert email from any of these sites had been seen when these were written (2026-12-08).
They were written by hand to look like typical marketplace alert mail (multipart/alternative,
quoted-printable, table layouts, click-tracking links, footers), using listing link shapes and a
few real listing ids taken from pages saved during the source research. Senders, layouts,
wording, prices, dates and the people named are invented. "example.com" and "art-deals.example"
addresses are placeholders.

  craigslist_alert.eml              Craigslist saved-search alert (HTML + plain text). The James Gibson
                                    link is the real listing id from ../craigslist_statewide.html, so
                                    the test can check both lanes give one painting one id.
  craigslist_alert_plain.eml        the same alert as plain text only, one "<title> - $price (Town) <url>" line
                                    per listing (tests the text fallback)
  ebay_saved_search.eml             eBay saved search: a rover link (mpre=), a direct /itm/ link, a
                                    base64 click link, and a tracker that hides its target
  liveauctioneers_saved_search.eml  LiveAuctioneers saved search: estimates, sale dates, house names,
                                    a current bid, an Amazon-SES style wrapped link
  hibid_digest.eml                  HiBid daily digest: lots grouped under each auction's heading
                                    (place and closing time are in the heading, not the lot)
  forwarded_invaluable.eml          an Invaluable alert forwarded by an ALERT_FORWARDERS address,
                                    with one plain lot link and one hidden tracker link
  unknown_sender.eml                mail from a sender that is not an alert source; must be ignored
  ebay_single_direct.eml            a direct eBay alert with ONE listing: a greeting, a saved-search header,
                                    eBay's "sent this message to <name> (<user id>)" account footer and an
                                    address line; the title says "auction" but the price is fixed
  forwarded_gmail_single.eml        a Gmail-forwarded LiveAuctioneers alert with ONE lot and no place of its
                                    own: the forwarder's note and signature (name, street, "Ocala, FL 34470",
                                    phone) sit in Gmail's outer <div dir="ltr"> above the gmail_quote
  forwarded_plain_single.eml        the same forward as plain text, Apple Mail style ("Begin forwarded
                                    message:", ">" quoting, "Sent from my iPhone")

The person, address, phone and user id in these files ("Robert Example", "1234 Palm Way", "(352) 555-0147",
"robex_1234") are invented; the tests check that none of them reaches any field of any item.

When the owner forwards real alerts, save them here WITHOUT the synthetic label (and with personal
details removed), add tests against them, and adjust finder/alert_formats.py to what they show.
