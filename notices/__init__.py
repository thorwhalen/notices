"""notices: one small interface for notifications and reminders over many channels.

>>> from notices import Notice, Notifier
>>> from notices.channels.recording import RecordingChannel
>>> nf = Notifier({"default": ["rec"]}, ledger={}, channels={"rec": RecordingChannel("rec")})
>>> [r.status for r in nf.send(Notice.reminder("call-bank", "Call the bank"))]
['sent']
>>> [r.status for r in nf.send(Notice.reminder("call-bank", "Call the bank"))]  # same: no-op
['sent']
>>> [r.status for r in nf.retract("call-bank")]
['retracted']

A :class:`Notice` is what to tell someone and when; a :class:`Notifier` routes it to
channels (plugins: ntfy, Apple Reminders and Calendar, macOS, Slack, Google Calendar),
keeps a ledger of the copies so a re-send is idempotent and a retract reaches every copy,
and reads back what the person did (Done, Snooze) as :class:`Event` objects. The module
functions (:func:`send`, :func:`retract`, :func:`poll`, :func:`tick`) use
:func:`default_notifier`, configured from ``~/.local/share/notices/config.toml``.
"""

from __future__ import annotations

from functools import lru_cache

from notices.base import Notifier, UnknownChannel
from notices.channels import (
    Channel,
    Unsupported,
    make_channel,
    plugins,
    register_channel,
)
from notices.model import (
    ACTION_KINDS,
    EVENT_TYPES,
    FEATURES,
    URGENCIES,
    Action,
    Capabilities,
    Event,
    Link,
    Notice,
    Receipt,
)


@lru_cache(maxsize=1)
def default_notifier() -> Notifier:
    """The notifier the module functions use (settings file, JSON ledger, inbox if set)."""
    return Notifier()


def send(notice: Notice, **kwargs):
    """Send ``notice`` with :func:`default_notifier` (see :meth:`Notifier.send`)."""
    return default_notifier().send(notice, **kwargs)


def retract(notice_id: str, **kwargs):
    """Withdraw every copy of a notice (see :meth:`Notifier.retract`)."""
    return default_notifier().retract(notice_id, **kwargs)


def poll(**kwargs):
    """New events: Done, Snooze, ... (see :meth:`Notifier.poll`)."""
    return default_notifier().poll(**kwargs)


def tick():
    """Send what is due (see :meth:`Notifier.tick`)."""
    return default_notifier().tick()


__all__ = [
    "ACTION_KINDS",
    "Action",
    "Capabilities",
    "Channel",
    "EVENT_TYPES",
    "Event",
    "FEATURES",
    "Link",
    "Notice",
    "Notifier",
    "Receipt",
    "URGENCIES",
    "UnknownChannel",
    "Unsupported",
    "default_notifier",
    "make_channel",
    "plugins",
    "poll",
    "register_channel",
    "retract",
    "send",
    "tick",
]
