"""Slack channel: a message in a channel or a DM, with link buttons, via the Web API.

Setup for one person (about five minutes):

1. Create a Slack app in your workspace (api.slack.com/apps, "From scratch").
2. Under *OAuth & Permissions* add the bot scopes ``chat:write`` and ``im:write``
   (``im:write`` is only needed to open a DM from a user id).
3. Install the app to the workspace and copy the *Bot User OAuth Token* (``xoxb-...``).
4. Keep the token where :mod:`notices.secrets` can find it, e.g. ``export SLACK_BOT_TOKEN=...``
   or ``token = "keychain:slack-bot-token"`` in the channel settings.
5. Set ``to`` to a channel id (``C...``; invite the bot to that channel first) or to your
   own member id (``U...``), which is opened as a DM with the bot.

Settings: ``token`` (secret reference, default ``env:SLACK_BOT_TOKEN``), ``to`` (required),
``opener`` (test seam for the HTTP transport).

Buttons are URL buttons: tapping one opens the reply link (and so puts an event in the
reply inbox), with no public endpoint and no Socket Mode. Slack answers HTTP 200 with
``{"ok": false, "error": ...}`` on failure; that is raised as ``RuntimeError`` so the
facade records a failed receipt.

A handle is ``"<channel>:<ts>"`` for a posted message and ``"<channel>:sched:<id>"`` for a
message Slack is holding (``chat.scheduleMessage``, up to 120 days ahead). Scheduled
messages carry no ``metadata`` because Slack does not post them if they do. Slack does not say
which message a scheduled one became, so once posted it can be neither edited nor deleted:
withdrawing it is noted as impossible, and a change is posted as a new message.
"""

from __future__ import annotations

import json
import re
from dataclasses import replace
from datetime import timedelta
from typing import Any
from urllib.parse import quote

from notices import secrets
from notices.channels.base import Channel, CopyGone, LinkMaker, http, no_links
from notices.model import Capabilities, Notice, Receipt

API = "https://slack.com/api/"
DFLT_TOKEN_REF = "env:SLACK_BOT_TOKEN"
HORIZON = timedelta(days=120)
MAX_ACTIONS = 5
SECTION_MAX = 3000  # Slack's limit for the text of one section block
BUTTON_LABEL_MAX = 75  # Slack's limit for plain_text button labels
SCHEDULED_TAG = "sched"
METADATA_EVENT_TYPE = "notices_notice"
#: Urgency levels that get a marker; none of them pings anyone.
URGENCY_PREFIX = {"high": ":exclamation: ", "urgent": ":rotating_light: "}
DONE_MARK = ":white_check_mark:"


def _escape(text: str) -> str:
    """Slack mrkdwn escaping: ``&``, ``<``, ``>`` only (so no accidental ``<!channel>``)."""
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _link(url: str) -> str | None:
    """``url`` fit for the inside of ``<url|label>``, or ``None`` if it is not a web link.

    >>> _link("https://x.example/a|b> <!channel")
    'https://x.example/a%7Cb%3E%20%3C!channel'
    >>> _link("!channel") is None
    True
    """
    if not url.lower().startswith(("https://", "http://")):
        return None
    return "".join(quote(c, safe="") if c in "<>|" or c.isspace() else c for c in url)


def _encode_handle(
    channel: str, ts: str | None = None, scheduled_id: str | None = None
) -> str:
    return (
        f"{channel}:{SCHEDULED_TAG}:{scheduled_id}"
        if scheduled_id
        else f"{channel}:{ts}"
    )


def _decode_handle(handle: str) -> tuple[str, str, bool]:
    """``(channel, ts_or_scheduled_id, is_scheduled)``.

    >>> _decode_handle("C1:1700000000.000100")
    ('C1', '1700000000.000100', False)
    >>> _decode_handle("C1:sched:Q9")
    ('C1', 'Q9', True)
    """
    channel, _, rest = handle.partition(":")
    if rest.startswith(SCHEDULED_TAG + ":"):
        return channel, rest[len(SCHEDULED_TAG) + 1 :], True
    return channel, rest, False


#: Slack allows 50 blocks in a message: the text's sections plus the one row of buttons.
MAX_SECTIONS = 49
#: The most characters sent in blocks: Slack has refused blocks that together held about
#: 13,000 (``msg_blocks_too_long``), a number its documentation does not give. A longer text
#: goes out as plain text, or is cut here when the message has buttons, which need blocks.
BLOCKS_TEXT_MAX = 12_000
#: Slack cuts a plain text longer than this.
PLAIN_TEXT_MAX = 40_000
TEXT_CUT = "text cut: longer than a Slack message holds"
_ENTITY_TAIL = re.compile(r"&[a-z]{0,4}$")


