"""The records the facade speaks: a notice, its actions, a receipt, an event, a capability set.

A :class:`Notice` is what a caller wants someone to be told or reminded of. It is not the
obligation itself: the obligation lives in the caller's system of record (openloops,
for example), and a notice is its *projection* onto one or more channels. Field names
follow JSCalendar (RFC 8984) where the two overlap (``title``, ``description``, ``due``,
``keywords``-like ``tags``), and the delivery words follow Web Push / ntfy (``urgency``,
a replace key that is the notice ``id``).

A :class:`Receipt` is one projection: this notice, on this channel, with the channel's own
handle, so a later update or retract can reach the copy. An :class:`Event` is something
that came back from a channel (a Done tap, a completed reminder), shaped like a CloudEvent
so ``source`` + ``id`` is its idempotency key.

Everything here is plain data: frozen dataclasses with ``to_dict`` / ``from_dict`` that
round-trip through JSON.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field, fields, replace
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping

#: The neutral urgency scale, lowest first. ntfy's five levels map one to one; a channel
#: with fewer levels maps several onto one (see each plugin's ``URGENCY_MAP``).
URGENCIES = ("min", "low", "normal", "high", "urgent")
DFLT_URGENCY = "normal"

#: The action kinds the facade understands. ``view`` opens ``Action.url``; the others come
#: back as an :class:`Event` of the same ``type``.
ACTION_KINDS = ("done", "snooze", "cancel", "view")

#: Receipt statuses. ``deferred``: held by the facade until its time (the channel cannot
#: schedule that far, or at all); ``held``: a real send refused under a test run;
#: ``orphaned``: the channel is no longer configured, so the copy cannot be reached;
#: ``withdrawing``: a retract failed and is retried (by ``retract`` and ``tick``).
SENT, SCHEDULED, DEFERRED, RETRACTED, FAILED, HELD, ORPHANED, WITHDRAWING = (
    "sent",
    "scheduled",
    "deferred",
    "retracted",
    "failed",
    "held",
    "orphaned",
    "withdrawing",
)
LIVE_STATUSES = frozenset({SENT, SCHEDULED, DEFERRED, WITHDRAWING})

#: What an :class:`Event` can say: an action kind that comes back, or ``dismissed`` (the copy
#: disappeared without a verdict, e.g. a deleted reminder or calendar event).
EVENT_TYPES = ("done", "snooze", "cancel", "dismissed")

#: The capability vocabulary. A plugin declares the subset it really implements.
FEATURES = frozenset(
    {
        "schedule",  # the channel holds the notice until ``at`` (within ``horizon``)
        "update",  # an existing copy can be changed in place
        "retract",  # an existing copy can be withdrawn (deleted, cleared, marked done)
        "reliable_retract",  # a retracted *scheduled* copy is guaranteed not to fire
        "actions",  # buttons the person can tap (done / snooze / view)
        "due",  # a deadline the channel shows natively
        "urgency",  # more than one level of urgency
        "lists",  # grouping into named lists / calendars
        "readback",  # the channel can be polled for what the person did to a copy
        "recurrence",  # the channel repeats natively (not used by the facade in v1)
        "amend",  # a copy's words can change without alerting again or moving its times
    }
)

#: How exposed a channel is. ``public``: a relay that anyone with the address can read
#: (ntfy.sh); the facade redacts unless ``Notice.reveal``. ``private``: an account only the
#: account holder reads (Apple Reminders via iCloud, a Slack DM). ``local``: never leaves the machine.
EXPOSURES = ("public", "private", "local")


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def aware(when: datetime | str | None) -> datetime | None:
    """An aware datetime from a datetime or ISO string; naive values are local time."""
    if when is None:
        return None
    if isinstance(when, str):
        # Python 3.10 does not read the "Z" suffix itself
        when = datetime.fromisoformat(re.sub(r"[Zz]$", "+00:00", when))
    if when.tzinfo is None:
        when = when.astimezone()  # interpret as local wall time
    return when


def _iso(when: datetime | None) -> str | None:
    return None if when is None else when.isoformat()


@dataclass(frozen=True)
class Action:
    """A button on a notice. ``kind`` is one of :data:`ACTION_KINDS`.

    ``value`` qualifies the action (a snooze length such as ``"1h"`` or ``"tomorrow"``);
    ``url`` is the target of a ``view`` action, whose ``value`` may be ``"clear"``: a tap
    then also dismisses the notification, on a channel that can (ntfy).
    """

    kind: str
    label: str = ""
    value: str | None = None
    url: str | None = None

    def __post_init__(self):
        if self.kind not in ACTION_KINDS:
            raise ValueError(
                f"unknown action kind {self.kind!r}; one of {ACTION_KINDS}"
            )
        if self.kind == "view" and not self.url:
            raise ValueError("a 'view' action needs a url")
        if self.value is not None and (
            not self.value or any(c.isspace() for c in self.value)
        ):
            raise ValueError(
                f"an action value is one word, such as '1h' or 'tomorrow', not {self.value!r}"
            )
        if not self.label:
            object.__setattr__(self, "label", _default_label(self))


def _default_label(action: Action) -> str:
    if action.kind == "snooze":
        return f"Snooze {action.value}" if action.value else "Snooze"
    return {"done": "Done", "cancel": "Drop", "view": "Open"}[action.kind]


#: The actions a reminder gets when the caller names none (``Notice.reminder``).
DFLT_REMINDER_ACTIONS = (
    Action("done"),
    Action("snooze", value="1h"),
    Action("snooze", value="tomorrow"),
)


@dataclass(frozen=True)
class Link:
    """An address the person can tap, and optionally what they will find there.

    >>> Link("https://example.com/a").line(), Link("https://example.com/a", "The plan").line()
    ('https://example.com/a', 'The plan: https://example.com/a')
    """

    url: str
    label: str = ""

    def __post_init__(self):
        if not _is_https(self.url):
            raise ValueError(f"a link is an https:// address, not {self.url!r}")
        object.__setattr__(self, "label", " ".join(str(self.label or "").split()))

    def line(self) -> str:
        """The link as one line of text; a phone turns the address into something to tap."""
        return f"{self.label}: {self.url}" if self.label else self.url


#: The titles a public relay shows for a redacted notice with, and without, reply actions
#: (unless the notice sets its own ``redacted_title``).
REDACTED_TITLE_REPLIES = "A reminder is due"
REDACTED_TITLE = "Update"
_LEGACY_REDACTED_TITLE = "Something needs your attention"  # REDACTED_TITLE before #10

#: The notice fields a fingerprint covers, and the version of that list.
FINGERPRINT_VERSION = 1
FINGERPRINT_FIELDS = (
    "title",
    "description",
    "at",
    "due",
    "urgency",
    "kind",
    "project",
    "tags",
    "url",
    "actions",
    "duration_min",
    "reveal",
    "native",
)


@dataclass(frozen=True)
class Notice:
    """What to tell someone, and when. ``id`` is the caller's stable key (a loop id).

    Sending a notice with the same ``id`` again is idempotent when nothing changed, and an
    update of every copy when something did. ``at`` is when it should reach the person
    (``None``: now); ``due`` is a deadline, shown natively by channels that have one.
    ``kind``, ``project`` and ``tags`` are what routing rules match on. ``reveal=False``
    keeps the title and text off public relays (only a neutral title goes out: see :meth:`redacted`).
    ``native`` carries per-channel parameters by plugin name, passed through untranslated.
    ``redacted_title`` is the title a public relay shows instead (see :meth:`redacted`);
    ``redacted_text`` its text, and ``redacted_url`` the link a tap on it opens (a page
    behind sign-in, so the copy stays actionable). All three are published as they are, so
    they must reveal nothing.

    ``private_links`` are addresses only the person may see. They go first in the text of a
    channel whose exposure is ``private`` (:meth:`with_links_in_text`) and never to a public
    relay, **whatever ``reveal`` says**: revealing a title does not reveal an address. The
    one address a relay may carry is ``url`` (when revealed) or ``redacted_url``.
    """

    id: str
    title: str
    description: str = ""
    at: datetime | None = None
    due: datetime | None = None
    urgency: str = DFLT_URGENCY
    kind: str | None = None
    project: str | None = None
    tags: tuple[str, ...] = ()
    url: str | None = None
    actions: tuple[Action, ...] = ()
    duration_min: int | None = None
    reveal: bool = False
    native: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    meta: Mapping[str, Any] = field(default_factory=dict)
    redacted_title: str | None = None
    redacted_text: str | None = None
    redacted_url: str | None = None
    private_links: tuple[Link, ...] = ()

    def __post_init__(self):
        if not self.id or not str(self.id).strip():
            raise ValueError("a notice needs a non-empty id (the caller's stable key)")
        if self.redacted_url is not None and not _is_https(self.redacted_url):
            raise ValueError(
                f"redacted_url goes to a public relay as it is: an https:// page behind sign-in, not {self.redacted_url!r}"
            )
        if self.urgency not in URGENCIES:
            raise ValueError(f"unknown urgency {self.urgency!r}; one of {URGENCIES}")
        object.__setattr__(self, "at", aware(self.at))
        object.__setattr__(self, "due", aware(self.due))
        object.__setattr__(self, "tags", tuple(self.tags))
        object.__setattr__(
            self,
            "actions",
            tuple(a if isinstance(a, Action) else Action(**a) for a in self.actions),
        )
        object.__setattr__(
            self,
            "private_links",
            tuple(
                x if isinstance(x, Link) else Link(**x)
                for x in (self.private_links or ())
            ),
        )

    @classmethod
    def reminder(cls, id: str, title: str, **kwargs) -> "Notice":
        """A notice with the default Done / Snooze actions and ``kind='reminder'``."""
        kwargs.setdefault("actions", DFLT_REMINDER_ACTIONS)
        kwargs.setdefault("kind", "reminder")
        return cls(id=id, title=title, **kwargs)

    def with_links_in_text(self) -> "Notice":
        """The copy a private channel gets: ``private_links`` first in the text, one a line.

        >>> n = Notice("a", "Call Dr Smith", "Back again.", private_links=(Link("https://example.com/a"),))
        >>> n.with_links_in_text().description.splitlines()
        ['https://example.com/a', 'Back again.']
        """
        lines = [link.line() for link in self.private_links]
        if self.description:
            lines.append(self.description)
        return replace(self, description="\n".join(lines), private_links=())

    def redacted(self) -> "Notice":
        """The copy a public relay may carry: nothing that says what it is about.

        Title, text, link, tags, kind, project, ``view`` actions and ``meta`` are removed;
        the urgency and the Done / Snooze actions stay (their links are opaque tokens).
        ``redacted_text`` and ``redacted_url``, when the caller set them, become the copy's
        text and link: a hint and a page behind sign-in, so the copy can still be acted on.

        The title is ``redacted_title`` when the caller set one (it is published as it is);
        else "A reminder is due" for a notice with reply actions; else the neutral "Update",
        which fits a notice that says something is over as well as one that says something
        is wrong.

        >>> Notice("a", "Disk full on db1").redacted().title
        'Update'
        >>> Notice("a", "Disk full on db1", redacted_title="Alert").redacted().title
        'Alert'
        >>> Notice.reminder("a", "Call Dr Smith").redacted().title
        'A reminder is due'
        >>> hinted = Notice.reminder("a", "Call Dr Smith", redacted_text="Tap to open it (a1)",
        ...                          redacted_url="https://example.com/board#a", url="tel:1")
        >>> hinted.redacted().description, hinted.redacted().url
        ('Tap to open it (a1)', 'https://example.com/board#a')
        """
        replies = tuple(
            replace(a, label=_default_label(a))
            for a in self.actions
            if a.kind != "view"
        )
        title = self.redacted_title or (
            REDACTED_TITLE_REPLIES if replies else REDACTED_TITLE
        )
        return replace(
            self,
            title=title,
            description=self.redacted_text or "",
            url=self.redacted_url or None,
            tags=(),
            kind=None,
            project=None,
            actions=replies,
            meta={},
            private_links=(),
        )

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["at"], d["due"] = _iso(self.at), _iso(self.due)
        d["tags"] = list(self.tags)
        d["actions"] = [asdict(a) for a in self.actions]
        d["private_links"] = [asdict(x) for x in self.private_links]
        d["native"], d["meta"] = dict(self.native), dict(self.meta)
        return d

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "Notice":
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in d.items() if k in known})

    def fingerprint(self) -> str:
        """A hash of what a channel would show, so a re-send can tell "same" from "changed".

        Only the fields in :data:`FINGERPRINT_FIELDS` count (``meta`` does not), times are
        compared as UTC instants, and the list is versioned: a field added in a later
        release joins it only with a new version, so stored fingerprints stay valid.

        ``redacted_title`` is not a field of its own: a public relay's copy shows it as its
        title, so it counts there and nowhere else (a private channel's copy is unchanged).
        Fingerprints earlier releases stored for the same copy are in
        :meth:`legacy_fingerprints`.

        >>> plain = Notice("a", "Disk full on db1")
        >>> plain.fingerprint() == Notice("a", "Disk full on db1", redacted_title="Done").fingerprint()
        True
        >>> plain.redacted().fingerprint() == plain.redacted().fingerprint()
        True
        >>> plain.redacted().fingerprint() != Notice("a", "x", redacted_title="Done").redacted().fingerprint()
        True
        """
        return _hash(self._shown())

    def legacy_fingerprints(self, *, redacted: bool) -> frozenset[str]:
        """Fingerprints earlier releases stored for this same copy, so upgrading re-sends nothing.

        ``redacted``: whether this copy is the one :meth:`redacted` made for a public relay.
        Releases 0.0.6 to 0.0.13 added ``redacted_title`` to every copy's fingerprint; before
        them, a redacted copy without reply actions was titled "Something needs your attention".
        """
        shown, olds = self._shown(), set()
        if self.redacted_title is not None:
            olds.add(_hash({**shown, "redacted_title": self.redacted_title}))
        elif redacted and self.title == REDACTED_TITLE:
            olds.add(_hash({**shown, "title": _LEGACY_REDACTED_TITLE}))
        return frozenset(olds)

    def _shown(self) -> dict[str, Any]:
        d = self.to_dict()
        for key in ("at", "due"):
            when = getattr(self, key)
            d[key] = None if when is None else when.astimezone(timezone.utc).isoformat()
        return {k: d[k] for k in FINGERPRINT_FIELDS}


def _is_https(url: Any) -> bool:
    """An https link with no space or control character in it."""
    text = str(url)
    return text.startswith("https://") and not any(
        c.isspace() or ord(c) < 32 for c in text
    )


def _hash(shown: Mapping[str, Any]) -> str:
    import hashlib
    import json

    blob = json.dumps([FINGERPRINT_VERSION, dict(shown)], sort_keys=True, default=str)
    return hashlib.sha256(blob.encode()).hexdigest()[:16]


@dataclass(frozen=True)
class Capabilities:
    """What a channel really does: a subset of :data:`FEATURES`, plus its limits."""

    features: frozenset[str] = frozenset()
    horizon: timedelta | None = (
        None  # how far ahead ``schedule`` reaches; None: no limit
    )
    min_lead: timedelta = timedelta(
        0
    )  # closer than this, ``schedule`` is refused: send now
    exposure: str = "private"
    max_actions: int | None = None

    def __post_init__(self):
        unknown = set(self.features) - FEATURES
        if unknown:
            raise ValueError(
                f"unknown features {sorted(unknown)}; vocabulary: {sorted(FEATURES)}"
            )
        if self.exposure not in EXPOSURES:
            raise ValueError(f"exposure must be one of {EXPOSURES}")
        object.__setattr__(self, "features", frozenset(self.features))

    def __contains__(self, feature: str) -> bool:
        return feature in self.features

    def can_schedule(self, at: datetime, now: datetime) -> bool:
        if "schedule" not in self.features:
            return False
        return self.horizon is None or at - now <= self.horizon

    def to_dict(self) -> dict[str, Any]:
        return {
            "features": sorted(self.features),
            "horizon_s": None
            if self.horizon is None
            else int(self.horizon.total_seconds()),
            "exposure": self.exposure,
            "max_actions": self.max_actions,
        }


@dataclass(frozen=True)
class Receipt:
    """One projection of a notice onto one channel."""

    notice_id: str
    channel: str
    status: str
    handle: str | None = None  # the channel's own id for the copy
    at: str | None = None  # ISO time it was sent or is scheduled for
    fingerprint: str | None = None
    notes: tuple[str, ...] = ()  # drops, coercions, warnings: never silent
    error: str | None = None
    attempts: int = 0  # failed tries in a row at sending, changing or withdrawing it
    raw: Mapping[str, Any] = field(default_factory=dict)

    @property
    def live(self) -> bool:
        return self.status in LIVE_STATUSES

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["notes"], d["raw"] = list(self.notes), dict(self.raw)
        return d

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "Receipt":
        d = dict(d)
        d["notes"] = tuple(d.get("notes", ()))
        return cls(**{k: v for k, v in d.items() if k in {f.name for f in fields(cls)}})


@dataclass(frozen=True)
class Event:
    """Something a person did to a copy, shaped like a CloudEvent (``source`` + ``id`` unique).

    ``type`` is an action kind (``done``, ``snooze``, ``cancel``) or ``dismissed`` (the copy
    disappeared without a verdict). ``subject`` is the notice id. ``data`` carries the
    action's value (``{"value": "1h"}`` for a snooze).
    """

    id: str
    source: str
    type: str
    subject: str
    time: str
    data: Mapping[str, Any] = field(default_factory=dict)

    @property
    def key(self) -> str:
        return f"{self.source}:{self.id}"

    def to_dict(self) -> dict[str, Any]:
        return {**asdict(self), "data": dict(self.data)}

    def to_cloudevent(self, *, type_prefix: str = "notice.") -> dict[str, Any]:
        """The CloudEvents 1.0 JSON form."""
        return {
            "specversion": "1.0",
            "id": self.id,
            "source": self.source,
            "type": f"{type_prefix}{self.type}",
            "subject": self.subject,
            "time": self.time,
            "datacontenttype": "application/json",
            "data": dict(self.data),
        }
