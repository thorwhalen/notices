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
  a real channel's send or retract returns ``held`` and changes no live copy in the ledger;
  ``tick`` neither sends, orphans nor prunes; ``poll`` reads no real inbox or channel; and
  unless ``$NOTICES_HOME`` or ``ledger=`` says where, the ledger is kept in memory, so a
  host's test suite can never touch the person's real one.
- **Public relays get a redacted copy** unless ``reveal`` (:meth:`Notice.redacted`).
- **A dropped feature is noted on the receipt**, never silent.
- **A channel failure is a ``failed`` receipt**, never an exception, and never loses a live
  copy: a failed update or replace keeps the old copy's receipt (with the error), and a
  failed retract leaves it ``withdrawing``, retried by ``retract`` and ``tick``. In ``tick`` and ``poll``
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

import contextlib
import functools
import os
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Iterable, Iterator, Mapping, MutableMapping

from notices import config as _config
from notices.channels import Channel, Unsupported, make_channel
from notices.channels.base import CopyGone, is_real_send_allowed
from notices.inbox import NtfyInbox
from notices.ledger import (
    MAX_SEEN,
    DFLT_KEEP,
    JsonFiles,
    Ledger,
    data_dir,
    json_files,
    when as _when,
)
from notices.model import (
    Capabilities,
    DEFERRED,
    FAILED,
    HELD,
    LIVE_STATUSES,
    ORPHANED,
    RETRACTED,
    SCHEDULED,
    SENT,
    WITHDRAWING,
    Event,
    Notice,
    Receipt,
    now_utc,
)
from notices.demote import (
    DEMOTED,
    NOT_SENT,
    REPLACED,
    REPLIABLE,
    TIER,
    UNSEEN,
    WITHDRAW_REASON,
    is_ignored,
    read_settings,
)
from notices.rules import asked_tier, tier_of
from notices.rules import route as _route

#: How long after its time ``tick`` keeps retrying a deferred copy before marking it failed.
DFLT_GIVE_UP = timedelta(hours=24)
#: How long a channel the OS will not let us use (``Channel.access_problem``) is left alone
#: before one more try: asking every minute only piles up permission requests.
DFLT_ACCESS_BACKOFF = timedelta(hours=6)
#: The same when the OS says access is granted: the app was only slow to answer (a busy
#: machine), so it is tried again soon, yet not on every call of a run.
DFLT_SLOW_BACKOFF = timedelta(minutes=5)
#: Where the blocked channels are kept in the ledger's state.
_ACCESS = "access_blocked"
#: Where the channels that were only slow are kept, apart from the blocked ones.
_SLOW = "access_slow"
#: Set in ``Receipt.raw`` when a send got no answer in time: the copy may exist all the same,
#: so the next try looks for it (:meth:`Channel.find`) before making another.
#: Its value counts the searches that failed: after ``_MAX_SEARCHES`` the notice is simply
#: sent, since a reminder lost is worse than one shown twice.
_UNSURE = "may_be_out"
_MAX_SEARCHES = 2
#: What such a send said (its fingerprint) and when it was first made, in ``Receipt.raw``: a
#: copy the person ticked since then is that one, and settles a new try that says the same.
#: A copy that is older, or a try with other words or another time, is a different matter.
_UNSURE_SAID = "may_be_out_said"
_UNSURE_SINCE = "may_be_out_since"
_UNSURE_MARKS = (_UNSURE, _UNSURE_SAID, _UNSURE_SINCE)
#: How often a real channel is read back at most, however often ``poll`` runs: reading an
#: Apple app back is one slow scripted call (tens of seconds on a big list), and a done tick
#: on a to-do is not urgent to the minute. What a read-back reports is the app's state, so
#: an event not acknowledged is read again next time. ``timedelta(0)`` reads on every poll.
DFLT_READBACK_EVERY = timedelta(minutes=15)
#: Where each channel's last read-back time is kept in the ledger's state.
_READ_AT = "readback_at"
#: The same for the last read-back whose replies were all acknowledged. The inbox has its own,
#: ``read_at``: one place that cannot be read holds up what is judged by it, and no other.
_LOOKED_AT = "looked_at"
#: In ``Receipt.raw``: in how many different hours a withdrawal was tried and failed, and
#: the last of them.
_FAILED_HOURS = "withdrawal_failed_hours"
#: What a copy remembers for the judging of demotions when it is withdrawn.
_MARKS = (TIER, DEMOTED, REPLIABLE, WITHDRAW_REASON, UNSEEN)


#: Set in ``Receipt.raw`` when its fingerprint is the current one. Releases up to 0.0.14
#: wrote none, and some of theirs hash more than a copy shows (``legacy_fingerprints``).
_CURRENT_FINGERPRINT = "current_fingerprint"


#: The fingerprint of a copy whose words alone are behind (an amend left or failed it),
#: in ``Receipt.raw``: its times are still right, though the stored notice has moved on.
_WORDS_BEHIND = "words_behind"
#: The fingerprint of what :meth:`Notifier.amend` last made a copy say, in ``Receipt.raw``.
_AMENDED = "amended"
#: Set in ``Receipt.raw`` by an amend that worked on a copy whose last change had failed: its
#: words are right now, its times are not known. The next send or update that works drops it.
_CHANGE_FAILED = "change_failed"
#: What a send or an update that worked ends, also when the plugin hands back the receipt it got.
_DONE_WITH = (*_UNSURE_MARKS, _WORDS_BEHIND, _AMENDED, _CHANGE_FAILED)


def _may_be_out(receipt: Receipt) -> bool:
    """Whether a copy is, or may be, where the person sees it: it is live, or its send got no
    answer."""
    return receipt.live or _UNSURE in receipt.raw


def _is_seen(receipt: Receipt) -> bool:
    """Whether a copy is out, as far as is known: not one whose send got no answer and that
    is being withdrawn."""
    return receipt.live and not receipt.raw.get(NOT_SENT)


def _sure(receipt: Receipt) -> Receipt:
    """``receipt`` without the marks of a send that got no answer."""
    raw = {k: v for k, v in receipt.raw.items() if k not in _UNSURE_MARKS}
    return replace(receipt, raw=raw)


