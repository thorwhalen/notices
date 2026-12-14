"""The reply inbox: how a tap in any channel comes back, with no server of our own.

A button needs somewhere to report to. Instead of a public HTTPS endpoint, the facade uses
one private ntfy topic as an inbox. Every action button is a link that *publishes* a short
line to that topic (``GET https://ntfy.sh/<topic>/publish?message=...`` publishes, which
was checked on ntfy.sh on 2026-12-05), and :meth:`NtfyInbox.poll` reads the topic back
with ``?poll=1&since=<cursor>``. ntfy's own ``http`` action buttons send the same request,
and a Slack URL button opens the same link, so every channel shares one way back.

The line is ``notices <kind> <ref> [value]``, where ``ref`` is the notice's reply token,
an opaque random string the facade keeps in its ledger: the notice id never travels, and
the facade drops any line whose token, action or copy it does not recognise. So knowing
the topic is not enough to close an arbitrary notice; a holder of the topic and of one
notice's link can still act on that notice. Keep the topic out of public places and do
not reuse the topic the pushes go to (on a public relay, the push carries the links).

An inbox is any object with ``link(ref, kind, value) -> url`` and
``poll(cursor) -> (events, cursor)``, where each event's ``subject`` is the ref;
:class:`NtfyInbox` is the default.
"""

from __future__ import annotations

import json
import urllib.parse
from typing import Any, Callable

from notices.channels.base import http
from notices.channels.ntfy import ntfy_server
from notices.model import Event
from notices.secrets import resolve

MARK = "notices"
DFLT_SERVER = "https://ntfy.sh"


def encode(kind: str, ref: str, value: str | None = None) -> str:
    if any(c.isspace() for c in ref) or (value and any(c.isspace() for c in value)):
        raise ValueError(
            f"a reply ref or value cannot contain whitespace: {ref!r} {value!r}"
        )
    return " ".join(p for p in (MARK, kind, ref, value) if p)


def decode(line: str) -> tuple[str, str, str | None] | None:
    """``(kind, ref, value)`` from an inbox line, or None if it is not ours."""
    parts = line.strip().split(" ", 3)
    if len(parts) < 3 or parts[0] != MARK:
        return None
    return parts[1], parts[2], parts[3] if len(parts) > 3 else None


class NtfyInbox:
    """An ntfy topic used as the reply inbox. ``topic`` is a secret reference."""

    real = True  # reads a real service: the facade does not poll it under a test run

    def __init__(
        self,
        topic: str,
        *,
        server: str | None = None,
        token: str | None = None,
        opener: Callable | None = None,
    ):
        self._topic_ref, self.server, self._token_ref = (
            topic,
            ntfy_server(server),
            token,
        )
        self._opener = opener

    @property
    def topic(self) -> str:
        return resolve(self._topic_ref, what="the reply inbox topic")

    def _headers(self) -> dict[str, str]:
        token = resolve(self._token_ref, required=False) if self._token_ref else None
        return {"Authorization": f"Bearer {token}"} if token else {}

    def link(self, ref: str, kind: str, value: str | None = None) -> str:
        query = urllib.parse.urlencode(
            {"message": encode(kind, ref, value), "title": MARK}
        )
        return f"{self.server}/{self.topic}/publish?{query}"

    def poll(self, cursor: str | None = None) -> tuple[list[Event], str | None]:
        since = cursor or "all"
        url = (
            f"{self.server}/{self.topic}/json?poll=1&since={urllib.parse.quote(since)}"
        )
        _, body = http("GET", url, headers=self._headers(), opener=self._opener)
        events, last = [], cursor
        for line in body.decode().splitlines():
            if not line.strip():
                continue
            msg: dict[str, Any] = json.loads(line)
            if msg.get("event") != "message":
                continue
            last = msg["id"]
            parsed = decode(msg.get("message", ""))
            if parsed is None:
                continue
            kind, ref, value = parsed
            from datetime import datetime, timezone

            events.append(
                Event(
                    id=msg["id"],
                    source=f"ntfy-inbox:{self.server}",
                    type=kind,
                    subject=ref,
                    time=datetime.fromtimestamp(msg["time"], timezone.utc).isoformat(),
                    data={} if value is None else {"value": value},
                )
            )
        return events, last
