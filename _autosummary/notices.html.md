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

A [`Notice`](#notices.Notice) is what to tell someone and when; a [`Notifier`](#notices.Notifier) routes it to
channels (plugins: ntfy, Apple Reminders and Calendar, macOS, Slack, Google Calendar),
keeps a ledger of the copies so a re-send is idempotent and a retract reaches every copy,
and reads back what the person did (Done, Snooze) as [`Event`](#notices.Event) objects. The module
functions ([`send()`](#notices.send), [`retract()`](#notices.retract), [`poll()`](#notices.poll), [`tick()`](#notices.tick)) use
[`default_notifier()`](#notices.default_notifier), configured from `~/.local/share/notices/config.toml`.

### Functions

| [`default_notifier`](#notices.default_notifier)()             | The notifier the module functions use (settings file, JSON ledger, inbox if set).                                                                              |
|---------------------------------------------------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`make_channel`](#notices.make_channel)(name[, settings]) | A channel instance called `name`; `settings['plugin']` picks the plugin (default: `name`).                                                                     |
| [`plugins`](#notices.plugins)()                      | Every plugin name and where it lives: built-in first, then entry points.                                                                                       |
| [`poll`](#notices.poll)(\*\*kwargs)               | New events: Done, Snooze, .                                                                                                                                    |
| [`register_channel`](#notices.register_channel)(name, ref)    | Add a plugin at run time, as `"module:Factory"` (the entry-point form).                                                                                        |
| [`retract`](#notices.retract)(notice_id, \*\*kwargs) | Withdraw every copy of a notice (see [`Notifier.retract()`](#notices.Notifier.retract)).                                                     |
| [`send`](#notices.send)(notice, \*\*kwargs)       | Send `notice` with [`default_notifier()`](#notices.default_notifier) (see [`Notifier.send()`](#notices.Notifier.send)). |
| [`tick`](#notices.tick)()                         | Send what is due (see [`Notifier.tick()`](#notices.Notifier.tick)).                                                                       |

### Classes

| [`Action`](#notices.Action)(kind[, label, value, url])                | A button on a notice.                                                                |
|---------------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------------|
| [`Capabilities`](#notices.Capabilities)([features, horizon, min_lead, ...]) | What a channel really does: a subset of `FEATURES`, plus its limits.                 |
| [`Channel`](#notices.Channel)([name])                                  | Base class for channels.                                                             |
| [`Event`](#notices.Event)(id, source, type, subject, time[, data])   | Something a person did to a copy, shaped like a CloudEvent (`source` + `id` unique). |
| [`Link`](#notices.Link)(url[, label])                               | An address the person can tap, and optionally what they will find there.             |
| [`Notice`](#notices.Notice)(id, title[, description, at, due, ...])   | What to tell someone, and when.                                                      |
| [`Notifier`](#notices.Notifier)([settings, ledger, inbox, ...])         | Sends notices to channels and keeps the ledger of copies.                            |
| [`Receipt`](#notices.Receipt)(notice_id, channel, status[, ...])       | One projection of a notice onto one channel.                                         |

### Exceptions

| [`UnknownChannel`](#notices.UnknownChannel)   | A channel name that no setting and no plugin defines.   |
|-------------------------------------------------------------------|---------------------------------------------------------|
| [`Unsupported`](#notices.Unsupported)      | This channel cannot do this operation.                  |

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
it only in a channel that has [`find()`](#notices.Channel.find), or each retry could leave another copy.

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
keeps the title and text off public relays (only a neutral title goes out: see [`redacted()`](#notices.Notice.redacted)).
`native` carries per-channel parameters by plugin name, passed through untranslated.
`redacted_title` is the title a public relay shows instead (see [`redacted()`](#notices.Notice.redacted));
`redacted_text` its text, and `redacted_url` the link a tap on it opens (a page
behind sign-in, so the copy stays actionable). All three are published as they are, so
they must reveal nothing.

`private_links` are addresses only the person may see. They go first in the text of a
channel whose exposure is `private` ([`with_links_in_text()`](#notices.Notice.with_links_in_text)) and never to a public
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
[`legacy_fingerprints()`](#notices.Notice.legacy_fingerprints).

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

`redacted`: whether this copy is the one [`redacted()`](#notices.Notice.redacted) made for a public relay.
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
  [`Notice`](notices.model.html.md#notices.model.Notice)

#### *classmethod* reminder(id, title, \*\*kwargs)

A notice with the default Done / Snooze actions and `kind='reminder'`.

* **Return type:**
  [`Notice`](notices.model.html.md#notices.model.Notice)

#### with_links_in_text()

The copy a private channel gets: `private_links` first in the text, one a line.

```pycon
>>> n = Notice("a", "Call Dr Smith", "Back again.", private_links=(Link("https://example.com/a"),))
>>> n.with_links_in_text().description.splitlines()
['https://example.com/a', 'Back again.']
```

* **Return type:**
  [`Notice`](notices.model.html.md#notices.model.Notice)

### *class* notices.Notifier(settings=None, \*, ledger=None, inbox=None, channels=None, clock=<function now_utc>, keep=datetime.timedelta(days=30), give_up=datetime.timedelta(days=1), access_backoff=datetime.timedelta(seconds=21600), slow_backoff=datetime.timedelta(seconds=300), readback_every=datetime.timedelta(seconds=900))

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Sends notices to channels and keeps the ledger of copies.

Every argument is a seam with a working default: `settings` (a path or mapping, see
[`notices.config`](notices.config.html.md#module-notices.config)), `ledger` (a [`Ledger`](notices.ledger.html.md#notices.ledger.Ledger), or a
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
next [`send()`](#notices.send) brings its times up to date.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`Receipt`](notices.model.html.md#notices.model.Receipt)]

#### blocked()

The channels left alone because the OS refused them, or they never answered:
`{name: {"why", "since", "until"}}` (`until`: the next try).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]

#### channel(name)

The channel called `name`, made from its settings on first use.

* **Return type:**
  [`Channel`](notices.channels.base.html.md#notices.channels.base.Channel)

#### newly_blocked *: [list](https://docs.python.org/3/builtins/stdtypes.html#list)[[str](https://docs.python.org/3/builtins/stdtypes.html#str)]*

Channels newly found blocked by this notifier (said once; see [`blocked()`](#notices.Notifier.blocked)).

#### plan(notice, `*`, channels=None)

What [`send()`](#notices.send) would do, channel by channel, without doing it.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

#### poll(`*`, commit=True)

New events from the reply inbox and from channels that can be read back.

Inbox lines are checked against the ledger (token, offered action, live copy) and
their `subject` becomes the notice id. With `commit=False` nothing is marked as
returned until [`ack()`](#notices.Notifier.ack), so a caller that crashes before applying an event sees
it again. Under a test run, real inboxes and channels are not read.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`Event`](notices.model.html.md#notices.model.Event)]

#### retract(notice_id, `*`, reason='done', channels=None)

Withdraw every live copy of a notice (or only those on `channels`), and one
that may be out because its send got no answer, if the channel can find it.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`Receipt`](notices.model.html.md#notices.model.Receipt)]

#### route(notice)

The channels the rules pick, judged at the time the notice is meant to arrive.

That is `notice.at` when it is ahead; for a notice already sent, the time its
first copy arrived (so re-sending it unchanged never reaches new channels); else now.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

#### send(notice, `*`, channels=None, dry_run=False)

Make every routed (and every already-live) copy of `notice` say what it says.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`Receipt`](notices.model.html.md#notices.model.Receipt)] | [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

#### status(notice_id)

The notice and its copies, as JSON-ready data; `LookupError` if unknown.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

#### tick()

Send what was deferred and is now due; retry failed tries; prune old records.

A notice or channel that fails is reported in `errors`; the others go on.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`Receipt`](notices.model.html.md#notices.model.Receipt)]

#### tier(notice, `*`, at=None)

The tier `notice` is routed with (see [`notices.rules.tier_of()`](notices.rules.html.md#notices.rules.tier_of)), after
any demotion of its sender ([`notices.demote`](notices.demote.html.md#module-notices.demote)).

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
  [`Notifier`](notices.base.html.md#notices.base.Notifier)

### notices.make_channel(name, settings=None)

A channel instance called `name`; `settings['plugin']` picks the plugin (default: `name`).

* **Return type:**
  [`Channel`](notices.channels.base.html.md#notices.channels.base.Channel)

### notices.plugins()

Every plugin name and where it lives: built-in first, then entry points.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### notices.poll(\*\*kwargs)

New events: Done, Snooze, … (see [`Notifier.poll()`](#notices.Notifier.poll)).

### notices.register_channel(name, ref)

Add a plugin at run time, as `"module:Factory"` (the entry-point form).

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

### notices.retract(notice_id, \*\*kwargs)

Withdraw every copy of a notice (see [`Notifier.retract()`](#notices.Notifier.retract)).

### notices.send(notice, \*\*kwargs)

Send `notice` with [`default_notifier()`](#notices.default_notifier) (see [`Notifier.send()`](#notices.Notifier.send)).

### notices.tick()

Send what is due (see [`Notifier.tick()`](#notices.Notifier.tick)).

### Modules

| [`base`](notices.base.html.md#module-notices.base)               | The facade: [`Notifier`](#notices.Notifier), the one path every send, update, retract and poll takes.   |
|-----------------------------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------|
| [`channels`](notices.channels.html.md#module-notices.channels)       | The channel registry: built-in plugins by name, plus any installed through entry points.                                          |
| [`claude_code`](notices.claude_code.html.md#module-notices.claude_code) | Claude Code's `Notification` hook as a sensor: its payload becomes a notice.                                                      |
| [`config`](notices.config.html.md#module-notices.config)           | Settings: channels, routes, tiers, intervals and the reply inbox, from one TOML file.                                             |
| [`demote`](notices.demote.html.md#module-notices.demote)           | Demoting a sender whose interrupting notices go unanswered, so the channel is not tuned out.                                      |
| [`inbox`](notices.inbox.html.md#module-notices.inbox)             | The reply inbox: how a tap in any channel comes back, with no server of our own.                                                  |
| [`ledger`](notices.ledger.html.md#module-notices.ledger)           | The projections ledger: which copies of which notice exist where.                                                                 |
| [`model`](notices.model.html.md#module-notices.model)             | The records the facade speaks: a notice, its actions, a receipt, an event, a capability set.                                      |
| [`openloops`](notices.openloops.html.md#module-notices.openloops)     | openloops' reminder channel over notices: its `deliver` seam, outbound and inbound.                                               |
| [`rules`](notices.rules.html.md#module-notices.rules)             | Routing: which channels a notice goes to, decided by an ordered list of rules.                                                    |
| [`secrets`](notices.secrets.html.md#module-notices.secrets)         | One way to name a secret in configuration: a reference, resolved on use.                                                          |
| [`testing`](notices.testing.html.md#module-notices.testing)         | What a channel plugin must pass, and the fakes to test with, shipped with the core.                                               |
| [`tools`](notices.tools.html.md#module-notices.tools)             | The operations as plain functions: JSON-ready arguments in, JSON-ready dicts out.                                                 |
