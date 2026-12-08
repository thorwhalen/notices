# notices.channels.slack_webhook

Slack incoming webhook: post a message with nothing but the webhook URL.

Setup: in Slack, add an *Incoming Webhook* to a channel and keep its URL where
[`notices.secrets`](notices.secrets.html.md#module-notices.secrets) can find it (default: `export SLACK_WEBHOOK_URL=...`).

Settings: `url` (secret reference, default `env:SLACK_WEBHOOK_URL`), `opener` (test
seam for the HTTP transport).

A webhook can only post: no schedule, update or withdrawal (use the `slack` channel and a
bot token for those). So a changed notice is posted again, and withdrawing one leaves the
message in Slack. The URL is itself the credential, so it is only ever sent to Slack’s
webhook host and never appears in an error or a receipt.

### Module Attributes

| [`MAX_SECTIONS`](#notices.channels.slack_webhook.MAX_SECTIONS)   | the text's sections plus the one row of buttons.   |
|-----------------------------------------------------------------|----------------------------------------------------|

### Classes

| [`SlackWebhookChannel`](#notices.channels.slack_webhook.SlackWebhookChannel)([name])   | Posts notices to the channel an incoming webhook belongs to.   |
|--------------------------------------------------------------------------------|----------------------------------------------------------------|

### notices.channels.slack_webhook.MAX_SECTIONS *= 49*

the text’s sections plus the one row of buttons.

* **Type:**
  Slack allows 50 blocks in a message

### *class* notices.channels.slack_webhook.SlackWebhookChannel(name=None, \*\*settings)

Bases: [`Channel`](notices.channels.base.html.md#notices.channels.base.Channel)

Posts notices to the channel an incoming webhook belongs to.

#### check()

Is this channel set up? `{"ok": bool, "detail": str}`; never sends anything.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

#### send(notice, \*, at=None, links=<function no_links>)

Deliver `notice` now, or schedule it for `at` (only if it can schedule).

* **Return type:**
  [`Receipt`](notices.model.html.md#notices.model.Receipt)
