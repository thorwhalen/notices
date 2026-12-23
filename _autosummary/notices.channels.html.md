# notices.channels

The channel registry: built-in plugins by name, plus any installed through entry points.

A plugin is named by a string (`"ntfy"`) and found as `"module:Factory"`. The built-in
ones are listed in `BUILTIN` and imported only when used, so `import notices`
never imports a channel. A third-party package adds a channel by declaring an entry point
in the group `ENTRY_POINT_GROUP`:

```default
[project.entry-points."notices.channels"]
telegram = "notices_telegram:TelegramChannel"
```

### Functions

| `load_plugin`(plugin)                                                           |                                                                                            |
|---------------------------------------------------------------------------------|--------------------------------------------------------------------------------------------|
| [`make_channel`](#notices.channels.make_channel)(name[, settings]) | A channel instance called `name`; `settings['plugin']` picks the plugin (default: `name`). |
| [`plugins`](#notices.channels.plugins)()                      | Every plugin name and where it lives: built-in first, then entry points.                   |
| [`register_channel`](#notices.channels.register_channel)(name, ref)    | Add a plugin at run time, as `"module:Factory"` (the entry-point form).                    |

### Classes

| [`Channel`](#notices.channels.Channel)([name])   | Base class for channels.   |
|--------------------------------------------------------------------|----------------------------|

### Exceptions

| [`UnknownPlugin`](#notices.channels.UnknownPlugin)   | No channel plugin by that name; the message lists the ones there are.   |
|------------------------------------------------------------------|-------------------------------------------------------------------------|
| [`Unsupported`](#notices.channels.Unsupported)     | This channel cannot do this operation.                                  |

### *class* notices.channels.Channel(name=None, \*\*settings)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Base class for channels. Subclasses set `plugin`, `capabilities` and `send`.

`real` says whether the channel reaches outside the process; real channels are held
by the facade under a test run. `settings` are this instance’s configuration (from
`[channels.<name>]`), with secret references left unresolved until used.

#### access_granted()

Whether the OS says, without asking the person anything, that this channel may be
used: `None` when it cannot say. `True` turns an unanswered call from “a prompt
is probably waiting” into “the app is slow”, which is left alone far less long: say
it only in a channel that has [`find()`](#notices.channels.Channel.find), or each retry could leave another copy.

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### access_problem(error)

Why `error` means this channel may not be used at all (access refused, or a
permission prompt left unanswered), else `None`. The notifier then leaves the
channel alone for a while instead of asking again on every call.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### action_buttons(notice, links, `*`, limit=None)

`[(action, url)]` for the notice’s actions, and the notes on what was dropped.

A `view` action uses its own url; the others need a reply link. Actions beyond
`limit` (the channel’s maximum) are dropped, and the drop is noted.

#### amend(receipt, notice)

Change the words of the copy `receipt` points at, and nothing else: no new
alert, its times and its done mark left as they are (only with `amend`).

* **Return type:**
  [`Receipt`](notices.model.html.md#notices.model.Receipt)

#### check()

Is this channel set up? `{"ok": bool, "detail": str}`; never sends anything.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

#### find(notice)

The handle of an open copy of `notice` already on this channel, else `None`.
Asked only after a send that got no answer; a channel that cannot tell says `None`.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### poll(receipts)

What the person did to these copies, as events (only with `readback`).

* **Return type:**
  [`Iterable`](https://docs.python.org/3/library/typing.html#typing.Iterable)[[`Event`](notices.model.html.md#notices.model.Event)]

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

### *exception* notices.channels.UnknownPlugin

Bases: [`LookupError`](https://docs.python.org/3/builtins/exceptions.html#LookupError)

No channel plugin by that name; the message lists the ones there are.

### *exception* notices.channels.Unsupported

Bases: [`NotImplementedError`](https://docs.python.org/3/builtins/exceptions.html#NotImplementedError)

This channel cannot do this operation.

### notices.channels.make_channel(name, settings=None)

A channel instance called `name`; `settings['plugin']` picks the plugin (default: `name`).

* **Return type:**
  [`Channel`](notices.channels.base.html.md#notices.channels.base.Channel)

### notices.channels.plugins()

Every plugin name and where it lives: built-in first, then entry points.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### notices.channels.register_channel(name, ref)

Add a plugin at run time, as `"module:Factory"` (the entry-point form).

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

### Modules

| [`apple_calendar`](notices.channels.apple_calendar.html.md#module-notices.channels.apple_calendar)   | Apple Calendar channel (macOS, through AppleScript; iCloud carries it to the phone).   |
|----------------------------------------------------------------------------------------------------------|----------------------------------------------------------------------------------------|
| [`apple_reminders`](notices.channels.apple_reminders.html.md#module-notices.channels.apple_reminders) | Apple Reminders channel (macOS, through AppleScript; iCloud carries it to the phone).  |
| [`base`](notices.channels.base.html.md#module-notices.channels.base)                       | The plugin contract: what a channel implements, and the helpers every plugin shares.   |
| [`digest`](notices.channels.digest.html.md#module-notices.channels.digest)                   | The daily digest: a channel that collects notices, and one summary that delivers them. |
| [`google_calendar`](notices.channels.google_calendar.html.md#module-notices.channels.google_calendar) | Google Calendar channel: a notice becomes an event with a popup reminder at its start. |
| [`macos`](notices.channels.macos.html.md#module-notices.channels.macos)                     | macOS notification-banner channel: send only, never leaves the machine.                |
| [`ntfy`](notices.channels.ntfy.html.md#module-notices.channels.ntfy)                       | ntfy: push notifications to a phone through an ntfy server (ntfy.sh or self-hosted).   |
| [`recording`](notices.channels.recording.html.md#module-notices.channels.recording)             | A channel that sends nothing and remembers everything: for tests, demos and dry runs.  |
| [`slack`](notices.channels.slack.html.md#module-notices.channels.slack)                     | Slack channel: a message in a channel or a DM, with link buttons, via the Web API.     |
| [`slack_webhook`](notices.channels.slack_webhook.html.md#module-notices.channels.slack_webhook)     | Slack incoming webhook: post a message with nothing but the webhook URL.               |
