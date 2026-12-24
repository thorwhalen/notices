> built 2026-12-24 09:14 UTC from 4a9159b (main) · notices 0.0.26. Details: build_info.json

# index.html.md

# notices

One small interface for notifications and reminders over many channels: send, schedule, update and withdraw a notice, and read back what the person did (Done, Snooze). No dependencies in the library; each channel is a plugin.

```bash
pip install notices
notices send "Kettle is on" --channel macos                 # a banner on this Mac, no setup
NTFY_TOPIC=my-secret-topic notices send "Back up the server" --at 2h --reminder
```

```python
from notices import Notice, send, retract, poll

send(Notice.reminder("call-bank", "Call the bank", at="2026-12-08T09:30", due="2026-12-08T17:00"))
send(Notice.reminder("call-bank", "Call the bank", at="2026-12-08T11:00"))  # same id: every copy moves
for event in poll():          # taps on Done / Snooze, completed Apple Reminders, ...
    print(event.type, event.subject, event.data)    # subject: the notice id
retract("call-bank")          # withdraw every copy, everywhere
```

## What it does

A `Notice` is what to tell someone and when: `id`, `title`, `description`, `at` (when it should reach them), `due` (a deadline), `urgency` (`min` … `urgent`), `kind`, `project` and `tags` (for routing), `url`, `actions` (Done, Snooze, Drop, Open), and `reveal` (whether a public relay may show the title; without it the relay sees “Update”, or “A reminder is due” for a notice with Done / Snooze, or your own safe-to-publish `redacted_title`).

A `Notifier` sends it to the channels the routing rules pick, and keeps a ledger of the copies:

- **Idempotent.** Sending the same notice again does nothing. Sending a changed one (same `id`) updates every copy in place where the channel can, and otherwise withdraws and re-sends.
- **Scheduled where the channel can hold it**, and held back otherwise: `notices tick` (run it every minute) sends what is due.
- **Reworded without a second alert** with `amend(notice)`: the title, text and links of the copies change where a channel can do that silently (Apple Reminders); times stay, and a channel that would alert again keeps its old words.
- **Withdrawn everywhere** with `retract(id)`. A copy the person already deleted counts as withdrawn; a withdrawal that fails is tried again by `tick`; one that failed in 24 different hours is given up once the time of the copy has passed, and that is said once.
- **Two-way.** Buttons publish to a private reply topic; `poll()` returns what the person did as events. Channels with their own state (Apple Reminders) are read back directly.
- **Honest.** Every receipt says what was dropped (a channel without buttons, a public relay that only gets “a reminder is due”), and a failed channel is a `failed` receipt, not a crash.

## Channels

| Channel                                   | Plugin            | Schedule               | Update   | Withdraw       | Buttons      | Reads back          | Setup                   |
|-------------------------------------------|-------------------|------------------------|----------|----------------|--------------|---------------------|-------------------------|
| ntfy (phone push)                         | `ntfy`            | up to 3 days           | yes      | yes (see note) | up to 3      | via the reply topic | a topic name            |
| Apple Reminders                           | `apple_reminders` | yes (the device fires) | yes      | yes            | the checkbox | completion          | one macOS permission    |
| Apple Calendar                            | `apple_calendar`  | yes                    | yes      | yes            | no           | no                  | one macOS permission    |
| macOS notification                        | `macos`           | no (held back)         | no       | no             | no           | no                  | none                    |
| Slack                                     | `slack`           | up to 120 days         | yes      | yes            | yes          | via the reply topic | a bot token             |
| Slack webhook                             | `slack_webhook`   | no (held back)         | no       | no             | yes          | via the reply topic | an incoming-webhook URL |
| Google Calendar                           | `google_calendar` | yes                    | yes      | yes            | no           | deletion            | an OAuth client         |
| Daily digest (collects, delivers nothing) | `digest`          | no (held back)         | yes      | yes            | no           | no                  | none                    |

`notices channels` shows what is configured and whether each channel is set up. On ntfy.sh, a scheduled message that was cancelled may still arrive; set `schedule = "tick"` on that channel to have `notices tick` send it at the time instead.

## Settings

One TOML file, `~/.local/share/notices/config.toml` (or `$NOTICES_HOME/config.toml`). Every part is optional. Where a missing file must mean something is wrong (a folder on a mount that is not there yet), set `NOTICES_REQUIRE_SETTINGS=1` and a missing file is an error. An empty or `/` `$HOME` is refused rather than turned into `/.local/share/notices`. Where a ntfy channel or the reply inbox names no `server`, `$NTFY_URL` is used, then `https://ntfy.sh`; the server’s `exposure` stays `public` (the text is redacted) until the settings say `private`.

```toml
default = ["phone"]

[channels.phone]
plugin = "ntfy"
topic = "keychain:my-ntfy-topic"     # env:NAME, keychain:SERVICE, file:PATH, or the value itself

[channels.todo]
plugin = "apple_reminders"
list = "Inbox"

[inbox]                               # where buttons report back; keep this topic secret
topic = "keychain:my-notices-inbox"

[[routes]]                            # first match wins; continue = true also tries the next
match = { kind = "errand" }
channels = ["todo"]
continue = true

[[routes]]
match = { urgency = ["high", "urgent"] }
channels = ["phone"]

[[routes]]
match = { project = "client-*" }
channels = ["slack"]
during = "work"

[[tiers]]                             # how much a notice may interrupt: 1, 2, 3, or 0
match = { kind = "idle-prompt" }
tier = 0

[intervals.work]
times = ["09:00-18:00"]
weekdays = ["mon", "tue", "wed", "thu", "fri"]
```

**Tiers** rank a notice by how much it may interrupt: 1 interrupt, 2 inbox, 3 digest, 0 drop. Without `[[tiers]]` rules the tier follows urgency (`high`/`urgent` 1, `normal` 2, `low`/`min` 3), and tier 1 is kept for what can be acted on (an action or a `url`); anything else is 2. A tier does nothing until a route matches it, for example `match = { tier = 1 }` to the phone, or `match = { tier = 0 }` with `channels = []`. As with any route change, sending a changed notice still updates the copies already out, even on a channel its new tier would not pick; withdraw it with `retract`.

**A daily digest** for what can wait: route a tier to the `digest` channel (`match = { tier = 3 }`, `channels = ["digest"]`) and run `notices digest NAME` once a day. It sends one notice listing what was collected to that channel. A notice that has since reached you on another channel is left out, and a public relay is refused unless every collected notice was sent with `reveal`.

When a notice is re-sent with a quieter tier, copies on channels its new route no longer picks are withdrawn rather than updated.

**Demoting what you ignore** is off until you ask for it: with a `[demote]` section (`after = 3`, `within = "1d"`), when the last three tier 1 notices of one sender (its `kind` and `project`) got no reply within a day, its next one is ranked 2. It judges only copies you could have replied to (buttons that reach the reply topic, or a list that is read back), and only once `notices poll` has run after the day passed. One reply, or the sender retracting a notice, ends it.

**Claude Code’s notifications** can go through the same routing: set `notices hook` as the command of its `Notification` hook. A permission prompt becomes a high-urgency `permission-prompt` notice, an idle prompt a low one of kind `idle-prompt` (drop it with a `tier = 0` rule). Each report replaces the one before it for that session and kind.

`notices route --kind errand --urgency high` shows which channels (and the tier, when your settings use tiers) a notice would reach, without sending.

## Command line

```bash
notices send TITLE [--at 10m|ISO] [--due ...] [--reminder] [--channel a,b] [--urgency high] [--kind ...] [--dry-run]
notices retract ID [--reason done|cancel]
notices poll        # new events, as JSON
notices tick        # send what is due; schedule it every minute
notices status ID   # a notice and its copies
notices channels    # configured channels, capabilities, setup check
notices digest NAME   # one summary of what the digest channel collected; run daily
```

## Where your data goes

- **ntfy.sh is a public relay**: anyone who knows a topic name can read it. `notices` sends a public relay only “A reminder is due” (with Done / Snooze buttons) or, for a notice without reply actions, “Update” (it may say something is over as well as something is wrong), unless you pass `reveal`. A `redacted_title` on the notice replaces both: it is published as it is, so write it to reveal nothing. (Before this change the no-actions title was “Something needs your attention”.) Use a long random topic, or run your own ntfy server and set `exposure = "private"` on that channel.
- **Links are private by default**: `private_links` (`Link(url, label)`, https only) open the text on a channel that is private to your account (Apple Reminders, Slack), one a line, where they can be tapped. A public relay or a banner never gets them, with or without `reveal`; the receipt says how many were withheld.
- **The reply topic acts as a password** for the buttons, and it appears inside the button links, so it travels with every push. Make it different from the push topic. A link only works for the notice it was made for.
- **Slack and Google Calendar** receive the full title and text (they are private to your account); Apple Reminders and Calendar keep it on your devices and in iCloud.
- **The ledger** (`~/.local/share/notices/`) keeps what was sent, so it can be updated or withdrawn; finished notices are pruned after 30 days.
- The software is provided as is (MIT), with no guarantee about any service’s handling of your data.

## Writing a channel

Subclass `notices.Channel`, declare `capabilities`, implement `send` (and `update`, `retract`, `poll` if the service can), and test it with `notices.testing.ChannelContract`. Register it in your package:

```toml
[project.entry-points."notices.channels"]
telegram = "notices_telegram:TelegramChannel"
```

The design and its reasons are in [docs/adr/0001-one-facade-for-notices.md](); the research behind it is in [docs/research/]().


# api.html.md

# API reference

