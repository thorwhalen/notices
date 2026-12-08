"""The daily digest: a channel that collects notices, and one summary that delivers them.

Route what can wait to it (``match = { tier = 3 }`` with ``channels = ["digest"]``); nothing
reaches the person then. :func:`send_digest` (``notices digest --to NAME``, run once a day by
the same scheduler that runs ``tick``) sends one notice listing what was collected to a real
channel, and forgets what it sent. A notice withdrawn before that is never mentioned.
"""

from __future__ import annotations

from typing import Any, MutableMapping

from notices.channels.base import Channel, no_links
from notices.ledger import JsonFiles, data_dir
from notices.model import SCHEDULED, SENT, Capabilities, Notice, Receipt, now_utc

#: What the summary notice is called and filed under (so routes and tiers can see it).
DIGEST_KIND = "digest"


class DigestChannel(Channel):
    """Keeps each notice routed to it until :func:`send_digest` lists them.

    ``store`` is any ``MutableMapping[str, dict]``; by default JSON files under the data folder
    (``path`` moves them). With the default the channel counts as real, so a test run cannot
    write into the person's own digest.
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
            store = JsonFiles(path or data_dir() / "digests" / self.name)
        self.store = store

    def send(self, notice: Notice, *, at=None, links=no_links) -> Receipt:
        self.store[notice.id] = {
            "title": notice.title,
            "project": notice.project,
            "url": notice.url,
            "collected": now_utc().isoformat(),
        }
        return self.receipt(notice, handle=notice.id)

    def update(
        self, receipt: Receipt, notice: Notice, *, at=None, links=no_links
    ) -> Receipt:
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


def send_digest(
    notifier: Any, to: str, *, channel: str = "digest", reveal: bool = False
) -> list[Receipt]:
    """Send what ``channel`` collected as one notice on ``to``; ``[]`` when nothing waits.

    The collected items are forgotten only once ``to`` has taken the summary: after a failure
    they are in the next one. A public relay would withhold the list, so it is refused unless
    ``reveal=True``.
    """
    source, target = notifier.channel(channel), notifier.channel(to)
    if not isinstance(source, DigestChannel):
        raise ValueError(f"channel {channel!r} is not a digest channel")
    if isinstance(target, DigestChannel):
        raise ValueError(f"a digest cannot be sent to another digest ({to!r})")
    if target.capabilities.exposure == "public" and not reveal:
        raise ValueError(
            f"channel {to!r} is a public relay and would show none of the list; "
            "pick a private channel, or pass reveal=True"
        )
    with notifier.ledger.lock():
        items = source.items()
        if not items:
            return []
        now = notifier.clock()
        summary = Notice(
            id=f"{DIGEST_KIND}-{channel}-{now:%Y%m%d%H%M%S}",
            title=f"{len(items)} update{'s' if len(items) > 1 else ''}",
            description="\n".join(_line(item) for _, item in items),
            kind=DIGEST_KIND,
            urgency="low",
            reveal=reveal,
        )
        receipts = notifier.send(summary, channels=[to])
        if all(r.status in (SENT, SCHEDULED) for r in receipts):
            for key, _ in items:
                source.store.pop(key, None)
        return receipts
