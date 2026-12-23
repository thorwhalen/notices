"""ntfy: push notifications to a phone through an ntfy server (ntfy.sh or self-hosted).

The best "send and tap" channel: priorities, up to three action buttons, server-side
scheduling, and update / retract by *sequence id*. The notice id is turned into an
ntfy-safe sequence id (:func:`sequence_id`), so :meth:`NtfyChannel.update` and
:meth:`NtfyChannel.retract` address the same message the first send created.

Settings (all keyword arguments, all optional):

- ``topic``: a secret reference (see :mod:`notices.secrets`), default ``env:NTFY_TOPIC``.
  A topic on a public server is a shared secret: anyone who knows it can read it. It is
  resolved when sending, never when constructing.
- ``server``: default ``$NTFY_URL``, else ``https://ntfy.sh``. It may be under a sub-path
  (``https://host.example/ntfy``).
- ``token``: a secret reference for an access token, sent as a Bearer token. It is the one
  way to give a token: with ntfy's ``?auth=`` in ``server`` a message cannot be withdrawn.
- ``exposure``: ``public`` (default: the facade redacts unless ``Notice.reveal``) or
  ``private`` for a self-hosted server only you can read.
- ``reliable_retract``: set ``True`` only when you have verified that on your server a
  DELETE stops a scheduled message. Measured on ntfy.sh on 2026-11-19: the DELETE is
  acknowledged but the scheduled original is delivered anyway.
- ``opener``: the test seam passed to :func:`notices.channels.base.http`.

Limits, declared in :attr:`NtfyChannel.capabilities` rather than hidden:

- scheduling reaches at most 3 days ahead (the server default); the facade defers
  anything further and sends it from ``tick``;
- retracting a *scheduled* message is not reliable on ntfy.sh (see above);
- whether the iOS app honours update, clear, delete and every action type is unverified.

Reference: ``docs/research/2026-12-05-channel-affordances.md`` section 1, and
https://docs.ntfy.sh/publish/.
"""

from __future__ import annotations

import hashlib
import json
from datetime import timedelta
from typing import Any, Mapping
from urllib.parse import urlsplit

from notices.channels.base import Channel, http, no_links
from notices.model import Capabilities, Notice, Receipt, URGENCIES
from notices.secrets import MissingSecret, resolve

DFLT_TOPIC_REF = "env:NTFY_TOPIC"
DFLT_SERVER = "https://ntfy.sh"
#: The environment variable that names the ntfy server where settings name none.
SERVER_ENV = "NTFY_URL"
DFLT_EXPOSURE = "public"
#: ntfy.sh's server-side maximum delay is 3 days; stay a little inside it.
SCHEDULE_HORIZON = timedelta(days=3) - timedelta(minutes=5)
MAX_ACTIONS = 3
#: The ``value`` of a ``view`` action whose tap also dismisses the notification. A reply
#: button always does.
CLEAR = "clear"
#: ntfy's priority levels, one to one with :data:`notices.model.URGENCIES`.
PRIORITY = dict(zip(URGENCIES, (1, 2, 3, 4, 5)))
SEQUENCE_PREFIX = "n"
_HASH_LEN = 20
#: ntfy refuses a delay shorter than this; anything closer is sent now.
MIN_DELAY = timedelta(seconds=10)
#: The features always declared; ``reliable_retract`` is added by the setting.
BASE_FEATURES = ("schedule", "update", "retract", "actions", "urgency")


def ntfy_server(server: str | None = None) -> str:
    """``server`` as given, else ``$NTFY_URL``, else ``https://ntfy.sh``; no trailing slash.

    The one place that decides which server a channel and the reply inbox talk to. Which
    server is *private* is not decided here: ``exposure`` stays ``public`` (the facade
    redacts) until the settings say ``private``, because guessing wrong reveals text.

    >>> ntfy_server("https://ntfy.example/")
    'https://ntfy.example'

    A setting wins over ``$NTFY_URL``; a value without ``http://`` or ``https://`` is refused.
    """
    import os

    chosen = (
        str(server or "").strip()
        or os.environ.get(SERVER_ENV, "").strip()
        or DFLT_SERVER
    )
    scheme, _, rest = chosen.partition("://")
    if scheme.lower() not in ("http", "https") or not rest.strip("/"):
        raise ValueError(
            f"the ntfy server {chosen!r} needs a scheme and a host (https://...); "
            f"set the channel's server or ${SERVER_ENV}"
        )
    return chosen.rstrip("/")


def _publish_url(server: str) -> str:
    """Where a JSON message is published: the server's root.

    A server under a sub-path needs the slash that ends its root: a reverse proxy that
    serves ``/ntfy/*`` does not match ``/ntfy``, so the message would be lost.

    >>> _publish_url("https://host.example/ntfy"), _publish_url("https://ntfy.sh")
    ('https://host.example/ntfy/', 'https://ntfy.sh')
    """
    parts = urlsplit(server)
    if not parts.path:
        return server
    return parts._replace(path=parts.path.rstrip("/") + "/").geturl()