| [`notices`](_autosummary/notices.html.md#module-notices)   | notices: one small interface for notifications and reminders over many channels.   |
|---------------------------------------------------------------------------|------------------------------------------------------------------------------------|


# _autosummary/notices.html.md

# notices

notices: one small interface for notifications and reminders over many channels.

```pycon
>>> from notices import Notice, Notifier
>>> from notices.channels.recording import RecordingChannel
>>> nf = Notifier({"default": ["rec"]}, ledger={}, channels={"rec": RecordingChannel("rec")})
>>> [r.status for r in nf.send(Notice.reminder("call-bank", "Call the bank"))]
['sent']
>>> [r.status for r in nf.send(Notice.reminder("call-bank", "Call the bank"))]  # same: no-op
['sent']
>>> [r.status for r in nf.retract("call-bank")]
['retracted']
```

A [`Notice`](_autosummary/notices.html.md#notices.Notice) is what to tell someone and when; a [`Notifier`](_autosummary/notices.html.md#notices.Notifier) routes it to
channels (plugins: ntfy, Apple Reminders and Calendar, macOS, Slack, Google Calendar),
keeps a ledger of the copies so a re-send is idempotent and a retract reaches every copy,
and reads back what the person did (Done, Snooze) as [`Event`](_autosummary/notices.html.md#notices.Event) objects. The module
functions ([`send()`](_autosummary/notices.html.md#notices.send), [`retract()`](_autosummary/notices.html.md#notices.retract), [`poll()`](_autosummary/notices.html.md#notices.poll), [`tick()`](_autosummary/notices.html.md#notices.tick)) use
[`default_notifier()`](_autosummary/notices.html.md#notices.default_notifier), configured from `~/.local/share/notices/config.toml`.

### Functions

| [`default_notifier`](_autosummary/notices.html.md#notices.default_notifier)()             | The notifier the module functions use (settings file, JSON ledger, inbox if set).                                                                              |
|---------------------------------------------------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`make_channel`](_autosummary/notices.html.md#notices.make_channel)(name[, settings]) | A channel instance called `name`; `settings['plugin']` picks the plugin (default: `name`).                                                                     |
| [`plugins`](_autosummary/notices.html.md#notices.plugins)()                      | Every plugin name and where it lives: built-in first, then entry points.                                                                                       |
| [`poll`](_autosummary/notices.html.md#notices.poll)(\*\*kwargs)               | New events: Done, Snooze, .                                                                                                                                    |
| [`register_channel`](_autosummary/notices.html.md#notices.register_channel)(name, ref)    | Add a plugin at run time, as `"module:Factory"` (the entry-point form).                                                                                        |
| [`retract`](_autosummary/notices.html.md#notices.retract)(notice_id, \*\*kwargs) | Withdraw every copy of a notice (see [`Notifier.retract()`](_autosummary/notices.html.md#notices.Notifier.retract)).                                                     |
| [`send`](_autosummary/notices.html.md#notices.send)(notice, \*\*kwargs)       | Send `notice` with [`default_notifier()`](_autosummary/notices.html.md#notices.default_notifier) (see [`Notifier.send()`](_autosummary/notices.html.md#notices.Notifier.send)). |
| [`tick`](_autosummary/notices.html.md#notices.tick)()                         | Send what is due (see [`Notifier.tick()`](_autosummary/notices.html.md#notices.Notifier.tick)).                                                                       |

### Classes

| [`Action`](_autosummary/notices.html.md#notices.Action)(kind[, label, value, url])                | A button on a notice.                                                                |
|---------------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------------|
| [`Capabilities`](_autosummary/notices.html.md#notices.Capabilities)([features, horizon, min_lead, ...]) | What a channel really does: a subset of `FEATURES`, plus its limits.                 |
| [`Channel`](_autosummary/notices.html.md#notices.Channel)([name])                                  | Base class for channels.                                                             |
| [`Event`](_autosummary/notices.html.md#notices.Event)(id, source, type, subject, time[, data])   | Something a person did to a copy, shaped like a CloudEvent (`source` + `id` unique). |
| [`Link`](_autosummary/notices.html.md#notices.Link)(url[, label])                               | An address the person can tap, and optionally what they will find there.             |
| [`Notice`](_autosummary/notices.html.md#notices.Notice)(id, title[, description, at, due, ...])   | What to tell someone, and when.                                                      |
| [`Notifier`](_autosummary/notices.html.md#notices.Notifier)([settings, ledger, inbox, ...])         | Sends notices to channels and keeps the ledger of copies.                            |
| [`Receipt`](_autosummary/notices.html.md#notices.Receipt)(notice_id, channel, status[, ...])       | One projection of a notice onto one channel.                                         |

### Exceptions

| [`UnknownChannel`](_autosummary/notices.html.md#notices.UnknownChannel)   | A channel name that no setting and no plugin defines.   |
|-------------------------------------------------------------------|---------------------------------------------------------|
| [`Unsupported`](_autosummary/notices.html.md#notices.Unsupported)      | This channel cannot do this operation.                  |

### *class* notices.Action(kind, label='', value=None, url=None)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

A button on a notice. `kind` is one of `ACTION_KINDS`.

`value` qualifies the action (a snooze length such as `"1h"` or `"tomorrow"`);
`url` is the target of a `view` action, whose `value` may be `"clear"`: a tap
then also dismisses the notification, on a channel that can (ntfy).

### *class* notices.Capabilities(features=frozenset({}), horizon=None, min_lead=datetime.timedelta(0), exposure='private', max_actions=None)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

What a channel really does: a subset of `FEATURES`, plus its limits.

### *class* notices.Channel(name=None, \*\*settings)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Base class for channels. Subclasses set `plugin`, `capabilities` and `send`.

`real` says whether the channel reaches outside the process; real channels are held
by the facade under a test run. `settings` are this instance’s configuration (from
`[channels.<name>]`), with secret references left unresolved until used.

#### access_granted()

Whether the OS says, without asking the person anything, that this channel may be
used: `None` when it cannot say. `True` turns an unanswered call from “a prompt
is probably waiting” into “the app is slow”, which is left alone far less long: say
it only in a channel that has [`find()`](_autosummary/notices.html.md#notices.Channel.find), or each retry could leave another copy.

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
  [`Receipt`](_autosummary/notices.model.html.md#notices.model.Receipt)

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
  [`Iterable`](https://docs.python.org/3/library/typing.html#typing.Iterable)[[`Event`](_autosummary/notices.model.html.md#notices.model.Event)]

#### retract(receipt, `*`, reason='done')

Withdraw the copy from the person’s attention (`reason`: done, cancel, replaced).

* **Return type:**
  [`Receipt`](_autosummary/notices.model.html.md#notices.model.Receipt)

#### send(notice, \*, at=None, links=<function no_links>)

Deliver `notice` now, or schedule it for `at` (only if it can schedule).

* **Return type:**
  [`Receipt`](_autosummary/notices.model.html.md#notices.model.Receipt)

#### update(receipt, notice, \*, at=None, links=<function no_links>)

Change the copy `receipt` points at to say `notice`.

* **Return type:**
  [`Receipt`](_autosummary/notices.model.html.md#notices.model.Receipt)

### *class* notices.Event(id, source, type, subject, time, data=dict())

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Something a person did to a copy, shaped like a CloudEvent (`source` + `id` unique).

`type` is an action kind (`done`, `snooze`, `cancel`) or `dismissed` (the copy
disappeared without a verdict). `subject` is the notice id. `data` carries the
action’s value (`{"value": "1h"}` for a snooze).

#### to_cloudevent(`*`, type_prefix='notice.')

The CloudEvents 1.0 JSON form.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### *class* notices.Link(url, label='')

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

An address the person can tap, and optionally what they will find there.

```pycon
>>> Link("https://example.com/a").line(), Link("https://example.com/a", "The plan").line()
('https://example.com/a', 'The plan: https://example.com/a')
```

#### line()

The link as one line of text; a phone turns the address into something to tap.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### *class* notices.Notice(id, title, description='', at=None, due=None, urgency='normal', kind=None, project=None, tags=(), url=None, actions=(), duration_min=None, reveal=False, native=dict(), meta=dict(), redacted_title=None, redacted_text=None, redacted_url=None, private_links=())

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

What to tell someone, and when. `id` is the caller’s stable key (a loop id).

Sending a notice with the same `id` again is idempotent when nothing changed, and an
update of every copy when something did. `at` is when it should reach the person
(`None`: now); `due` is a deadline, shown natively by channels that have one.
`kind`, `project` and `tags` are what routing rules match on. `reveal=False`
keeps the title and text off public relays (only a neutral title goes out: see [`redacted()`](_autosummary/notices.html.md#notices.Notice.redacted)).
`native` carries per-channel parameters by plugin name, passed through untranslated.
`redacted_title` is the title a public relay shows instead (see [`redacted()`](_autosummary/notices.html.md#notices.Notice.redacted));
`redacted_text` its text, and `redacted_url` the link a tap on it opens (a page
behind sign-in, so the copy stays actionable). All three are published as they are, so
they must reveal nothing.

`private_links` are addresses only the person may see. They go first in the text of a
channel whose exposure is `private` ([`with_links_in_text()`](_autosummary/notices.html.md#notices.Notice.with_links_in_text)) and never to a public
relay, \*\*whatever `reveal` says\*\*: revealing a title does not reveal an address. The
one address a relay may carry is `url` (when revealed) or `redacted_url`.

#### fingerprint()

A hash of what a channel would show, so a re-send can tell “same” from “changed”.

Only the fields in `FINGERPRINT_FIELDS` count (`meta` does not), times are
compared as UTC instants, and the list is versioned: a field added in a later
release joins it only with a new version, so stored fingerprints stay valid.

`redacted_title` is not a field of its own: a public relay’s copy shows it as its
title, so it counts there and nowhere else (a private channel’s copy is unchanged).
Fingerprints earlier releases stored for the same copy are in
[`legacy_fingerprints()`](_autosummary/notices.html.md#notices.Notice.legacy_fingerprints).

```pycon
>>> plain = Notice("a", "Disk full on db1")
>>> plain.fingerprint() == Notice("a", "Disk full on db1", redacted_title="Done").fingerprint()
True
>>> plain.redacted().fingerprint() == plain.redacted().fingerprint()
True
>>> plain.redacted().fingerprint() != Notice("a", "x", redacted_title="Done").redacted().fingerprint()
True
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

#### legacy_fingerprints(`*`, redacted)

Fingerprints earlier releases stored for this same copy, so upgrading re-sends nothing.

`redacted`: whether this copy is the one [`redacted()`](_autosummary/notices.html.md#notices.Notice.redacted) made for a public relay.
Releases 0.0.6 to 0.0.13 added `redacted_title` to every copy’s fingerprint; before
them, a redacted copy without reply actions was titled “Something needs your attention”.

* **Return type:**
  [`frozenset`](https://docs.python.org/3/builtins/stdtypes.html#frozenset)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

#### redacted()

The copy a public relay may carry: nothing that says what it is about.

Title, text, link, tags, kind, project, `view` actions and `meta` are removed;
the urgency and the Done / Snooze actions stay (their links are opaque tokens).
`redacted_text` and `redacted_url`, when the caller set them, become the copy’s
text and link: a hint and a page behind sign-in, so the copy can still be acted on.

The title is `redacted_title` when the caller set one (it is published as it is);
else “A reminder is due” for a notice with reply actions; else the neutral “Update”,
which fits a notice that says something is over as well as one that says something
is wrong.

```pycon
>>> Notice("a", "Disk full on db1").redacted().title
'Update'
>>> Notice("a", "Disk full on db1", redacted_title="Alert").redacted().title
'Alert'
>>> Notice.reminder("a", "Call Dr Smith").redacted().title
'A reminder is due'
>>> hinted = Notice.reminder("a", "Call Dr Smith", redacted_text="Tap to open it (a1)",
...                          redacted_url="https://example.com/board#a", url="tel:1")
>>> hinted.redacted().description, hinted.redacted().url
('Tap to open it (a1)', 'https://example.com/board#a')
```

* **Return type:**
  [`Notice`](_autosummary/notices.model.html.md#notices.model.Notice)

#### *classmethod* reminder(id, title, \*\*kwargs)

A notice with the default Done / Snooze actions and `kind='reminder'`.

* **Return type:**
  [`Notice`](_autosummary/notices.model.html.md#notices.model.Notice)

#### with_links_in_text()

The copy a private channel gets: `private_links` first in the text, one a line.

```pycon
>>> n = Notice("a", "Call Dr Smith", "Back again.", private_links=(Link("https://example.com/a"),))
>>> n.with_links_in_text().description.splitlines()
['https://example.com/a', 'Back again.']
```

* **Return type:**
  [`Notice`](_autosummary/notices.model.html.md#notices.model.Notice)

### *class* notices.Notifier(settings=None, \*, ledger=None, inbox=None, channels=None, clock=<function now_utc>, keep=datetime.timedelta(days=30), give_up=datetime.timedelta(days=1), access_backoff=datetime.timedelta(seconds=21600), slow_backoff=datetime.timedelta(seconds=300), readback_every=datetime.timedelta(seconds=900))

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Sends notices to channels and keeps the ledger of copies.

Every argument is a seam with a working default: `settings` (a path or mapping, see
[`notices.config`](_autosummary/notices.config.html.md#module-notices.config)), `ledger` (a [`Ledger`](_autosummary/notices.ledger.html.md#notices.ledger.Ledger), or a
`MutableMapping` for the notice records; JSON files under the data folder by default),
`inbox` (an object with `link`/`poll`; an ntfy topic when `[inbox]` is set, else
none), `channels` (ready instances by name, which win over settings), `clock` and
`keep` (how long a finished notice stays in the ledger, and how long a copy is read back).

#### ack(events=None)

Mark the last `poll(commit=False)` (or only these of its events) as handled.

The inbox cursor moves on only once every inbox event of that poll is acknowledged,
so an event left out is returned by the next poll.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### amend(notice)

Change what the live copies of `notice` say, without telling the person again.

Only the words change (title, text, links): the times, the urgency and what the
rules route on stay as last sent, whatever `notice` says. A channel without the
`amend` feature keeps its copy as it is, with a note: changing it there would
interrupt again. Nothing new is ever sent, so a notice with no live copy gives `[]`.
A copy that was already behind (a failed update) still counts as behind, so the
next [`send()`](_autosummary/notices.html.md#notices.send) brings its times up to date.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`Receipt`](_autosummary/notices.model.html.md#notices.model.Receipt)]

#### blocked()

The channels left alone because the OS refused them, or they never answered:
`{name: {"why", "since", "until"}}` (`until`: the next try).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]

#### channel(name)

The channel called `name`, made from its settings on first use.

* **Return type:**
  [`Channel`](_autosummary/notices.channels.base.html.md#notices.channels.base.Channel)

#### newly_blocked *: [list](https://docs.python.org/3/builtins/stdtypes.html#list)[[str](https://docs.python.org/3/builtins/stdtypes.html#str)]*

Channels newly found blocked by this notifier (said once; see [`blocked()`](_autosummary/notices.html.md#notices.Notifier.blocked)).

#### plan(notice, `*`, channels=None)

What [`send()`](_autosummary/notices.html.md#notices.send) would do, channel by channel, without doing it.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

#### poll(`*`, commit=True)

New events from the reply inbox and from channels that can be read back.

Inbox lines are checked against the ledger (token, offered action, live copy) and
their `subject` becomes the notice id. With `commit=False` nothing is marked as
returned until [`ack()`](_autosummary/notices.html.md#notices.Notifier.ack), so a caller that crashes before applying an event sees
it again. Under a test run, real inboxes and channels are not read.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`Event`](_autosummary/notices.model.html.md#notices.model.Event)]

#### retract(notice_id, `*`, reason='done', channels=None)

Withdraw every live copy of a notice (or only those on `channels`), and one
that may be out because its send got no answer, if the channel can find it.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`Receipt`](_autosummary/notices.model.html.md#notices.model.Receipt)]

#### route(notice)

The channels the rules pick, judged at the time the notice is meant to arrive.

That is `notice.at` when it is ahead; for a notice already sent, the time its
first copy arrived (so re-sending it unchanged never reaches new channels); else now.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

#### send(notice, `*`, channels=None, dry_run=False)

Make every routed (and every already-live) copy of `notice` say what it says.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`Receipt`](_autosummary/notices.model.html.md#notices.model.Receipt)] | [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

#### status(notice_id)

The notice and its copies, as JSON-ready data; `LookupError` if unknown.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

#### tick()

Send what was deferred and is now due; retry failed tries; prune old records.

A notice or channel that fails is reported in `errors`; the others go on.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`Receipt`](_autosummary/notices.model.html.md#notices.model.Receipt)]

#### tier(notice, `*`, at=None)

The tier `notice` is routed with (see [`notices.rules.tier_of()`](_autosummary/notices.rules.html.md#notices.rules.tier_of)), after
any demotion of its sender ([`notices.demote`](_autosummary/notices.demote.html.md#module-notices.demote)).

* **Return type:**
  [`int`](https://docs.python.org/3/builtins/functions.html#int)

### *class* notices.Receipt(notice_id, channel, status, handle=None, at=None, fingerprint=None, notes=(), error=None, attempts=0, raw=dict())

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

One projection of a notice onto one channel.

### *exception* notices.UnknownChannel

Bases: [`LookupError`](https://docs.python.org/3/builtins/exceptions.html#LookupError)

A channel name that no setting and no plugin defines.

### *exception* notices.Unsupported

Bases: [`NotImplementedError`](https://docs.python.org/3/builtins/exceptions.html#NotImplementedError)

This channel cannot do this operation.

### notices.default_notifier()

The notifier the module functions use (settings file, JSON ledger, inbox if set).

* **Return type:**
  [`Notifier`](_autosummary/notices.base.html.md#notices.base.Notifier)

### notices.make_channel(name, settings=None)

A channel instance called `name`; `settings['plugin']` picks the plugin (default: `name`).

* **Return type:**
  [`Channel`](_autosummary/notices.channels.base.html.md#notices.channels.base.Channel)

### notices.plugins()

Every plugin name and where it lives: built-in first, then entry points.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### notices.poll(\*\*kwargs)

New events: Done, Snooze, … (see [`Notifier.poll()`](_autosummary/notices.html.md#notices.Notifier.poll)).

### notices.register_channel(name, ref)

Add a plugin at run time, as `"module:Factory"` (the entry-point form).

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

### notices.retract(notice_id, \*\*kwargs)

Withdraw every copy of a notice (see [`Notifier.retract()`](_autosummary/notices.html.md#notices.Notifier.retract)).

### notices.send(notice, \*\*kwargs)

Send `notice` with [`default_notifier()`](_autosummary/notices.html.md#notices.default_notifier) (see [`Notifier.send()`](_autosummary/notices.html.md#notices.Notifier.send)).

### notices.tick()

Send what is due (see [`Notifier.tick()`](_autosummary/notices.html.md#notices.Notifier.tick)).

### Modules

| [`base`](_autosummary/notices.base.html.md#module-notices.base)               | The facade: [`Notifier`](_autosummary/notices.html.md#notices.Notifier), the one path every send, update, retract and poll takes.   |
|-----------------------------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------|
| [`channels`](_autosummary/notices.channels.html.md#module-notices.channels)       | The channel registry: built-in plugins by name, plus any installed through entry points.                                          |
| [`claude_code`](_autosummary/notices.claude_code.html.md#module-notices.claude_code) | Claude Code's `Notification` hook as a sensor: its payload becomes a notice.                                                      |
| [`config`](_autosummary/notices.config.html.md#module-notices.config)           | Settings: channels, routes, tiers, intervals and the reply inbox, from one TOML file.                                             |
| [`demote`](_autosummary/notices.demote.html.md#module-notices.demote)           | Demoting a sender whose interrupting notices go unanswered, so the channel is not tuned out.                                      |
| [`inbox`](_autosummary/notices.inbox.html.md#module-notices.inbox)             | The reply inbox: how a tap in any channel comes back, with no server of our own.                                                  |
| [`ledger`](_autosummary/notices.ledger.html.md#module-notices.ledger)           | The projections ledger: which copies of which notice exist where.                                                                 |
| [`model`](_autosummary/notices.model.html.md#module-notices.model)             | The records the facade speaks: a notice, its actions, a receipt, an event, a capability set.                                      |
| [`openloops`](_autosummary/notices.openloops.html.md#module-notices.openloops)     | openloops' reminder channel over notices: its `deliver` seam, outbound and inbound.                                               |
| [`rules`](_autosummary/notices.rules.html.md#module-notices.rules)             | Routing: which channels a notice goes to, decided by an ordered list of rules.                                                    |
| [`secrets`](_autosummary/notices.secrets.html.md#module-notices.secrets)         | One way to name a secret in configuration: a reference, resolved on use.                                                          |
| [`testing`](_autosummary/notices.testing.html.md#module-notices.testing)         | What a channel plugin must pass, and the fakes to test with, shipped with the core.                                               |
| [`tools`](_autosummary/notices.tools.html.md#module-notices.tools)             | The operations as plain functions: JSON-ready arguments in, JSON-ready dicts out.                                                 |


# _autosummary/notices.base.html.md

# notices.base

The facade: [`Notifier`](_autosummary/notices.base.html.md#notices.base.Notifier), the one path every send, update, retract and poll takes.

A caller hands it a [`Notice`](_autosummary/notices.model.html.md#notices.model.Notice); it routes the notice to channels,
compares with what the ledger says each channel already holds, and does the least that
makes every copy say what the notice says:

- nothing, when a live copy already carries this exact content (idempotent re-send);
- an update in place, when the channel can and the copy is live;
- a retract then a fresh send, when it cannot;
- a scheduled send, when `at` is in the future and the channel can hold it that long;
- a deferral otherwise: the ledger keeps it and [`Notifier.tick()`](_autosummary/notices.base.html.md#notices.base.Notifier.tick) sends it on time.

The honesty rules live here, not in plugins, so no entry point can skip them:

- **Nothing real happens under a test run** (see [`is_real_send_allowed()`](_autosummary/notices.channels.base.html.md#notices.channels.base.is_real_send_allowed)):
  a real channel’s send or retract returns `held` and changes no live copy in the ledger;
  `tick` neither sends, orphans nor prunes; `poll` reads no real inbox or channel; and
  unless `$NOTICES_HOME` or `ledger=` says where, the ledger is kept in memory, so a
  host’s test suite can never touch the person’s real one.
- **Public relays get a redacted copy** unless `reveal` (`Notice.redacted()`).
- **A dropped feature is noted on the receipt**, never silent.
- \*\*A channel failure is a `failed` receipt\*\*, never an exception, and never loses a live
  copy: a failed update or replace keeps the old copy’s receipt (with the error), and a
  failed retract leaves it `withdrawing`, retried by `retract` and `tick`. In `tick` and `poll`
  a failing notice or channel is reported in `Notifier.errors` and the others go on.
  Configuration errors (an unknown channel the rules name) raise before anything is sent.
- **Each receipt is recorded as soon as its channel returns**, under a ledger lock, so a
  crash midway leaves no copy the ledger does not know about.
- **Reply links are opaque tokens** checked on the way back: an inbox line is accepted only
  if its token belongs to a notice with a live copy that offered that action.

The facade never decides what an event means. `poll` returns what people did (Done,
Snooze) and the caller, which owns the obligation, decides, then calls `retract` or
`send` again. `poll(commit=False)` + [`Notifier.ack()`](_autosummary/notices.base.html.md#notices.base.Notifier.ack) gives at-least-once delivery.

### Module Attributes

| [`DFLT_GIVE_UP`](_autosummary/notices.base.html.md#notices.base.DFLT_GIVE_UP)        | How long after its time `tick` keeps retrying a deferred copy before marking it failed.                                                                            |
|----------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`DFLT_ACCESS_BACKOFF`](_autosummary/notices.base.html.md#notices.base.DFLT_ACCESS_BACKOFF) | How long a channel the OS will not let us use (`Channel.access_problem`) is left alone before one more try: asking every minute only piles up permission requests. |
| [`DFLT_SLOW_BACKOFF`](_autosummary/notices.base.html.md#notices.base.DFLT_SLOW_BACKOFF)   | the app was only slow to answer (a busy machine), so it is tried again soon, yet not on every call of a run.                                                       |
| [`DFLT_READBACK_EVERY`](_autosummary/notices.base.html.md#notices.base.DFLT_READBACK_EVERY) | reading an Apple app back is one slow scripted call (tens of seconds on a big list), and a done tick on a to-do is not urgent to the minute.                       |

### Classes

| [`Notifier`](_autosummary/notices.base.html.md#notices.base.Notifier)([settings, ledger, inbox, ...])   | Sends notices to channels and keeps the ledger of copies.   |
|---------------------------------------------------------------------------------------------|-------------------------------------------------------------|

### Exceptions

| [`UnknownChannel`](_autosummary/notices.base.html.md#notices.base.UnknownChannel)   | A channel name that no setting and no plugin defines.   |
|-------------------------------------------------------------------|---------------------------------------------------------|

### notices.base.DFLT_ACCESS_BACKOFF *= datetime.timedelta(seconds=21600)*

How long a channel the OS will not let us use (`Channel.access_problem`) is left alone
before one more try: asking every minute only piles up permission requests.

### notices.base.DFLT_GIVE_UP *= datetime.timedelta(days=1)*

How long after its time `tick` keeps retrying a deferred copy before marking it failed.

### notices.base.DFLT_READBACK_EVERY *= datetime.timedelta(seconds=900)*

reading an
Apple app back is one slow scripted call (tens of seconds on a big list), and a done tick
on a to-do is not urgent to the minute. What a read-back reports is the app’s state, so
an event not acknowledged is read again next time. `timedelta(0)` reads on every poll.

* **Type:**
  How often a real channel is read back at most, however often `poll` runs

### notices.base.DFLT_SLOW_BACKOFF *= datetime.timedelta(seconds=300)*

the app was only slow to answer (a busy
machine), so it is tried again soon, yet not on every call of a run.

* **Type:**
  The same when the OS says access is granted

### *class* notices.base.Notifier(settings=None, \*, ledger=None, inbox=None, channels=None, clock=<function now_utc>, keep=datetime.timedelta(days=30), give_up=datetime.timedelta(days=1), access_backoff=datetime.timedelta(seconds=21600), slow_backoff=datetime.timedelta(seconds=300), readback_every=datetime.timedelta(seconds=900))

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Sends notices to channels and keeps the ledger of copies.

Every argument is a seam with a working default: `settings` (a path or mapping, see
[`notices.config`](_autosummary/notices.config.html.md#module-notices.config)), `ledger` (a [`Ledger`](_autosummary/notices.ledger.html.md#notices.ledger.Ledger), or a
`MutableMapping` for the notice records; JSON files under the data folder by default),
`inbox` (an object with `link`/`poll`; an ntfy topic when `[inbox]` is set, else
none), `channels` (ready instances by name, which win over settings), `clock` and
`keep` (how long a finished notice stays in the ledger, and how long a copy is read back).

#### ack(events=None)

Mark the last `poll(commit=False)` (or only these of its events) as handled.

The inbox cursor moves on only once every inbox event of that poll is acknowledged,
so an event left out is returned by the next poll.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### amend(notice)

Change what the live copies of `notice` say, without telling the person again.

Only the words change (title, text, links): the times, the urgency and what the
rules route on stay as last sent, whatever `notice` says. A channel without the
`amend` feature keeps its copy as it is, with a note: changing it there would
interrupt again. Nothing new is ever sent, so a notice with no live copy gives `[]`.
A copy that was already behind (a failed update) still counts as behind, so the
next [`send()`](_autosummary/notices.base.html.md#notices.base.Notifier.send) brings its times up to date.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`Receipt`](_autosummary/notices.model.html.md#notices.model.Receipt)]

#### blocked()

The channels left alone because the OS refused them, or they never answered:
`{name: {"why", "since", "until"}}` (`until`: the next try).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]

#### channel(name)

The channel called `name`, made from its settings on first use.

* **Return type:**
  [`Channel`](_autosummary/notices.channels.base.html.md#notices.channels.base.Channel)

#### newly_blocked *: [list](https://docs.python.org/3/builtins/stdtypes.html#list)[[str](https://docs.python.org/3/builtins/stdtypes.html#str)]*

Channels newly found blocked by this notifier (said once; see [`blocked()`](_autosummary/notices.base.html.md#notices.base.Notifier.blocked)).

#### plan(notice, `*`, channels=None)

What [`send()`](_autosummary/notices.base.html.md#notices.base.Notifier.send) would do, channel by channel, without doing it.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

#### poll(`*`, commit=True)

New events from the reply inbox and from channels that can be read back.

Inbox lines are checked against the ledger (token, offered action, live copy) and
their `subject` becomes the notice id. With `commit=False` nothing is marked as
returned until [`ack()`](_autosummary/notices.base.html.md#notices.base.Notifier.ack), so a caller that crashes before applying an event sees
it again. Under a test run, real inboxes and channels are not read.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`Event`](_autosummary/notices.model.html.md#notices.model.Event)]

#### retract(notice_id, `*`, reason='done', channels=None)

Withdraw every live copy of a notice (or only those on `channels`), and one
that may be out because its send got no answer, if the channel can find it.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`Receipt`](_autosummary/notices.model.html.md#notices.model.Receipt)]

#### route(notice)

The channels the rules pick, judged at the time the notice is meant to arrive.

That is `notice.at` when it is ahead; for a notice already sent, the time its
first copy arrived (so re-sending it unchanged never reaches new channels); else now.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

#### send(notice, `*`, channels=None, dry_run=False)

Make every routed (and every already-live) copy of `notice` say what it says.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`Receipt`](_autosummary/notices.model.html.md#notices.model.Receipt)] | [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

#### status(notice_id)

The notice and its copies, as JSON-ready data; `LookupError` if unknown.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

#### tick()

Send what was deferred and is now due; retry failed tries; prune old records.

A notice or channel that fails is reported in `errors`; the others go on.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`Receipt`](_autosummary/notices.model.html.md#notices.model.Receipt)]

#### tier(notice, `*`, at=None)

The tier `notice` is routed with (see [`notices.rules.tier_of()`](_autosummary/notices.rules.html.md#notices.rules.tier_of)), after
any demotion of its sender ([`notices.demote`](_autosummary/notices.demote.html.md#module-notices.demote)).

* **Return type:**
  [`int`](https://docs.python.org/3/builtins/functions.html#int)

### *exception* notices.base.UnknownChannel

Bases: [`LookupError`](https://docs.python.org/3/builtins/exceptions.html#LookupError)

A channel name that no setting and no plugin defines.


# _autosummary/notices.channels.html.md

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
| [`make_channel`](_autosummary/notices.channels.html.md#notices.channels.make_channel)(name[, settings]) | A channel instance called `name`; `settings['plugin']` picks the plugin (default: `name`). |
| [`plugins`](_autosummary/notices.channels.html.md#notices.channels.plugins)()                      | Every plugin name and where it lives: built-in first, then entry points.                   |
| [`register_channel`](_autosummary/notices.channels.html.md#notices.channels.register_channel)(name, ref)    | Add a plugin at run time, as `"module:Factory"` (the entry-point form).                    |

### Classes

| [`Channel`](_autosummary/notices.channels.html.md#notices.channels.Channel)([name])   | Base class for channels.   |
|--------------------------------------------------------------------|----------------------------|

### Exceptions

| [`UnknownPlugin`](_autosummary/notices.channels.html.md#notices.channels.UnknownPlugin)   | No channel plugin by that name; the message lists the ones there are.   |
|------------------------------------------------------------------|-------------------------------------------------------------------------|
| [`Unsupported`](_autosummary/notices.channels.html.md#notices.channels.Unsupported)     | This channel cannot do this operation.                                  |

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
it only in a channel that has [`find()`](_autosummary/notices.channels.html.md#notices.channels.Channel.find), or each retry could leave another copy.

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
  [`Receipt`](_autosummary/notices.model.html.md#notices.model.Receipt)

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
  [`Iterable`](https://docs.python.org/3/library/typing.html#typing.Iterable)[[`Event`](_autosummary/notices.model.html.md#notices.model.Event)]

#### retract(receipt, `*`, reason='done')

Withdraw the copy from the person’s attention (`reason`: done, cancel, replaced).

* **Return type:**
  [`Receipt`](_autosummary/notices.model.html.md#notices.model.Receipt)

#### send(notice, \*, at=None, links=<function no_links>)

Deliver `notice` now, or schedule it for `at` (only if it can schedule).

* **Return type:**
  [`Receipt`](_autosummary/notices.model.html.md#notices.model.Receipt)

#### update(receipt, notice, \*, at=None, links=<function no_links>)

Change the copy `receipt` points at to say `notice`.

* **Return type:**
  [`Receipt`](_autosummary/notices.model.html.md#notices.model.Receipt)

### *exception* notices.channels.UnknownPlugin

Bases: [`LookupError`](https://docs.python.org/3/builtins/exceptions.html#LookupError)

No channel plugin by that name; the message lists the ones there are.

### *exception* notices.channels.Unsupported

Bases: [`NotImplementedError`](https://docs.python.org/3/builtins/exceptions.html#NotImplementedError)

This channel cannot do this operation.

### notices.channels.make_channel(name, settings=None)

A channel instance called `name`; `settings['plugin']` picks the plugin (default: `name`).

* **Return type:**
  [`Channel`](_autosummary/notices.channels.base.html.md#notices.channels.base.Channel)

### notices.channels.plugins()

Every plugin name and where it lives: built-in first, then entry points.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### notices.channels.register_channel(name, ref)

Add a plugin at run time, as `"module:Factory"` (the entry-point form).

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

### Modules

| [`apple_calendar`](_autosummary/notices.channels.apple_calendar.html.md#module-notices.channels.apple_calendar)   | Apple Calendar channel (macOS, through AppleScript; iCloud carries it to the phone).   |
|----------------------------------------------------------------------------------------------------------|----------------------------------------------------------------------------------------|
| [`apple_reminders`](_autosummary/notices.channels.apple_reminders.html.md#module-notices.channels.apple_reminders) | Apple Reminders channel (macOS, through AppleScript; iCloud carries it to the phone).  |
| [`base`](_autosummary/notices.channels.base.html.md#module-notices.channels.base)                       | The plugin contract: what a channel implements, and the helpers every plugin shares.   |
| [`digest`](_autosummary/notices.channels.digest.html.md#module-notices.channels.digest)                   | The daily digest: a channel that collects notices, and one summary that delivers them. |
| [`google_calendar`](_autosummary/notices.channels.google_calendar.html.md#module-notices.channels.google_calendar) | Google Calendar channel: a notice becomes an event with a popup reminder at its start. |
| [`macos`](_autosummary/notices.channels.macos.html.md#module-notices.channels.macos)                     | macOS notification-banner channel: send only, never leaves the machine.                |
| [`ntfy`](_autosummary/notices.channels.ntfy.html.md#module-notices.channels.ntfy)                       | ntfy: push notifications to a phone through an ntfy server (ntfy.sh or self-hosted).   |
| [`recording`](_autosummary/notices.channels.recording.html.md#module-notices.channels.recording)             | A channel that sends nothing and remembers everything: for tests, demos and dry runs.  |
| [`slack`](_autosummary/notices.channels.slack.html.md#module-notices.channels.slack)                     | Slack channel: a message in a channel or a DM, with link buttons, via the Web API.     |
| [`slack_webhook`](_autosummary/notices.channels.slack_webhook.html.md#module-notices.channels.slack_webhook)     | Slack incoming webhook: post a message with nothing but the webhook URL.               |


# _autosummary/notices.channels.apple_calendar.html.md

# notices.channels.apple_calendar

Apple Calendar channel (macOS, through AppleScript; iCloud carries it to the phone).

A notice becomes an event in one calendar (setting `calendar`, default `"notices"`,
created if missing): summary is the title, it starts at `at` (else `due`, else now)
and lasts `notice.duration_min` minutes, with one display alarm at the start. The
description ends with `notices:<notice id>`; the handle is the event `uid`. A calendar
has no completion state, so there is no read-back in v1.

### Module Attributes

| [`APP_ID`](_autosummary/notices.channels.apple_calendar.html.md#notices.channels.apple_calendar.APP_ID)      | The app this channel controls, as macOS names it.               |
|--------------------------------------------------------------|-----------------------------------------------------------------|
| [`CALENDAR`](_autosummary/notices.channels.apple_calendar.html.md#notices.channels.apple_calendar.CALENDAR)    | Where a copy keeps the name of its calendar, in `Receipt.raw`.  |
| [`NO_CALENDAR`](_autosummary/notices.channels.apple_calendar.html.md#notices.channels.apple_calendar.NO_CALENDAR) | The scripts' own error number for a calendar that is not there. |

### Functions

| `description_text`(notice)                                                              |                                                                                  |
|-----------------------------------------------------------------------------------------|----------------------------------------------------------------------------------|
| [`find_script`](_autosummary/notices.channels.apple_calendar.html.md#notices.channels.apple_calendar.find_script)(notice_id, \*[, calendar]) | The uid of the event whose description ends with this notice's line, or nothing. |
| `retract_script`(handle, \*[, calendar])                                                |                                                                                  |
| `send_script`(notice, \*[, at, calendar])                                               |                                                                                  |
| [`times`](_autosummary/notices.channels.apple_calendar.html.md#notices.channels.apple_calendar.times)(notice, \*[, at])                | `(start, end)`: `at`, else `due`, else now; plus the duration.                   |
| `update_script`(handle, notice, \*[, at, calendar])                                     |                                                                                  |

### Classes

| [`AppleCalendarChannel`](_autosummary/notices.channels.apple_calendar.html.md#notices.channels.apple_calendar.AppleCalendarChannel)([name, run])   | Calendar on this Mac.   |
|--------------------------------------------------------------------------------------|-------------------------|

### notices.channels.apple_calendar.APP_ID *= 'com.apple.iCal'*

The app this channel controls, as macOS names it.

### *class* notices.channels.apple_calendar.AppleCalendarChannel(name=None, \*, run=<function run>, \*\*settings)

Bases: [`Channel`](_autosummary/notices.channels.base.html.md#notices.channels.base.Channel)

Calendar on this Mac. Settings: `calendar`. `run` is the test seam.

#### access_granted()

Whether the OS says, without asking the person anything, that this channel may be
used: `None` when it cannot say. `True` turns an unanswered call from “a prompt
is probably waiting” into “the app is slow”, which is left alone far less long: say
it only in a channel that has [`find()`](_autosummary/notices.channels.apple_calendar.html.md#notices.channels.apple_calendar.AppleCalendarChannel.find), or each retry could leave another copy.

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### access_problem(error)

Why `error` means this channel may not be used at all (access refused, or a
permission prompt left unanswered), else `None`. The notifier then leaves the
channel alone for a while instead of asking again on every call.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### check()

Is this channel set up? `{"ok": bool, "detail": str}`; never sends anything.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

#### find(notice)

The handle of an open copy of `notice` already on this channel, else `None`.
Asked only after a send that got no answer; a channel that cannot tell says `None`.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### retract(receipt, `*`, reason='done')

Withdraw the copy from the person’s attention (`reason`: done, cancel, replaced).

* **Return type:**
  [`Receipt`](_autosummary/notices.model.html.md#notices.model.Receipt)

#### send(notice, \*, at=None, links=<function no_links>)

Deliver `notice` now, or schedule it for `at` (only if it can schedule).

* **Return type:**
  [`Receipt`](_autosummary/notices.model.html.md#notices.model.Receipt)

#### update(receipt, notice, \*, at=None, links=<function no_links>)

Change the copy `receipt` points at to say `notice`.

* **Return type:**
  [`Receipt`](_autosummary/notices.model.html.md#notices.model.Receipt)

### notices.channels.apple_calendar.CALENDAR *= 'calendar'*

Where a copy keeps the name of its calendar, in `Receipt.raw`.

### notices.channels.apple_calendar.NO_CALENDAR *= 9001*

The scripts’ own error number for a calendar that is not there.

### notices.channels.apple_calendar.find_script(notice_id, `*`, calendar='notices')

The uid of the event whose description ends with this notice’s line, or nothing.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### notices.channels.apple_calendar.times(notice, `*`, at=None)

`(start, end)`: `at`, else `due`, else now; plus the duration.


# _autosummary/notices.channels.apple_reminders.html.md

# notices.channels.apple_reminders

Apple Reminders channel (macOS, through AppleScript; iCloud carries it to the phone).

A notice becomes a reminder in one list (setting `list`, default `"notices"`, created
if missing). The device fires the alarm, so there is no scheduling horizon. The reminder’s
body holds the text, the url and, last, `notices:<notice id>`; an address in the body is
what the app shows as something to tap (its own URL field cannot be written by a script).
[`AppleRemindersChannel.amend()`](_autosummary/notices.channels.apple_reminders.html.md#notices.channels.apple_reminders.AppleRemindersChannel.amend) changes the words alone, so nothing rings again. The native checkbox is Done, and
[`AppleRemindersChannel.poll()`](_autosummary/notices.channels.apple_reminders.html.md#notices.channels.apple_reminders.AppleRemindersChannel.poll) reads completion back in ONE osascript call (Reminders
scripting is slow, so reads are batched over the whole list).

The first use triggers the macOS Automation prompt (“<terminal> wants to control
Reminders”); `check()` is the call that surfaces it.

### Module Attributes

| [`APP_ID`](_autosummary/notices.channels.apple_reminders.html.md#notices.channels.apple_reminders.APP_ID)             | The app this channel controls, as macOS names it.                                       |
|---------------------------------------------------------------------|-----------------------------------------------------------------------------------------|
| [`URGENCY_MAP`](_autosummary/notices.channels.apple_reminders.html.md#notices.channels.apple_reminders.URGENCY_MAP)        | 0 none, 1 high, 5 medium, 9 low.                                                        |
| [`COMPLETING_REASONS`](_autosummary/notices.channels.apple_reminders.html.md#notices.channels.apple_reminders.COMPLETING_REASONS) | Retract reasons that mean "finished" (mark completed) rather than "withdrawn" (delete). |

### Functions

| [`amend_script`](_autosummary/notices.channels.apple_reminders.html.md#notices.channels.apple_reminders.amend_script)(handle, notice)                   | Set the title and the body, and nothing else: no date, no priority, no done mark.                                                                                                                          |
|-------------------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`body_text`](_autosummary/notices.channels.apple_reminders.html.md#notices.channels.apple_reminders.body_text)(notice)                              | Description, then the url (unless the description has it), then the final `notices:<id>` line.                                                                                                             |
| [`events_from_poll`](_autosummary/notices.channels.apple_reminders.html.md#notices.channels.apple_reminders.events_from_poll)(output, receipts, \*, source) | Events for receipts whose reminder is completed (`done`) or gone (`dismissed`).                                                                                                                            |
| [`find_script`](_autosummary/notices.channels.apple_reminders.html.md#notices.channels.apple_reminders.find_script)(notice_id, \*[, list_name, ...])   | The id of the open reminder whose body ends with this notice's line, or nothing; with `ticked_since`, of the completed one made from that time on: an older one is from an earlier sending of the same id. |
| [`poll_script`](_autosummary/notices.channels.apple_reminders.html.md#notices.channels.apple_reminders.poll_script)(list_name)                         | One call: `id<TAB>completed` per reminder in the list (bulk property fetch).                                                                                                                               |
| `retract_script`(handle, \*, complete)                                                          |                                                                                                                                                                                                            |
| `send_script`(notice, \*[, at, list_name])                                                      |                                                                                                                                                                                                            |
| `update_script`(handle, notice, \*[, at])                                                       |                                                                                                                                                                                                            |

### Classes

| [`AppleRemindersChannel`](_autosummary/notices.channels.apple_reminders.html.md#notices.channels.apple_reminders.AppleRemindersChannel)([name, run])   | Reminders list on this Mac.   |
|---------------------------------------------------------------------------------------|-------------------------------|

### notices.channels.apple_reminders.APP_ID *= 'com.apple.reminders'*

The app this channel controls, as macOS names it.

### *class* notices.channels.apple_reminders.AppleRemindersChannel(name=None, \*, run=<function run>, \*\*settings)

Bases: [`Channel`](_autosummary/notices.channels.base.html.md#notices.channels.base.Channel)

Reminders list on this Mac. Settings: `list`. `run` is the test seam.

#### access_granted()

Whether the OS says, without asking the person anything, that this channel may be
used: `None` when it cannot say. `True` turns an unanswered call from “a prompt
is probably waiting” into “the app is slow”, which is left alone far less long: say
it only in a channel that has [`find()`](_autosummary/notices.channels.apple_reminders.html.md#notices.channels.apple_reminders.AppleRemindersChannel.find), or each retry could leave another copy.

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### access_problem(error)

Why `error` means this channel may not be used at all (access refused, or a
permission prompt left unanswered), else `None`. The notifier then leaves the
channel alone for a while instead of asking again on every call.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### amend(receipt, notice)

Change the words of the copy `receipt` points at, and nothing else: no new
alert, its times and its done mark left as they are (only with `amend`).

* **Return type:**
  [`Receipt`](_autosummary/notices.model.html.md#notices.model.Receipt)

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
  [`Iterable`](https://docs.python.org/3/library/typing.html#typing.Iterable)[[`Event`](_autosummary/notices.model.html.md#notices.model.Event)]

#### retract(receipt, `*`, reason='done')

Withdraw the copy from the person’s attention (`reason`: done, cancel, replaced).

* **Return type:**
  [`Receipt`](_autosummary/notices.model.html.md#notices.model.Receipt)

#### send(notice, \*, at=None, links=<function no_links>)

Deliver `notice` now, or schedule it for `at` (only if it can schedule).

* **Return type:**
  [`Receipt`](_autosummary/notices.model.html.md#notices.model.Receipt)

#### update(receipt, notice, \*, at=None, links=<function no_links>)

Change the copy `receipt` points at to say `notice`.

* **Return type:**
  [`Receipt`](_autosummary/notices.model.html.md#notices.model.Receipt)

### notices.channels.apple_reminders.COMPLETING_REASONS *= frozenset({'done'})*

Retract reasons that mean “finished” (mark completed) rather than “withdrawn” (delete).

### notices.channels.apple_reminders.URGENCY_MAP *= {'high': 1, 'low': 9, 'min': 9, 'normal': 5, 'urgent': 1}*

0 none, 1 high, 5 medium, 9 low.

* **Type:**
  Reminders AppleScript priority

### notices.channels.apple_reminders.amend_script(handle, notice)

Set the title and the body, and nothing else: no date, no priority, no done mark.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### notices.channels.apple_reminders.body_text(notice)

Description, then the url (unless the description has it), then the final
`notices:<id>` line.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### notices.channels.apple_reminders.events_from_poll(output, receipts, `*`, source)

Events for receipts whose reminder is completed (`done`) or gone (`dismissed`).

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`Event`](_autosummary/notices.model.html.md#notices.model.Event)]

### notices.channels.apple_reminders.find_script(notice_id, `*`, list_name='notices', ticked_since=None)

The id of the open reminder whose body ends with this notice’s line, or nothing; with
`ticked_since`, of the completed one made from that time on: an older one is from an
earlier sending of the same id.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### notices.channels.apple_reminders.poll_script(list_name)

One call: `id<TAB>completed` per reminder in the list (bulk property fetch).

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)


# _autosummary/notices.channels.base.html.md

# notices.channels.base

The plugin contract: what a channel implements, and the helpers every plugin shares.

A channel is a small class. It declares [`Capabilities`](_autosummary/notices.model.html.md#notices.model.Capabilities) honestly
(what it really does, not what the service could do) and implements `send`; the other
operations are optional and raise [`Unsupported`](_autosummary/notices.channels.base.html.md#notices.channels.base.Unsupported) by default, which the facade
reads as “this channel cannot”. The facade, not the plugin, decides *whether* to call:
it checks capabilities, holds real sends under a test run, redacts for public relays,
and turns any exception into a failed receipt. A plugin only translates.

Each operation returns a [`Receipt`](_autosummary/notices.model.html.md#notices.model.Receipt) (the facade fills in status,
fingerprint and time) or, for `poll`, [`Event`](_autosummary/notices.model.html.md#notices.model.Event) objects.

`links` is how a plugin makes a button that comes back: `links(notice_id, kind,
value)` returns a URL that, when opened or requested, puts an event in the reply inbox
(or `None` when no inbox is configured, in which case the plugin leaves the button out
and says so in `notes`).

### Module Attributes

| [`LinkMaker`](_autosummary/notices.channels.base.html.md#notices.channels.base.LinkMaker)   | `links(notice_id, kind, value) -> url | None`   |
|--------------------------------------------------------------|-------------------------------------------------|

### Functions

| [`http`](_autosummary/notices.channels.base.html.md#notices.channels.base.http)(method, url, \*[, data, headers, ...])   | One HTTP request with the standard library; `opener` is the test seam.            |
|------------------------------------------------------------------------------------------------|-----------------------------------------------------------------------------------|
| [`is_real_send_allowed`](_autosummary/notices.channels.base.html.md#notices.channels.base.is_real_send_allowed)()                        | False in a test run that has not opted in; the facade holds real sends then.      |
| `no_links`(notice_id, kind[, value])                                                           |                                                                                   |
| [`run`](_autosummary/notices.channels.base.html.md#notices.channels.base.run)(cmd, \*[, input, timeout])                | Run a helper command; return stdout, raise `RuntimeError` with stderr on failure. |

### Classes

| [`Channel`](_autosummary/notices.channels.base.html.md#notices.channels.base.Channel)([name])   | Base class for channels.   |
|--------------------------------------------------------------------|----------------------------|

### Exceptions

| [`CopyGone`](_autosummary/notices.channels.base.html.md#notices.channels.base.CopyGone)                       | The copy to change is not there any more: the person deleted it in the app.   |
|---------------------------------------------------------------------------------|-------------------------------------------------------------------------------|
| [`HttpError`](_autosummary/notices.channels.base.html.md#notices.channels.base.HttpError)(message, \*, status) | A 4xx or 5xx answer; `status` is the HTTP code, the message carries the body. |
| [`Unsupported`](_autosummary/notices.channels.base.html.md#notices.channels.base.Unsupported)                    | This channel cannot do this operation.                                        |

### *class* notices.channels.base.Channel(name=None, \*\*settings)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Base class for channels. Subclasses set `plugin`, `capabilities` and `send`.

`real` says whether the channel reaches outside the process; real channels are held
by the facade under a test run. `settings` are this instance’s configuration (from
`[channels.<name>]`), with secret references left unresolved until used.

#### access_granted()

Whether the OS says, without asking the person anything, that this channel may be
used: `None` when it cannot say. `True` turns an unanswered call from “a prompt
is probably waiting” into “the app is slow”, which is left alone far less long: say
it only in a channel that has [`find()`](_autosummary/notices.channels.base.html.md#notices.channels.base.Channel.find), or each retry could leave another copy.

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
  [`Receipt`](_autosummary/notices.model.html.md#notices.model.Receipt)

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
  [`Iterable`](https://docs.python.org/3/library/typing.html#typing.Iterable)[[`Event`](_autosummary/notices.model.html.md#notices.model.Event)]

#### retract(receipt, `*`, reason='done')

Withdraw the copy from the person’s attention (`reason`: done, cancel, replaced).

* **Return type:**
  [`Receipt`](_autosummary/notices.model.html.md#notices.model.Receipt)

#### send(notice, \*, at=None, links=<function no_links>)

Deliver `notice` now, or schedule it for `at` (only if it can schedule).

* **Return type:**
  [`Receipt`](_autosummary/notices.model.html.md#notices.model.Receipt)

#### update(receipt, notice, \*, at=None, links=<function no_links>)

Change the copy `receipt` points at to say `notice`.

* **Return type:**
  [`Receipt`](_autosummary/notices.model.html.md#notices.model.Receipt)

### *exception* notices.channels.base.CopyGone

Bases: [`RuntimeError`](https://docs.python.org/3/builtins/exceptions.html#RuntimeError)

The copy to change is not there any more: the person deleted it in the app.

Raised by [`Channel.update()`](_autosummary/notices.channels.base.html.md#notices.channels.base.Channel.update); the notifier then sends the notice anew.

### *exception* notices.channels.base.HttpError(message, `*`, status)

Bases: [`RuntimeError`](https://docs.python.org/3/builtins/exceptions.html#RuntimeError)

A 4xx or 5xx answer; `status` is the HTTP code, the message carries the body.

### notices.channels.base.LinkMaker

`links(notice_id, kind, value) -> url | None`

alias of `Callable`[[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str), `str | None`], `str | None`]

### *exception* notices.channels.base.Unsupported

Bases: [`NotImplementedError`](https://docs.python.org/3/builtins/exceptions.html#NotImplementedError)

This channel cannot do this operation.

### notices.channels.base.http(method, url, `*`, data=None, headers=None, timeout=15, opener=None)

One HTTP request with the standard library; `opener` is the test seam.

Returns `(status, body)`; raises [`HttpError`](_autosummary/notices.channels.base.html.md#notices.channels.base.HttpError) (`.status`) on 4xx/5xx.

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`int`](https://docs.python.org/3/builtins/functions.html#int), [`bytes`](https://docs.python.org/3/builtins/stdtypes.html#bytes)]

### notices.channels.base.is_real_send_allowed()

False in a test run that has not opted in; the facade holds real sends then.

pytest sets `PYTEST_CURRENT_TEST` for each test; a suite can set
`NOTICES_UNDER_TEST=1` for the whole session. `NOTICES_ALLOW_UNDER_TEST=1` is the
explicit opt-in for a test that fakes the transport and wants the real path.

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### notices.channels.base.run(cmd, `*`, input=None, timeout=30)

Run a helper command; return stdout, raise `RuntimeError` with stderr on failure.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)


# _autosummary/notices.channels.digest.html.md

# notices.channels.digest

The daily digest: a channel that collects notices, and one summary that delivers them.

Route what can wait to it (`match = { tier = 3 }` with `channels = ["digest"]`); nothing
reaches the person then. [`send_digest()`](_autosummary/notices.channels.digest.html.md#notices.channels.digest.send_digest) (`notices digest NAME`, run once a day by
the same scheduler that runs `tick`) sends one notice listing what was collected to a real
channel, and forgets what it sent. A notice withdrawn before that, or one that has since reached
the person on another channel, is not mentioned.

### Module Attributes

| [`DIGEST_KIND`](_autosummary/notices.channels.digest.html.md#notices.channels.digest.DIGEST_KIND)   | What the summary notice is called and filed under (so routes and tiers can see it).    |
|----------------------------------------------------------------|----------------------------------------------------------------------------------------|
| [`TEXT_MAX`](_autosummary/notices.channels.digest.html.md#notices.channels.digest.TEXT_MAX)      | under what Slack, the channel with the longest messages, takes as plain text (40,000). |

### Functions

| [`send_digest`](_autosummary/notices.channels.digest.html.md#notices.channels.digest.send_digest)(notifier, to, \*[, channel])   | Send what `channel` collected as one notice on `to`; `[]` when nothing waits.   |
|---------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------|

### Classes

| [`DigestChannel`](_autosummary/notices.channels.digest.html.md#notices.channels.digest.DigestChannel)([name, store, path])   | Keeps each notice routed to it until [`send_digest()`](_autosummary/notices.channels.digest.html.md#notices.channels.digest.send_digest) lists them.   |
|---------------------------------------------------------------------------------------|-------------------------------------------------------------------------------------------------------------------|

### notices.channels.digest.DIGEST_KIND *= 'digest'*

What the summary notice is called and filed under (so routes and tiers can see it).

### *class* notices.channels.digest.DigestChannel(name=None, `*`, store=None, path=None, \*\*settings)

Bases: [`Channel`](_autosummary/notices.channels.base.html.md#notices.channels.base.Channel)

Keeps each notice routed to it until [`send_digest()`](_autosummary/notices.channels.digest.html.md#notices.channels.digest.send_digest) lists them.

`store` is any `MutableMapping[str, dict]`; by default JSON files under the data folder
(`path` moves them). With the default the channel counts as real, and as with the ledger a
test run that did not say where (`path` or `$NOTICES_HOME`) keeps it in memory.

#### items()

What is waiting, oldest first.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)]]

#### retract(receipt, `*`, reason='done')

Withdraw the copy from the person’s attention (`reason`: done, cancel, replaced).

* **Return type:**
  [`Receipt`](_autosummary/notices.model.html.md#notices.model.Receipt)

#### send(notice, \*, at=None, links=<function no_links>)

Deliver `notice` now, or schedule it for `at` (only if it can schedule).

* **Return type:**
  [`Receipt`](_autosummary/notices.model.html.md#notices.model.Receipt)

#### update(receipt, notice, \*, at=None, links=<function no_links>)

Change the copy `receipt` points at to say `notice`.

* **Return type:**
  [`Receipt`](_autosummary/notices.model.html.md#notices.model.Receipt)

### notices.channels.digest.TEXT_MAX *= 30000*

under what Slack, the channel with the
longest messages, takes as plain text (40,000).

* **Type:**
  The most characters of lines in one summary

### notices.channels.digest.send_digest(notifier, to, `*`, channel='digest')

Send what `channel` collected as one notice on `to`; `[]` when nothing waits.

The collected items are forgotten only once `to` has taken the summary: after a failure
they are in the next one, and so are those beyond `TEXT_MAX` characters. A public relay
is refused unless every collected notice was sent with `reveal=True`: each notice keeps
its own choice.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`Receipt`](_autosummary/notices.model.html.md#notices.model.Receipt)]


# _autosummary/notices.channels.google_calendar.html.md

# notices.channels.google_calendar

Google Calendar channel: a notice becomes an event with a popup reminder at its start.

Setup for one person:

1. In Google Cloud Console create a project and enable the *Google Calendar API*.
2. Configure the OAuth consent screen, then **publish it** (status “In production”). In
   “Testing” status Google expires refresh tokens after 7 days. An unverified production
   app only shows a warning screen, which is fine for yourself.
3. Create an OAuth client of type *Desktop app*; keep its client id and secret.
4. Run [`authorize()`](_autosummary/notices.channels.google_calendar.html.md#notices.channels.google_calendar.authorize) once (it opens a browser and listens on a loopback port) and store
   the refresh token it returns, e.g. in the macOS Keychain.
5. Point the settings at them: `client_id`, `client_secret`, `refresh_token` are secret
   references (defaults `env:GOOGLE_CLIENT_ID`, `env:GOOGLE_CLIENT_SECRET`,
   `env:GOOGLE_REFRESH_TOKEN`).

Settings: `calendar` (default `primary`), the three secret references,
`links_in_description` (default `False`), `opener` (test seam), `clock` (test seam).

Why action links stay out of the description by default: calendar and mail scanners may
prefetch any link in an event, and a prefetched “Done” link would fire the Done. Set
`links_in_description=True` only if you accept that. Without links, the event has no
buttons; `readback` reports a deleted event as `dismissed`.

The handle is the Google event id. The notice id is kept in the description
(`notices:<id>`) and in `extendedProperties.private.notices_id`.

### Module Attributes

| [`CALENDAR`](_autosummary/notices.channels.google_calendar.html.md#notices.channels.google_calendar.CALENDAR)   | Where a copy keeps the id of its calendar, in `Receipt.raw`.   |
|-------------------------------------------------------------|----------------------------------------------------------------|

### Functions

| [`authorize`](_autosummary/notices.channels.google_calendar.html.md#notices.channels.google_calendar.authorize)(client_id, client_secret, \*[, ...])   | Run the installed-app OAuth flow once and return the refresh token.                 |
|---------------------------------------------------------------------------------------------------|-------------------------------------------------------------------------------------|
| [`build_auth_url`](_autosummary/notices.channels.google_calendar.html.md#notices.channels.google_calendar.build_auth_url)(client_id, redirect_uri, state)   | The consent URL; `access_type=offline` and `prompt=consent` ensure a refresh token. |
| [`exchange_code`](_autosummary/notices.channels.google_calendar.html.md#notices.channels.google_calendar.exchange_code)(client_id, client_secret, ...)     | Trade the authorization code for tokens; return the refresh token.                  |

### Classes

| [`GoogleCalendarChannel`](_autosummary/notices.channels.google_calendar.html.md#notices.channels.google_calendar.GoogleCalendarChannel)([name])   | Creates, moves and deletes Google Calendar events; reads back deletions.   |
|----------------------------------------------------------------------------------|----------------------------------------------------------------------------|

### notices.channels.google_calendar.CALENDAR *= 'calendar'*

Where a copy keeps the id of its calendar, in `Receipt.raw`.

### *class* notices.channels.google_calendar.GoogleCalendarChannel(name=None, \*\*settings)

Bases: [`Channel`](_autosummary/notices.channels.base.html.md#notices.channels.base.Channel)

Creates, moves and deletes Google Calendar events; reads back deletions.

#### check()

Is this channel set up? `{"ok": bool, "detail": str}`; never sends anything.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

#### poll(receipts)

A `dismissed` event for each copy the person deleted from their calendar.

* **Return type:**
  [`Iterable`](https://docs.python.org/3/library/typing.html#typing.Iterable)[[`Event`](_autosummary/notices.model.html.md#notices.model.Event)]

#### retract(receipt, `*`, reason='done')

Withdraw the copy from the person’s attention (`reason`: done, cancel, replaced).

* **Return type:**
  [`Receipt`](_autosummary/notices.model.html.md#notices.model.Receipt)

#### send(notice, \*, at=None, links=<function no_links>)

Deliver `notice` now, or schedule it for `at` (only if it can schedule).

* **Return type:**
  [`Receipt`](_autosummary/notices.model.html.md#notices.model.Receipt)

#### update(receipt, notice, \*, at=None, links=<function no_links>)

Change the copy `receipt` points at to say `notice`.

* **Return type:**
  [`Receipt`](_autosummary/notices.model.html.md#notices.model.Receipt)

### notices.channels.google_calendar.authorize(client_id, client_secret, `*`, port=0, open_browser=True, timeout=300, opener=None, on_url=None)

Run the installed-app OAuth flow once and return the refresh token.

Listens on `127.0.0.1:<port>` (`0`: any free port) for Google’s redirect. The URL to
visit goes to the browser when `open_browser` and to `on_url` if given (so a caller
can print it). The token is returned, never printed: store it (e.g. in the Keychain).

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### notices.channels.google_calendar.build_auth_url(client_id, redirect_uri, state)

The consent URL; `access_type=offline` and `prompt=consent` ensure a refresh token.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### notices.channels.google_calendar.exchange_code(client_id, client_secret, code, redirect_uri, `*`, opener=None)

Trade the authorization code for tokens; return the refresh token.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)


# _autosummary/notices.channels.macos.html.md

# notices.channels.macos

macOS notification-banner channel: send only, never leaves the machine.

Uses `terminal-notifier` when it is on `PATH` (it can open a URL on click and
replaces a banner that shares a `-group`), else `osascript`’s `display notification`
(no click action, so a notice url is dropped and the receipt says so). The facade holds
real sends under a test run; this plugin only translates.

### Classes

| [`MacosChannel`](_autosummary/notices.channels.macos.html.md#notices.channels.macos.MacosChannel)([name, run, which])   | Banner on this Mac.   |
|-------------------------------------------------------------------------------------|-----------------------|

### *class* notices.channels.macos.MacosChannel(name=None, \*, run=<function run>, which=<function which>, \*\*settings)

Bases: [`Channel`](_autosummary/notices.channels.base.html.md#notices.channels.base.Channel)

Banner on this Mac. Settings: none. `run` is the test seam (also `which`).

#### check()

Is this channel set up? `{"ok": bool, "detail": str}`; never sends anything.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

#### send(notice, \*, at=None, links=<function no_links>)

Deliver `notice` now, or schedule it for `at` (only if it can schedule).

* **Return type:**
  [`Receipt`](_autosummary/notices.model.html.md#notices.model.Receipt)


# _autosummary/notices.channels.ntfy.html.md

# notices.channels.ntfy

ntfy: push notifications to a phone through an ntfy server (ntfy.sh or self-hosted).

The best “send and tap” channel: priorities, up to three action buttons, server-side
scheduling, and update / retract by *sequence id*. The notice id is turned into an
ntfy-safe sequence id ([`sequence_id()`](_autosummary/notices.channels.ntfy.html.md#notices.channels.ntfy.sequence_id)), so [`NtfyChannel.update()`](_autosummary/notices.channels.ntfy.html.md#notices.channels.ntfy.NtfyChannel.update) and
[`NtfyChannel.retract()`](_autosummary/notices.channels.ntfy.html.md#notices.channels.ntfy.NtfyChannel.retract) address the same message the first send created.

Settings (all keyword arguments, all optional):

- `topic`: a secret reference (see [`notices.secrets`](_autosummary/notices.secrets.html.md#module-notices.secrets)), default `env:NTFY_TOPIC`.
  A topic on a public server is a shared secret: anyone who knows it can read it. It is
  resolved when sending, never when constructing.
- `server`: default `$NTFY_URL`, else `https://ntfy.sh`. It may be under a sub-path
  (`https://host.example/ntfy`).
- `token`: a secret reference for an access token, sent as a Bearer token. It is the one
  way to give a token: with ntfy’s `?auth=` in `server` a message cannot be withdrawn.
- `exposure`: `public` (default: the facade redacts unless `Notice.reveal`) or
  `private` for a self-hosted server only you can read.
- `reliable_retract`: set `True` only when you have verified that on your server a
  DELETE stops a scheduled message. Measured on ntfy.sh on 2026-11-19: the DELETE is
  acknowledged but the scheduled original is delivered anyway.
- `opener`: the test seam passed to [`notices.channels.base.http()`](_autosummary/notices.channels.base.html.md#notices.channels.base.http).

Limits, declared in `NtfyChannel.capabilities` rather than hidden:

- scheduling reaches at most 3 days ahead (the server default); the facade defers
  anything further and sends it from `tick`;
- retracting a *scheduled* message is not reliable on ntfy.sh (see above);
- whether the iOS app honours update, clear, delete and every action type is unverified.

Reference: `docs/research/2026-12-05-channel-affordances.md` section 1, and
[https://docs.ntfy.sh/publish/](https://docs.ntfy.sh/publish/).

### Module Attributes

| [`SERVER_ENV`](_autosummary/notices.channels.ntfy.html.md#notices.channels.ntfy.SERVER_ENV)       | The environment variable that names the ntfy server where settings name none.                                                             |
|-------------------------------------------------------------------|-------------------------------------------------------------------------------------------------------------------------------------------|
| [`SCHEDULE_HORIZON`](_autosummary/notices.channels.ntfy.html.md#notices.channels.ntfy.SCHEDULE_HORIZON) | ntfy.sh's server-side maximum delay is 3 days; stay a little inside it.                                                                   |
| [`CLEAR`](_autosummary/notices.channels.ntfy.html.md#notices.channels.ntfy.CLEAR)            | The `value` of a `view` action whose tap also dismisses the notification.                                                                 |
| [`PRIORITY`](_autosummary/notices.channels.ntfy.html.md#notices.channels.ntfy.PRIORITY)         | ntfy's priority levels, one to one with [`notices.model.URGENCIES`](_autosummary/notices.model.html.md#notices.model.URGENCIES). |
| [`MIN_DELAY`](_autosummary/notices.channels.ntfy.html.md#notices.channels.ntfy.MIN_DELAY)        | ntfy refuses a delay shorter than this; anything closer is sent now.                                                                      |
| [`BASE_FEATURES`](_autosummary/notices.channels.ntfy.html.md#notices.channels.ntfy.BASE_FEATURES)    | The features always declared; `reliable_retract` is added by the setting.                                                                 |

### Functions

| [`ntfy_server`](_autosummary/notices.channels.ntfy.html.md#notices.channels.ntfy.ntfy_server)([server])   | `server` as given, else `$NTFY_URL`, else `https://ntfy.sh`; no trailing slash.       |
|--------------------------------------------------------------------------|---------------------------------------------------------------------------------------|
| [`sequence_id`](_autosummary/notices.channels.ntfy.html.md#notices.channels.ntfy.sequence_id)(notice_id)  | An ntfy-safe sequence id for a notice id: a hash, so the id never shows on the relay. |

### Classes

| [`NtfyChannel`](_autosummary/notices.channels.ntfy.html.md#notices.channels.ntfy.NtfyChannel)([name, topic, server, token, ...])   | Publish notices to an ntfy topic; see the module docstring for settings and limits.   |
|---------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------|

### notices.channels.ntfy.BASE_FEATURES *= ('schedule', 'update', 'retract', 'actions', 'urgency')*

The features always declared; `reliable_retract` is added by the setting.

### notices.channels.ntfy.CLEAR *= 'clear'*

The `value` of a `view` action whose tap also dismisses the notification. A reply
button always does.

### notices.channels.ntfy.MIN_DELAY *= datetime.timedelta(seconds=10)*

ntfy refuses a delay shorter than this; anything closer is sent now.

### *class* notices.channels.ntfy.NtfyChannel(name=None, `*`, topic='env:NTFY_TOPIC', server=None, token=None, exposure='public', reliable_retract=False, opener=None, \*\*settings)

Bases: [`Channel`](_autosummary/notices.channels.base.html.md#notices.channels.base.Channel)

Publish notices to an ntfy topic; see the module docstring for settings and limits.

#### check()

Whether the topic resolves. Never sends and never raises.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

#### retract(receipt, `*`, reason='done')

`DELETE /<topic>/<sequence_id>`; `reason` is ignored by ntfy.

* **Return type:**
  [`Receipt`](_autosummary/notices.model.html.md#notices.model.Receipt)

#### send(notice, \*, at=None, links=<function no_links>)

Publish now, or with a `delay` timestamp when `at` is given.

* **Return type:**
  [`Receipt`](_autosummary/notices.model.html.md#notices.model.Receipt)

#### update(receipt, notice, \*, at=None, links=<function no_links>)

Publish again under the same sequence id, which replaces the message.

* **Return type:**
  [`Receipt`](_autosummary/notices.model.html.md#notices.model.Receipt)

### notices.channels.ntfy.PRIORITY *= {'high': 4, 'low': 2, 'min': 1, 'normal': 3, 'urgent': 5}*

ntfy’s priority levels, one to one with [`notices.model.URGENCIES`](_autosummary/notices.model.html.md#notices.model.URGENCIES).

### notices.channels.ntfy.SCHEDULE_HORIZON *= datetime.timedelta(days=2, seconds=86100)*

ntfy.sh’s server-side maximum delay is 3 days; stay a little inside it.

### notices.channels.ntfy.SERVER_ENV *= 'NTFY_URL'*

The environment variable that names the ntfy server where settings name none.

### notices.channels.ntfy.ntfy_server(server=None)

`server` as given, else `$NTFY_URL`, else `https://ntfy.sh`; no trailing slash.

The one place that decides which server a channel and the reply inbox talk to. Which
server is *private* is not decided here: `exposure` stays `public` (the facade
redacts) until the settings say `private`, because guessing wrong reveals text.

```pycon
>>> ntfy_server("https://ntfy.example/")
'https://ntfy.example'
```

A setting wins over `$NTFY_URL`; a value without `http://` or `https://` is refused.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### notices.channels.ntfy.sequence_id(notice_id)

An ntfy-safe sequence id for a notice id: a hash, so the id never shows on the relay.

```pycon
>>> sid = sequence_id("owner/repo#12")
>>> sid.startswith("n") and len(sid) == 21 and sid.isalnum()
True
>>> sequence_id("a b/c") != sequence_id("a_b/c")
True
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)


# _autosummary/notices.channels.recording.html.md

# notices.channels.recording

A channel that sends nothing and remembers everything: for tests, demos and dry runs.

It declares every feature, so the facade exercises every path through it. `outbox`
holds what was sent, updated and retracted; `act()` simulates the person tapping a
button, and the next `poll` returns that as an event.

### Classes

| [`RecordingChannel`](_autosummary/notices.channels.recording.html.md#notices.channels.recording.RecordingChannel)([name])   |    |
|-----------------------------------------------------------------------------|----|

### *class* notices.channels.recording.RecordingChannel(name=None, \*\*settings)

Bases: [`Channel`](_autosummary/notices.channels.base.html.md#notices.channels.base.Channel)

#### act(notice_id, kind, value=None)

Simulate the person acting on a copy; returned by the next `poll`.

* **Return type:**
  [`Event`](_autosummary/notices.model.html.md#notices.model.Event)

#### amend(receipt, notice)

Change the words of the copy `receipt` points at, and nothing else: no new
alert, its times and its done mark left as they are (only with `amend`).

* **Return type:**
  [`Receipt`](_autosummary/notices.model.html.md#notices.model.Receipt)

#### poll(receipts)

What the person did to these copies, as events (only with `readback`).

* **Return type:**
  [`Iterable`](https://docs.python.org/3/library/typing.html#typing.Iterable)[[`Event`](_autosummary/notices.model.html.md#notices.model.Event)]

#### retract(receipt, `*`, reason='done')

Withdraw the copy from the person’s attention (`reason`: done, cancel, replaced).

* **Return type:**
  [`Receipt`](_autosummary/notices.model.html.md#notices.model.Receipt)

#### send(notice, \*, at=None, links=<function no_links>)

Deliver `notice` now, or schedule it for `at` (only if it can schedule).

* **Return type:**
  [`Receipt`](_autosummary/notices.model.html.md#notices.model.Receipt)

#### update(receipt, notice, \*, at=None, links=<function no_links>)

Change the copy `receipt` points at to say `notice`.

* **Return type:**
  [`Receipt`](_autosummary/notices.model.html.md#notices.model.Receipt)


# _autosummary/notices.channels.slack.html.md

# notices.channels.slack

Slack channel: a message in a channel or a DM, with link buttons, via the Web API.

Setup for one person (about five minutes):

1. Create a Slack app in your workspace (api.slack.com/apps, “From scratch”).
2. Under *OAuth & Permissions* add the bot scopes `chat:write` and `im:write`
   (`im:write` is only needed to open a DM from a user id).
3. Install the app to the workspace and copy the *Bot User OAuth Token* (`xoxb-...`).
4. Keep the token where [`notices.secrets`](_autosummary/notices.secrets.html.md#module-notices.secrets) can find it, e.g. `export SLACK_BOT_TOKEN=...`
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

| [`URGENCY_PREFIX`](_autosummary/notices.channels.slack.html.md#notices.channels.slack.URGENCY_PREFIX)   | Urgency levels that get a marker; none of them pings anyone.                                                                |
|-------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------|
| [`MAX_SECTIONS`](_autosummary/notices.channels.slack.html.md#notices.channels.slack.MAX_SECTIONS)     | the text's sections plus the one row of buttons.                                                                            |
| [`BLOCKS_TEXT_MAX`](_autosummary/notices.channels.slack.html.md#notices.channels.slack.BLOCKS_TEXT_MAX)  | Slack has refused blocks that together held about 13,000 (`msg_blocks_too_long`), a number its documentation does not give. |
| [`PLAIN_TEXT_MAX`](_autosummary/notices.channels.slack.html.md#notices.channels.slack.PLAIN_TEXT_MAX)   | Slack cuts a plain text longer than this.                                                                                   |

### Classes

| [`SlackChannel`](_autosummary/notices.channels.slack.html.md#notices.channels.slack.SlackChannel)([name])   | Posts, edits, schedules and withdraws Slack messages for one person.   |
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

Bases: [`Channel`](_autosummary/notices.channels.base.html.md#notices.channels.base.Channel)

Posts, edits, schedules and withdraws Slack messages for one person.

#### check()

Is this channel set up? `{"ok": bool, "detail": str}`; never sends anything.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

#### retract(receipt, `*`, reason='done')

Withdraw the copy from the person’s attention (`reason`: done, cancel, replaced).

* **Return type:**
  [`Receipt`](_autosummary/notices.model.html.md#notices.model.Receipt)

#### send(notice, \*, at=None, links=<function no_links>)

Deliver `notice` now, or schedule it for `at` (only if it can schedule).

* **Return type:**
  [`Receipt`](_autosummary/notices.model.html.md#notices.model.Receipt)

#### update(receipt, notice, \*, at=None, links=<function no_links>)

Change the copy `receipt` points at to say `notice`.

* **Return type:**
  [`Receipt`](_autosummary/notices.model.html.md#notices.model.Receipt)

### notices.channels.slack.URGENCY_PREFIX *= {'high': ':exclamation: ', 'urgent': ':rotating_light: '}*

Urgency levels that get a marker; none of them pings anyone.


# _autosummary/notices.channels.slack_webhook.html.md

# notices.channels.slack_webhook

Slack incoming webhook: post a message with nothing but the webhook URL.

Setup: in Slack, add an *Incoming Webhook* to a channel and keep its URL where
[`notices.secrets`](_autosummary/notices.secrets.html.md#module-notices.secrets) can find it (default: `export SLACK_WEBHOOK_URL=...`).

Settings: `url` (secret reference, default `env:SLACK_WEBHOOK_URL`), `opener` (test
seam for the HTTP transport).

A webhook can only post: no schedule, update or withdrawal (use the `slack` channel and a
bot token for those). So a changed notice is posted again, and withdrawing one leaves the
message in Slack. The URL is itself the credential, so it is only ever sent to Slack’s
webhook host and never appears in an error or a receipt.

### Classes

| [`SlackWebhookChannel`](_autosummary/notices.channels.slack_webhook.html.md#notices.channels.slack_webhook.SlackWebhookChannel)([name])   | Posts notices to the channel an incoming webhook belongs to.   |
|--------------------------------------------------------------------------------|----------------------------------------------------------------|

### *class* notices.channels.slack_webhook.SlackWebhookChannel(name=None, \*\*settings)

Bases: [`Channel`](_autosummary/notices.channels.base.html.md#notices.channels.base.Channel)

Posts notices to the channel an incoming webhook belongs to.

#### check()

Is this channel set up? `{"ok": bool, "detail": str}`; never sends anything.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

#### send(notice, \*, at=None, links=<function no_links>)

Deliver `notice` now, or schedule it for `at` (only if it can schedule).

* **Return type:**
  [`Receipt`](_autosummary/notices.model.html.md#notices.model.Receipt)


# _autosummary/notices.claude_code.html.md

# notices.claude_code

Claude Code’s `Notification` hook as a sensor: its payload becomes a notice.

The runtime reports one kind of event with no importance, so the routing decides: the
payload’s `notification_type` becomes the notice’s `kind` (`permission-prompt`,
`idle-prompt`), which `[[tiers]]` and `[[routes]]` match on. One id per session and
kind, and each report is a new event however alike it reads: it replaces the copy before it.

In the runtime’s settings, with its own terminal notification turned off:

```default
{"hooks": {"Notification": [{"hooks": [{"type": "command", "command": "notices hook"}]}]}}
```

### Module Attributes

| [`BLOCKING`](_autosummary/notices.claude_code.html.md#notices.claude_code.BLOCKING)   | only these are sent with a reply button and high urgency.   |
|-------------------------------------------------------------|-------------------------------------------------------------|

### Functions

| [`notice_from_hook`](_autosummary/notices.claude_code.html.md#notices.claude_code.notice_from_hook)(payload)   | The notice for a `Notification` hook payload; None for any other event.   |
|------------------------------------------------------------------------------|---------------------------------------------------------------------------|

### notices.claude_code.BLOCKING *= ('permission-prompt', 'elicitation-dialog')*

only these are sent with a reply button and high urgency.

* **Type:**
  What a blocked session waits for

### notices.claude_code.notice_from_hook(payload)

The notice for a `Notification` hook payload; None for any other event.

```pycon
>>> n = notice_from_hook({"hook_event_name": "Notification", "session_id": "s1",
...     "notification_type": "permission_prompt", "message": "Allow Bash?", "cwd": "/a/app"})
>>> n.id, n.kind, n.project, n.urgency
('claude-code:s1:permission-prompt', 'permission-prompt', 'app', 'high')
>>> notice_from_hook({"hook_event_name": "Stop"}) is None
True
```

* **Return type:**
  [`Notice`](_autosummary/notices.model.html.md#notices.model.Notice) | [`None`](https://docs.python.org/3/builtins/constants.html#None)


# _autosummary/notices.config.html.md

# notices.config

Settings: channels, routes, tiers, intervals and the reply inbox, from one TOML file.

The file is `$NOTICES_HOME/config.toml` (default `~/.local/share/notices/config.toml`).
Every part is optional; with no file at all, the default route is the `ntfy` channel
with its topic from `$NTFY_TOPIC`. An example:

```default
default = ["phone"]

[channels.phone]
plugin = "ntfy"
topic = "keychain:my-ntfy-topic"       # a secret reference (see notices.secrets)

[channels.todo]
plugin = "apple_reminders"
list = "Loops"

[inbox]
topic = "keychain:my-notices-inbox"

[[routes]]
match = { kind = "errand" }
channels = ["todo"]
continue = true

[[routes]]
match = { urgency = ["high", "urgent"] }
channels = ["phone"]

[[tiers]]                              # how much it may interrupt (notices.rules)
match = { kind = "idle-prompt" }
tier = 0

[demote]                               # off by default (notices.demote)
after = 3

[intervals.work]
times = ["09:00-18:00"]
weekdays = ["mon", "tue", "wed", "thu", "fri"]
```

A host that owns its own settings (openloops, for example) passes the same structure as a
mapping (`settings=`) instead of a file.

### Module Attributes

| [`REQUIRE_SETTINGS_ENV`](_autosummary/notices.config.html.md#notices.config.REQUIRE_SETTINGS_ENV)   | Set to `1` where a missing settings file means something is wrong (an unmounted folder), not "use the defaults".   |
|-------------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------|

### Functions

| `config_path`()                                                 |                                                      |
|-----------------------------------------------------------------|------------------------------------------------------|
| [`load`](_autosummary/notices.config.html.md#notices.config.load)([source]) | Settings as a plain dict with every section present. |

### Exceptions

| [`ConfigError`](_autosummary/notices.config.html.md#notices.config.ConfigError)   | A settings file or mapping that cannot be used; raised before anything is sent.   |
|----------------------------------------------------------------|-----------------------------------------------------------------------------------|

### *exception* notices.config.ConfigError

Bases: [`ValueError`](https://docs.python.org/3/builtins/exceptions.html#ValueError)

A settings file or mapping that cannot be used; raised before anything is sent.

### notices.config.REQUIRE_SETTINGS_ENV *= 'NOTICES_REQUIRE_SETTINGS'*

Set to `1` where a missing settings file means something is wrong (an unmounted
folder), not “use the defaults”.

### notices.config.load(source=None)

Settings as a plain dict with every section present.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]


# _autosummary/notices.demote.html.md

# notices.demote

Demoting a sender whose interrupting notices go unanswered, so the channel is not tuned out.

A **sender** is what a notice says it is about: its `kind` and `project` (a notice with
neither has no sender and is never demoted). When the last `after` tier 1 notices from one
sender got no reply within `within`, its next tier 1 notice is ranked 2. One reply (or the
sender retracting one, which means it was dealt with elsewhere) ends the streak; a copy
withdrawn only because another took its place does not.

Silence only counts where a reply was possible and has been looked for: a copy with a reply
action (Done, Snooze) that got a button reaching the reply inbox or that can be read back,
and a `poll` that looked where the reply would be (the inbox, or that list) after its
window closed. So a host that never polls demotes
nothing, and a notice answered by opening its link alone is not judged.

Off unless the settings say so:

```default
[demote]
after = 3        # unanswered in a row
within = "1d"    # how long a reply is waited for: 30m, 2h, 1d
```

### Module Attributes

| [`TIER`](_autosummary/notices.demote.html.md#notices.demote.TIER)            | the tier a copy was sent with, and whether it was demoted to it.                                              |
|------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------|
| [`REPLIABLE`](_autosummary/notices.demote.html.md#notices.demote.REPLIABLE)       | Set on a copy that could be replied to.                                                                       |
| [`WITHDRAW_REASON`](_autosummary/notices.demote.html.md#notices.demote.WITHDRAW_REASON) | Why a copy was withdrawn, and the reason that means another copy took its place.                              |
| [`UNSEEN`](_autosummary/notices.demote.html.md#notices.demote.UNSEEN)          | it was withdrawn before the time it was to arrive, or before a reply was looked for at the end of its window. |
| [`NOT_SENT`](_autosummary/notices.demote.html.md#notices.demote.NOT_SENT)        | nobody got it.                                                                                                |

### Functions

| [`is_ignored`](_autosummary/notices.demote.html.md#notices.demote.is_ignored)(notice, records, \*, after, ...[, ...])   | Whether `notice`'s sender has left `after` tier 1 notices in a row unanswered.   |
|-------------------------------------------------------------------------------------------------------|----------------------------------------------------------------------------------|
| [`read_settings`](_autosummary/notices.demote.html.md#notices.demote.read_settings)(raw)                                   | `{"after": int, "within": timedelta}` from a `[demote]` section, or None (off).  |
| `sender_of`(notice)                                                                                   |                                                                                  |

### notices.demote.NOT_SENT *= 'not_sent'*

nobody got it.

* **Type:**
  Set on a withdrawn copy whose send failed and which was never found

### notices.demote.REPLIABLE *= 'repliable'*

Set on a copy that could be replied to.

### notices.demote.TIER *= 'tier'*

the tier a copy was sent with, and whether it was demoted to it.

* **Type:**
  Keys of `Receipt.raw`

### notices.demote.UNSEEN *= 'unseen'*

it was withdrawn before
the time it was to arrive, or before a reply was looked for at the end of its window.

* **Type:**
  Set on a replaced copy that nobody can be said to have ignored

### notices.demote.WITHDRAW_REASON *= 'withdraw_reason'*

Why a copy was withdrawn, and the reason that means another copy took its place.

### notices.demote.is_ignored(notice, records, `*`, after, within, answered, read_at, looked_at=None)

Whether `notice`’s sender has left `after` tier 1 notices in a row unanswered.

`records` are the ledger’s notices and receipts, `answered` the ids that got a
reply, `read_at` when replies were last looked for; `looked_at` says it for one
copy instead (`None`: never).

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### notices.demote.read_settings(raw)

`{"after": int, "within": timedelta}` from a `[demote]` section, or None (off).

```pycon
>>> read_settings({}) is None, read_settings({"after": 2})["after"]
(True, 2)
```

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)] | [`None`](https://docs.python.org/3/builtins/constants.html#None)


# _autosummary/notices.inbox.html.md

# notices.inbox

The reply inbox: how a tap in any channel comes back, with no server of our own.

A button needs somewhere to report to. Instead of a public HTTPS endpoint, the facade uses
one private ntfy topic as an inbox. Every action button is a link that *publishes* a short
line to that topic (`GET https://ntfy.sh/<topic>/publish?message=...` publishes, which
was checked on ntfy.sh on 2026-12-05), and `NtfyInbox.poll()` reads the topic back
with `?poll=1&since=<cursor>`. ntfy’s own `http` action buttons send the same request,
and a Slack URL button opens the same link, so every channel shares one way back.

The line is `notices <kind> <ref> [value]`, where `ref` is the notice’s reply token,
an opaque random string the facade keeps in its ledger: the notice id never travels, and
the facade drops any line whose token, action or copy it does not recognise. So knowing
the topic is not enough to close an arbitrary notice; a holder of the topic and of one
notice’s link can still act on that notice. Keep the topic out of public places and do
not reuse the topic the pushes go to (on a public relay, the push carries the links).

An inbox is any object with `link(ref, kind, value) -> url` and
`poll(cursor) -> (events, cursor)`, where each event’s `subject` is the ref;
[`NtfyInbox`](_autosummary/notices.inbox.html.md#notices.inbox.NtfyInbox) is the default.

### Functions

| [`decode`](_autosummary/notices.inbox.html.md#notices.inbox.decode)(line)   | `(kind, ref, value)` from an inbox line, or None if it is not ours.   |
|-----------------------------------------------------------------|-----------------------------------------------------------------------|
| `encode`(kind, ref[, value])                                    |                                                                       |

### Classes

| [`NtfyInbox`](_autosummary/notices.inbox.html.md#notices.inbox.NtfyInbox)(topic, \*[, server, token, opener])   | An ntfy topic used as the reply inbox.   |
|--------------------------------------------------------------------------------------------------|------------------------------------------|

### *class* notices.inbox.NtfyInbox(topic, `*`, server=None, token=None, opener=None)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

An ntfy topic used as the reply inbox. `topic` is a secret reference.

### notices.inbox.decode(line)

`(kind, ref, value)` from an inbox line, or None if it is not ours.

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`None`](https://docs.python.org/3/builtins/constants.html#None)] | [`None`](https://docs.python.org/3/builtins/constants.html#None)


# _autosummary/notices.ledger.html.md

# notices.ledger

The projections ledger: which copies of which notice exist where.

The ledger is delivery state, not the truth about the obligation: the caller’s system of
record owns that, and the ledger can be rebuilt from it by sending again. What it knows is
what an outbox knows: for each notice id, the notice last sent, one
[`Receipt`](_autosummary/notices.model.html.md#notices.model.Receipt) per channel, and the notice’s reply token (the opaque part
of its Done / Snooze links). That is what makes a second `send` of the same notice a
no-op, a changed one an update of every copy, and a `retract` reach every copy.

It sits on any `MutableMapping[str, dict]`: a `dict` in tests, JSON files under the
data folder by default ([`JsonFiles`](_autosummary/notices.ledger.html.md#notices.ledger.JsonFiles)). The facade’s own bookkeeping (the inbox
cursor, the events already returned) is a second mapping, so it never mixes with notices.

Why not `dol`: the library has no dependencies, and [`JsonFiles`](_autosummary/notices.ledger.html.md#notices.ledger.JsonFiles) is the one store
it needs; `Notifier(ledger=...)` takes any `MutableMapping`, a `dol` store included.

### Module Attributes

| [`MAX_SEEN`](_autosummary/notices.ledger.html.md#notices.ledger.MAX_SEEN)          | How many returned event keys are kept for de-duplication.                    |
|--------------------------------------------------------------------|------------------------------------------------------------------------------|
| [`DFLT_LOCK_TIMEOUT`](_autosummary/notices.ledger.html.md#notices.ledger.DFLT_LOCK_TIMEOUT) | How long `lock()` waits for another process before raising `TimeoutError`.   |
| [`DFLT_KEEP`](_autosummary/notices.ledger.html.md#notices.ledger.DFLT_KEEP)         | How long a copy stays worth reading back or keeping in the ledger (default). |

### Functions

| [`data_dir`](_autosummary/notices.ledger.html.md#notices.ledger.data_dir)()   | `$NOTICES_HOME` or `~/.local/share/notices`.                            |
|---------------------------------------------------------------|-------------------------------------------------------------------------|
| `json_files`([rootdir])                                       |                                                                         |
| [`when`](_autosummary/notices.ledger.html.md#notices.ledger.when)(text)   | An aware datetime from a stored time, or None if missing or unreadable. |

### Classes

| [`JsonFiles`](_autosummary/notices.ledger.html.md#notices.ledger.JsonFiles)(rootdir, \*[, lock_timeout])   | A `MutableMapping[str, dict]` over one JSON file per key in a folder.             |
|-------------------------------------------------------------------------------------------|-----------------------------------------------------------------------------------|
| [`Ledger`](_autosummary/notices.ledger.html.md#notices.ledger.Ledger)([store, state])                   | Notices, their receipts and reply tokens over a mapping, plus the facade's state. |

### notices.ledger.DFLT_KEEP *= datetime.timedelta(days=30)*

How long a copy stays worth reading back or keeping in the ledger (default).

### notices.ledger.DFLT_LOCK_TIMEOUT *= 120.0*

How long `lock()` waits for another process before raising `TimeoutError`.

### *class* notices.ledger.JsonFiles(rootdir, `*`, lock_timeout=120.0)

Bases: [`MutableMapping`](https://docs.python.org/3/library/collections.abc.html#collections.abc.MutableMapping)

A `MutableMapping[str, dict]` over one JSON file per key in a folder.

File names are a readable prefix of the key plus a hash of the whole key, so two keys
never share a file; each file also stores its key, checked on read. Writes go to a
unique temporary file, are flushed to disk, then renamed into place. `lock()` is a
folder-wide exclusive lock for read-modify-write sequences across processes.

#### lock()

An exclusive lock on the folder (`fcntl.flock`; a no-op where unavailable).

Re-entrant within a thread, so a host may hold it around several calls. Waits at
most `lock_timeout` seconds for another process, then raises `TimeoutError`.

### *class* notices.ledger.Ledger(store=None, `*`, state=None)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Notices, their receipts and reply tokens over a mapping, plus the facade’s state.

#### by_token(token)

The notice id a reply token belongs to.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### prune(`*`, before)

Forget notices with no live copy whose last copy is older than `before`.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

#### record(notice, receipts, `*`, token=None)

Store the notice and merge `receipts` over the ones already held.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### save_state(state)

Save `state`; its `seen` keys are added to the ones already stored.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### token(notice_id)

The notice’s reply token: the stored one, or a new one (saved if a record exists).

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### notices.ledger.MAX_SEEN *= 5000*

How many returned event keys are kept for de-duplication.

### notices.ledger.data_dir()

`$NOTICES_HOME` or `~/.local/share/notices`.

Refuses what would silently become another folder: an empty or `/` `$HOME` (the default
would be `/.local/share/notices`, which reads as “no settings”) and a `~user` the
machine does not know. Both say what was wrong.

* **Return type:**
  [`Path`](https://docs.python.org/3/library/pathlib.html#pathlib.Path)

### notices.ledger.when(text)

An aware datetime from a stored time, or None if missing or unreadable.

* **Return type:**
  [`datetime`](https://docs.python.org/3/library/datetime.html#datetime.datetime) | [`None`](https://docs.python.org/3/builtins/constants.html#None)


# _autosummary/notices.model.html.md

# notices.model

The records the facade speaks: a notice, its actions, a receipt, an event, a capability set.

A [`Notice`](_autosummary/notices.model.html.md#notices.model.Notice) is what a caller wants someone to be told or reminded of. It is not the
obligation itself: the obligation lives in the caller’s system of record (openloops,
for example), and a notice is its *projection* onto one or more channels. Field names
follow JSCalendar (RFC 8984) where the two overlap (`title`, `description`, `due`,
`keywords`-like `tags`), and the delivery words follow Web Push / ntfy (`urgency`,
a replace key that is the notice `id`).

A [`Receipt`](_autosummary/notices.model.html.md#notices.model.Receipt) is one projection: this notice, on this channel, with the channel’s own
handle, so a later update or retract can reach the copy. An [`Event`](_autosummary/notices.model.html.md#notices.model.Event) is something
that came back from a channel (a Done tap, a completed reminder), shaped like a CloudEvent
so `source` + `id` is its idempotency key.

Everything here is plain data: frozen dataclasses with `to_dict` / `from_dict` that
round-trip through JSON.

### Module Attributes

| [`URGENCIES`](_autosummary/notices.model.html.md#notices.model.URGENCIES)              | The neutral urgency scale, lowest first.                                                                                                                                                                                                                                                     |
|-------------------------------------------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`ACTION_KINDS`](_autosummary/notices.model.html.md#notices.model.ACTION_KINDS)           | The action kinds the facade understands.                                                                                                                                                                                                                                                     |
| [`SENT`](_autosummary/notices.model.html.md#notices.model.SENT)                   | held by the facade until its time (the channel cannot schedule that far, or at all); `held`: a real send refused under a test run; `orphaned`: the channel is no longer configured, so the copy cannot be reached; `withdrawing`: a retract failed and is retried (by `retract` and `tick`). |
| [`SCHEDULED`](_autosummary/notices.model.html.md#notices.model.SCHEDULED)              | held by the facade until its time (the channel cannot schedule that far, or at all); `held`: a real send refused under a test run; `orphaned`: the channel is no longer configured, so the copy cannot be reached; `withdrawing`: a retract failed and is retried (by `retract` and `tick`). |
| [`DEFERRED`](_autosummary/notices.model.html.md#notices.model.DEFERRED)               | held by the facade until its time (the channel cannot schedule that far, or at all); `held`: a real send refused under a test run; `orphaned`: the channel is no longer configured, so the copy cannot be reached; `withdrawing`: a retract failed and is retried (by `retract` and `tick`). |
| [`RETRACTED`](_autosummary/notices.model.html.md#notices.model.RETRACTED)              | held by the facade until its time (the channel cannot schedule that far, or at all); `held`: a real send refused under a test run; `orphaned`: the channel is no longer configured, so the copy cannot be reached; `withdrawing`: a retract failed and is retried (by `retract` and `tick`). |
| [`FAILED`](_autosummary/notices.model.html.md#notices.model.FAILED)                 | held by the facade until its time (the channel cannot schedule that far, or at all); `held`: a real send refused under a test run; `orphaned`: the channel is no longer configured, so the copy cannot be reached; `withdrawing`: a retract failed and is retried (by `retract` and `tick`). |
| [`HELD`](_autosummary/notices.model.html.md#notices.model.HELD)                   | held by the facade until its time (the channel cannot schedule that far, or at all); `held`: a real send refused under a test run; `orphaned`: the channel is no longer configured, so the copy cannot be reached; `withdrawing`: a retract failed and is retried (by `retract` and `tick`). |
| [`ORPHANED`](_autosummary/notices.model.html.md#notices.model.ORPHANED)               | held by the facade until its time (the channel cannot schedule that far, or at all); `held`: a real send refused under a test run; `orphaned`: the channel is no longer configured, so the copy cannot be reached; `withdrawing`: a retract failed and is retried (by `retract` and `tick`). |
| [`WITHDRAWING`](_autosummary/notices.model.html.md#notices.model.WITHDRAWING)            | held by the facade until its time (the channel cannot schedule that far, or at all); `held`: a real send refused under a test run; `orphaned`: the channel is no longer configured, so the copy cannot be reached; `withdrawing`: a retract failed and is retried (by `retract` and `tick`). |
| [`EVENT_TYPES`](_autosummary/notices.model.html.md#notices.model.EVENT_TYPES)            | an action kind that comes back, or `dismissed` (the copy disappeared without a verdict, e.g. a deleted reminder or calendar event).                                                                                                                                                          |
| [`FEATURES`](_autosummary/notices.model.html.md#notices.model.FEATURES)               | The capability vocabulary.                                                                                                                                                                                                                                                                   |
| [`EXPOSURES`](_autosummary/notices.model.html.md#notices.model.EXPOSURES)              | a relay that anyone with the address can read (ntfy.sh); the facade redacts unless `Notice.reveal`.                                                                                                                                                                                          |
| [`DFLT_REMINDER_ACTIONS`](_autosummary/notices.model.html.md#notices.model.DFLT_REMINDER_ACTIONS)  | The actions a reminder gets when the caller names none (`Notice.reminder`).                                                                                                                                                                                                                  |
| [`REDACTED_TITLE_REPLIES`](_autosummary/notices.model.html.md#notices.model.REDACTED_TITLE_REPLIES) | The titles a public relay shows for a redacted notice with, and without, reply actions (unless the notice sets its own `redacted_title`).                                                                                                                                                    |
| [`FINGERPRINT_VERSION`](_autosummary/notices.model.html.md#notices.model.FINGERPRINT_VERSION)    | The notice fields a fingerprint covers, and the version of that list.                                                                                                                                                                                                                        |

### Functions

| [`aware`](_autosummary/notices.model.html.md#notices.model.aware)(when)   | An aware datetime from a datetime or ISO string; naive values are local time.   |
|----------------------------------------------------------------|---------------------------------------------------------------------------------|
| `now_utc`()                                                    |                                                                                 |

### Classes

| [`Action`](_autosummary/notices.model.html.md#notices.model.Action)(kind[, label, value, url])                | A button on a notice.                                                                                               |
|---------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------|
| [`Capabilities`](_autosummary/notices.model.html.md#notices.model.Capabilities)([features, horizon, min_lead, ...]) | What a channel really does: a subset of [`FEATURES`](_autosummary/notices.model.html.md#notices.model.FEATURES), plus its limits. |
| [`Event`](_autosummary/notices.model.html.md#notices.model.Event)(id, source, type, subject, time[, data])   | Something a person did to a copy, shaped like a CloudEvent (`source` + `id` unique).                                |
| [`Link`](_autosummary/notices.model.html.md#notices.model.Link)(url[, label])                               | An address the person can tap, and optionally what they will find there.                                            |
| [`Notice`](_autosummary/notices.model.html.md#notices.model.Notice)(id, title[, description, at, due, ...])   | What to tell someone, and when.                                                                                     |
| [`Receipt`](_autosummary/notices.model.html.md#notices.model.Receipt)(notice_id, channel, status[, ...])       | One projection of a notice onto one channel.                                                                        |

### notices.model.ACTION_KINDS *= ('done', 'snooze', 'cancel', 'view')*

The action kinds the facade understands. `view` opens `Action.url`; the others come
back as an [`Event`](_autosummary/notices.model.html.md#notices.model.Event) of the same `type`.

### *class* notices.model.Action(kind, label='', value=None, url=None)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

A button on a notice. `kind` is one of [`ACTION_KINDS`](_autosummary/notices.model.html.md#notices.model.ACTION_KINDS).

`value` qualifies the action (a snooze length such as `"1h"` or `"tomorrow"`);
`url` is the target of a `view` action, whose `value` may be `"clear"`: a tap
then also dismisses the notification, on a channel that can (ntfy).

### *class* notices.model.Capabilities(features=frozenset({}), horizon=None, min_lead=datetime.timedelta(0), exposure='private', max_actions=None)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

What a channel really does: a subset of [`FEATURES`](_autosummary/notices.model.html.md#notices.model.FEATURES), plus its limits.

### notices.model.DEFERRED *= 'deferred'*

held by the facade until its time (the channel cannot
schedule that far, or at all); `held`: a real send refused under a test run;
`orphaned`: the channel is no longer configured, so the copy cannot be reached;
`withdrawing`: a retract failed and is retried (by `retract` and `tick`).

* **Type:**
  Receipt statuses. `deferred`

### notices.model.DFLT_REMINDER_ACTIONS *= (Action(kind='done', label='Done', value=None, url=None), Action(kind='snooze', label='Snooze 1h', value='1h', url=None), Action(kind='snooze', label='Snooze tomorrow', value='tomorrow', url=None))*

The actions a reminder gets when the caller names none (`Notice.reminder`).

### notices.model.EVENT_TYPES *= ('done', 'snooze', 'cancel', 'dismissed')*

an action kind that comes back, or `dismissed` (the copy
disappeared without a verdict, e.g. a deleted reminder or calendar event).

* **Type:**
  What an [`Event`](_autosummary/notices.model.html.md#notices.model.Event) can say

### notices.model.EXPOSURES *= ('public', 'private', 'local')*

a relay that anyone with the address can read
(ntfy.sh); the facade redacts unless `Notice.reveal`. `private`: an account only the
account holder reads (Apple Reminders via iCloud, a Slack DM). `local`: never leaves the machine.

* **Type:**
  How exposed a channel is. `public`

### *class* notices.model.Event(id, source, type, subject, time, data=dict())

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Something a person did to a copy, shaped like a CloudEvent (`source` + `id` unique).

`type` is an action kind (`done`, `snooze`, `cancel`) or `dismissed` (the copy
disappeared without a verdict). `subject` is the notice id. `data` carries the
action’s value (`{"value": "1h"}` for a snooze).

#### to_cloudevent(`*`, type_prefix='notice.')

The CloudEvents 1.0 JSON form.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### notices.model.FAILED *= 'failed'*

held by the facade until its time (the channel cannot
schedule that far, or at all); `held`: a real send refused under a test run;
`orphaned`: the channel is no longer configured, so the copy cannot be reached;
`withdrawing`: a retract failed and is retried (by `retract` and `tick`).

* **Type:**
  Receipt statuses. `deferred`

### notices.model.FEATURES *= frozenset({'actions', 'amend', 'due', 'lists', 'readback', 'recurrence', 'reliable_retract', 'retract', 'schedule', 'update', 'urgency'})*

The capability vocabulary. A plugin declares the subset it really implements.

### notices.model.FINGERPRINT_VERSION *= 1*

The notice fields a fingerprint covers, and the version of that list.

### notices.model.HELD *= 'held'*

held by the facade until its time (the channel cannot
schedule that far, or at all); `held`: a real send refused under a test run;
`orphaned`: the channel is no longer configured, so the copy cannot be reached;
`withdrawing`: a retract failed and is retried (by `retract` and `tick`).

* **Type:**
  Receipt statuses. `deferred`

### *class* notices.model.Link(url, label='')

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

An address the person can tap, and optionally what they will find there.

```pycon
>>> Link("https://example.com/a").line(), Link("https://example.com/a", "The plan").line()
('https://example.com/a', 'The plan: https://example.com/a')
```

#### line()

The link as one line of text; a phone turns the address into something to tap.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### *class* notices.model.Notice(id, title, description='', at=None, due=None, urgency='normal', kind=None, project=None, tags=(), url=None, actions=(), duration_min=None, reveal=False, native=dict(), meta=dict(), redacted_title=None, redacted_text=None, redacted_url=None, private_links=())

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

What to tell someone, and when. `id` is the caller’s stable key (a loop id).

Sending a notice with the same `id` again is idempotent when nothing changed, and an
update of every copy when something did. `at` is when it should reach the person
(`None`: now); `due` is a deadline, shown natively by channels that have one.
`kind`, `project` and `tags` are what routing rules match on. `reveal=False`
keeps the title and text off public relays (only a neutral title goes out: see [`redacted()`](_autosummary/notices.model.html.md#notices.model.Notice.redacted)).
`native` carries per-channel parameters by plugin name, passed through untranslated.
`redacted_title` is the title a public relay shows instead (see [`redacted()`](_autosummary/notices.model.html.md#notices.model.Notice.redacted));
`redacted_text` its text, and `redacted_url` the link a tap on it opens (a page
behind sign-in, so the copy stays actionable). All three are published as they are, so
they must reveal nothing.

`private_links` are addresses only the person may see. They go first in the text of a
channel whose exposure is `private` ([`with_links_in_text()`](_autosummary/notices.model.html.md#notices.model.Notice.with_links_in_text)) and never to a public
relay, \*\*whatever `reveal` says\*\*: revealing a title does not reveal an address. The
one address a relay may carry is `url` (when revealed) or `redacted_url`.

#### fingerprint()

A hash of what a channel would show, so a re-send can tell “same” from “changed”.

Only the fields in `FINGERPRINT_FIELDS` count (`meta` does not), times are
compared as UTC instants, and the list is versioned: a field added in a later
release joins it only with a new version, so stored fingerprints stay valid.

`redacted_title` is not a field of its own: a public relay’s copy shows it as its
title, so it counts there and nowhere else (a private channel’s copy is unchanged).
Fingerprints earlier releases stored for the same copy are in
[`legacy_fingerprints()`](_autosummary/notices.model.html.md#notices.model.Notice.legacy_fingerprints).

```pycon
>>> plain = Notice("a", "Disk full on db1")
>>> plain.fingerprint() == Notice("a", "Disk full on db1", redacted_title="Done").fingerprint()
True
>>> plain.redacted().fingerprint() == plain.redacted().fingerprint()
True
>>> plain.redacted().fingerprint() != Notice("a", "x", redacted_title="Done").redacted().fingerprint()
True
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

#### legacy_fingerprints(`*`, redacted)

Fingerprints earlier releases stored for this same copy, so upgrading re-sends nothing.

`redacted`: whether this copy is the one [`redacted()`](_autosummary/notices.model.html.md#notices.model.Notice.redacted) made for a public relay.
Releases 0.0.6 to 0.0.13 added `redacted_title` to every copy’s fingerprint; before
them, a redacted copy without reply actions was titled “Something needs your attention”.

* **Return type:**
  [`frozenset`](https://docs.python.org/3/builtins/stdtypes.html#frozenset)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

#### redacted()

The copy a public relay may carry: nothing that says what it is about.

Title, text, link, tags, kind, project, `view` actions and `meta` are removed;
the urgency and the Done / Snooze actions stay (their links are opaque tokens).
`redacted_text` and `redacted_url`, when the caller set them, become the copy’s
text and link: a hint and a page behind sign-in, so the copy can still be acted on.

The title is `redacted_title` when the caller set one (it is published as it is);
else “A reminder is due” for a notice with reply actions; else the neutral “Update”,
which fits a notice that says something is over as well as one that says something
is wrong.

```pycon
>>> Notice("a", "Disk full on db1").redacted().title
'Update'
>>> Notice("a", "Disk full on db1", redacted_title="Alert").redacted().title
'Alert'
>>> Notice.reminder("a", "Call Dr Smith").redacted().title
'A reminder is due'
>>> hinted = Notice.reminder("a", "Call Dr Smith", redacted_text="Tap to open it (a1)",
...                          redacted_url="https://example.com/board#a", url="tel:1")
>>> hinted.redacted().description, hinted.redacted().url
('Tap to open it (a1)', 'https://example.com/board#a')
```

* **Return type:**
  [`Notice`](_autosummary/notices.model.html.md#notices.model.Notice)

#### *classmethod* reminder(id, title, \*\*kwargs)

A notice with the default Done / Snooze actions and `kind='reminder'`.

* **Return type:**
  [`Notice`](_autosummary/notices.model.html.md#notices.model.Notice)

#### with_links_in_text()

The copy a private channel gets: `private_links` first in the text, one a line.

```pycon
>>> n = Notice("a", "Call Dr Smith", "Back again.", private_links=(Link("https://example.com/a"),))
>>> n.with_links_in_text().description.splitlines()
['https://example.com/a', 'Back again.']
```

* **Return type:**
  [`Notice`](_autosummary/notices.model.html.md#notices.model.Notice)

### notices.model.ORPHANED *= 'orphaned'*

held by the facade until its time (the channel cannot
schedule that far, or at all); `held`: a real send refused under a test run;
`orphaned`: the channel is no longer configured, so the copy cannot be reached;
`withdrawing`: a retract failed and is retried (by `retract` and `tick`).

* **Type:**
  Receipt statuses. `deferred`

### notices.model.REDACTED_TITLE_REPLIES *= 'A reminder is due'*

The titles a public relay shows for a redacted notice with, and without, reply actions
(unless the notice sets its own `redacted_title`).

### notices.model.RETRACTED *= 'retracted'*

held by the facade until its time (the channel cannot
schedule that far, or at all); `held`: a real send refused under a test run;
`orphaned`: the channel is no longer configured, so the copy cannot be reached;
`withdrawing`: a retract failed and is retried (by `retract` and `tick`).

* **Type:**
  Receipt statuses. `deferred`

### *class* notices.model.Receipt(notice_id, channel, status, handle=None, at=None, fingerprint=None, notes=(), error=None, attempts=0, raw=dict())

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

One projection of a notice onto one channel.

### notices.model.SCHEDULED *= 'scheduled'*

held by the facade until its time (the channel cannot
schedule that far, or at all); `held`: a real send refused under a test run;
`orphaned`: the channel is no longer configured, so the copy cannot be reached;
`withdrawing`: a retract failed and is retried (by `retract` and `tick`).

* **Type:**
  Receipt statuses. `deferred`

### notices.model.SENT *= 'sent'*

held by the facade until its time (the channel cannot
schedule that far, or at all); `held`: a real send refused under a test run;
`orphaned`: the channel is no longer configured, so the copy cannot be reached;
`withdrawing`: a retract failed and is retried (by `retract` and `tick`).

* **Type:**
  Receipt statuses. `deferred`

### notices.model.URGENCIES *= ('min', 'low', 'normal', 'high', 'urgent')*

The neutral urgency scale, lowest first. ntfy’s five levels map one to one; a channel
with fewer levels maps several onto one (see each plugin’s `URGENCY_MAP`).

### notices.model.WITHDRAWING *= 'withdrawing'*

held by the facade until its time (the channel cannot
schedule that far, or at all); `held`: a real send refused under a test run;
`orphaned`: the channel is no longer configured, so the copy cannot be reached;
`withdrawing`: a retract failed and is retried (by `retract` and `tick`).

* **Type:**
  Receipt statuses. `deferred`

### notices.model.aware(when)

An aware datetime from a datetime or ISO string; naive values are local time.

* **Return type:**
  [`datetime`](https://docs.python.org/3/library/datetime.html#datetime.datetime) | [`None`](https://docs.python.org/3/builtins/constants.html#None)


# _autosummary/notices.openloops.html.md

# notices.openloops

openloops’ reminder channel over notices: its `deliver` seam, outbound and inbound.

openloops keeps every loop (the record); notices carries the copies. Name this channel in
openloops’ settings file (`~/.config/openloops/config.json`):

```default
{"remind": {"deliver": "notices.openloops:delivery"}}
```

or with `OPENLOOPS_REMIND_DELIVER=notices.openloops:delivery`. openloops then calls:

- `schedule(loop, at=, title=, text=, public=)` / `now(loop, title=, text=, public=)`:
  one `Notice.reminder()` with the loop id as notice id, so a re-send (a snooze, a
  repeat) updates every copy in place. `redacts = True` tells openloops to hand over the
  real title: notices withholds it on public relays unless `loop.reveal`. `public` is
  what openloops says a public relay may show instead (`title`, `text`, `url`: a hint
  and a link to the loop behind sign-in), as the notice’s `redacted_*` fields.
- Both also take `links=` (what the loop is about: private addresses) and `page=` (the
  loop’s own page behind sign-in, where it can be marked done or snoozed). A private
  channel’s copy starts with all of them; a public relay gets the page and never the
  links, **even for a revealed loop** (`Notice.private_links`).
- `amend(loop, title=, text=, links=, page=, public=)`: new words for the copies already
  out, without a new alert or a moved time (`Notifier.amend()`).
- `cancel(loop)`: `Notifier.retract()`, `reason="done"` for a completed loop.
- `replies()` / `ack(keys)`: `Notifier.poll()` with `commit=False`, as plain
  `{key, type, loop, value}` mappings; openloops’ remind tick applies them, then acks.
  Do not also schedule `notices poll`: a poll consumes events.

**Switching over.** A loop armed by openloops’ previous channel has an ntfy copy whose
sequence id is in `loop.armed["sequence_id"]` and no record here. The first time such a
loop is sent again or cancelled, that copy is withdrawn once on the `legacy_channel` (by
default the first configured `ntfy` channel), so the person does not get two pushes and
a closed loop clears its old one. ntfy.sh may still deliver a copy it was holding.

Routing uses `kind` = the loop’s place (its GTD list), `project` and `tags` (its
contexts), so “errands to Apple Reminders” is a `[[routes]]` rule, not code.

```pycon
>>> from types import SimpleNamespace
>>> from notices.channels.recording import RecordingChannel
>>> rec = RecordingChannel("rec")
>>> d = OpenloopsDelivery(Notifier({"default": ["rec"]}, ledger={}, channels={"rec": rec}))
>>> loop = SimpleNamespace(id="loop-1", title="Call the bank", list="next", due=None,
...                        project=None, contexts=(), reveal=False, source=None,
...                        state="submitted")
>>> d.now(loop, title="Call the bank", text="Call the bank")
>>> rec.outbox[-1]["notice"].title
'Call the bank'
>>> _ = rec.act("loop-1", "snooze", "1h")
>>> d.replies()
[{'key': 'notices/rec:act-2', 'type': 'snooze', 'loop': 'loop-1', 'value': '1h'}]
>>> d.ack(["notices/rec:act-2"]); d.replies()
[]
```

### Functions

| [`delivery`](_autosummary/notices.openloops.html.md#notices.openloops.delivery)()   | The factory openloops' settings name (`notices.openloops:delivery`).   |
|---------------------------------------------------------------|------------------------------------------------------------------------|

### Classes

| [`OpenloopsDelivery`](_autosummary/notices.openloops.html.md#notices.openloops.OpenloopsDelivery)([notifier, legacy_channel])   | openloops' `deliver`: schedule / now / cancel, and replies / ack.   |
|--------------------------------------------------------------------------------------------------|---------------------------------------------------------------------|

### *class* notices.openloops.OpenloopsDelivery(notifier=None, `*`, legacy_channel=None)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

openloops’ `deliver`: schedule / now / cancel, and replies / ack.

#### ack(keys)

Mark these replies applied; any left out come back on the next poll.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### amend(loop, `*`, title, text, public=None, links=None, page=None)

New words on the copies already out: `[{channel, amended, why}]`.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

#### problems()

Channels this delivery newly found the OS refusing (or not answering), one line
each, said once: the notifier then leaves them alone for a while
([`notices.base.DFLT_ACCESS_BACKOFF`](_autosummary/notices.base.html.md#notices.base.DFLT_ACCESS_BACKOFF)) instead of asking again every tick.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

#### redacts *= True*

openloops hands over the real title; notices redacts per channel exposure.

#### replies()

What the person did since the last ack, as openloops reads it.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

### notices.openloops.delivery()

The factory openloops’ settings name (`notices.openloops:delivery`).

* **Return type:**
  [`OpenloopsDelivery`](_autosummary/notices.openloops.html.md#notices.openloops.OpenloopsDelivery)


# _autosummary/notices.rules.html.md

# notices.rules

Routing: which channels a notice goes to, decided by an ordered list of rules.

The shape is Prometheus Alertmanager’s routing tree, flattened to one level: each rule has
matchers and a list of channels; the first rule that matches wins, unless it says
`continue = true`, in which case later rules are tried too and their channels added
(fan-out). When nothing matched, the default route applies.

A rule is a mapping (it comes from TOML or JSON):

```default
{"match": {"kind": "errand"}, "channels": ["reminders"], "continue": true}
{"match": {"urgency": ["high", "urgent"]}, "channels": ["phone"]}
{"match": {"project": "client-*"}, "channels": ["slack"], "during": "work"}
```

Matchers test the notice’s `kind`, `project`, `urgency`, `tags` (a tag matcher
matches when any tag matches) and its `tier`. A value matches by equality, a list by any of
its items, and a string with `*` as a glob. `during` names an interval: the rule
applies only while the clock is inside it. Intervals are `{"times": ["22:00-07:30"],
"weekdays": ["sat", "sun"], "tz": "Europe/Paris"}`; a time range may cross midnight, and
`tz` (an IANA zone; default: this machine’s zone) says whose clock the times are on, which
matters on a server running in UTC. The facade judges a route at the time the notice is
meant to arrive, not when it was sent.

A **tier** says how much a notice may interrupt ([`tier_of()`](_autosummary/notices.rules.html.md#notices.rules.tier_of)): 1 interrupt, 2 inbox,
3 digest, 0 drop. It only matters where a route matches on it. Without tier rules it follows
urgency (`high`/`urgent` 1, `normal` 2, `low`/`min` 3). Tier rules, shaped like
routes, set it by what the notice is:

```default
{"match": {"kind": "idle-prompt"}, "tier": 0}
{"match": {"kind": "deploy-alarm"}, "tier": 1}
{"match": {"project": "client-*"}, "tier": 3, "during": "night"}
```

Tier 1 is only for something the person can act on: a notice with no action and no `url`
gets 2 instead, whatever asked for 1. The tier delivers nothing by itself: give each its
route (`match = { tier = 1 }`), and `channels = []` for the tier to be dropped.

```pycon
>>> from notices.model import Notice
>>> rules = [{"match": {"kind": "errand"}, "channels": ["reminders"], "continue": True},
...          {"match": {"urgency": ["high", "urgent"]}, "channels": ["phone"]}]
>>> route(Notice("a", "buy milk", kind="errand", urgency="high"), rules, default=["mac"])
['reminders', 'phone']
>>> route(Notice("b", "ping"), rules, default=["mac"])
['mac']
>>> by_tier = [{"match": {"tier": 1}, "channels": ["phone"]},
...            {"match": {"tier": 0}, "channels": []}]
>>> quiet = [{"match": {"kind": "idle-prompt"}, "tier": 0}]
>>> route(Notice("c", "Deploy failed", urgency="high", url="https://x.test/run"),
...       by_tier, default=["mac"])
['phone']
>>> route(Notice("d", "waiting", kind="idle-prompt"), by_tier, tiers=quiet, default=["mac"])
[]
```

### Module Attributes

| [`MATCHABLE`](_autosummary/notices.rules.html.md#notices.rules.MATCHABLE)            | The notice fields a matcher may test.                      |
|-----------------------------------------------------------------------|------------------------------------------------------------|
| [`TIERS`](_autosummary/notices.rules.html.md#notices.rules.TIERS)                | 1 interrupt, 2 inbox, 3 digest, 0 drop.                    |
| [`DFLT_TIER_OF_URGENCY`](_autosummary/notices.rules.html.md#notices.rules.DFLT_TIER_OF_URGENCY) | The tier of a notice no tier rule matched, by its urgency. |

### Functions

| [`asked_tier`](_autosummary/notices.rules.html.md#notices.rules.asked_tier)(notice[, tiers, intervals, now])     | The tier the rules (or the urgency) ask for, before asking whether one could act on it.                                      |
|--------------------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------|
| [`check_tier_rules`](_autosummary/notices.rules.html.md#notices.rules.check_tier_rules)([tiers, routes, intervals])    | Raise [`RuleError`](_autosummary/notices.rules.html.md#notices.rules.RuleError) for any tier rule, or route tier matcher, that cannot work. |
| [`in_interval`](_autosummary/notices.rules.html.md#notices.rules.in_interval)(interval, when)                     | Whether `when` falls inside a named interval, read on the interval's `tz` clock.                                             |
| [`matches`](_autosummary/notices.rules.html.md#notices.rules.matches)(notice, match, \*[, tier])              | Whether every matcher in `match` holds for `notice` (`tier`: its tier).                                                      |
| [`route`](_autosummary/notices.rules.html.md#notices.rules.route)(notice[, rules, default, intervals, ...]) | The channel names for `notice`, in order, without duplicates.                                                                |
| [`tier_of`](_autosummary/notices.rules.html.md#notices.rules.tier_of)(notice[, tiers, intervals, now])        | The notice's tier: the first tier rule that matches, else by urgency.                                                        |

### Exceptions

| [`RuleError`](_autosummary/notices.rules.html.md#notices.rules.RuleError)   | A rule or interval that cannot be read; raised before anything is sent.   |
|--------------------------------------------------------------|---------------------------------------------------------------------------|

### notices.rules.DFLT_TIER_OF_URGENCY *= {'high': 1, 'low': 3, 'min': 3, 'normal': 2, 'urgent': 1}*

The tier of a notice no tier rule matched, by its urgency.

### notices.rules.MATCHABLE *= ('kind', 'project', 'urgency', 'tags', 'tier')*

The notice fields a matcher may test.

### *exception* notices.rules.RuleError

Bases: [`ValueError`](https://docs.python.org/3/builtins/exceptions.html#ValueError)

A rule or interval that cannot be read; raised before anything is sent.

### notices.rules.TIERS *= (0, 1, 2, 3)*

1 interrupt, 2 inbox, 3 digest, 0 drop.

* **Type:**
  How much a notice may interrupt

### notices.rules.asked_tier(notice, tiers=(), `*`, intervals=None, now=None)

The tier the rules (or the urgency) ask for, before asking whether one could act on it.

* **Return type:**
  [`int`](https://docs.python.org/3/builtins/functions.html#int)

### notices.rules.check_tier_rules(tiers=(), routes=(), `*`, intervals=None)

Raise [`RuleError`](_autosummary/notices.rules.html.md#notices.rules.RuleError) for any tier rule, or route tier matcher, that cannot work.

Every rule is checked, not only the ones a notice happens to reach.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

### notices.rules.in_interval(interval, when)

Whether `when` falls inside a named interval, read on the interval’s `tz` clock.

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### notices.rules.matches(notice, match, `*`, tier=None)

Whether every matcher in `match` holds for `notice` (`tier`: its tier).

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### notices.rules.route(notice, rules=(), `*`, default=(), intervals=None, now=None, tiers=(), tier=None)

The channel names for `notice`, in order, without duplicates.

`tier`: the tier to match on, when the caller ranked the notice itself.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### notices.rules.tier_of(notice, tiers=(), `*`, intervals=None, now=None)

The notice’s tier: the first tier rule that matches, else by urgency.

```pycon
>>> tier_of(Notice("a", "PR landed"))
2
>>> tier_of(Notice("b", "Look!", urgency="urgent"))  # nothing to act on
2
>>> tier_of(Notice.reminder("c", "Approve it", urgency="urgent"))
1
```

* **Return type:**
  [`int`](https://docs.python.org/3/builtins/functions.html#int)


# _autosummary/notices.secrets.html.md

# notices.secrets

One way to name a secret in configuration: a reference, resolved on use.

A channel’s settings never hold a token or a topic directly unless the caller wrote it
there. They hold a reference that says where to find it:

- `env:NAME`: the environment variable `NAME`;
- `keychain:SERVICE` or `keychain:SERVICE/ACCOUNT`: the macOS login Keychain
  (`security find-generic-password -s SERVICE [-a ACCOUNT] -w`);
- `file:PATH`: the first line of a file (`~` expanded; an error names the path as
  written, never the expanded one);
- anything else: the literal value.

```pycon
>>> resolve("plain-value")
'plain-value'
>>> import os; os.environ["NOTICES_DOCTEST"] = "x1"; resolve("env:NOTICES_DOCTEST")
'x1'
```

### Module Attributes

| [`SUBPROCESS_TIMEOUT_S`](_autosummary/notices.secrets.html.md#notices.secrets.SUBPROCESS_TIMEOUT_S)   | Helper processes never hang their caller.   |
|-------------------------------------------------------------------------|---------------------------------------------|

### Functions

| [`resolve`](_autosummary/notices.secrets.html.md#notices.secrets.resolve)(ref, \*[, required, what])   | The value a reference names; raise [`MissingSecret`](_autosummary/notices.secrets.html.md#notices.secrets.MissingSecret) if required and absent.   |
|---------------------------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------|

### Exceptions

| [`MissingSecret`](_autosummary/notices.secrets.html.md#notices.secrets.MissingSecret)   | A secret reference that resolved to nothing; the message says where it looked.   |
|------------------------------------------------------------------|----------------------------------------------------------------------------------|

### *exception* notices.secrets.MissingSecret

Bases: [`LookupError`](https://docs.python.org/3/builtins/exceptions.html#LookupError)

A secret reference that resolved to nothing; the message says where it looked.

### notices.secrets.SUBPROCESS_TIMEOUT_S *= 15*

Helper processes never hang their caller.

### notices.secrets.resolve(ref, `*`, required=True, what='secret')

The value a reference names; raise [`MissingSecret`](_autosummary/notices.secrets.html.md#notices.secrets.MissingSecret) if required and absent.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`None`](https://docs.python.org/3/builtins/constants.html#None)


# _autosummary/notices.testing.html.md

# notices.testing

What a channel plugin must pass, and the fakes to test with, shipped with the core.

A plugin’s test module subclasses [`ChannelContract`](_autosummary/notices.testing.html.md#notices.testing.ChannelContract) and says how to build the
channel with its transport faked:

```default
from notices.testing import ChannelContract, FakeHttp

class TestNtfy(ChannelContract):
    def make_channel(self):
        self.http = FakeHttp()
        return NtfyChannel("t", topic="test-topic", opener=self.http)
```

pytest then runs every `test_*` method of the contract against it, plus the plugin’s own
tests. The contract checks the promises the facade relies on: declared capabilities are in
the vocabulary, `send` returns a receipt for the right notice with a handle, the optional
operations exist exactly when declared, dropped actions are noted rather than silent, and
`check` never raises. [`no_network()`](_autosummary/notices.testing.html.md#notices.testing.no_network) makes any real socket connection an error, so a
test that forgot to fake its transport fails instead of notifying someone (with a
`BaseException`, [`ForbiddenInTest`](_autosummary/notices.testing.html.md#notices.testing.ForbiddenInTest), that no `except Exception` hides).

### Functions

| `fake_links`(notice_id, kind[, value])                        |                                                                                                                                                                                                                                   |
|---------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`no_network`](_autosummary/notices.testing.html.md#notices.testing.no_network)() | Within this block, a non-loopback connection, datagram or name lookup, and any new process, raises [`ForbiddenInTest`](_autosummary/notices.testing.html.md#notices.testing.ForbiddenInTest) (a `BaseException`, so `except Exception` cannot swallow it). |
| `sample_notice`(\*\*overrides)                                |                                                                                                                                                                                                                                   |

### Classes

| [`ChannelContract`](_autosummary/notices.testing.html.md#notices.testing.ChannelContract)()     | Mixin of tests every channel must pass.                                                                                                                         |
|------------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`FakeHttp`](_autosummary/notices.testing.html.md#notices.testing.FakeHttp)([responses]) | An `opener` for [`notices.channels.base.http()`](_autosummary/notices.channels.base.html.md#notices.channels.base.http) that records requests.                 |
| [`FakeRun`](_autosummary/notices.testing.html.md#notices.testing.FakeRun)([outputs])    | A stand-in for [`notices.channels.base.run()`](_autosummary/notices.channels.base.html.md#notices.channels.base.run): records commands, returns canned output. |

### Exceptions

| [`ForbiddenInTest`](_autosummary/notices.testing.html.md#notices.testing.ForbiddenInTest)   | Raised by [`no_network()`](_autosummary/notices.testing.html.md#notices.testing.no_network) for a connection or process a test must have faked.   |
|--------------------------------------------------------------------|-------------------------------------------------------------------------------------------------------------------------------|

### *class* notices.testing.ChannelContract

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Mixin of tests every channel must pass. Subclass it as `Test<Plugin>`.

### *class* notices.testing.FakeHttp(responses=None)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

An `opener` for [`notices.channels.base.http()`](_autosummary/notices.channels.base.html.md#notices.channels.base.http) that records requests.

`responses` is a list of `(status, body)` returned in order (the last one repeats);
`body` may be bytes, str or any JSON-able value.

### *class* notices.testing.FakeRun(outputs=None)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

A stand-in for [`notices.channels.base.run()`](_autosummary/notices.channels.base.html.md#notices.channels.base.run): records commands, returns canned output.

### *exception* notices.testing.ForbiddenInTest

Bases: [`BaseException`](https://docs.python.org/3/builtins/exceptions.html#BaseException)

Raised by [`no_network()`](_autosummary/notices.testing.html.md#notices.testing.no_network) for a connection or process a test must have faked.

A `BaseException` on purpose: the facade turns every `Exception` from a channel
into a failed receipt, so a test that asserts `not ok` would pass after a forbidden
connection. This one goes through `except Exception`.

### notices.testing.no_network()

Within this block, a non-loopback connection, datagram or name lookup, and any new
process, raises [`ForbiddenInTest`](_autosummary/notices.testing.html.md#notices.testing.ForbiddenInTest) (a `BaseException`, so `except Exception`
cannot swallow it).

So a plugin test that forgot to fake its transport (`opener=`) or its helper command
(`run=`) fails instead of pushing to a phone or creating a real reminder. Covered:
`socket.connect`/`connect_ex`/`sendto`/`sendmsg`, `socket.getaddrinfo` (`gethostbyname` and `getnameinfo` are not guarded),
`subprocess` (`run`, `Popen` and what calls them), `os.system`, `os.exec*`,
`os.spawn*`, `os.posix_spawn*`, `os.fork`/`forkpty` and the asyncio subprocess
helpers. Loopback addresses and unix sockets stay allowed.

A forbidden call interrupts the facade at that point: `tick` stops its pass and
`send` keeps the copies it had already made, which is fine for a test that expects it.


# _autosummary/notices.tools.html.md

# notices.tools

The operations as plain functions: JSON-ready arguments in, JSON-ready dicts out.

This module is the single source for every surface. The command line (`notices <verb>`)
is generated from `_dispatch_funcs` by `cw`; an MCP server can be made from the
same functions by string reference (`py2mcp.mk_mcp_from_refs(["notices.tools:send", ...])`)
without the core importing MCP. Every parameter is JSON-able: the notifier they use is not
a parameter but a context ([`using()`](_autosummary/notices.tools.html.md#notices.tools.using)), so no surface can expose it.

### Functions

| [`parse_time`](_autosummary/notices.tools.html.md#notices.tools.parse_time)(text, \*[, now])                       | An aware datetime from ISO 8601 (naive is local time) or a relative `10m`/`2h`/`1d`.       |
|----------------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------------------|
| [`using`](_autosummary/notices.tools.html.md#notices.tools.using)(notifier)                                   | Within this block, the tools use `notifier` (tests, hosts with their own settings).        |
| [`send`](_autosummary/notices.tools.html.md#notices.tools.send)(title, \*[, id, description, at, due, ...])  | Send a notice (or schedule it with `at`).                                                  |
| [`retract`](_autosummary/notices.tools.html.md#notices.tools.retract)(id, \*[, reason, channel])                | Withdraw every live copy of notice `id` (`reason`: done, cancel, snoozed).                 |
| [`poll`](_autosummary/notices.tools.html.md#notices.tools.poll)()                                            | New Done / Snooze / dismissed events from the reply inbox and readable channels.           |
| [`tick`](_autosummary/notices.tools.html.md#notices.tools.tick)()                                            | Send what was held back and is now due.                                                    |
| [`status`](_autosummary/notices.tools.html.md#notices.tools.status)(id)                                        | A notice and its copies on every channel.                                                  |
| [`channels`](_autosummary/notices.tools.html.md#notices.tools.channels)()                                        | The configured channels with their plugin, capabilities and setup check, and every plugin. |
| [`route`](_autosummary/notices.tools.html.md#notices.tools.route)([title, kind, project, urgency, tags, ...]) | Which channels (and, when settings use tiers, which tier) a notice like this gets.         |
| [`digest`](_autosummary/notices.tools.html.md#notices.tools.digest)(to, \*[, channel])                         | Send what the `digest` channel collected as one notice on `to`.                            |
| [`hook`](_autosummary/notices.tools.html.md#notices.tools.hook)([payload])                                   | Send what a Claude Code `Notification` hook reports (JSON on stdin, or `payload`).         |

### notices.tools.channels()

The configured channels with their plugin, capabilities and setup check, and every plugin.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### notices.tools.digest(to, `*`, channel='digest')

Send what the `digest` channel collected as one notice on `to`. Run it daily.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### notices.tools.hook(payload=None)

Send what a Claude Code `Notification` hook reports (JSON on stdin, or `payload`).

It replaces the session’s last report of the same kind. When that one cannot be
withdrawn, `tick` tries again: schedule it, or the old copy stays.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### notices.tools.parse_time(text, `*`, now=None)

An aware datetime from ISO 8601 (naive is local time) or a relative `10m`/`2h`/`1d`.

* **Return type:**
  [`datetime`](https://docs.python.org/3/library/datetime.html#datetime.datetime) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### notices.tools.poll()

New Done / Snooze / dismissed events from the reply inbox and readable channels.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### notices.tools.retract(id, `*`, reason='done', channel=None)

Withdraw every live copy of notice `id` (`reason`: done, cancel, snoozed).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### notices.tools.route(title='routing test', `*`, kind=None, project=None, urgency='normal', tags=None, url=None, reminder=False)

Which channels (and, when settings use tiers, which tier) a notice like this gets.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### notices.tools.send(title, `*`, id=None, description='', at=None, due=None, urgency='normal', kind=None, project=None, tags=None, url=None, channel=None, reminder=False, reveal=False, redacted_title=None, redacted_text=None, redacted_url=None, dry_run=False)

Send a notice (or schedule it with `at`). Same `id` again: no-op, or an update.

`channel`: comma-separated channel names; omitted, the routing rules choose.
`reminder`: add Done / Snooze buttons. `reveal`: let a public relay show the title.
`redacted_title`: the title a public relay shows instead (published as it is);
`redacted_text` and `redacted_url` its text and the link a tap opens (as they are).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### notices.tools.status(id)

A notice and its copies on every channel.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### notices.tools.tick()

Send what was held back and is now due. Run it every minute (a whenthen job).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### notices.tools.using(notifier)

Within this block, the tools use `notifier` (tests, hosts with their own settings).

* **Return type:**
  [`Iterator`](https://docs.python.org/3/library/typing.html#typing.Iterator)[[`Notifier`](_autosummary/notices.base.html.md#notices.base.Notifier)]


# ai-agents.html.md

# For AI agents

`notices` ships artifacts for coding agents alongside its code. This page lists
them, says where each lives in the repository, and points at the
machine-readable copies of this documentation.

## Skills

Skills are folders holding a `SKILL.md` (the [Agent Skills](https://agentskills.io) format): a description that tells an agent when to use it and a body with the procedure. Install one into your agent with `gh skill` (any host: `--agent claude-code`, `copilot`, `cursor`, `codex`, `gemini`), or use the copy bundled in the wheel.

### `notices`

Send, schedule, update or withdraw a notification or reminder on any channel (ntfy phone push, Apple Reminders, Apple Calendar, a macOS banner, Slack, Google Calendar) through one command, and read back what the person did (Done, Snooze). Use whenever code or an agent needs to tell a person something or remind them at a time: “notify me”, “push to my phone”, “put it in Apple Reminders”, “add it to my calendar”, “send me a Slack DM when”, “remind me at”, “which channel should this go to”, “routing rules for notifications”, “did they tap Done”. Also use before writing any direct ntfy, osascript, Slack webhook or calendar API call: route it through notices instead. Not for conversations with people (email threads, chat replies): that is correspond.

```bash
gh skill install thorwhalen/notices notices --agent claude-code
```

Source: [`skills/notices`](https://github.com/thorwhalen/notices/tree/HEAD/skills/notices).

## Machine-readable documentation

This site publishes the same documentation in forms that fit an agent’s context window:

- [`llms.txt`](https://thorwhalen.github.io/notices/llms.txt): an index of every page with a one-line description ([llms.txt](https://llmstxt.org) format)
- [`notices.md`](https://thorwhalen.github.io/notices/notices.md): the whole documentation as one Markdown file
- `<page>.html.md`: a rendered Markdown twin of every page, advertised from each page’s `<head>` with `<link rel="alternate" type="text/markdown">`
- [`objects.inv`](https://thorwhalen.github.io/notices/objects.inv): the Sphinx inventory: a symbol-to-URL index (`sphobjinv convert plain objects.inv -`)


# about-this-build.html.md

# About this build

This documentation was built on **2026-12-24 09:14 UTC** from commit 4a9159b on branch main, for **notices 0.0.26** (from pyproject.toml).

#### NOTE
Nothing suggests a mismatch: the tree was clean at the commit above, and the documented version is the one on PyPI.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | 4a9159b08fbad062c4e9fc916e15393ef3c4947a |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/thorwhalen/notices    |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | thorwhalen/notices                                                            |
| Run          | 51552956771                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | 4a9159b08fbad062c4e9fc916e15393ef3c4947a (in the history of the built commit) |

## Tools

|          |         |
|----------|---------|
| epythet  | 0.2.32  |
| Sphinx   | 9.1.1   |
| docutils | 0.22.4  |
| Python   | 3.12.16 |

## Configuration as resolved

|               |                           |
|---------------|---------------------------|
| theme         | auto (Sphinx theme furo)  |
| accent        | #933239                   |
| api_generator | autosummary               |
| ignore        | tests/, scrap/, examples/ |
| agent_outputs | true                      |
| aggregates    | md                        |
| ai_artifacts  | true                      |

## Package on PyPI

Latest release: 0.0.26, the same as the documented version.

## Reproduce

```bash
git clone https://github.com/thorwhalen/notices && cd notices
git checkout 4a9159b08fbad062c4e9fc916e15393ef3c4947a
pip install "epythet==0.2.32"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).


