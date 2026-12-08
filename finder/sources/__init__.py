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
"""
from dataclasses import dataclass, field


@dataclass
class Context:
    fetch: object          # fetch(url) -> text; see finder/fetch.py
    env: dict
    today: str = ""
    old: dict = field(default_factory=dict)  # stored listings by id

    @property
    def known(self):
        return set(self.old)
