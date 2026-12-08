"""Slack incoming webhook: post a message with nothing but the webhook URL.

Setup: in Slack, add an *Incoming Webhook* to a channel and keep its URL where
:mod:`notices.secrets` can find it (default: ``export SLACK_WEBHOOK_URL=...``).

Settings: ``url`` (secret reference, default ``env:SLACK_WEBHOOK_URL``), ``opener`` (test
seam for the HTTP transport).

A webhook can only post: no schedule, update or withdrawal (use the ``slack`` channel and a
bot token for those). So a changed notice is posted again, and withdrawing one leaves the
message in Slack. The URL is itself the credential, so it is only ever sent to Slack's
webhook host and never appears in an error or a receipt.
"""

from __future__ import annotations

import json
import re
from typing import Any

from notices import secrets
from notices.channels.base import Channel, HttpError, LinkMaker, http, no_links
from notices.channels.slack import MAX_ACTIONS, SlackChannel
from notices.model import Capabilities, Notice, Receipt

WEBHOOK_PREFIX = "https://hooks.slack.com/"
DFLT_URL_REF = "env:SLACK_WEBHOOK_URL"
SECTION_MAX = 3000  # Slack's limit for the text of one section block


def _open_without_redirects(request, *, timeout):
    """``urlopen`` that refuses a redirect: the URL was checked for one host only."""
    import urllib.request

    class _NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None  # the 3xx answer is then raised as an HTTPError

    return urllib.request.build_opener(_NoRedirect).open(request, timeout=timeout)


#: Slack allows 50 blocks in a message: the text's sections plus the one row of buttons.
MAX_SECTIONS = 49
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
    return pieces + [text] if text else pieces


class SlackWebhookChannel(Channel):
    """Posts notices to the channel an incoming webhook belongs to."""

    plugin = "slack_webhook"
    real = True
    capabilities = Capabilities(
        features=frozenset({"actions", "urgency"}),
        exposure="private",
        max_actions=MAX_ACTIONS,
    )
    _render = SlackChannel._render  # one rendering for both Slack channels

    def _url(self) -> str:
        url = secrets.resolve(
            self.settings.get("url", DFLT_URL_REF), what="Slack webhook URL"
        )
        if not url.startswith(WEBHOOK_PREFIX):
            raise ValueError(
                f"slack_webhook: the webhook URL must start with {WEBHOOK_PREFIX}"
            )
        return url

    def _payload(self, notice: Notice, links: LinkMaker) -> tuple[dict, list[str]]:
        _, (section, *buttons), notes = self._render(notice, links)
        text = section["text"]["text"]
        payload: dict[str, Any] = {"text": text}  # a long message needs no blocks
        if buttons:
            chunks = _sections(text)
            if len(chunks) > MAX_SECTIONS:
                chunks = chunks[:MAX_SECTIONS]
                notes.append("text cut: longer than a Slack message holds")
            payload["blocks"] = [
                {"type": "section", "text": {"type": "mrkdwn", "text": chunk}}
                for chunk in chunks
            ] + buttons
        return payload, notes

    def send(self, notice: Notice, *, at=None, links: LinkMaker = no_links) -> Receipt:
        if at is not None:
            raise ValueError("slack_webhook: a webhook cannot schedule a message")
        url = self._url()
        payload, notes = self._payload(notice, links)
        status = failure = None
        try:
            http(
                "POST",
                url,
                data=json.dumps(payload).encode(),
                headers={"Content-Type": "application/json; charset=utf-8"},
                opener=self.settings.get("opener") or _open_without_redirects,
            )
        except HttpError as e:
            status = e.status
        except Exception as e:
            failure = type(e).__name__
        # Raised outside the handlers, so the original (which can carry the URL) is not
        # attached to ours; nor is the URL left in this frame for an error reporter.
        del url
        if status is not None:
            raise HttpError(f"slack webhook: HTTP {status}", status=status)
        if failure is not None:
            raise RuntimeError(f"slack webhook: {failure}")
        return self.receipt(notice, handle=f"webhook:{notice.id}", notes=notes)

    def check(self) -> dict[str, Any]:
        try:
            self._url()
        except (secrets.MissingSecret, ValueError) as e:
            return {"ok": False, "detail": str(e)}
        return {"ok": True, "detail": "webhook URL found (not tested against Slack)"}
