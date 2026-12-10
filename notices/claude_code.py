"""Claude Code's ``Notification`` hook as a sensor: its payload becomes a notice.

The runtime reports one kind of event with no importance, so the routing decides: the
payload's ``notification_type`` becomes the notice's ``kind`` (``permission-prompt``,
``idle-prompt``), which ``[[tiers]]`` and ``[[routes]]`` match on. One id per session and
kind: a repeat of an unchanged quiet notification sends nothing, while each blocking one
(a new request, however alike) replaces the copy before it.

In the runtime's settings, with its own terminal notification turned off::

    {"hooks": {"Notification": [{"hooks": [{"type": "command", "command": "notices hook"}]}]}}
"""

from __future__ import annotations

from pathlib import PurePosixPath, PureWindowsPath
from typing import Any, Mapping

from notices.model import Notice

#: What a blocked session waits for: only these are sent with a reply button and high urgency.
BLOCKING = ("permission-prompt", "elicitation-dialog")
_QUIET_URGENCY = "low"


def _folder(cwd: str) -> str | None:
    path = PureWindowsPath(cwd) if "\\" in cwd else PurePosixPath(cwd)
    return path.name or None


def notice_from_hook(payload: Mapping[str, Any]) -> Notice | None:
    """The notice for a ``Notification`` hook payload; None for any other event.

    >>> n = notice_from_hook({"hook_event_name": "Notification", "session_id": "s1",
    ...     "notification_type": "permission_prompt", "message": "Allow Bash?", "cwd": "/a/app"})
    >>> n.id, n.kind, n.project, n.urgency
    ('claude-code:s1:permission-prompt', 'permission-prompt', 'app', 'high')
    >>> notice_from_hook({"hook_event_name": "Stop"}) is None
    True
    """
    if payload.get("hook_event_name") != "Notification":
        return None
    kind = str(payload.get("notification_type") or "notification").replace("_", "-")
    project = _folder(str(payload.get("cwd") or ""))
    message = str(payload.get("message") or "").strip()
    blocking = kind in BLOCKING
    make = Notice.reminder if blocking else Notice
    return make(
        f"claude-code:{payload.get('session_id') or 'unknown'}:{kind}",
        f"{project}: waiting for you" if blocking and project else message or kind,
        description=message,
        kind=kind,
        project=project,
        urgency="high" if blocking else _QUIET_URGENCY,
    )
