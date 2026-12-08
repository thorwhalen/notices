"""Slack incoming webhook: post a message with nothing but the webhook URL.

Setup: in Slack, add an *Incoming Webhook* to a channel and keep its URL where
:mod:`notices.secrets` can find it (default: ``export SLACK_WEBHOOK_URL=...``).

Settings: ``url`` (secret reference, default ``env:SLACK_WEBHOOK_URL``), ``opener`` (test
seam for the HTTP transport).

A webhook can only post: no schedule, update or withdrawal (use the ``slack`` channel and a
bot token for those). The URL is itself the credential, so it is only ever sent to Slack's
webhook host and never appears in an error or a receipt.
"""

from __future__ import annotations

import json
from typing import Any

from notices import secrets
from notices.channels.base import Channel, HttpError, LinkMaker, http, no_links
from notices.channels.slack import MAX_ACTIONS, SlackChannel
from notices.model import Capabilities, Notice, Receipt

WEBHOOK_PREFIX = "https://hooks.slack.com/"
DFLT_URL_REF = "env:SLACK_WEBHOOK_URL"
SECTION_MAX = 3000  # Slack's limit for the text of one section block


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
            chunks = (
                text[i : i + SECTION_MAX] for i in range(0, len(text), SECTION_MAX)
            )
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
        try:
            http(
                "POST",
                url,
                data=json.dumps(payload).encode(),
                headers={"Content-Type": "application/json; charset=utf-8"},
                opener=self.settings.get("opener"),
            )
        # `from None` and no message from the original: both can carry the URL.
        except HttpError as e:
            raise HttpError(
                f"slack webhook: HTTP {e.status}", status=e.status
            ) from None
        except Exception as e:
            raise RuntimeError(f"slack webhook: {type(e).__name__}") from None
        return self.receipt(notice, handle=f"webhook:{notice.id}", notes=notes)

    def check(self) -> dict[str, Any]:
        try:
            self._url()
        except (secrets.MissingSecret, ValueError) as e:
            return {"ok": False, "detail": str(e)}
        return {"ok": True, "detail": "webhook URL found (not tested against Slack)"}
