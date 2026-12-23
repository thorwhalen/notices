"""The operations as plain functions: JSON-ready arguments in, JSON-ready dicts out.

This module is the single source for every surface. The command line (``notices <verb>``)
is generated from :data:`_dispatch_funcs` by ``cw``; an MCP server can be made from the
same functions by string reference (``py2mcp.mk_mcp_from_refs(["notices.tools:send", ...])``)
without the core importing MCP. Every parameter is JSON-able: the notifier they use is not
a parameter but a context (:func:`using`), so no surface can expose it.
"""

from __future__ import annotations

import contextlib
import contextvars
import itertools
import json
import re
import secrets as _secrets
import sys
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any, Iterator

from notices.base import Notifier
from notices.claude_code import notice_from_hook
from notices.channels import plugins as _plugins
from notices.demote import REPLACED
from notices.model import ORPHANED, WITHDRAWING, Notice, Receipt, aware, now_utc

_RELATIVE = re.compile(r"^\+?(\d+)\s*([smhdw])$")
#: How many earlier reports of one kind ``hook`` keeps trying to withdraw.
MAX_STUCK = 3
_UNIT = {"s": "seconds", "m": "minutes", "h": "hours", "d": "days", "w": "weeks"}


def parse_time(text: str | None, *, now: datetime | None = None) -> datetime | None:
    """An aware datetime from ISO 8601 (naive is local time) or a relative ``10m``/``2h``/``1d``."""
    if text is None or text == "":
        return None
    m = _RELATIVE.match(text.strip())
    if m:
        return (now or now_utc()) + timedelta(**{_UNIT[m.group(2)]: int(m.group(1))})
    try:
        return aware(text)
    except ValueError as e:
        raise ValueError(
            f"cannot read the time {text!r}: use ISO 8601 or a span like 10m, 2h, 1d"
        ) from e


def _split(text: str | list | None) -> list[str] | None:
    if text is None or text == "":
        return None
    if isinstance(text, (list, tuple)):
        return [p for t in text for p in _split(t) or []]
    return [p.strip() for p in str(text).split(",") if p.strip()]


_NOTIFIER: contextvars.ContextVar[Notifier | None] = contextvars.ContextVar(
    "notices_notifier", default=None
)


@contextlib.contextmanager
def using(notifier: Notifier) -> Iterator[Notifier]:
    """Within this block, the tools use ``notifier`` (tests, hosts with their own settings)."""
    token = _NOTIFIER.set(notifier)
    try:
        yield notifier
    finally:
        _NOTIFIER.reset(token)


def _nf() -> Notifier:
    return _NOTIFIER.get() or Notifier()


def _new_id() -> str:
    return f"n-{_secrets.token_hex(5)}"


