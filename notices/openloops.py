"""openloops' reminder channel over notices: its ``deliver`` seam, outbound and inbound.

openloops keeps every loop (the record); notices carries the copies. Name this channel in
openloops' settings file (``~/.config/openloops/config.json``)::

    {"remind": {"deliver": "notices.openloops:delivery"}}

or with ``OPENLOOPS_REMIND_DELIVER=notices.openloops:delivery``. openloops then calls:

- ``schedule(loop, at=, title=, text=)`` / ``now(loop, title=, text=)``: one
  :meth:`Notice.reminder` with the loop id as notice id, so a re-send (a snooze, a repeat)
  updates every copy in place. ``redacts = True`` tells openloops to hand over the real
  title: notices withholds it on public relays unless ``loop.reveal``.
- ``cancel(loop)``: :meth:`Notifier.retract`, ``reason="done"`` for a completed loop.
- ``replies()`` / ``ack(keys)``: :meth:`Notifier.poll` with ``commit=False``, as plain
  ``{key, type, loop, value}`` mappings; openloops' remind tick applies them, then acks.
  Do not also schedule ``notices poll``: a poll consumes events.

Routing uses ``kind`` = the loop's place (its GTD list), ``project`` and ``tags`` (its
contexts), so "errands to Apple Reminders" is a ``[[routes]]`` rule, not code.

>>> from types import SimpleNamespace
>>> from notices.channels.recording import RecordingChannel
>>> rec = RecordingChannel("rec")
>>> d = OpenloopsDelivery(Notifier({"default": ["rec"]}, ledger={}, channels={"rec": rec}))
>>> loop = SimpleNamespace(id="loop-1", title="Call the bank", list="next", due=None,
...                        project=None, contexts=(), reveal=False, source=None,
...                        state="submitted")
>>> d.now(loop, title="Call the bank", text="Call the bank")
>>> rec.outbox[-1]["notice"].title
'Call the bank'
>>> _ = rec.act("loop-1", "snooze", "1h")
>>> d.replies()
[{'key': 'notices/rec:act-2', 'type': 'snooze', 'loop': 'loop-1', 'value': '1h'}]
>>> d.ack(["notices/rec:act-2"]); d.replies()
[]
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import datetime
from typing import Any

from notices.base import Notifier
from notices.model import FAILED, Event, Notice

__all__ = ["OpenloopsDelivery", "delivery"]


def _failed(loop_id: str, receipts: Iterable[Any]) -> None:
    """Raise openloops' ``DeliveryError`` when every copy failed, so its tick logs and retries."""
    receipts = [r for r in receipts if hasattr(r, "status")]
    if receipts and all(r.status == FAILED for r in receipts):
        why = "; ".join(f"{r.channel}: {r.error or 'failed'}" for r in receipts)
        try:
            from openloops.remind import DeliveryError
        except ImportError:  # pragma: no cover - only openloops calls this
            DeliveryError = RuntimeError
        raise DeliveryError(f"{loop_id}: {why}")


class OpenloopsDelivery:
    """openloops' ``deliver``: schedule / now / cancel, and replies / ack."""

    #: openloops hands over the real title; notices redacts per channel exposure.
    redacts = True

    def __init__(self, notifier: Notifier | None = None):
        self._nf = notifier
        self._polled: dict[str, Event] = {}

    @property
    def nf(self) -> Notifier:
        if self._nf is None:
            self._nf = Notifier()
        return self._nf

    @staticmethod
    def _notice(loop: Any, *, at: datetime | None, title: str, text: str) -> Notice:
        source = getattr(loop, "source", None) or {}
        return Notice.reminder(
            id=loop.id,
            title=title,
            description=text if text != title else "",
            at=at,
            due=getattr(loop, "due", None),
            kind=getattr(loop, "list", None) or "reminder",
            project=getattr(loop, "project", None),
            tags=tuple(getattr(loop, "contexts", ()) or ()),
            reveal=bool(getattr(loop, "reveal", False)),
            url=source.get("url") if isinstance(source, Mapping) else None,
        )

    def schedule(self, loop: Any, *, at: datetime, title: str, text: str) -> None:
        _failed(
            loop.id, self.nf.send(self._notice(loop, at=at, title=title, text=text))
        )

    def now(self, loop: Any, *, title: str, text: str) -> None:
        _failed(
            loop.id, self.nf.send(self._notice(loop, at=None, title=title, text=text))
        )

    def cancel(self, loop: Any) -> None:
        reason = "done" if getattr(loop, "state", "") == "completed" else "cancel"
        self.nf.retract(loop.id, reason=reason)

    def replies(self) -> list[dict[str, Any]]:
        """What the person did since the last ack, as openloops reads it."""
        events = self.nf.poll(commit=False)
        self._polled = {e.key: e for e in events}
        return [
            {
                "key": e.key,
                "type": e.type,
                "loop": e.subject,
                "value": (e.data or {}).get("value"),
            }
            for e in events
        ]

    def ack(self, keys: Iterable[str]) -> None:
        """Mark these replies applied; any left out come back on the next poll."""
        events = [self._polled[k] for k in keys if k in self._polled]
        if events:
            self.nf.ack(events)


def delivery() -> OpenloopsDelivery:
    """The factory openloops' settings name (``notices.openloops:delivery``)."""
    return OpenloopsDelivery()