def _marked(receipt: Receipt, fingerprint: str) -> Receipt:
    """``receipt`` carrying ``fingerprint``, marked as computed the current way."""
    raw = {**receipt.raw, _CURRENT_FINGERPRINT: True}
    return replace(receipt, fingerprint=fingerprint, raw=raw)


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
        give_up: timedelta = DFLT_GIVE_UP,
        access_backoff: timedelta = DFLT_ACCESS_BACKOFF,
        slow_backoff: timedelta = DFLT_SLOW_BACKOFF,
        readback_every: timedelta = DFLT_READBACK_EVERY,
    ):
        self.settings = _config.load(settings)
        self._demote = read_settings(self.settings["demote"])
        #: What :meth:`_deciding_once` has decided so far; ``None`` outside of it.
        self._decided: dict[int, tuple[Notice, bool]] | None = None
        if isinstance(ledger, Ledger):
            self.ledger = ledger
        elif ledger is not None:
            self.ledger = Ledger(ledger)
        elif is_real_send_allowed() or os.environ.get("NOTICES_HOME"):
            self.ledger = Ledger(json_files(), state=JsonFiles(data_dir() / "state"))
        else:  # a test run that did not say where: never the person's real ledger
            self.ledger = Ledger({})
        self.give_up = give_up
        self.access_backoff = access_backoff
        self.slow_backoff = slow_backoff
        self.readback_every = readback_every
        #: Channels newly found blocked by this notifier (said once; see :meth:`blocked`).
        self.newly_blocked: list[str] = []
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
        return NtfyInbox(
            cfg["topic"], **{k: v for k, v in cfg.items() if k in ("server", "token")}
        )

    def channel(self, name: str) -> Channel:
        """The channel called ``name``, made from its settings on first use."""
        if name not in self._channels:
            cfg = self.settings["channels"].get(name)
            try:
                self._channels[name] = make_channel(name, cfg)
            except LookupError as e:
                raise UnknownChannel(
                    f"no channel {name!r}: not in [channels] and not a plugin name. {e}"
                ) from e
        return self._channels[name]

    def _arrival(self, notice: Notice) -> datetime:
        """When routes and tiers are judged: ``notice.at`` when it is ahead; for a notice
        already sent, when its first copy arrived; else now."""
        now = self.clock()
        if notice.at and notice.at > now:
            return notice.at
        copies = self.ledger.receipts(notice.id).values()
        # a withdrawn notice sent again is a new arrival
        sent = [_when(r.at) for r in copies if _is_seen(r)]
        sent = [t for t in sent if t is not None]
        return min(sent) if sent else now

    def route(self, notice: Notice) -> list[str]:
        """The channels the rules pick, judged at the time the notice is meant to arrive.

        That is ``notice.at`` when it is ahead; for a notice already sent, the time its
        first copy arrived (so re-sending it unchanged never reaches new channels); else now.
        """
        s = self.settings
        at = self._arrival(notice)
        return _route(
            notice,
            s["routes"],
            default=s["default"],
            intervals=s["intervals"],
            now=at,
            tiers=s["tiers"],
            tier=self.tier(notice, at=at),
        )

    # --- tiers ---------------------------------------------------------------------
    def _uses_tiers(self) -> bool:
        s = self.settings
        return bool(s["tiers"]) or any(
            "tier" in r.get("match", {}) for r in s["routes"]
        )

    def tier(self, notice: Notice, *, at: datetime | None = None) -> int:
        """The tier ``notice`` is routed with (see :func:`notices.rules.tier_of`), after
        any demotion of its sender (:mod:`notices.demote`)."""
        s = self.settings
        tier = tier_of(
            notice,
            s["tiers"],
            intervals=s["intervals"],
            now=at or self._arrival(notice),
        )
        return 2 if tier == 1 and self._demoted(notice) else tier

    @contextlib.contextmanager
    def _deciding_once(self) -> Iterator[None]:
        """Within this block a notice's demotion is judged once, not at each question: the
        first judgement reads the whole ledger."""
        self._decided = {}
        try:
            yield
        finally:
            self._decided = None

    def _demoted(self, notice: Notice) -> bool:
        """Decided when a notice is first sent, and kept: its copies remember it."""
        if self._demote is None:
            return False
        decided = self._decided
        if decided is None:
            return self._judge_demoted(notice)
        # by identity: a notice and its earlier version share an id. Kept, so none is reused.
        if id(notice) not in decided:
            decided[id(notice)] = (notice, self._judge_demoted(notice))
        return decided[id(notice)][1]

    def _judge_demoted(self, notice: Notice) -> bool:
        sent = [r for r in self.ledger.receipts(notice.id).values() if _is_seen(r)]
        if sent:
            return any(r.raw.get(DEMOTED) for r in sent)
        s = self.settings
        at = self._arrival(notice)
        if tier_of(notice, s["tiers"], intervals=s["intervals"], now=at) != 1:
            return False
        state = self.ledger.state()
        looked = functools.lru_cache(maxsize=None)(self._replies_looked_for)
        return is_ignored(
            notice,
            self._readable_records(),
            answered=set(state.get("answered", [])),
            read_at=None,  # each copy has its own
            looked_at=lambda receipt: looked(receipt.channel),
            **self._demote,
        )

    def _readable_records(self) -> Iterator[tuple[Notice, dict[str, Receipt]]]:
        """The ledger's notices and their copies, passing over a record that cannot be read
        (``tick`` reports it): it says nothing about a sender, and must not stop a send."""
        for notice_id in self.ledger.ids():
            try:
                notice = self.ledger.notice(notice_id)
                receipts = self.ledger.receipts(notice_id)
            except Exception:
                continue
            if notice and all(isinstance(r.raw, Mapping) for r in receipts.values()):
                yield notice, receipts

    def _replies_looked_for(self, name: str) -> datetime | None:
        """Up to when a reply on a copy of channel ``name`` was looked for, wherever it could
        be: read back from the channel, or from the inbox its buttons reach. ``None``: never.
        Never later than the last look whose replies were acknowledged: those of a
        ``poll(commit=False)`` are not in the ledger yet."""
        if (caps := self._capabilities(name)) is None:
            return None
        state, times = self.ledger.state(), []
        if "readback" in caps:
            looked = state.get(_LOOKED_AT)
            looked = looked if isinstance(looked, Mapping) else {}
            times.append(self._past(looked.get(name)))
        if "actions" in caps and self.inbox is not None:
            times.append(self._past(state.get("read_at")))
        return min(times) if times and None not in times else None

    def _capabilities(self, name: str) -> Capabilities | None:
        """What channel ``name`` can do; ``None`` when it is not configured any more."""
        try:
            return self.channel(name).capabilities
        except UnknownChannel:
            return None

    def _past(self, text: str | None) -> datetime | None:
        """A stored time; ``None`` for one that cannot be read, or has not come (the clock
        was wrong)."""
        at = _when(text)
        return None if at is None or at > self.clock() else at

    def _tier_marks(self, notice: Notice) -> dict[str, Any]:
        """What a copy records so that later demotions can be judged."""
        if self._demote is None:
            return {}
        marks = {TIER: self.tier(notice)}
        return {**marks, DEMOTED: True} if self._demoted(notice) else marks

    def _reply_marks(self, channel: Channel, notice: Notice, links) -> dict[str, Any]:
        """Whether this copy (``notice`` as the channel gets it) can be replied to: it is read
        back, or one of the buttons it has room for reaches the inbox."""
        if self._demote is None or not any(a.kind != "view" for a in notice.actions):
            return {}
        if channel.real and not is_real_send_allowed():
            return {}  # nothing goes out, and a link would read a secret
        caps = channel.capabilities
        can = "readback" in caps
        if not can and "actions" in caps:
            try:
                shown, _ = channel.action_buttons(notice, links, limit=caps.max_actions)
            except Exception:  # the channel meets the same error, and reports it
                return {}
            can = any(action.kind != "view" for action, _ in shown)
        return {REPLIABLE: True} if can else {}

    def _quieter(self, notice: Notice) -> bool:
        """Whether this notice now interrupts less than the version already sent."""
        before = self.ledger.notice(notice.id)
        if before is None or not self._uses_tiers():
            return False
        at = self._arrival(notice)
        loudness = {1: 3, 2: 2, 3: 1, 0: 0}
        return loudness[self.tier(notice, at=at)] < loudness[self.tier(before, at=at)]

    def _demotion_note(self, notice: Notice) -> tuple[str, ...]:
        s = self.settings
        if self._demoted(notice):
            return ("ranked tier 2, not 1: the last from this sender got no reply",)
        if not self._uses_tiers():
            return ()
        at = self._arrival(notice)
        asked = asked_tier(notice, s["tiers"], intervals=s["intervals"], now=at)
        if asked == 1 and self.tier(notice, at=at) != 1:
            return ("ranked tier 2, not 1: nothing here the person can act on",)
        return ()

    def _mode(self, channel: Channel, at: datetime | None, now: datetime) -> str:
        """``now``, ``schedule`` or ``defer``."""
        caps = channel.capabilities
        if at is None or at - now <= caps.min_lead:
            return "now"
        if channel.settings.get("schedule", "native") == "native" and caps.can_schedule(
            at, now
        ):
            return "schedule"
        return "defer"

    def _links(self, token: str):
        """The ``links`` callable handed to channels: reply links carrying the token."""

        def links(notice_id: str, kind: str, value: str | None = None) -> str | None:
            return None if self.inbox is None else self.inbox.link(token, kind, value)

        return links

    def _prepare(
        self, channel: Channel, notice: Notice, token: str | None = None
    ) -> tuple[Notice, list[str]]:
        """The notice as this channel will get it, and the notes on what it loses.

        On a public relay the copy is redacted (unless ``reveal``) and, given the reply
        ``token``, carries an alias id derived from it, so the relay cannot trace it to the
        notice id, and a copy stays the same message when ``reveal`` changes.
        """
        caps, notes = channel.capabilities, []
        if caps.exposure == "public" and token:
            notice = replace(
                notice, id=f"r{token}"
            )  # the same alias whether redacted or not
        if notice.private_links and caps.exposure == "private":
            notice = notice.with_links_in_text()
        elif (
            notice.private_links
        ):  # whatever ``reveal`` says: a title is not an address
            notes.append(
                f"{len(notice.private_links)} private link(s) withheld: "
                + (
                    "public relay"
                    if caps.exposure == "public"
                    else f"{channel.plugin} is not a private account"
                )
            )
            notice = replace(notice, private_links=())
        if caps.exposure == "public" and not notice.reveal:
            notice = notice.redacted()
            notes.append(
                "title and text withheld: public relay (send with reveal=True to show them)"
            )
        if notice.actions and "actions" not in caps:
            notes.append(
                f"{len(notice.actions)} action(s) dropped: {channel.plugin} has no buttons"
            )
        if notice.due and "due" not in caps:
            notes.append(f"due date not shown natively by {channel.plugin}")
        return notice, notes

    # --- fingerprints of earlier releases ---------------------------------------------
    def _legacy_match(self, channel: Channel, receipt: Receipt, notice: Notice) -> bool:
        """Is ``receipt``, written by an earlier release, a copy of what ``notice`` says?

        Only an unmarked receipt can be: one written since carries the current
        fingerprint, and is judged by that alone.
        """
        if receipt.raw.get(_CURRENT_FINGERPRINT):
            return False
        copy = self._prepare(channel, notice)[0]
        redacted = channel.capabilities.exposure == "public" and not notice.reveal
        return receipt.fingerprint in {
            copy.fingerprint(),
            *copy.legacy_fingerprints(redacted=redacted),
        }

    def _upgraded(self, receipts: Mapping[str, Receipt], before: Notice | None) -> dict:
        """The receipts an earlier release wrote, restated with the current fingerprint.

        Each is judged by the stored notice (``before``), the nearest record of what it
        was sent with, so it must be done before a newer notice replaces that one. A
        receipt the stored notice does not explain is left as it is.
        """
        out = {}
        for name, r in receipts.items():
            if before is None or not r.live:
                continue
            try:
                channel = self.channel(name)
            except UnknownChannel:
                continue
            if self._legacy_match(channel, r, before):
                copy = self._prepare(channel, before)[0]
                out[name] = _marked(r, copy.fingerprint())
        return out

    # --- planning ----------------------------------------------------------------------
    def plan(
        self, notice: Notice, *, channels: Iterable[str] | None = None
    ) -> list[dict[str, Any]]:
        """What :meth:`send` would do, channel by channel, without doing it."""
        now = self.clock()
        names = list(channels) if channels is not None else self.route(notice)
        for name in names:  # a routed name must exist: fail before anything is sent
            self.channel(name)
        existing = self.ledger.receipts(notice.id)
        before = self.ledger.notice(notice.id)
        existing = {**existing, **self._upgraded(existing, before)}
        # A change must reach every live copy, except one a quieter tier no longer routes
        # to, where the channel can withdraw it: told again, it would interrupt again.
        # A copy already being withdrawn and no longer routed to stays on its way out.
        quieter = channels is None and self._quieter(notice)

        def can(name: str, feature: str) -> bool:
            try:
                return feature in self.channel(name).capabilities
            except UnknownChannel:
                return False

        def withdrawable(name: str) -> bool:
            return can(name, "retract")

        withdrawals = []
        for ch, r in existing.items():
            if not r.live or ch in names:
                continue
            pending = r.status == WITHDRAWING
            # a deferred copy is still held here: cancelling it needs nothing from the channel
            cancellable = r.status == DEFERRED or withdrawable(ch)
            if quieter and not pending and not cancellable and not can(ch, "update"):
                continue  # neither withdrawn nor updated in place: a resend would interrupt again
            if pending or (quieter and cancellable):
                why = (
                    "retry of a withdrawal that failed"
                    if pending
                    else "ranks quieter now and its route no longer picks this channel"
                )
                withdrawals.append(
                    {"channel": ch, "op": "retract", "mode": None, "why": why}
                )
            else:
                names.append(ch)
        steps = []
        for name in names:
            prev = existing.get(name)
            try:
                channel = self.channel(name)
            except UnknownChannel:
                steps.append(
                    {
                        "channel": name,
                        "op": "orphan",
                        "mode": None,
                        "why": "channel no longer configured",
                    }
                )
                continue
            mode = self._mode(channel, notice.at, now)
            copy = self._prepare(channel, notice)[0]
            if (
                prev is not None
                and prev.live
                and prev.status != WITHDRAWING
                # after a change that failed, what the copy says now is not known
                and (
                    prev.status == DEFERRED
                    or (prev.error is None and _CHANGE_FAILED not in prev.raw)
                )
                and (
                    prev.fingerprint == copy.fingerprint()
                    or self._legacy_match(channel, prev, notice)
                )
            ):
                op, why = "keep", "this copy already says this"
            elif prev is not None and prev.live:
                can_update = (
                    "update" in channel.capabilities
                    and prev.status != DEFERRED
                    and _UNSURE not in prev.raw  # not known to be there
                    and mode != "defer"
                )
                op = "update" if can_update else "replace"
                failed = prev.error is not None or _CHANGE_FAILED in prev.raw
                why = "an earlier change failed" if failed else "changed"
                if can_update:
                    why += "; the channel can edit in place"
            else:
                op, why = (
                    mode,
                    {
                        "now": "deliver now",
                        "schedule": f"the channel holds it until {notice.at}",
                        "defer": f"held here until {notice.at} (the channel cannot schedule that far)",
                    }[mode],
                )
            steps.append(
                {
                    "channel": name,
                    "op": op,
                    "mode": mode,
                    "why": why,
                    "fingerprint": copy.fingerprint(),
                }
            )
        return steps + withdrawals

    # --- the operations ----------------------------------------------------------------
    def send(
        self,
        notice: Notice,
        *,
        channels: Iterable[str] | None = None,
        dry_run: bool = False,
    ) -> list[Receipt] | list[dict[str, Any]]:
        """Make every routed (and every already-live) copy of ``notice`` say what it says."""
        with self.ledger.lock(), self._deciding_once():
            steps = self.plan(notice, channels=channels)
            if dry_run:
                return steps
            existing = self.ledger.receipts(notice.id)
            token = self.ledger.token(notice.id)
            before = self.ledger.notice(notice.id)
            upgraded = self._upgraded(existing, before)
            existing.update(upgraded)
            # Saved while the stored notice is still the one they were judged by, copies
            # this send does not touch included.
            if upgraded:  # test run or not: the marks only record what was sent
                self.ledger.record(before, upgraded, token=token)
            out, kept = [], False
            demotion = self._demotion_note(notice)
            for step in steps:
                name, prev = step["channel"], existing.get(step["channel"])
                if step["op"] == "keep":
                    right = prev
                    if (
                        prev.fingerprint != step["fingerprint"]
                        and is_real_send_allowed()
                    ):
                        right = _marked(prev, step["fingerprint"])
                        self.ledger.record(notice, {name: right}, token=token)
                    out.append(right)
                    kept = True
                    continue
                if step["op"] == "orphan":
                    got = replace(
                        prev, status=ORPHANED, notes=("channel no longer configured",)
                    )
                elif step["op"] == "retract":
                    reason = prev.raw.get(WITHDRAW_REASON, REPLACED)
                    got = self._withdraw(name, prev, reason=reason)
                else:
                    got = self._execute(self.channel(name), notice, step, prev, token)
                    got = replace(got, notes=(*got.notes, *demotion))
                out.append(got)
                if not (got.status == HELD and prev is not None and prev.live):
                    self.ledger.record(
                        notice, {name: got}, token=token
                    )  # at once, not at the end
            if (
                kept and is_real_send_allowed()
            ):  # the stored notice follows invisible changes too
                self.ledger.record(notice, {}, token=token)
            return out

    def amend(self, notice: Notice) -> list[Receipt]:
        """Change what the live copies of ``notice`` say, without telling the person again.

        Only the words change (title, text, links): the times, the urgency and what the
        rules route on stay as last sent, whatever ``notice`` says. A channel without the
        ``amend`` feature keeps its copy as it is, with a note: changing it there would
        interrupt again. Nothing new is ever sent, so a notice with no live copy gives ``[]``.
        A copy that was already behind (a failed update) still counts as behind, so the
        next :meth:`send` brings its times up to date.
        """
        with self.ledger.lock():
            before = self.ledger.notice(notice.id)
            if before is None:
                return []
            notice = replace(
                notice,
                at=before.at,
                due=before.due,
                urgency=before.urgency,
                kind=before.kind,
                project=before.project,
                tags=before.tags,
            )
            token, out = self.ledger.token(notice.id), []
            receipts = self.ledger.receipts(notice.id)
            receipts.update(self._upgraded(receipts, before))
            changed: dict[str, Receipt] = {}
            for name, prev in receipts.items():
                if not prev.live or prev.status == WITHDRAWING:
                    continue
                got = self._amend_copy(name, prev, before, notice, token)
                out.append(got)
                if got.status != HELD and got.error is None and got.raw != prev.raw:
                    changed[name] = got
            if changed:
                for name, prev in receipts.items():
                    if name not in changed and self._times_right(name, prev, before):
                        raw = {**prev.raw, _WORDS_BEHIND: prev.fingerprint}
                        changed[name] = replace(prev, raw=raw)
                self.ledger.record(notice, changed, token=token)
            return out

    def _times_right(self, name: str, receipt: Receipt, before: Notice) -> bool:
        """Whether this live copy is what ``before`` says, or differs in its words alone."""
        if not receipt.live or receipt.status == WITHDRAWING:
            return False
        if receipt.raw.get(_WORDS_BEHIND) == receipt.fingerprint:
            return True
        try:
            copy = self._prepare(self.channel(name), before)[0]
        except UnknownChannel:
            return False
        return receipt.fingerprint == copy.fingerprint()

    def _amend_copy(
        self, name: str, prev: Receipt, before: Notice, notice: Notice, token: str
    ) -> Receipt:
        """One copy's new words; ``error`` set when the channel failed (the copy stands)."""
        try:
            channel = self.channel(name)
        except UnknownChannel:
            return replace(prev, notes=("channel no longer configured",))
        copy = self._prepare(channel, notice, token)[0]
        # fingerprints are taken without the alias a public relay's copy carries
        says = self._prepare(channel, notice)[0].fingerprint()
        if says in (prev.fingerprint, prev.raw.get(_AMENDED)):
            return prev
        raw = {**prev.raw, _AMENDED: says}
        if prev.error is not None:
            raw[_CHANGE_FAILED] = True
        done = replace(
            prev,
            raw=raw,
            fingerprint=says
            if self._times_right(name, prev, before)
            else prev.fingerprint,
        )
        if prev.status == DEFERRED:  # still held here: it goes out with the new words
            return done
        if "amend" not in channel.capabilities:
            return replace(
                prev, notes=(f"left as it was: {channel.plugin} would alert again",)
            )
        if channel.real and not is_real_send_allowed():
            return replace(prev, status=HELD, notes=("not amended: test run",))
        held = self._held_off(name)
        if held:
            return replace(prev, error=f"amend {held}")
        try:
            channel.amend(prev, copy)
        except Exception as e:  # a channel failure is a receipt, never a crash
            self._access_failed(channel, e)
            return replace(prev, error=f"amend failed: {type(e).__name__}: {e}")
        self._access_ok(channel)
        return replace(done, error=None)

    def _execute(
        self,
        channel: Channel,
        notice: Notice,
        step: Mapping,
        prev: Receipt | None,
        token: str,
    ) -> Receipt:
        mode, op = step["mode"], step["op"]
        if mode == "schedule" and self._mode(channel, notice.at, self.clock()) == "now":
            # The plan read the clock once; a slow channel before this one can leave a
            # time within the channel's lead (or past), which it would refuse: send now.
            mode = "now"
        at_iso = notice.at.isoformat() if notice.at else self.clock().isoformat()
        sendable, notes = self._prepare(channel, notice, token)
        links = self._links(token)
        unsure = {
            k: v for k, v in (prev.raw if prev else {}).items() if k in _UNSURE_MARKS
        }
        base = _marked(
            Receipt(
                notice.id,
                channel.name,
                SENT,
                at=at_iso,
                raw={
                    **self._tier_marks(notice),
                    **self._reply_marks(channel, sendable, links),
                    **unsure,
                },
            ),
            sendable.fingerprint(),
        )
        if channel.real and not is_real_send_allowed():
            return replace(base, status=HELD, notes=("not sent: test run",))
        live_prev = (
            prev is not None and prev.live and prev.status != DEFERRED and not unsure
        )

        def kept(
            error: str,
        ) -> Receipt:  # a failure never loses the copy that is out there
            # its times may be behind too now, not its words alone
            raw = {k: v for k, v in prev.raw.items() if k != _WORDS_BEHIND}
            return replace(
                prev,
                raw=raw,
                error=error,
                attempts=prev.attempts + 1,
                notes=tuple(notes) + (error,),
            )

        if op == "replace" and live_prev:
            gone = self._try_retract(channel, prev, reason=REPLACED)
            if gone.status == WITHDRAWING:
                return kept(f"not replaced: {gone.error}")
            notes += gone.notes
        if mode == "defer":
            return replace(base, status=DEFERRED, notes=tuple(notes))
        at = notice.at if mode == "schedule" else None
        held = self._held_off(channel.name)
        if held:  # the OS refused this channel lately: no call, no new prompt
            if op == "update" and live_prev:
                return kept(f"update {held}")
            return replace(base, status=FAILED, error=held, notes=tuple(notes))
        out, searches = None, unsure.get(_UNSURE)
        if searches is not None and op != "update" and searches < _MAX_SEARCHES:
            since = _when(unsure.get(_UNSURE_SINCE))
            if unsure.get(_UNSURE_SAID) != base.fingerprint:
                since = None  # one ticked is no answer to what is said now
            if since and self.clock() - since > self.give_up:
                since = None  # nor is an old one: this is the notice of another day
            try:
                out = channel.find(notice)
                ticked = since and not out and channel._find_ticked(notice, since)
            except (
                Exception
            ) as e:  # paused as usual, so the next try is not in the same slow spell
                self._access_failed(channel, e)
                raw = {**base.raw, _UNSURE: searches + 1}
                error = f"looking for the earlier copy: {type(e).__name__}: {e}"
                return replace(
                    base, status=FAILED, error=error, notes=tuple(notes), raw=raw
                )
            if ticked:  # it did arrive, and is dealt with: the next poll says so
                self._access_ok(channel)
                return replace(
                    _sure(base),
                    status=SCHEDULED if at else SENT,
                    handle=ticked,
                    notes=(*notes, "it had arrived, and is already ticked"),
                )
        started = self.clock().isoformat()
        try:
            if op == "update":
                try:
                    got = channel.update(prev, sendable, at=at, links=links)
                except CopyGone as e:  # nothing to keep: a failure now is of a new send
                    op, notes = "send", [*notes, f"made again: {e}"]
                    got = channel.send(sendable, at=at, links=links)
            else:
                if out:  # the send that got no answer did arrive
                    there = replace(base, handle=out)
                    got = channel.update(there, sendable, at=at, links=links)
                else:
                    got = channel.send(sendable, at=at, links=links)
        except Exception as e:  # a channel failure is a receipt, never a crash
            self._access_failed(channel, e)
            error = f"{type(e).__name__}: {e}"
            if op == "update" and live_prev:
                return kept(f"update failed: {error}")
            if "timed out" in error:
                said = base.fingerprint
                first = {_UNSURE_SAID: said, _UNSURE_SINCE: started}
                again = _UNSURE_SINCE in unsure and unsure.get(_UNSURE_SAID) == said
                raw = {**base.raw, **({} if again else first), _UNSURE: 0}
                base = replace(base, raw=raw)
            return replace(base, status=FAILED, error=error, notes=tuple(notes))
        self._access_ok(channel)
        return replace(
            got,
            notice_id=notice.id,
            channel=channel.name,
            status=SCHEDULED if at else SENT,
            at=at_iso,
            fingerprint=base.fingerprint,
            raw={
                k: v for k, v in {**got.raw, **base.raw}.items() if k not in _DONE_WITH
            },
            notes=tuple(notes) + tuple(got.notes),
            error=None,
            attempts=0,
        )

    # --- access: a channel the OS will not let us use is left alone for a while ------------
    # Two pauses, kept apart because the ledger is shared by programs that macOS grants
    # access one by one. "Blocked" is about the program: one that is surely allowed goes
    # past it and leaves it standing for the others. "Slow" is about the app: it holds for
    # every program.
    def blocked(self) -> dict[str, dict[str, str]]:
        """The channels left alone because the OS refused them, or they never answered:
        ``{name: {"why", "since", "until"}}`` (``until``: the next try)."""
        return {**self._pauses(_ACCESS), **self._pauses(_SLOW)}

    def _pauses(self, kind: str) -> dict[str, dict[str, Any]]:
        """The pauses of one kind as stored; a damaged one counts as none."""
        stored = self.ledger.state().get(kind)
        return {
            name: dict(entry)
            for name, entry in (stored if isinstance(stored, Mapping) else {}).items()
            if isinstance(entry, Mapping)
            and all(isinstance(entry.get(k), str) for k in ("why", "since", "until"))
            and isinstance(entry.get("tries", 0), int)
        }

    def _held_off(self, name: str) -> str | None:
        """Why channel ``name`` is not to be called now, or ``None`` (not blocked, or due a try)."""
        for kind in (_SLOW, _ACCESS):
            entry = self._pauses(kind).get(name)
            if not entry or entry["until"] <= self.clock().isoformat():
                continue
            if kind == _ACCESS and self._granted(name):
                continue  # no prompt can come of a call by this program
            return f"skipped: {entry['why']}; blocked since {entry['since']}, next try after {entry['until']}"
        return None

    def _granted(self, name: str) -> bool:
        """Whether the OS itself says channel ``name`` may be used (asked without a prompt)."""
        try:
            return self.channel(name).access_granted() is True
        except Exception:  # unsure is not granted
            return False

    def _access_failed(
        self, channel: Channel, error: Exception, *, cleaning: bool = False
    ) -> None:
        """Pause ``channel`` when ``error`` is an access problem: for :attr:`access_backoff`,
        or, when the OS says access is granted (the app was slow), for :attr:`slow_backoff`,
        doubled at each failure in a row and never longer than the other.
        The first one is said once (in :attr:`errors` and :attr:`newly_blocked`); a failed
        retry keeps its ``since`` and is not said again."""
        why = channel.access_problem(error)
        if not why:
            return
        state = self.ledger.state()
        now, wait, kind, tries = self.clock(), self.access_backoff, _ACCESS, 1
        if self._granted(channel.name):
            kind, why = _SLOW, "slow: allowed, but no answer in time"
        entries = self._pauses(kind)
        before = entries.get(channel.name) or {}
        if kind == _SLOW:
            # ``cleaning``: a search made to withdraw a copy. No notice needs its result, so it
            # does not lengthen the pause that the others wait through
            tries = before.get("tries", 0) + (0 if cleaning else 1)
            longer = 0 if cleaning else min(tries - 1, 16)
            wait = min(self.slow_backoff * 2**longer, wait)
        entries[channel.name] = {
            "why": why,
            "since": before.get("since") or now.isoformat(),
            "until": (now + wait).isoformat(),
            **({"tries": tries} if kind == _SLOW else {}),
        }
        state[kind] = entries
        self.ledger.save_state(state)
        if not before:
            self.newly_blocked.append(channel.name)
            self.errors.append(
                f"{channel.name}: {why}; left alone until {entries[channel.name]['until']}"
            )

    def _access_ok(self, channel: Channel) -> None:
        """A call on ``channel`` worked: it is not slow, nor blocked for this program. A
        block still running was set by another program, which may still be refused."""
        state, now = self.ledger.state(), self.clock().isoformat()
        slow, blocked = self._pauses(_SLOW), self._pauses(_ACCESS)
        was = slow.pop(channel.name, None)
        if (blocked.get(channel.name) or {}).get("until", "") <= now:
            was = blocked.pop(channel.name, None) or was
        if was is not None:
            state[_SLOW], state[_ACCESS] = slow, blocked
            self.ledger.save_state(state)

    def _readback_due(self, name: str) -> bool:
        """Whether channel ``name`` was last read back at least :attr:`readback_every` ago."""
        last = self._last_read(name)
        return last is None or self.clock() - last >= self.readback_every

    def _last_read(self, name: str) -> datetime | None:
        """When channel ``name`` was read back last; ``None``: never."""
        times = self.ledger.state().get(_READ_AT)
        return self._past(times.get(name)) if isinstance(times, Mapping) else None

    def _readback_done(self, name: str) -> None:
        state = self.ledger.state()
        times = state.get(_READ_AT)
        state[_READ_AT] = {
            **(times if isinstance(times, Mapping) else {}),
            name: self.clock().isoformat(),
        }
        self.ledger.save_state(state)

    def _try_retract(self, channel: Channel, prev: Receipt, *, reason: str) -> Receipt:
        """Withdraw one copy: ``retracted``, or ``withdrawing`` with the error if it failed."""
        notes = []
        prev = self._marked_withdrawn(prev, reason)
        if prev.status == SCHEDULED and "reliable_retract" not in channel.capabilities:
            notes.append(f"{channel.plugin} may still deliver the copy it was holding")
        if "retract" not in channel.capabilities:
            notes.append(f"{channel.plugin} cannot withdraw a copy; the old one stays")
            return replace(prev, status=RETRACTED, notes=tuple(notes))
        held = self._held_off(channel.name)
        try:
            if held:
                raise RuntimeError(held)
            got = channel.retract(prev, reason=prev.raw[WITHDRAW_REASON])
        except Unsupported:
            notes.append(f"{channel.plugin} cannot withdraw a copy; the old one stays")
            got = prev
        except Exception as e:
            return self._withdrawal_failed(channel, prev, e, held=held, notes=notes)
        return replace(
            got,
            status=RETRACTED,
            error=None,
            notes=tuple(notes) + tuple(got.notes),
            # a channel may answer with a receipt of its own: these marks are not its business
            raw={**got.raw, **{k: v for k, v in prev.raw.items() if k in _MARKS}},
        )

    def _withdrawal_failed(
        self,
        channel: Channel,
        prev: Receipt,
        error: Exception,
        *,
        held,
        notes=(),
        cleaning: bool = False,
    ) -> Receipt:
        """``prev`` waiting for the next try; ``held``: the channel was not even asked."""
        if not held:
            self._access_failed(channel, error, cleaning=cleaning)
        first = prev.status != WITHDRAWING or _FAILED_HOURS not in prev.raw
        hours, last = (0, "") if first else prev.raw[_FAILED_HOURS]
        hour = f"{self.clock().astimezone(timezone.utc):%Y-%m-%dT%H}"
        tried = 0 if held else 1  # a channel left alone was not asked
        if tried and hour != last:
            hours, last = hours + 1, hour
        return replace(
            prev,
            status=WITHDRAWING,
            error=f"retract: {type(error).__name__}: {error}",
            raw={**prev.raw, _FAILED_HOURS: [hours, last]},
            attempts=(0 if first else prev.attempts) + tried,
            notes=tuple(notes),
        )

    def _withdraw_unsure(self, channel: Channel, prev: Receipt, reason: str) -> Receipt:
        """Withdraw a copy whose send got no answer: look whether it is there first.

        Each search that fails pauses the channel for every notice, so after
        ``_MAX_SEARCHES`` of them the copy, if there is one, stays, and that is said."""
        held = self._held_off(channel.name)
        if prev.status in (FAILED, DEFERRED):  # nobody is known to have seen it
            prev = replace(prev, raw={**prev.raw, NOT_SENT: True})
        try:
            if held:
                raise RuntimeError(held)
            handle = channel.find(self.ledger.notice(prev.notice_id))
        except Exception as e:
            searches = prev.raw[_UNSURE] + (0 if held else 1)
            prev = self._marked_withdrawn(_sure(prev), reason)
            if searches >= _MAX_SEARCHES:
                if not held:
                    self._access_failed(channel, e, cleaning=True)
                why = f"a copy may have arrived; it could not be looked for ({e}), so it stays"
                return replace(prev, status=RETRACTED, error=None, notes=(why,))
            # without the words of that send: a new one after this is a matter of its own
            prev = replace(prev, raw={**prev.raw, _UNSURE: searches})
            return self._withdrawal_failed(channel, prev, e, held=held, cleaning=True)
        self._access_ok(channel)
        prev = _sure(prev)
        if handle:
            prev = replace(
                prev, raw={k: v for k, v in prev.raw.items() if k != NOT_SENT}
            )
            status = WITHDRAWING if prev.status == WITHDRAWING else SCHEDULED
            there = replace(prev, handle=handle, status=status)
            return self._try_retract(channel, there, reason=reason)
        if prev.status == FAILED:  # it failed, and that is all: nothing to withdraw
            return replace(
                prev, raw={k: v for k, v in prev.raw.items() if k != NOT_SENT}
            )
        return replace(
            self._marked_withdrawn(prev, reason),
            status=RETRACTED,
            error=None,
            notes=("withdrawn: no copy of it was found",),
        )

    def _marked_withdrawn(self, prev: Receipt, reason: str) -> Receipt:
        """``prev`` remembering why it is withdrawn (a retry must do it for the same reason:
        "done" completes a to-do), and whether anybody can have seen and ignored it."""
        if prev.status == WITHDRAWING and reason == REPLACED:  # "done" still says more
            reason = prev.raw.get(WITHDRAW_REASON, reason)
        due = _when(prev.at)
        early = prev.status == DEFERRED or (
            prev.status in (SCHEDULED, WITHDRAWING)
            and due is not None
            and due > self.clock()
        )
        raw = {k: v for k, v in prev.raw.items() if k != UNSEEN}
        unseen = self._demote is not None and (
            early or self._reply_may_be_lost(prev, due)
        )
        return replace(
            prev,
            raw={**raw, WITHDRAW_REASON: reason, **({UNSEEN: True} if unseen else {})},
        )

    def _reply_may_be_lost(self, prev: Receipt, came: datetime | None) -> bool:
        """Whether a reply on this copy can go with it: none was looked for since the time
        it was waited for ended."""
        if not prev.raw.get(REPLIABLE):
            return False
        caps = self._capabilities(prev.channel)
        if prev.status == WITHDRAWING and caps is not None and "readback" in caps:
            return UNSEEN in prev.raw  # such a copy is not read back while it waits
        looked = self._replies_looked_for(prev.channel)
        return came is None or looked is None or looked < came + self._demote["within"]

    def retract(
        self,
        notice_id: str,
        *,
        reason: str = "done",
        channels: Iterable[str] | None = None,
    ) -> list[Receipt]:
        """Withdraw every live copy of a notice (or only those on ``channels``), and one
        that may be out because its send got no answer, if the channel can find it."""
        with self.ledger.lock():
            notice = self.ledger.notice(notice_id)
            if notice is None:
                return []
            only = None if channels is None else set(channels)
            out = []
            for name, prev in self.ledger.receipts(notice_id).items():
                if not _may_be_out(prev) or (only is not None and name not in only):
                    continue
                got = self._withdraw(name, prev, reason=reason)
                if got.status != FAILED:
                    out.append(got)
                if got.status != HELD:
                    self.ledger.record(notice, {name: got})
            return out

    def _withdraw(self, name: str, prev: Receipt, *, reason: str) -> Receipt:
        try:
            channel = self.channel(name)
        except UnknownChannel:
            channel = None
        if not is_real_send_allowed() and (channel is None or channel.real):
            return replace(prev, status=HELD, notes=("not withdrawn: test run",))
        if channel is not None and _UNSURE in prev.raw:
            return self._withdraw_unsure(channel, prev, reason)
        if prev.status == DEFERRED:
            return replace(
                self._marked_withdrawn(_sure(prev), reason),
                status=RETRACTED,
                notes=("withdrawn before it was sent",),
            )
        if channel is None:
            return replace(
                _sure(prev), status=ORPHANED, notes=("channel no longer configured",)
            )
        return self._try_retract(channel, prev, reason=reason)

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
            if is_real_send_allowed():
                self.ledger.prune(before=now - self.keep)
        return out

    def _tick_one(self, notice_id: str, now: datetime) -> list[Receipt]:
        notice, out = self.ledger.notice(notice_id), []
        token = self.ledger.token(notice_id)
        for name, prev in self.ledger.receipts(notice_id).items():
            if prev.status == WITHDRAWING:
                reason = prev.raw.get(WITHDRAW_REASON, "done")
                got = self._withdraw(name, prev, reason=reason)
                if self._is_hopeless(got, now):
                    got = self._given_up(got)
            elif prev.status == DEFERRED:
                got = self._send_deferred(name, prev, notice, now, token)
            else:
                continue
            if got is None or got.status == HELD:
                continue
            self.ledger.record(notice, {name: got}, token=token)
            out.append(got)
        return out

    def _is_hopeless(self, copy: Receipt, now: datetime) -> bool:
        """Whether withdrawing ``copy`` failed in as many different hours as
        :attr:`give_up` has: the hours a machine slept do not count. One that is still to
        come is never given up."""
        due = _when(copy.at)
        if copy.status != WITHDRAWING or (due is not None and due > now):
            return False
        hours, _ = copy.raw.get(_FAILED_HOURS, (0, ""))
        return hours * timedelta(hours=1) >= self.give_up

    def _given_up(self, copy: Receipt) -> Receipt:
        """``copy`` as one that stays where it is, as on a channel that cannot withdraw."""
        why = f"given up: {copy.channel} cannot withdraw this copy, it stays ({copy.error})"
        self.errors.append(f"{copy.notice_id}: {why}")
        return replace(_sure(copy), status=RETRACTED, error=None, notes=(why,))

    def _send_deferred(
        self, name: str, prev: Receipt, notice: Notice, now: datetime, token: str
    ) -> Receipt | None:
        real_ok = is_real_send_allowed()
        try:
            channel = self.channel(name)
        except UnknownChannel:
            return (
                replace(
                    _sure(prev),
                    status=ORPHANED,
                    notes=("channel no longer configured",),
                )
                if real_ok
                else None
            )
        if channel.real and not real_ok:
            return None
        mode = self._mode(channel, notice.at, now)
        if mode == "defer":
            return None
        got = self._execute(channel, notice, {"op": mode, "mode": mode}, prev, token)
        if got.status == FAILED:
            late = notice.at is not None and now - notice.at > self.give_up
            got = replace(
                prev,
                status=FAILED if late else DEFERRED,
                attempts=prev.attempts + 1,
                error=got.error,
                raw={
                    **prev.raw,
                    **{k: v for k, v in got.raw.items() if k in _UNSURE_MARKS},
                },
            )
        return got

    def poll(self, *, commit: bool = True) -> list[Event]:
        """New events from the reply inbox and from channels that can be read back.

        Inbox lines are checked against the ledger (token, offered action, live copy) and
        their ``subject`` becomes the notice id. With ``commit=False`` nothing is marked as
        returned until :meth:`ack`, so a caller that crashes before applying an event sees
        it again. Under a test run, real inboxes and channels are not read.
        """
        self.errors = []
        real_ok = is_real_send_allowed()
        with self.ledger.lock():
            state = self.ledger.state()
            seen = set(state.get("seen", []))
            cursor = state.get("cursors", {}).get("inbox")
            from_inbox: list[Event] = []
            now, looked = self.clock().isoformat(), {}
            if self.inbox is not None and (
                real_ok or not getattr(self.inbox, "real", True)
            ):
                try:
                    got, new_cursor = self.inbox.poll(cursor)
                    # one returned or ignored before stays so, however often it is read
                    new = [e for e in got if e.key not in seen]
                    from_inbox, ignored, all_read = self._verified(new)
                    if all_read:  # else the same lines are read again
                        cursor, looked["read_at"] = new_cursor, now
                    if ignored:
                        state["seen"] = ignored  # added to those stored
                        self.ledger.save_state(state)
                except Exception as e:
                    self.errors.append(f"inbox: {type(e).__name__}: {e}")
            read_back, names = self._read_back(real_ok)
            looked[_LOOKED_AT] = dict.fromkeys(names, now)
            events = [e for e in from_inbox + read_back if e.key not in seen]
            self._pending = {
                "answered": {e.key: e.subject for e in events},
                "looked": looked,
                "cursor": cursor,
                "keys": [e.key for e in events],
                "inbox_keys": {e.key for e in from_inbox if e.key not in seen},
            }
            if commit:
                self.ack()
            elif not events and self._demote is not None:  # nothing to acknowledge
                self.ledger.save_state(self._with_looks(self.ledger.state()))
        return events

    def _with_looks(self, state: dict[str, Any]) -> dict[str, Any]:
        """``state`` with the times of the last poll's looks, where they succeeded."""
        looked = dict((self._pending or {}).get("looked", {}))
        lists, before = looked.pop(_LOOKED_AT, {}), state.get(_LOOKED_AT)
        before = before if isinstance(before, Mapping) else {}
        return {**state, **looked, _LOOKED_AT: {**before, **lists}}

    def ack(self, events: Iterable[Event] | None = None) -> None:
        """Mark the last ``poll(commit=False)`` (or only these of its events) as handled.

        The inbox cursor moves on only once every inbox event of that poll is acknowledged,
        so an event left out is returned by the next poll.
        """
        pending = self._pending or {}
        events = None if events is None else list(events)
        keys = (
            [e.key for e in events]
            if events is not None
            else list(pending.get("keys", []))
        )
        with self.ledger.lock():
            state = self.ledger.state()
            state["seen"] = list(state.get("seen", [])) + keys
            if self._demote is not None:
                # an event says itself what it answers, also one of an earlier poll
                subjects = {e.key: e.subject for e in events or ()}
                subjects = {**subjects, **pending.get("answered", {})}
                answered = dict.fromkeys(
                    [
                        *state.get("answered", []),
                        *(subjects[k] for k in keys if k in subjects),
                    ]
                )
                state["answered"] = list(answered)[-MAX_SEEN:]
                if set(pending.get("keys", ())) <= set(state["seen"]):  # none left out
                    state = self._with_looks(state)
            if "cursor" in pending and set(pending.get("inbox_keys", ())) <= set(keys):
                state.setdefault("cursors", {})["inbox"] = pending["cursor"]
            self.ledger.save_state(state)
        if events is None or set(pending.get("keys", ())) <= set(keys):
            self._pending = None

    def _verified(self, events: Iterable[Event]) -> tuple[list[Event], list[str], bool]:
        """The events that answer a live copy, the keys of those that never will, and whether
        the ledger could say so of each. Only withdrawn copies never will: one whose send
        failed, or whose channel is gone, may be out all the same, or be sent again."""
        out, ignored, all_read = [], [], True
        for e in events:
            try:
                notice_id = self.ledger.by_token(e.subject)
                notice = self.ledger.notice(notice_id) if notice_id else None
                offered = {a.kind for a in notice.actions} if notice else set()
                copies = self.ledger.receipts(notice_id).values() if notice_id else ()
                live = any(r.live for r in copies)
            except Exception as error:  # one bad record never stops the other lines
                all_read = False
                self.errors.append(f"inbox: {type(error).__name__}: {error}")
                continue
            if e.type not in offered or not live:
                self.errors.append(
                    f"inbox: ignored an unverified line ({e.type}) from {e.source}"
                )
                if copies and all(r.status == RETRACTED for r in copies):
                    ignored.append(e.key)
                continue
            out.append(replace(e, subject=notice_id))
        return out, ignored, all_read

    def _read_back(self, real_ok: bool) -> tuple[list[Event], list[str]]:
        """The events of the channels that are read back, and the channels that were read."""
        horizon = self.clock() - self.keep
        live_by_channel: dict[str, list[Receipt]] = {}
        for notice_id in self.ledger.ids():
            try:
                receipts = self.ledger.receipts(notice_id)
            except Exception as e:  # one bad record never hides the others' events
                self.errors.append(f"read back {notice_id}: {type(e).__name__}: {e}")
                continue
            for name, r in receipts.items():
                at = _when(r.at)
                if r.status in (SENT, SCHEDULED) and (at is None or at >= horizon):
                    live_by_channel.setdefault(name, []).append(r)
        events, read = [], []
        for name, receipts in live_by_channel.items():
            try:
                channel = self.channel(name)
            except UnknownChannel:
                if (
                    real_ok
                ):  # mark them once, so the error is not reported on every poll
                    for r in receipts:
                        gone = replace(
                            r, status=ORPHANED, notes=("channel no longer configured",)
                        )
                        self.ledger.record(
                            self.ledger.notice(r.notice_id), {name: gone}
                        )
                continue
            try:
                if "readback" not in channel.capabilities:
                    continue
                if (
                    (channel.real and not real_ok)
                    or self._held_off(name)  # blocked by the OS: not until its next try
                    or (channel.real and not self._readback_due(name))  # read lately
                ):
                    continue
                events += list(channel.poll(receipts))
                read.append(name)
                self._access_ok(channel)
                self._readback_done(name)
            except (
                Exception
            ) as e:  # one channel's failure never hides the others' events
                self._access_failed(channel, e)
                if name not in self.newly_blocked:
                    self.errors.append(f"read back {name}: {type(e).__name__}: {e}")
        return events, read

    def status(self, notice_id: str) -> dict[str, Any]:
        """The notice and its copies, as JSON-ready data; ``LookupError`` if unknown."""
        notice = self.ledger.notice(notice_id)
        if notice is None:
            raise LookupError(f"no notice {notice_id!r} in the ledger")
        return {
            "notice": notice.to_dict(),
            "receipts": {
                n: r.to_dict() for n, r in self.ledger.receipts(notice_id).items()
            },
        }
