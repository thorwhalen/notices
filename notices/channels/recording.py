"""A channel that sends nothing and remembers everything: for tests, demos and dry runs.

It declares every feature, so the facade exercises every path through it. ``outbox``
holds what was sent, updated and retracted; :meth:`act` simulates the person tapping a
button, and the next ``poll`` returns that as an event.
"""

from __future__ import annotations

import itertools
from typing import Iterable

from notices.channels.base import Channel, no_links
from notices.model import Capabilities, Event, FEATURES, Notice, Receipt, now_utc


class RecordingChannel(Channel):
    plugin = "recording"
    real = False
    capabilities = Capabilities(features=FEATURES, exposure="local")

    def __init__(self, name: str | None = None, **settings):
        super().__init__(name, **settings)
        self.outbox: list[dict] = []
        self._pending: list[Event] = []
        self._ids = itertools.count(1)

    def send(self, notice: Notice, *, at=None, links=no_links) -> Receipt:
        handle = f"rec-{next(self._ids)}"
        buttons, notes = self.action_buttons(notice, links)
        self.outbox.append(
            {
                "op": "send",
                "handle": handle,
                "notice": notice,
                "at": at,
                "buttons": buttons,
            }
        )
        return self.receipt(notice, handle=handle, notes=notes)

    def update(
        self, receipt: Receipt, notice: Notice, *, at=None, links=no_links
    ) -> Receipt:
        buttons, notes = self.action_buttons(notice, links)
        self.outbox.append(
            {
                "op": "update",
                "handle": receipt.handle,
                "notice": notice,
                "at": at,
                "buttons": buttons,
            }
        )
        return self.receipt(notice, handle=receipt.handle, notes=notes)

    def amend(self, receipt: Receipt, notice: Notice) -> Receipt:
        self.outbox.append({"op": "amend", "handle": receipt.handle, "notice": notice})
        return receipt

    def retract(self, receipt: Receipt, *, reason: str = "done") -> Receipt:
        self.outbox.append(
            {"op": "retract", "handle": receipt.handle, "reason": reason}
        )
        return receipt

    def act(self, notice_id: str, kind: str, value: str | None = None) -> Event:
        """Simulate the person acting on a copy; returned by the next ``poll``."""
        event = Event(
            id=f"act-{next(self._ids)}",
            source=f"notices/{self.name}",
            type=kind,
            subject=notice_id,
            time=now_utc().isoformat(),
            data={} if value is None else {"value": value},
        )
        self._pending.append(event)
        return event

    def poll(self, receipts: Iterable[Receipt]) -> Iterable[Event]:
        ids = {r.notice_id for r in receipts}
        events = [e for e in self._pending if e.subject in ids]
        self._pending = [e for e in self._pending if e.subject not in ids]
        return events