def _sections(text: str) -> list[str]:
    """``text`` (already escaped) in pieces of at most ``SECTION_MAX`` characters, cut at a
    line end or a space where there is one, and never inside an ``&amp;``-style entity.

    >>> [len(p) for p in _sections("a" * 2995 + " &amp;" + "b" * 10)]
    [2995, 16]
    """
    pieces = []
    while len(text) > SECTION_MAX:
        cut = max(text.rfind("\n", 0, SECTION_MAX), text.rfind(" ", 0, SECTION_MAX))
        if cut <= 0:
            cut = SECTION_MAX
            tail = _ENTITY_TAIL.search(text[:cut])
            if tail:
                cut = tail.start()
        pieces.append(text[:cut])
        text = text[cut:]
    return [piece for piece in [*pieces, text] if piece.strip()]


def _text_blocks(text: str) -> tuple[list[dict], list[str]]:
    """``text`` as section blocks, and a note when it is longer than blocks may hold."""
    chunks, notes, total = [], [], 0
    for chunk in _sections(text):
        total += len(chunk)
        if total > BLOCKS_TEXT_MAX or len(chunks) == MAX_SECTIONS:
            notes = [TEXT_CUT]
            break
        chunks.append(chunk)
    return [
        {"type": "section", "text": {"type": "mrkdwn", "text": chunk}}
        for chunk in chunks
    ], notes


#: The answers that mean the message is not there (any more): a held one was posted already,
#: is about to be (within a minute) or was cancelled; a posted one was deleted.
_GONE = frozenset({"invalid_scheduled_message_id", "message_not_found"})
_ALREADY_POSTED = (
    "slack cannot withdraw a message it held once it is posted; if it was, it stays"
)


class _SlackError(RuntimeError):
    """An ``{"ok": false}`` answer; ``code`` is Slack's own word for it."""

    def __init__(self, method: str, code: str):
        super().__init__(f"slack {method}: {code}")
        self.code = code


