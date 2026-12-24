# notices.base

The facade: [`Notifier`](#notices.base.Notifier), the one path every send, update, retract and poll takes.

A caller hands it a [`Notice`](notices.model.html.md#notices.model.Notice); it routes the notice to channels,
compares with what the ledger says each channel already holds, and does the least that
makes every copy say what the notice says:

- nothing, when a live copy already carries this exact content (idempotent re-send);
- an update in place, when the channel can and the copy is live;
- a retract then a fresh send, when it cannot;
- a scheduled send, when `at` is in the future and the channel can hold it that long;
- a deferral otherwise: the ledger keeps it and [`Notifier.tick()`](#notices.base.Notifier.tick) sends it on time.

The honesty rules live here, not in plugins, so no entry point can skip them:

- **Nothing real happens under a test run** (see [`is_real_send_allowed()`](notices.channels.base.html.md#notices.channels.base.is_real_send_allowed)):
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
`send` again. `poll(commit=False)` + [`Notifier.ack()`](#notices.base.Notifier.ack) gives at-least-once delivery.

### Module Attributes

| [`DFLT_GIVE_UP`](#notices.base.DFLT_GIVE_UP)        | How long after its time `tick` keeps retrying a deferred copy before marking it failed.                                                                            |
|----------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`DFLT_ACCESS_BACKOFF`](#notices.base.DFLT_ACCESS_BACKOFF) | How long a channel the OS will not let us use (`Channel.access_problem`) is left alone before one more try: asking every minute only piles up permission requests. |
| [`DFLT_SLOW_BACKOFF`](#notices.base.DFLT_SLOW_BACKOFF)   | the app was only slow to answer (a busy machine), so it is tried again soon, yet not on every call of a run.                                                       |
| [`DFLT_READBACK_EVERY`](#notices.base.DFLT_READBACK_EVERY) | reading an Apple app back is one slow scripted call (tens of seconds on a big list), and a done tick on a to-do is not urgent to the minute.                       |

### Classes

| [`Notifier`](#notices.base.Notifier)([settings, ledger, inbox, ...])   | Sends notices to channels and keeps the ledger of copies.   |
|---------------------------------------------------------------------------------------------|-------------------------------------------------------------|

### Exceptions

| [`UnknownChannel`](#notices.base.UnknownChannel)   | A channel name that no setting and no plugin defines.   |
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
next [`send()`](#notices.base.Notifier.send) brings its times up to date.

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

Channels newly found blocked by this notifier (said once; see [`blocked()`](#notices.base.Notifier.blocked)).

#### plan(notice, `*`, channels=None)

What [`send()`](#notices.base.Notifier.send) would do, channel by channel, without doing it.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

#### poll(`*`, commit=True)

New events from the reply inbox and from channels that can be read back.

Inbox lines are checked against the ledger (token, offered action, live copy) and
their `subject` becomes the notice id. With `commit=False` nothing is marked as
returned until [`ack()`](#notices.base.Notifier.ack), so a caller that crashes before applying an event sees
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

### *exception* notices.base.UnknownChannel

Bases: [`LookupError`](https://docs.python.org/3/builtins/exceptions.html#LookupError)

A channel name that no setting and no plugin defines.
