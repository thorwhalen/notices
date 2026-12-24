# notices.channels.slack

Slack channel: a message in a channel or a DM, with link buttons, via the Web API.

Setup for one person (about five minutes):

1. Create a Slack app in your workspace (api.slack.com/apps, “From scratch”).
2. Under *OAuth & Permissions* add the bot scopes `chat:write` and `im:write`
   (`im:write` is only needed to open a DM from a user id).
3. Install the app to the workspace and copy the *Bot User OAuth Token* (`xoxb-...`).
4. Keep the token where [`notices.secrets`](notices.secrets.html.md#module-notices.secrets) can find it, e.g. `export SLACK_BOT_TOKEN=...`
   or `token = "keychain:slack-bot-token"` in the channel settings.
5. Set `to` to a channel id (`C...`; invite the bot to that channel first) or to your
   own member id (`U...`), which is opened as a DM with the bot.

Settings: `token` (secret reference, default `env:SLACK_BOT_TOKEN`), `to` (required),
`opener` (test seam for the HTTP transport).

Buttons are URL buttons: tapping one opens the reply link (and so puts an event in the
reply inbox), with no public endpoint and no Socket Mode. Slack answers HTTP 200 with
`{"ok": false, "error": ...}` on failure; that is raised as `RuntimeError` so the
facade records a failed receipt.

A handle is `"<channel>:<ts>"` for a posted message and `"<channel>:sched:<id>"` for a
message Slack is holding (`chat.scheduleMessage`, up to 120 days ahead). Scheduled
messages carry no `metadata` because Slack does not post them if they do. Slack does not say
which message a scheduled one became, so once posted it can be neither edited nor deleted:
withdrawing it is noted as impossible, and a change is posted as a new message.

### Module Attributes

| [`URGENCY_PREFIX`](#notices.channels.slack.URGENCY_PREFIX)   | Urgency levels that get a marker; none of them pings anyone.                                                                |
|-------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------|
| [`MAX_SECTIONS`](#notices.channels.slack.MAX_SECTIONS)     | the text's sections plus the one row of buttons.                                                                            |
| [`BLOCKS_TEXT_MAX`](#notices.channels.slack.BLOCKS_TEXT_MAX)  | Slack has refused blocks that together held about 13,000 (`msg_blocks_too_long`), a number its documentation does not give. |
| [`PLAIN_TEXT_MAX`](#notices.channels.slack.PLAIN_TEXT_MAX)   | Slack cuts a plain text longer than this.                                                                                   |

### Classes

| [`SlackChannel`](#notices.channels.slack.SlackChannel)([name])   | Posts, edits, schedules and withdraws Slack messages for one person.   |
|-------------------------------------------------------------------------|------------------------------------------------------------------------|

### notices.channels.slack.BLOCKS_TEXT_MAX *= 12000*

Slack has refused blocks that together held about
13,000 (`msg_blocks_too_long`), a number its documentation does not give. A longer text
goes out as plain text, or is cut here when the message has buttons, which need blocks.

* **Type:**
  The most characters sent in blocks

### notices.channels.slack.MAX_SECTIONS *= 49*

the text’s sections plus the one row of buttons.

* **Type:**
  Slack allows 50 blocks in a message

### notices.channels.slack.PLAIN_TEXT_MAX *= 40000*

Slack cuts a plain text longer than this.

### *class* notices.channels.slack.SlackChannel(name=None, \*\*settings)

Bases: [`Channel`](notices.channels.base.html.md#notices.channels.base.Channel)

Posts, edits, schedules and withdraws Slack messages for one person.

#### check()

Is this channel set up? `{"ok": bool, "detail": str}`; never sends anything.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

#### retract(receipt, `*`, reason='done')

Withdraw the copy from the person’s attention (`reason`: done, cancel, replaced).

* **Return type:**
  [`Receipt`](notices.model.html.md#notices.model.Receipt)

#### send(notice, \*, at=None, links=<function no_links>)

Deliver `notice` now, or schedule it for `at` (only if it can schedule).

* **Return type:**
  [`Receipt`](notices.model.html.md#notices.model.Receipt)

#### update(receipt, notice, \*, at=None, links=<function no_links>)

Change the copy `receipt` points at to say `notice`.

* **Return type:**
  [`Receipt`](notices.model.html.md#notices.model.Receipt)

### notices.channels.slack.URGENCY_PREFIX *= {'high': ':exclamation: ', 'urgent': ':rotating_light: '}*

Urgency levels that get a marker; none of them pings anyone.