class SlackChannel(Channel):
    """Posts, edits, schedules and withdraws Slack messages for one person."""

    plugin = "slack"
    real = True
    capabilities = Capabilities(
        features=frozenset(
            {"schedule", "update", "retract", "reliable_retract", "actions", "urgency"}
        ),
        horizon=HORIZON,
        exposure="private",
        max_actions=MAX_ACTIONS,
    )

    def __init__(self, name: str | None = None, **settings: Any):
        super().__init__(name, **settings)
        self._dm_cache: dict[str, str] = {}

    # --- transport ---------------------------------------------------------------------
    def _token(self) -> str:
        return secrets.resolve(
            self.settings.get("token", DFLT_TOKEN_REF), what="Slack bot token"
        )

    def _call(self, method: str, **payload: Any) -> dict[str, Any]:
        _, body = http(
            "POST",
            API + method,
            data=json.dumps(payload).encode(),
            headers={
                "Authorization": f"Bearer {self._token()}",
                "Content-Type": "application/json; charset=utf-8",
            },
            opener=self.settings.get("opener"),
        )
        result = json.loads(body or b"{}")
        if not result.get("ok"):
            raise _SlackError(method, result.get("error", "unknown error"))
        return result

    def _call_unless_gone(self, method: str, **payload: Any) -> dict[str, Any] | None:
        """:meth:`_call`, or ``None`` when the message it is about is not there."""
        try:
            return self._call(method, **payload)
        except _SlackError as e:
            if e.code not in _GONE:
                raise
            return None

    def _target(self) -> str:
        to = self.settings.get("to")
        if not to:
            raise ValueError("slack: set `to` (a channel id, or your member id U...)")
        if to.startswith("U") or to.startswith("W"):
            if to not in self._dm_cache:
                self._dm_cache[to] = self._call("conversations.open", users=to)[
                    "channel"
                ]["id"]
            return self._dm_cache[to]
        return to

    # --- rendering ---------------------------------------------------------------------
    def _render(
        self, notice: Notice, links: LinkMaker
    ) -> tuple[str, list[dict], list[str]]:
        """``(fallback_text, blocks, notes)`` for a notice; no blocks when it is too long
        for them, and the text then says it all."""
        title, text, buttons, notes = self._parts(notice, links)
        if not buttons and len(text) > BLOCKS_TEXT_MAX:
            cut = [TEXT_CUT] if len(text) > PLAIN_TEXT_MAX else []
            return text, [], notes + cut
        blocks, cut = _text_blocks(text)
        return title, blocks + buttons, notes + cut

    def _parts(
        self, notice: Notice, links: LinkMaker
    ) -> tuple[str, str, list[dict], list[str]]:
        """``(title, text, button_blocks, notes)``: the notice in Slack's markup, uncut."""
        prefix = URGENCY_PREFIX.get(notice.urgency, "")
        lines = [f"{prefix}*{_escape(notice.title)}*"]
        if notice.description:
            lines.append(_escape(notice.description))
        if notice.due:
            lines.append(f"Due {notice.due.strftime('%a %d %b %H:%M')}")
        link = _link(notice.url) if notice.url else None
        if link:
            lines.append(f"<{link}|Open>")
        blocks: list[dict] = []
        buttons, notes = self.action_buttons(notice, links, limit=MAX_ACTIONS)
        web = [
            (a, u)
            for a, u in buttons
            if str(u).lower().startswith(("https://", "http://"))
        ]
        if len(web) < len(buttons):
            notes.append("a button left out: not an http(s) link")
        buttons = web
        if buttons:
            blocks.append(
                {
                    "type": "actions",
                    "elements": [
                        {
                            "type": "button",
                            "text": {
                                "type": "plain_text",
                                "text": action.label[:BUTTON_LABEL_MAX],
                            },
                            "url": url,
                            "action_id": f"notices_{action.kind}_{i}",
                        }
                        for i, (action, url) in enumerate(buttons)
                    ],
                }
            )
        if notice.url and not link:
            notes.append("url left out: not an http(s) link")
        return f"{prefix}{_escape(notice.title)}", "\n".join(lines), blocks, notes

    # --- operations --------------------------------------------------------------------
    def send(self, notice: Notice, *, at=None, links: LinkMaker = no_links) -> Receipt:
        text, blocks, notes = self._render(notice, links)
        channel = self._target()
        if at is not None:
            got = self._call(
                "chat.scheduleMessage",
                channel=channel,
                post_at=int(at.timestamp()),
                text=text,
                blocks=blocks,
            )
            handle = _encode_handle(channel, scheduled_id=got["scheduled_message_id"])
        else:
            got = self._call(
                "chat.postMessage",
                channel=channel,
                text=text,
                blocks=blocks,
                metadata={
                    "event_type": METADATA_EVENT_TYPE,
                    "event_payload": {"notice_id": notice.id},
                },
            )
            handle = _encode_handle(got.get("channel", channel), ts=got["ts"])
        return self.receipt(
            notice, handle=handle, notes=notes, raw={**got, "title": notice.title}
        )

    def update(
        self, receipt: Receipt, notice: Notice, *, at=None, links: LinkMaker = no_links
    ) -> Receipt:
        channel, ident, scheduled = _decode_handle(receipt.handle or "")
        if scheduled:
            cancelled = self._call_unless_gone(
                "chat.deleteScheduledMessage",
                channel=channel,
                scheduled_message_id=ident,
            )
            new = self.send(notice, at=at, links=links)
            if cancelled is None:
                new = replace(new, notes=(*new.notes, _ALREADY_POSTED))
            return new
        text, blocks, notes = self._render(notice, links)
        got = self._call_unless_gone(
            "chat.update", channel=channel, ts=ident, text=text, blocks=blocks
        )
        if got is None:
            raise CopyGone("the message was deleted in Slack")
        return self.receipt(
            notice,
            handle=receipt.handle,
            notes=notes,
            raw={**got, "title": notice.title},
        )

    def retract(self, receipt: Receipt, *, reason: str = "done") -> Receipt:
        channel, ident, scheduled = _decode_handle(receipt.handle or "")
        if scheduled:
            cancelled = self._call_unless_gone(
                "chat.deleteScheduledMessage",
                channel=channel,
                scheduled_message_id=ident,
            )
            if cancelled is None:
                return replace(receipt, notes=(_ALREADY_POSTED,))
        elif reason == "done":
            title = self._title_of(receipt)
            text = f"{DONE_MARK} Done: ~{_escape(title)}~"
            self._call_unless_gone(
                "chat.update",
                channel=channel,
                ts=ident,
                text=text,
                blocks=[{"type": "section", "text": {"type": "mrkdwn", "text": text}}],
            )
        else:
            self._call_unless_gone("chat.delete", channel=channel, ts=ident)
        return receipt

    def _title_of(self, receipt: Receipt) -> str:
        """The title to strike through: kept in ``raw`` by us when known, else the notice id."""
        return str(receipt.raw.get("title") or receipt.notice_id)

    def check(self) -> dict[str, Any]:
        try:
            self._token()
        except secrets.MissingSecret as e:
            return {"ok": False, "detail": str(e)}
        if not self.settings.get("to"):
            return {"ok": False, "detail": "set `to` (a channel id or your member id)"}
        return {"ok": True, "detail": "token found (not tested against Slack)"}
