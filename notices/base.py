"""The facade: :class:`Notifier`, the one path every send, update, retract and poll takes.

A caller hands it a :class:`~notices.model.Notice`; it routes the notice to channels,
compares with what the ledger says each channel already holds, and does the least that
makes every copy say what the notice says:

- nothing, when a live copy already carries this exact content (idempotent re-send);
- an update in place, when the channel can and the copy is live;
- a retract then a fresh send, when it cannot;
- a scheduled send, when ``at`` is in the future and the channel can hold it that long;
- a deferral otherwise: the ledger keeps it and :meth:`Notifier.tick` sends it on time.

The honesty rules live here, not in plugins, so no entry point can skip them:

- **Nothing real happens under a test run** (see :func:`~notices.channels.base.is_real_send_allowed`):
  a real channel's send returns ``held`` and the ledger is not changed over a live copy;
  ``tick`` skips real channels; ``poll`` does not read a real inbox or channel.
- **Public relays get a redacted copy** unless ``reveal`` (:meth:`Notice.redacted`).
- **A dropped feature is noted on the receipt**, never silent.
- **A channel failure is a ``failed`` receipt**, never an exception; in ``tick`` and ``poll``
  a failing notice or channel is reported in :attr:`Notifier.errors` and the others go on.
  Configuration errors (an unknown channel the rules name) raise before anything is sent.
- **Each receipt is recorded as soon as its channel returns**, under a ledger lock, so a
  crash midway leaves no copy the ledger does not know about.
- **Reply links are opaque tokens** checked on the way back: an inbox line is accepted only
  if its token belongs to a notice with a live copy that offered that action.

The facade never decides what an event means. ``poll`` returns what people did (Done,
Snooze) and the caller, which owns the obligation, decides, then calls ``retract`` or
``send`` again. ``poll(commit=False)`` + :meth:`Notifier.ack` gives at-least-once delivery.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any, Callable, Iterable, Mapping, MutableMapping

from notices import config as _config
from notices.channels import Channel, Unsupported, make_channel
from notices.channels.base import is_real_send_allowed
from notices.inbox import NtfyInbox
from notices.ledger import DFLT_KEEP, JsonFiles, Ledger, data_dir, json_files
from notices.model import (
    DEFERRED,
    FAILED,
    HELD,
    LIVE_STATUSES,
    ORPHANED,
    RETRACTED,
    SCHEDULED,
    SENT,
    Event,
    Notice,
    Receipt,
    now_utc,
)
from notices.rules import route as _route

#: Tries at sending a deferred copy before it is marked failed (``tick`` runs each minute).
MAX_ATTEMPTS = 10


class UnknownChannel(LookupError):
    """A channel name that no setting and no plugin defines."""


class Notifier:
    """Sends notices to channels and keeps the ledger of copies.

    Every argument is a seam with a working default: ``settings`` (a path or mapping, see
    :mod:`notices.config`), ``ledger`` (a :class:`~notices.ledger.Ledger`, or a
    ``MutableMapping`` for the notice records; JSON files under the data folder by default),
    ``inbox`` (an object with ``link``/``poll``; an ntfy topic when ``[inbox]`` is set, else
    none), ``channels`` (ready instances by name, which win over settings), ``clock`` and
    ``keep`` (how long a finished notice stays in the ledger, and how long a copy is read back).
    """

    def __init__(
        self,
        settings: str | Mapping[str, Any] | None = None,
        *,
        ledger: Ledger | MutableMapping[str, Any] | None = None,
        inbox: Any = None,
        channels: Mapping[str, Channel] | None = None,
        clock: Callable[[], datetime] = now_utc,
        keep: timedelta = DFLT_KEEP,
    ):
        self.settings = _config.load(settings)
        if isinstance(ledger, Ledger):
            self.ledger = ledger
        elif ledger is None:
            self.ledger = Ledger(json_files(), state=JsonFiles(data_dir() / "state"))
        else:
            self.ledger = Ledger(ledger)
        self.inbox = inbox if inbox is not None else self._default_inbox()
        self._channels: dict[str, Channel] = dict(channels or {})
        self.clock = clock
        self.keep = keep
        self.errors: list[str] = []  # what the last tick / poll could not do
        self._pending: dict[str, Any] | None = None

    # --- configuration ---------------------------------------------------------------
    def _default_inbox(self):
        cfg = self.settings["inbox"]
        if not cfg.get("topic"):
            return None
        return NtfyInbox(cfg["topic"], **{k: v for k, v in cfg.items() if k in ("server", "token")})

    def channel(self, name: str) -> Channel:
        """The channel called ``name``, made from its settings on first use."""
        if name not in self._channels:
            cfg = self.settings["channels"].get(name)
            try:
                self._channels[name] = make_channel(name, cfg)
            except LookupError as e:
                raise UnknownChannel(f"no channel {name!r}: not in [channels] and not a plugin name. {e}") from e
        return self._channels[name]

    def route(self, notice: Notice) -> list[str]:
        """The channels the rules pick, judged at the time the notice is meant to arrive."""
        s, now = self.settings, self.clock()
        when = notice.at if notice.at and notice.at > now else now
        return _route(notice, s["routes"], default=s["default"], intervals=s["intervals"], now=when)

    def _mode(self, channel: Channel, at: datetime | None, now: datetime) -> str:
        """``now``, ``schedule`` or ``defer``."""
        caps = channel.capabilities
        if at is None or at - now <= caps.min_lead:
            return "now"
        if channel.settings.get("schedule", "native") == "native" and caps.can_schedule(at, now):
            return "schedule"
        return "defer"

    def _links(self, token: str):
        """The ``links`` callable handed to channels: reply links carrying the token."""

        def links(notice_id: str, kind: str, value: str | None = None) -> str | None:
            return None if self.inbox is None else self.inbox.link(token, kind, value)

        return links

    def _prepare(self, channel: Channel, notice: Notice) -> tuple[Notice, list[str]]:
        """The notice as this channel will get it, and the notes on what it loses."""
        caps, notes = channel.capabilities, []
        if caps.exposure == "public" and not notice.reveal:
            notice = notice.redacted()
            notes.append("title and text withheld: public relay (send with reveal=True to show them)")
        if notice.actions and "actions" not in caps:
            notes.append(f"{len(notice.actions)} action(s) dropped: {channel.plugin} has no buttons")
        if notice.due and "due" not in caps:
            notes.append(f"due date not shown natively by {channel.plugin}")
        return notice, notes

    # --- planning ----------------------------------------------------------------------
    def plan(self, notice: Notice, *, channels: Iterable[str] | None = None) -> list[dict[str, Any]]:
        """What :meth:`send` would do, channel by channel, without doing it."""
        now = self.clock()
        names = list(channels) if channels is not None else self.route(notice)
        for name in names:  # a routed name must exist: fail before anything is sent
            self.channel(name)
        existing = self.ledger.receipts(notice.id)
        for ch, r in existing.items():  # a change must reach every live copy
            if r.live and ch not in names:
                names.append(ch)
        steps = []
        for name in names:
            prev = existing.get(name)
            try:
                channel = self.channel(name)
            except UnknownChannel:
                steps.append({"channel": name, "op": "orphan", "mode": None, "why": "channel no longer configured"})
                continue
            mode = self._mode(channel, notice.at, now)
            fp = self._prepare(channel, notice)[0].fingerprint()
            if prev is not None and prev.live and prev.fingerprint == fp:
                op, why = "keep", "this copy already says this"
            elif prev is not None and prev.live:
                can_update = "update" in channel.capabilities and prev.status != DEFERRED and mode != "defer"
                op = "update" if can_update else "replace"
                why = "changed; the channel can edit in place" if can_update else "changed"
            else:
                op, why = mode, {
                    "now": "deliver now",
                    "schedule": f"the channel holds it until {notice.at}",
                    "defer": f"held here until {notice.at} (the channel cannot schedule that far)",
                }[mode]
            steps.append({"channel": name, "op": op, "mode": mode, "why": why, "fingerprint": fp})
        return steps

    # --- the operations ----------------------------------------------------------------
    def send(
        self, notice: Notice, *, channels: Iterable[str] | None = None, dry_run: bool = False
    ) -> list[Receipt] | list[dict[str, Any]]:
        """Make every routed (and every already-live) copy of ``notice`` say what it says."""
        with self.ledger.lock():
            steps = self.plan(notice, channels=channels)
            if dry_run:
                return steps
            existing = self.ledger.receipts(notice.id)
            token = self.ledger.token(notice.id)
            out = []
            for step in steps:
                name, prev = step["channel"], existing.get(step["channel"])
                if step["op"] == "keep":
                    out.append(prev)
                    continue
                if step["op"] == "orphan":
                    got = replace(prev, status=ORPHANED, notes=("channel no longer configured",))
                else:
                    got = self._execute(self.channel(name), notice, step, prev, token)
                out.append(got)
                if not (got.status == HELD and prev is not None and prev.live):
                    self.ledger.record(notice, {name: got}, token=token)  # at once, not at the end
            return out

    def _execute(self, channel: Channel, notice: Notice, step: Mapping, prev: Receipt | None, token: str) -> Receipt:
        mode, op = step["mode"], step["op"]
        at_iso = notice.at.isoformat() if notice.at else self.clock().isoformat()
        sendable, notes = self._prepare(channel, notice)
        base = Receipt(notice.id, channel.name, SENT, at=at_iso, fingerprint=sendable.fingerprint())
        if channel.real and not is_real_send_allowed():
            return replace(base, status=HELD, notes=("not sent: test run",))
        if mode == "defer":
            if op == "replace" and prev is not None and prev.status != DEFERRED:
                notes += self._try_retract(channel, prev, reason="replaced").notes
            return replace(base, status=DEFERRED, notes=tuple(notes))
        at = notice.at if mode == "schedule" else None
        links = self._links(token)
        try:
            if op == "update":
                got = channel.update(prev, sendable, at=at, links=links)
            else:
                if op == "replace" and prev is not None and prev.status != DEFERRED:
                    notes += self._try_retract(channel, prev, reason="replaced").notes
                got = channel.send(sendable, at=at, links=links)
        except Exception as e:  # a channel failure is a receipt, never a crash
            return replace(base, status=FAILED, error=f"{type(e).__name__}: {e}", notes=tuple(notes))
        return replace(
            got,
            notice_id=notice.id,
            channel=channel.name,
            status=SCHEDULED if at else SENT,
            at=at_iso,
            fingerprint=base.fingerprint,
            notes=tuple(notes) + tuple(got.notes),
            error=None,
            attempts=0,
        )

    def _try_retract(self, channel: Channel, prev: Receipt, *, reason: str) -> Receipt:
        notes = []
        if prev.status == SCHEDULED and "reliable_retract" not in channel.capabilities:
            notes.append(f"{channel.plugin} may still deliver the copy it was holding")
        if "retract" not in channel.capabilities:
            notes.append(f"{channel.plugin} cannot withdraw a copy; the old one stays")
            return replace(prev, status=RETRACTED, notes=tuple(notes))
        try:
            got = channel.retract(prev, reason=reason)
        except Unsupported:
            notes.append(f"{channel.plugin} cannot withdraw a copy; the old one stays")
            got = prev
        except Exception as e:
            return replace(prev, status=FAILED, error=f"retract: {type(e).__name__}: {e}", notes=tuple(notes))
        return replace(got, status=RETRACTED, notes=tuple(notes) + tuple(got.notes))

    def retract(self, notice_id: str, *, reason: str = "done", channels: Iterable[str] | None = None) -> list[Receipt]:
        """Withdraw every live copy of a notice (or only those on ``channels``)."""
        with self.ledger.lock():
            notice = self.ledger.notice(notice_id)
            if notice is None:
                return []
            only = None if channels is None else set(channels)
            out = []
            for name, prev in self.ledger.receipts(notice_id).items():
                if not prev.live or (only is not None and name not in only):
                    continue
                if prev.status == DEFERRED:
                    got = replace(prev, status=RETRACTED, notes=("withdrawn before it was sent",))
                else:
                    try:
                        channel = self.channel(name)
                    except UnknownChannel:
                        got = replace(prev, status=ORPHANED, notes=("channel no longer configured",))
                    else:
                        if channel.real and not is_real_send_allowed():
                            out.append(replace(prev, status=HELD, notes=("not withdrawn: test run",)))
                            continue
                        got = self._try_retract(channel, prev, reason=reason)
                out.append(got)
                self.ledger.record(notice, {name: got})
            return out

    def tick(self) -> list[Receipt]:
        """Send what was deferred and is now due; retry failed tries; prune old records.

        A notice or channel that fails is reported in :attr:`errors`; the others go on.
        """
        self.errors = []
        now, out = self.clock(), []
        with self.ledger.lock():
            for notice_id in self.ledger.ids():
                try:
                    out += self._tick_one(notice_id, now)
                except Exception as e:  # one bad record never stops the others
                    self.errors.append(f"tick {notice_id}: {type(e).__name__}: {e}")
            self.ledger.prune(before=now - self.keep)
        return out

    def _tick_one(self, notice_id: str, now: datetime) -> list[Receipt]:
        notice, out = self.ledger.notice(notice_id), []
        for name, prev in self.ledger.receipts(notice_id).items():
            if prev.status != DEFERRED:
                continue
            try:
                channel = self.channel(name)
            except UnknownChannel:
                got = replace(prev, status=ORPHANED, notes=("channel no longer configured",))
                self.ledger.record(notice, {name: got})
                out.append(got)
                continue
            if channel.real and not is_real_send_allowed():
                continue
            mode = self._mode(channel, notice.at, now)
            if mode == "defer":
                continue
            got = self._execute(channel, notice, {"op": mode, "mode": mode}, None, self.ledger.token(notice_id))
            if got.status == FAILED:
                attempts = prev.attempts + 1
                status = FAILED if attempts >= MAX_ATTEMPTS else DEFERRED
                got = replace(prev, status=status, attempts=attempts, error=got.error)
            self.ledger.record(notice, {name: got})
            out.append(got)
        return out

    def poll(self, *, commit: bool = True) -> list[Event]:
        """New events from the reply inbox and from channels that can be read back.

        Inbox lines are checked against the ledger (token, offered action, live copy) and
        their ``subject`` becomes the notice id. With ``commit=False`` nothing is marked as
        returned until :meth:`ack`, so a caller that crashes before applying an event sees
        it again. Under a test run, real inboxes and channels are not read.
        """
        self.errors = []
        real_ok = is_real_send_allowed()
        state = self.ledger.state()
        seen, events = set(state.get("seen", [])), []
        cursor = state.get("cursors", {}).get("inbox")
        if self.inbox is not None and (real_ok or not getattr(self.inbox, "real", False)):
            try:
                got, cursor = self.inbox.poll(cursor)
                events += self._verified(got)
            except Exception as e:
                self.errors.append(f"inbox: {type(e).__name__}: {e}")
        events += self._read_back(real_ok)
        new = [e for e in events if e.key not in seen]
        self._pending = {"cursor": cursor, "keys": [e.key for e in new]}
        if commit:
            self.ack()
        return new

    def ack(self, events: Iterable[Event] | None = None) -> None:
        """Mark the last ``poll(commit=False)`` (or these events) as handled."""
        state = self.ledger.state()
        pending = self._pending or {}
        keys = [e.key for e in events] if events is not None else pending.get("keys", [])
        state["seen"] = list(state.get("seen", [])) + list(keys)
        if "cursor" in pending:
            state.setdefault("cursors", {})["inbox"] = pending["cursor"]
        self.ledger.save_state(state)
        self._pending = None

    def _verified(self, events: Iterable[Event]) -> list[Event]:
        out = []
        for e in events:
            notice_id = self.ledger.by_token(e.subject)
            notice = self.ledger.notice(notice_id) if notice_id else None
            offered = {a.kind for a in notice.actions} if notice else set()
            live = notice_id and any(r.live for r in self.ledger.receipts(notice_id).values())
            if notice is None or e.type not in offered or not live:
                self.errors.append(f"inbox: ignored an unverified line ({e.type}) from {e.source}")
                continue
            out.append(replace(e, subject=notice_id))
        return out

    def _read_back(self, real_ok: bool) -> list[Event]:
        horizon = self.clock() - self.keep
        live_by_channel: dict[str, list[Receipt]] = {}
        for notice_id in self.ledger.ids():
            for name, r in self.ledger.receipts(notice_id).items():
                recent = r.at is None or datetime.fromisoformat(r.at) >= horizon
                if r.status in LIVE_STATUSES and r.status != DEFERRED and recent:
                    live_by_channel.setdefault(name, []).append(r)
        events = []
        for name, receipts in live_by_channel.items():
            try:
                channel = self.channel(name)
                if "readback" not in channel.capabilities or (channel.real and not real_ok):
                    continue
                events += list(channel.poll(receipts))
            except Exception as e:  # one channel's failure never hides the others' events
                self.errors.append(f"read back {name}: {type(e).__name__}: {e}")
        return events

    def status(self, notice_id: str) -> dict[str, Any]:
        """The notice and its copies, as JSON-ready data; ``LookupError`` if unknown."""
        notice = self.ledger.notice(notice_id)
        if notice is None:
            raise LookupError(f"no notice {notice_id!r} in the ledger")
        return {
            "notice": notice.to_dict(),
            "receipts": {n: r.to_dict() for n, r in self.ledger.receipts(notice_id).items()},
        }