def send(
    title: str,
    *,
    id: str | None = None,
    description: str = "",
    at: str | None = None,
    due: str | None = None,
    urgency: str = "normal",
    kind: str | None = None,
    project: str | None = None,
    tags: str | None = None,
    url: str | None = None,
    channel: str | None = None,
    reminder: bool = False,
    reveal: bool = False,
    redacted_title: str | None = None,
    redacted_text: str | None = None,
    redacted_url: str | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Send a notice (or schedule it with ``at``). Same ``id`` again: no-op, or an update.

    ``channel``: comma-separated channel names; omitted, the routing rules choose.
    ``reminder``: add Done / Snooze buttons. ``reveal``: let a public relay show the title.
    ``redacted_title``: the title a public relay shows instead (published as it is);
    ``redacted_text`` and ``redacted_url`` its text and the link a tap opens (as they are).
    """
    nf = _nf()
    notice = (Notice.reminder if reminder else Notice)(
        id=id or _new_id(),
        title=title,
        description=description,
        at=parse_time(at),
        due=parse_time(due),
        urgency=urgency,
        kind=kind,
        project=project,
        tags=tuple(_split(tags) or ()),
        url=url,
        reveal=reveal,
        redacted_title=redacted_title or None,
        redacted_text=redacted_text or None,
        redacted_url=redacted_url or None,
    )
    result = nf.send(notice, channels=_split(channel), dry_run=dry_run)
    if dry_run:
        return {"id": notice.id, "plan": result}
    return {"id": notice.id, "receipts": [r.to_dict() for r in result]}


def retract(
    id: str, *, reason: str = "done", channel: str | None = None
) -> dict[str, Any]:
    """Withdraw every live copy of notice ``id`` (``reason``: done, cancel, snoozed)."""
    nf = _nf()
    return {
        "id": id,
        "receipts": [
            r.to_dict() for r in nf.retract(id, reason=reason, channels=_split(channel))
        ],
    }


def poll() -> dict[str, Any]:
    """New Done / Snooze / dismissed events from the reply inbox and readable channels."""
    nf = _nf()
    events = nf.poll()
    return {"events": [e.to_dict() for e in events], "errors": nf.errors}


def tick() -> dict[str, Any]:
    """Send what was held back and is now due. Run it every minute (a whenthen job)."""
    nf = _nf()
    sent = nf.tick()
    return {"sent": [r.to_dict() for r in sent], "errors": nf.errors}


def digest(to: str, *, channel: str = "digest") -> dict[str, Any]:
    """Send what the ``digest`` channel collected as one notice on ``to``. Run it daily."""
    from notices.channels.digest import send_digest

    receipts = send_digest(_nf(), to, channel=channel)
    return {"receipts": [r.to_dict() for r in receipts]}


def status(id: str) -> dict[str, Any]:
    """A notice and its copies on every channel."""
    nf = _nf()
    return nf.status(id)


def channels() -> dict[str, Any]:
    """The configured channels with their plugin, capabilities and setup check, and every plugin."""
    nf = _nf()
    configured = {}
    for name in sorted(set(nf.settings["channels"]) | set(nf.settings["default"])):
        try:
            ch = nf.channel(name)
            configured[name] = {
                "plugin": ch.plugin,
                "capabilities": ch.capabilities.to_dict(),
                "check": ch.check(),
            }
        except Exception as e:
            configured[name] = {"error": f"{type(e).__name__}: {e}"}
    return {
        "configured": configured,
        "plugins": sorted(_plugins()),
        "inbox": nf.inbox is not None,
    }


def route(
    title: str = "routing test",
    *,
    kind: str | None = None,
    project: str | None = None,
    urgency: str = "normal",
    tags: str | None = None,
    url: str | None = None,
    reminder: bool = False,
) -> dict[str, Any]:
    """Which channels (and, when settings use tiers, which tier) a notice like this gets."""
    nf = _nf()
    notice = (Notice.reminder if reminder else Notice)(
        id="route-test",
        title=title,
        urgency=urgency,
        tags=tuple(_split(tags) or ()),
        url=url,
        project=project,
        # left out when not given, so a reminder previews with its own default kind
        **({} if kind is None else {"kind": kind}),
    )
    out: dict[str, Any] = {"channels": nf.route(notice)}
    s = nf.settings
    if s["tiers"] or any("tier" in r.get("match", {}) for r in s["routes"]):
        out["tier"] = nf.tier(notice)
    return out


def hook(payload: str | None = None) -> dict[str, Any]:
    """Send what a Claude Code ``Notification`` hook reports (JSON on stdin, or ``payload``)."""
    data = json.loads(payload if payload is not None else sys.stdin.read())
    if not isinstance(data, dict):
        raise ValueError("a hook payload is a JSON object")
    notice = notice_from_hook(data)
    if notice is None:
        return {"id": None, "receipts": []}
    nf = _nf()
    # The runtime reports each event once, so each report is a new one, even when it reads
    # like the last: withdraw that one, or nothing would be sent.
    with nf.ledger.lock():
        notice = replace(notice, id=_free_id(nf, notice.id))
        return {"id": notice.id, "receipts": [r.to_dict() for r in nf.send(notice)]}


def _free_id(nf: Notifier, id: str) -> str:
    """Withdraw what earlier reports left under ``id`` (or ``id:2``, ``id:3``, ...), and
    return the first of these ids with no copy still out.

    A copy that cannot be withdrawn keeps its id, and ``tick`` tries again: under that id
    the new report would be ranked at the old one's time, or not sent at all. Past
    :data:`MAX_STUCK` of them the oldest is given up, so a channel that never withdraws
    does not fill the ledger.
    """
    earlier = re.compile(rf"{re.escape(id)}(?::(\d+))?")
    stuck = {}
    for known in nf.ledger.ids():
        if not (found := earlier.fullmatch(known)):
            continue
        if any(r.live and r.status != WITHDRAWING for r in _copies(nf, known)):
            nf.retract(known, reason=REPLACED)
        if left := [r for r in _copies(nf, known) if r.status == WITHDRAWING]:
            stuck[int(found[1] or 1)] = (known, left)
    by_age = sorted(stuck, key=lambda n: min(r.at or "" for r in stuck[n][1]))
    for n in by_age[: max(0, len(stuck) - MAX_STUCK)]:
        known, left = stuck.pop(n)
        note = f"given up: it could not be withdrawn ({left[0].error})"
        gone = {r.channel: replace(r, status=ORPHANED, notes=(note,)) for r in left}
        nf.ledger.record(nf.ledger.notice(known), gone)
    n = next(n for n in itertools.count(1) if n not in stuck)
    return id if n == 1 else f"{id}:{n}"


def _copies(nf: Notifier, id: str) -> list[Receipt]:
    return list(nf.ledger.receipts(id).values())


_dispatch_funcs = [send, retract, poll, tick, status, channels, route, digest, hook]

__all__ = ["parse_time", "using"] + [f.__name__ for f in _dispatch_funcs]