def sequence_id(notice_id: str) -> str:
    """An ntfy-safe sequence id for a notice id: a hash, so the id never shows on the relay.

    >>> sid = sequence_id("owner/repo#12")
    >>> sid.startswith("n") and len(sid) == 21 and sid.isalnum()
    True
    >>> sequence_id("a b/c") != sequence_id("a_b/c")
    True
    """
    return SEQUENCE_PREFIX + hashlib.sha256(notice_id.encode()).hexdigest()[:_HASH_LEN]


def _action_json(action, url: str) -> dict[str, Any]:
    if action.kind == "view":
        clear = {"clear": True} if action.value == CLEAR else {}
        return {"action": "view", "label": action.label, "url": url, **clear}
    return {
        "action": "http",
        "label": action.label,
        "url": url,
        "method": "GET",
        "clear": True,
    }


class NtfyChannel(Channel):
    """Publish notices to an ntfy topic; see the module docstring for settings and limits."""

    plugin = "ntfy"
    real = True

    def __init__(
        self,
        name: str | None = None,
        *,
        topic: str = DFLT_TOPIC_REF,
        server: str | None = None,
        token: str | None = None,
        exposure: str = DFLT_EXPOSURE,
        reliable_retract: bool = False,
        opener=None,
        **settings: Any,
    ):
        super().__init__(
            name,
            topic=topic,
            server=ntfy_server(server),
            token=token,
            exposure=exposure,
            reliable_retract=reliable_retract,
            **settings,
        )
        self._opener = opener
        features = set(BASE_FEATURES) | (
            {"reliable_retract"} if reliable_retract else set()
        )
        self.capabilities = Capabilities(
            features=features,
            horizon=SCHEDULE_HORIZON,
            min_lead=MIN_DELAY,
            exposure=exposure,
            max_actions=MAX_ACTIONS,
        )

    # --- settings, resolved lazily ---------------------------------------------------
    @property
    def _server(self) -> str:
        return str(self.settings["server"]).rstrip("/")

    def _topic(self) -> str:
        ref = self.settings["topic"]
        try:
            return resolve(ref, what="ntfy topic")
        except MissingSecret as e:
            hint = (
                f" Set the environment variable {ref[4:]}."
                if str(ref).startswith("env:")
                else ""
            )
            raise MissingSecret(f"{e}.{hint}") from e

    def _headers(self, *, json_body: bool = False) -> dict[str, str]:
        headers = {"Content-Type": "application/json"} if json_body else {}
        token = resolve(self.settings.get("token"), required=False, what="ntfy token")
        if token:
            headers["Authorization"] = f"Bearer {token}"
        return headers

    def _request(
        self, method: str, url: str, *, body: Mapping | None = None
    ) -> dict[str, Any]:
        data = None if body is None else json.dumps(body).encode()
        _, raw = http(
            method,
            url,
            data=data,
            headers=self._headers(json_body=body is not None),
            opener=self._opener,
        )
        try:
            return json.loads(raw) if raw else {}
        except ValueError:
            return {"body": raw.decode(errors="replace")}

    # --- translation -----------------------------------------------------------------
    def _payload(self, notice: Notice, buttons, at) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "topic": self._topic(),
            "title": notice.title,
            "message": notice.description or notice.title,
            "priority": PRIORITY[notice.urgency],
            "tags": [*notice.tags, *([notice.kind] if notice.kind else [])],
            "sequence_id": sequence_id(notice.id),
        }
        if notice.url:
            payload["click"] = notice.url
        if buttons:
            payload["actions"] = [_action_json(a, url) for a, url in buttons]
        if at is not None:
            payload["delay"] = str(int(at.timestamp()))
        return payload

    def _publish(self, notice: Notice, at, links) -> Receipt:
        buttons, notes = self.action_buttons(notice, links, limit=MAX_ACTIONS)
        raw = self._request(
            "POST",
            _publish_url(self._server),
            body=self._payload(notice, buttons, at),
        )
        return self.receipt(notice, handle=sequence_id(notice.id), notes=notes, raw=raw)

    # --- the operations --------------------------------------------------------------
    def send(self, notice: Notice, *, at=None, links=no_links) -> Receipt:
        """Publish now, or with a ``delay`` timestamp when ``at`` is given."""
        return self._publish(notice, at, links)

    def update(
        self, receipt: Receipt, notice: Notice, *, at=None, links=no_links
    ) -> Receipt:
        """Publish again under the same sequence id, which replaces the message."""
        return self._publish(notice, at, links)

    def retract(self, receipt: Receipt, *, reason: str = "done") -> Receipt:
        """``DELETE /<topic>/<sequence_id>``; ``reason`` is ignored by ntfy."""
        handle = receipt.handle or sequence_id(receipt.notice_id)
        self._request("DELETE", f"{self._server}/{self._topic()}/{handle}")
        return receipt

    def check(self) -> dict[str, Any]:
        """Whether the topic resolves. Never sends and never raises."""
        try:
            self._topic()
        except MissingSecret as e:
            return {"ok": False, "detail": str(e)}
        return {"ok": True, "detail": f"topic resolves; server {self._server}"}
