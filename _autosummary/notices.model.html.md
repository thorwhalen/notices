# notices.model

The records the facade speaks: a notice, its actions, a receipt, an event, a capability set.

A [`Notice`](#notices.model.Notice) is what a caller wants someone to be told or reminded of. It is not the
obligation itself: the obligation lives in the caller’s system of record (openloops,
for example), and a notice is its *projection* onto one or more channels. Field names
follow JSCalendar (RFC 8984) where the two overlap (`title`, `description`, `due`,
`keywords`-like `tags`), and the delivery words follow Web Push / ntfy (`urgency`,
a replace key that is the notice `id`).

A [`Receipt`](#notices.model.Receipt) is one projection: this notice, on this channel, with the channel’s own
handle, so a later update or retract can reach the copy. An [`Event`](#notices.model.Event) is something
that came back from a channel (a Done tap, a completed reminder), shaped like a CloudEvent
so `source` + `id` is its idempotency key.

Everything here is plain data: frozen dataclasses with `to_dict` / `from_dict` that
round-trip through JSON.

### Module Attributes

| [`URGENCIES`](#notices.model.URGENCIES)              | The neutral urgency scale, lowest first.                                                                                                                                                                                                                                                     |
|-------------------------------------------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`ACTION_KINDS`](#notices.model.ACTION_KINDS)           | The action kinds the facade understands.                                                                                                                                                                                                                                                     |
| [`SENT`](#notices.model.SENT)                   | held by the facade until its time (the channel cannot schedule that far, or at all); `held`: a real send refused under a test run; `orphaned`: the channel is no longer configured, so the copy cannot be reached; `withdrawing`: a retract failed and is retried (by `retract` and `tick`). |
| [`SCHEDULED`](#notices.model.SCHEDULED)              | held by the facade until its time (the channel cannot schedule that far, or at all); `held`: a real send refused under a test run; `orphaned`: the channel is no longer configured, so the copy cannot be reached; `withdrawing`: a retract failed and is retried (by `retract` and `tick`). |
| [`DEFERRED`](#notices.model.DEFERRED)               | held by the facade until its time (the channel cannot schedule that far, or at all); `held`: a real send refused under a test run; `orphaned`: the channel is no longer configured, so the copy cannot be reached; `withdrawing`: a retract failed and is retried (by `retract` and `tick`). |
| [`RETRACTED`](#notices.model.RETRACTED)              | held by the facade until its time (the channel cannot schedule that far, or at all); `held`: a real send refused under a test run; `orphaned`: the channel is no longer configured, so the copy cannot be reached; `withdrawing`: a retract failed and is retried (by `retract` and `tick`). |
| [`FAILED`](#notices.model.FAILED)                 | held by the facade until its time (the channel cannot schedule that far, or at all); `held`: a real send refused under a test run; `orphaned`: the channel is no longer configured, so the copy cannot be reached; `withdrawing`: a retract failed and is retried (by `retract` and `tick`). |
| [`HELD`](#notices.model.HELD)                   | held by the facade until its time (the channel cannot schedule that far, or at all); `held`: a real send refused under a test run; `orphaned`: the channel is no longer configured, so the copy cannot be reached; `withdrawing`: a retract failed and is retried (by `retract` and `tick`). |
| [`ORPHANED`](#notices.model.ORPHANED)               | held by the facade until its time (the channel cannot schedule that far, or at all); `held`: a real send refused under a test run; `orphaned`: the channel is no longer configured, so the copy cannot be reached; `withdrawing`: a retract failed and is retried (by `retract` and `tick`). |
| [`WITHDRAWING`](#notices.model.WITHDRAWING)            | held by the facade until its time (the channel cannot schedule that far, or at all); `held`: a real send refused under a test run; `orphaned`: the channel is no longer configured, so the copy cannot be reached; `withdrawing`: a retract failed and is retried (by `retract` and `tick`). |
| [`EVENT_TYPES`](#notices.model.EVENT_TYPES)            | an action kind that comes back, or `dismissed` (the copy disappeared without a verdict, e.g. a deleted reminder or calendar event).                                                                                                                                                          |
| [`FEATURES`](#notices.model.FEATURES)               | The capability vocabulary.                                                                                                                                                                                                                                                                   |
| [`EXPOSURES`](#notices.model.EXPOSURES)              | a relay that anyone with the address can read (ntfy.sh); the facade redacts unless `Notice.reveal`.                                                                                                                                                                                          |
| [`DFLT_REMINDER_ACTIONS`](#notices.model.DFLT_REMINDER_ACTIONS)  | The actions a reminder gets when the caller names none (`Notice.reminder`).                                                                                                                                                                                                                  |
| [`REDACTED_TITLE_REPLIES`](#notices.model.REDACTED_TITLE_REPLIES) | The titles a public relay shows for a redacted notice with, and without, reply actions (unless the notice sets its own `redacted_title`).                                                                                                                                                    |
| [`FINGERPRINT_VERSION`](#notices.model.FINGERPRINT_VERSION)    | The notice fields a fingerprint covers, and the version of that list.                                                                                                                                                                                                                        |

### Functions

| [`aware`](#notices.model.aware)(when)   | An aware datetime from a datetime or ISO string; naive values are local time.   |
|----------------------------------------------------------------|---------------------------------------------------------------------------------|
| `now_utc`()                                                    |                                                                                 |

### Classes

| [`Action`](#notices.model.Action)(kind[, label, value, url])                | A button on a notice.                                                                                               |
|---------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------|
| [`Capabilities`](#notices.model.Capabilities)([features, horizon, min_lead, ...]) | What a channel really does: a subset of [`FEATURES`](#notices.model.FEATURES), plus its limits. |
| [`Event`](#notices.model.Event)(id, source, type, subject, time[, data])   | Something a person did to a copy, shaped like a CloudEvent (`source` + `id` unique).                                |
| [`Link`](#notices.model.Link)(url[, label])                               | An address the person can tap, and optionally what they will find there.                                            |
| [`Notice`](#notices.model.Notice)(id, title[, description, at, due, ...])   | What to tell someone, and when.                                                                                     |
| [`Receipt`](#notices.model.Receipt)(notice_id, channel, status[, ...])       | One projection of a notice onto one channel.                                                                        |

### notices.model.ACTION_KINDS *= ('done', 'snooze', 'cancel', 'view')*

The action kinds the facade understands. `view` opens `Action.url`; the others come
back as an [`Event`](#notices.model.Event) of the same `type`.

### *class* notices.model.Action(kind, label='', value=None, url=None)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

A button on a notice. `kind` is one of [`ACTION_KINDS`](#notices.model.ACTION_KINDS).

`value` qualifies the action (a snooze length such as `"1h"` or `"tomorrow"`);
`url` is the target of a `view` action, whose `value` may be `"clear"`: a tap
then also dismisses the notification, on a channel that can (ntfy).

### *class* notices.model.Capabilities(features=frozenset({}), horizon=None, min_lead=datetime.timedelta(0), exposure='private', max_actions=None)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

What a channel really does: a subset of [`FEATURES`](#notices.model.FEATURES), plus its limits.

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
  What an [`Event`](#notices.model.Event) can say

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
keeps the title and text off public relays (only a neutral title goes out: see [`redacted()`](#notices.model.Notice.redacted)).
`native` carries per-channel parameters by plugin name, passed through untranslated.
`redacted_title` is the title a public relay shows instead (see [`redacted()`](#notices.model.Notice.redacted));
`redacted_text` its text, and `redacted_url` the link a tap on it opens (a page
behind sign-in, so the copy stays actionable). All three are published as they are, so
they must reveal nothing.

`private_links` are addresses only the person may see. They go first in the text of a
channel whose exposure is `private` ([`with_links_in_text()`](#notices.model.Notice.with_links_in_text)) and never to a public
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
[`legacy_fingerprints()`](#notices.model.Notice.legacy_fingerprints).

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

`redacted`: whether this copy is the one [`redacted()`](#notices.model.Notice.redacted) made for a public relay.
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
  [`Notice`](#notices.model.Notice)

#### *classmethod* reminder(id, title, \*\*kwargs)

A notice with the default Done / Snooze actions and `kind='reminder'`.

* **Return type:**
  [`Notice`](#notices.model.Notice)

#### with_links_in_text()

The copy a private channel gets: `private_links` first in the text, one a line.

```pycon
>>> n = Notice("a", "Call Dr Smith", "Back again.", private_links=(Link("https://example.com/a"),))
>>> n.with_links_in_text().description.splitlines()
['https://example.com/a', 'Back again.']
```

* **Return type:**
  [`Notice`](#notices.model.Notice)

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
