"""The daily digest: a channel that collects notices, and one summary that delivers them.

Route what can wait to it (``match = { tier = 3 }`` with ``channels = ["digest"]``); nothing
reaches the person then. :func:`send_digest` (``notices digest NAME``, run once a day by
the same scheduler that runs ``tick``) sends one notice listing what was collected to a real
channel, and forgets what it sent. A notice withdrawn before that, or one that has since reached
the person on another channel, is not mentioned.
"""

from __future__ import annotations

import os
import secrets
from html import escape
from typing import Any, MutableMapping

from notices.channels.base import Channel, is_real_send_allowed, no_links
from notices.ledger import JsonFiles, data_dir
from notices.model import SCHEDULED, SENT, Capabilities, Notice, Receipt, now_utc

#: What the summary notice is called and filed under (so routes and tiers can see it).
DIGEST_KIND = "digest"
#: The most characters of lines in one summary: under what Slack, the channel with the
#: longest messages, takes as plain text (40,000).
TEXT_MAX = 30_000


class DigestChannel(Channel):
    """Keeps each notice routed to it until :func:`send_digest` lists them.

    ``store`` is any ``MutableMapping[str, dict]``; by default JSON files under the data folder
    (``path`` moves them). With the default the channel counts as real, and as with the ledger a
    test run that did not say where (``path`` or ``$NOTICES_HOME``) keeps it in memory.
    """

    plugin = "digest"
    capabilities = Capabilities(
        features=frozenset({"update", "retract", "reliable_retract"}), exposure="local"
    )

    def __init__(
        self,
        name: str | None = None,
        *,
        store: MutableMapping[str, Any] | None = None,
        path: str | None = None,
        **settings: Any,
    ):
        super().__init__(name, **settings)
        self.real = store is None
        if store is None:
            if path or is_real_send_allowed() or os.environ.get("NOTICES_HOME"):
                store = JsonFiles(path or data_dir() / "digests" / self.name)
            else:
                store = {}
        self.store = store

    def send(self, notice: Notice, *, at=None, links=no_links) -> Receipt:
        before = self.store.get(notice.id, {})
        item = {
            "title": notice.title,
            "project": notice.project,
            "url": notice.url,
            "reveal": notice.reveal,
            "collected": before.get("collected") or now_utc().isoformat(),
        }
        self.store[notice.id] = item
        return self.receipt(notice, handle=notice.id, raw={"line": _line(item)})

    def update(
        self, receipt: Receipt, notice: Notice, *, at=None, links=no_links
    ) -> Receipt:
        # Already listed, and the line would read the same: do not say it twice.
        line = _line(
            {"title": notice.title, "project": notice.project, "url": notice.url}
        )
        if notice.id not in self.store and receipt.raw.get("line") == line:
            return self.receipt(notice, handle=notice.id, raw={"line": line})
        return self.send(notice)

    def retract(self, receipt: Receipt, *, reason: str = "done") -> Receipt:
        self.store.pop(receipt.handle, None)
        return receipt

    def items(self) -> list[tuple[str, dict]]:
        """What is waiting, oldest first."""
        return sorted(self.store.items(), key=lambda kv: kv[1]["collected"])


def _line(item: dict) -> str:
    project = f" ({item['project']})" if item.get("project") else ""
    url = f" {item['url']}" if item.get("url") else ""
    return f"- {item['title']}{project}{url}"


def _that_fit(items: list[tuple[str, dict]]) -> tuple[list[tuple[str, dict]], int]:
    """The oldest items whose lines fit in one message (one at least), and how many wait."""
    size = 0
    for n, (_, item) in enumerate(items):
        size += len(escape(_line(item), quote=False)) + 1  # as Slack counts it
        if n and size > TEXT_MAX:
            return items[:n], len(items) - n
    return items, 0


def send_digest(notifier: Any, to: str, *, channel: str = "digest") -> list[Receipt]:
    """Send what ``channel`` collected as one notice on ``to``; ``[]`` when nothing waits.

    The collected items are forgotten only once ``to`` has taken the summary: after a failure
    they are in the next one, and so are those beyond ``TEXT_MAX`` characters. A public relay
    is refused unless every collected notice was sent with ``reveal=True``: each notice keeps
    its own choice.
    """
    source, target = notifier.channel(channel), notifier.channel(to)
    if not isinstance(source, DigestChannel):
        raise ValueError(f"channel {channel!r} is not a digest channel")
    if isinstance(target, DigestChannel):
        raise ValueError(f"a digest cannot be sent to another digest ({to!r})")
    # A test run may read a store it was pointed at, but never empties the person's.
    may_forget = not source.real or is_real_send_allowed()

    def reached(name: str) -> bool:  # a channel removed from the config reaches no one
        try:
            return not isinstance(notifier.channel(name), DigestChannel)
        except LookupError:  # UnknownChannel
            return False

    def reached_elsewhere(notice_id: str) -> bool:
        return any(
            receipt.status == SENT and reached(name)
            for name, receipt in notifier.ledger.receipts(notice_id).items()
        )

    with notifier.ledger.lock():
        items = []
        for key, item in source.items():
            if not reached_elsewhere(key):
                items.append((key, item))
            elif may_forget:
                source.store.pop(key, None)
        if not items:
            return []
        public = target.capabilities.exposure == "public"
        hidden = sum(not item.get("reveal") for _, item in items)
        if public and hidden:
            raise ValueError(
                f"channel {to!r} is a public relay and {hidden} collected notice(s) were not "
                "sent with reveal=True; send the digest to a private channel"
            )
        items, later = _that_fit(items)
        lines = [_line(item) for _, item in items]
        if later:
            lines.append(f"({later} more in the next digest)")
        now = notifier.clock()
        summary = Notice(
            # Unique: a reused id would edit the previous summary instead of adding one.
            id=f"{DIGEST_KIND}-{channel}-{now:%Y%m%d%H%M%S}-{secrets.token_hex(4)}",
            title=f"{len(items)} update{'s' if len(items) > 1 else ''}",
            description="\n".join(lines),
            kind=DIGEST_KIND,
            urgency="low",
            reveal=public,
        )
        receipts = notifier.send(summary, channels=[to])
        if may_forget and all(r.status in (SENT, SCHEDULED) for r in receipts):
            for key, _ in items:
                source.store.pop(key, None)
        return receipts
