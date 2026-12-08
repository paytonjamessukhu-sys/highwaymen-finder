"""The places the finder reads ("lanes"). Each lane is a module with:

    NAME               short id, also used in SOURCES_OFF
    LABEL              how the briefing names it
    CONFIRMS_ABSENCE   True if a listing missing from a good read means it came down. False for lanes
                       that only hear about a listing once (email alerts).
    sweep(ctx)         -> (items, stats)

stats["state"] is one of:
    online          read normally
    failed          could not be read today
    blocked         the site turned us away (we do not retry around that)
    layout_changed  the page came back but no longer looks the way the reader expects
    needs_key       waiting for an API key or password
    off             switched off with SOURCES_OFF
and stats["read"] counts the items returned. "note" may explain.

A lane that must remember something between days that is not a listing (ids it opened and turned
down, a page's last-modified stamp) keeps it in ctx.memory[NAME], a small JSON-able dict that the
daily job saves in status.json and hands back the next day. Keep it small and prune old entries.
status.json is published with the site: never keep anything private there.

An item may carry "snippet" to say what of it may be published; otherwise the first 220 characters
of its body, scrubbed of contact details (finder/scrub.py), are published. Lanes reading private text
(email) must set it. Every published field also passes through scrub.scrub_listing.
"""
from dataclasses import dataclass, field


@dataclass
class Context:
    fetch: object          # fetch(url) -> text; see finder/fetch.py
    env: dict
    today: str = ""
    old: dict = field(default_factory=dict)  # stored listings by id
    memory: dict = field(default_factory=dict)  # lane name -> that lane's own notes between days

    def notes(self, lane):
        """This lane's notes from earlier days; change the returned dict in place to keep notes."""
        return self.memory.setdefault(lane, {})

    @property
    def known(self):
        return set(self.old)
