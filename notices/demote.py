"""Demoting a sender whose interrupting notices go unanswered, so the channel is not tuned out.

A **sender** is what a notice says it is about: its ``kind`` and ``project`` (a notice with
neither has no sender and is never demoted). When the last ``after`` tier 1 notices from one
sender got no reply within ``within``, its next tier 1 notice is ranked 2. One reply (or the
sender retracting one, which means it was dealt with elsewhere) ends the streak; a copy
withdrawn only because another took its place does not.

Silence only counts where a reply was possible and has been looked for: a copy with a reply
action (Done, Snooze) that got a button reaching the reply inbox or that can be read back,
and a ``poll`` that looked where the reply would be (the inbox, or that list) after its
window closed. So a host that never polls demotes
nothing, and a notice answered by opening its link alone is not judged.

Off unless the settings say so::

    [demote]
    after = 3        # unanswered in a row
    within = "1d"    # how long a reply is waited for: 30m, 2h, 1d
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Any, Callable, Collection, Iterable, Mapping

from notices.model import (
    DEFERRED,
    FAILED,
    HELD,
    ORPHANED,
    RETRACTED,
    WITHDRAWING,
    Notice,
    Receipt,
    aware,
)

DFLT_AFTER = 3
DFLT_WITHIN = "1d"
#: Keys of ``Receipt.raw``: the tier a copy was sent with, and whether it was demoted to it.
TIER = "tier"
DEMOTED = "demoted"
#: Set on a copy that could be replied to.
REPLIABLE = "repliable"
#: Why a copy was withdrawn, and the reason that means another copy took its place.
WITHDRAW_REASON = "withdraw_reason"
REPLACED = "replaced"
#: Set on a replaced copy that nobody can be said to have ignored: it was withdrawn before
#: the time it was to arrive, or before a reply was looked for at the end of its window.
UNSEEN = "unseen"
#: Set on a withdrawn copy whose send failed and which was never found: nobody got it.
NOT_SENT = "not_sent"
UNDELIVERED = (DEFERRED, FAILED, HELD, ORPHANED)
_SPAN = re.compile(r"^(\d+)\s*([mhdw])$")
_UNIT = {"m": "minutes", "h": "hours", "d": "days", "w": "weeks"}


def read_settings(raw: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """``{"after": int, "within": timedelta}`` from a ``[demote]`` section, or None (off).

    >>> read_settings({}) is None, read_settings({"after": 2})["after"]
    (True, 2)
    """
    if not raw:
        return None
    unknown = set(raw) - {"after", "within"}
    if unknown:
        raise ValueError(f"unknown keys in [demote]: {sorted(unknown)}")
    after = raw.get("after", DFLT_AFTER)
    if type(after) is not int or after < 1:
        raise ValueError(f"[demote] after must be a whole number from 1, not {after!r}")
    span = _SPAN.match(str(raw.get("within", DFLT_WITHIN)).strip())
    if not span:
        raise ValueError("[demote] within must be a span like 30m, 2h or 1d")
    within = timedelta(**{_UNIT[span.group(2)]: int(span.group(1))})
    return {"after": after, "within": within}


def sender_of(notice: Notice) -> tuple[str | None, str | None] | None:
    return (notice.kind, notice.project) if notice.kind or notice.project else None


def _moment(text: str) -> datetime | None:
    """A receipt's time, or None for a record that cannot be read: it must not stop a send."""
    try:
        return aware(text)
    except (AttributeError, TypeError, ValueError):
        return None


def _replaced(receipt: Receipt) -> bool:
    return (
        receipt.status in (RETRACTED, WITHDRAWING)
        and receipt.raw.get(WITHDRAW_REASON) == REPLACED
    )


def _can_reply(copies: Iterable[Receipt]) -> bool:
    return any(r.raw.get(REPLIABLE) for r in copies)


def _interrupts(copies: Iterable[Receipt]) -> bool:
    return any(r.raw.get(TIER) == 1 for r in copies)


def is_ignored(
    notice: Notice,
    records: Iterable[tuple[Notice, Mapping[str, Receipt]]],
    *,
    after: int,
    within: timedelta,
    answered: Collection[str],
    read_at: datetime | None,
    looked_at: Callable[[Receipt], datetime | None] | None = None,
) -> bool:
    """Whether ``notice``'s sender has left ``after`` tier 1 notices in a row unanswered.

    ``records`` are the ledger's notices and receipts, ``answered`` the ids that got a
    reply, ``read_at`` when replies were last looked for; ``looked_at`` says it for one
    copy instead (``None``: never).
    """
    sender = sender_of(notice)
    if sender is None or (read_at is None and looked_at is None):
        return False
    earlier = []
    for other, receipts in records:
        if other.id == notice.id or sender_of(other) != sender:
            continue
        sent = [t for t in (_moment(r.at) for r in receipts.values() if r.at) if t]
        # a copy that never reached anyone is not one that went unanswered
        copies = [r for r in receipts.values() if not r.raw.get(NOT_SENT)]
        reached = [r for r in copies if r.status not in UNDELIVERED]
        held_back = any(r.raw.get(DEMOTED) for r in receipts.values())
        if not (sent and _can_reply(reached) and (_interrupts(reached) or held_back)):
            continue
        settled = other.id in answered or any(
            r.status in (RETRACTED, WITHDRAWING) and not _replaced(r) for r in copies
        )
        seen = [r for r in reached if not (_replaced(r) and r.raw.get(UNSEEN))]
        looked = [
            looked_at(r) if looked_at else read_at for r in seen if r.raw.get(REPLIABLE)
        ]
        ignored = (
            _interrupts(seen)
            and bool(looked)
            and all(at is not None and min(sent) + within <= at for at in looked)
        )
        earlier.append((min(sent), settled, ignored))
    streak = 0
    for _, settled, ignored in sorted(earlier, reverse=True):
        if settled:
            break
        if ignored:
            streak += 1
            if streak >= after:
                return True
    return False
