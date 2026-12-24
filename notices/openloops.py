"""openloops' reminder channel over notices: its ``deliver`` seam, outbound and inbound.

openloops keeps every loop (the record); notices carries the copies. Name this channel in
openloops' settings file (``~/.config/openloops/config.json``)::

    {"remind": {"deliver": "notices.openloops:delivery"}}

or with ``OPENLOOPS_REMIND_DELIVER=notices.openloops:delivery``. openloops then calls:

- ``schedule(loop, at=, title=, text=, public=)`` / ``now(loop, title=, text=, public=)``:
  one :meth:`Notice.reminder` with the loop id as notice id, so a re-send (a snooze, a
  repeat) updates every copy in place. ``redacts = True`` tells openloops to hand over the
  real title: notices withholds it on public relays unless ``loop.reveal``. ``public`` is
  what openloops says a public relay may show instead (``title``, ``text``, ``url``: a hint
  and a link to the loop behind sign-in), as the notice's ``redacted_*`` fields.
- Both also take ``links=`` (what the loop is about: private addresses) and ``page=`` (the
  loop's own page behind sign-in, where it can be marked done or snoozed). A private
  channel's copy starts with all of them; a public relay gets the page and never the
  links, **even for a revealed loop** (``Notice.private_links``).
- ``amend(loop, title=, text=, links=, page=, public=)``: new words for the copies already
  out, without a new alert or a moved time (:meth:`Notifier.amend`).
- ``cancel(loop)``: :meth:`Notifier.retract`, ``reason="done"`` for a completed loop.
- ``replies()`` / ``ack(keys)``: :meth:`Notifier.poll` with ``commit=False``, as plain
  ``{key, type, loop, value}`` mappings; openloops' remind tick applies them, then acks.
  Do not also schedule ``notices poll``: a poll consumes events.

**Switching over.** A loop armed by openloops' previous channel has an ntfy copy whose
sequence id is in ``loop.armed["sequence_id"]`` and no record here. The first time such a
loop is sent again or cancelled, that copy is withdrawn once on the ``legacy_channel`` (by
default the first configured ``ntfy`` channel), so the person does not get two pushes and
a closed loop clears its old one. ntfy.sh may still deliver a copy it was holding.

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

from notices.base import Notifier, UnknownChannel
from notices.channels.base import is_real_send_allowed
from notices.model import DEFERRED, FAILED, HELD, SENT, Event, Link, Notice, Receipt

__all__ = ["OpenloopsDelivery", "delivery"]

#: What the person can do on the loop's own page, said before its address.
PAGE_LABEL = "Done or snooze"


def _did_not_go_out(receipt: Receipt) -> bool:
    """Whether this copy does not say what was just sent, and nothing here will retry it.

    A failed update or replace keeps the old copy's receipt, status and all, with the error
    beside it. A deferred copy can carry the error of an earlier try: ``tick`` sends it.
    """
    return receipt.status == FAILED or (
        receipt.error is not None and receipt.status != DEFERRED
    )


def _says_it(receipt: Receipt) -> bool:
    """Whether this copy carries the notice: one that was withdrawn, or whose channel is
    gone from the settings, tells nobody."""
    return receipt.live or receipt.status == HELD


def _failed(loop_id: str, receipts: Iterable[Any]) -> None:
    """Raise openloops' ``DeliveryError`` when no copy says what was sent, so its tick logs
    and retries."""
    receipts = [r for r in receipts if hasattr(r, "status")]
    failed = [r for r in receipts if _did_not_go_out(r)]
    if failed and not any(_says_it(r) for r in receipts if r not in failed):
        why = "; ".join(f"{r.channel}: {r.error or 'failed'}" for r in failed)
        try:
            from openloops.remind import DeliveryError
        except ImportError:  # pragma: no cover - only openloops calls this
            DeliveryError = RuntimeError
        raise DeliveryError(f"{loop_id}: {why}")


class OpenloopsDelivery:
    """openloops' ``deliver``: schedule / now / cancel, and replies / ack."""

    #: openloops hands over the real title; notices redacts per channel exposure.
    redacts = True

    def __init__(
        self, notifier: Notifier | None = None, *, legacy_channel: str | None = None
    ):
        self._nf = notifier
        self._legacy_channel = legacy_channel
        self._polled: dict[str, Event] = {}

    def _legacy_name(self) -> str | None:
        if self._legacy_channel:
            return self._legacy_channel
        channels = self.nf.settings["channels"]
        return next(
            (n for n, c in channels.items() if (c or {}).get("plugin", n) == "ntfy"),
            None,
        )

    def _withdraw_legacy(self, loop: Any) -> None:
        """Withdraw, once, the copy openloops' previous channel left for this loop."""
        armed = getattr(loop, "armed", None)
        sid = armed.get("sequence_id") if isinstance(armed, Mapping) else None
        if not sid or self.nf.ledger.receipts(loop.id):
            return
        name = self._legacy_name()
        if name is None:
            return
        with self.nf.ledger.lock():
            state = self.nf.ledger.state()
            done = list(state.get("legacy_withdrawn", []))
            if sid in done:
                return
            try:
                channel = self.nf.channel(name)
            except UnknownChannel:
                return
            if channel.real and not is_real_send_allowed():
                return
            try:
                channel.retract(
                    Receipt(loop.id, name, SENT, handle=sid), reason="replaced"
                )
            except Exception as e:  # best effort: the new copy goes out regardless
                self.nf.errors.append(
                    f"legacy copy of {loop.id}: {type(e).__name__}: {e}"
                )
            state["legacy_withdrawn"] = (done + [sid])[-5000:]
            self.nf.ledger.save_state(state)

    def problems(self) -> list[str]:
        """Channels this delivery newly found the OS refusing (or not answering), one line
        each, said once: the notifier then leaves them alone for a while
        (:data:`notices.base.DFLT_ACCESS_BACKOFF`) instead of asking again every tick."""
        if self._nf is None:
            return []
        blocked = self.nf.blocked()
        return [
            f"{name}: {blocked[name]['why']}; left alone until {blocked[name]['until']}"
            for name in self.nf.newly_blocked
            if name in blocked
        ]

    @property
    def nf(self) -> Notifier:
        if self._nf is None:
            self._nf = Notifier()
        return self._nf

    @staticmethod
    def _notice(
        loop: Any,
        *,
        at: datetime | None,
        title: str,
        text: str,
        public: Mapping[str, Any] | None = None,
        links: Iterable[Mapping[str, Any]] | None = None,
        page: str | None = None,
    ) -> Notice:
        source = getattr(loop, "source", None) or {}
        public = public or {}
        private = [
            Link(x["url"], x.get("label") or "") for x in links or () if x.get("url")
        ]
        if page:
            private.append(Link(page, PAGE_LABEL))
        if (
            links is None and page is None
        ):  # an openloops that only knows a source's url
            url = source.get("url") if isinstance(source, Mapping) else None
        else:  # the only address a relay may carry, and only the page is safe there
            url = page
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
            url=url,
            private_links=private,
            redacted_title=public.get("title") or None,
            redacted_text=public.get("text") or None,
            redacted_url=public.get("url") or None,
        )

    def schedule(
        self,
        loop: Any,
        *,
        at: datetime,
        title: str,
        text: str,
        public: Mapping[str, Any] | None = None,
        links: Iterable[Mapping[str, Any]] | None = None,
        page: str | None = None,
    ) -> None:
        self._withdraw_legacy(loop)
        notice = self._notice(
            loop, at=at, title=title, text=text, public=public, links=links, page=page
        )
        _failed(loop.id, self.nf.send(notice))

    def now(
        self,
        loop: Any,
        *,
        title: str,
        text: str,
        public: Mapping[str, Any] | None = None,
        links: Iterable[Mapping[str, Any]] | None = None,
        page: str | None = None,
    ) -> None:
        self._withdraw_legacy(loop)
        notice = self._notice(
            loop, at=None, title=title, text=text, public=public, links=links, page=page
        )
        _failed(loop.id, self.nf.send(notice))

    def amend(
        self,
        loop: Any,
        *,
        title: str,
        text: str,
        public: Mapping[str, Any] | None = None,
        links: Iterable[Mapping[str, Any]] | None = None,
        page: str | None = None,
    ) -> list[dict[str, Any]]:
        """New words on the copies already out: ``[{channel, amended, why}]``."""
        notice = self._notice(
            loop, at=None, title=title, text=text, public=public, links=links, page=page
        )
        before = self.nf.ledger.receipts(loop.id)
        return [
            {
                "channel": r.channel,
                "amended": r.error is None
                and r.status != HELD
                and r.raw != before[r.channel].raw,
                "why": r.error or "; ".join(r.notes),
            }
            for r in self.nf.amend(notice)
        ]

    def cancel(self, loop: Any) -> None:
        reason = "done" if getattr(loop, "state", "") == "completed" else "cancel"
        self._withdraw_legacy(loop)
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
