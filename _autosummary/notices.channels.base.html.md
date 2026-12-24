# notices.channels.base

The plugin contract: what a channel implements, and the helpers every plugin shares.

A channel is a small class. It declares [`Capabilities`](notices.model.html.md#notices.model.Capabilities) honestly
(what it really does, not what the service could do) and implements `send`; the other
operations are optional and raise [`Unsupported`](#notices.channels.base.Unsupported) by default, which the facade
reads as “this channel cannot”. The facade, not the plugin, decides *whether* to call:
it checks capabilities, holds real sends under a test run, redacts for public relays,
and turns any exception into a failed receipt. A plugin only translates.

Each operation returns a [`Receipt`](notices.model.html.md#notices.model.Receipt) (the facade fills in status,
fingerprint and time) or, for `poll`, [`Event`](notices.model.html.md#notices.model.Event) objects.

`links` is how a plugin makes a button that comes back: `links(notice_id, kind,
value)` returns a URL that, when opened or requested, puts an event in the reply inbox
(or `None` when no inbox is configured, in which case the plugin leaves the button out
and says so in `notes`).

### Module Attributes

| [`LinkMaker`](#notices.channels.base.LinkMaker)   | `links(notice_id, kind, value) -> url | None`   |
|--------------------------------------------------------------|-------------------------------------------------|

### Functions

| [`http`](#notices.channels.base.http)(method, url, \*[, data, headers, ...])   | One HTTP request with the standard library; `opener` is the test seam.            |
|------------------------------------------------------------------------------------------------|-----------------------------------------------------------------------------------|
| [`is_real_send_allowed`](#notices.channels.base.is_real_send_allowed)()                        | False in a test run that has not opted in; the facade holds real sends then.      |
| `no_links`(notice_id, kind[, value])                                                           |                                                                                   |
| [`run`](#notices.channels.base.run)(cmd, \*[, input, timeout])                | Run a helper command; return stdout, raise `RuntimeError` with stderr on failure. |

### Classes

| [`Channel`](#notices.channels.base.Channel)([name])   | Base class for channels.   |
|--------------------------------------------------------------------|----------------------------|

### Exceptions

| [`CopyGone`](#notices.channels.base.CopyGone)                       | The copy to change is not there any more: the person deleted it in the app.   |
|---------------------------------------------------------------------------------|-------------------------------------------------------------------------------|
| [`HttpError`](#notices.channels.base.HttpError)(message, \*, status) | A 4xx or 5xx answer; `status` is the HTTP code, the message carries the body. |
| [`Unsupported`](#notices.channels.base.Unsupported)                    | This channel cannot do this operation.                                        |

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
it only in a channel that has [`find()`](#notices.channels.base.Channel.find), or each retry could leave another copy.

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

### *exception* notices.channels.base.CopyGone

Bases: [`RuntimeError`](https://docs.python.org/3/builtins/exceptions.html#RuntimeError)

The copy to change is not there any more: the person deleted it in the app.

Raised by [`Channel.update()`](#notices.channels.base.Channel.update); the notifier then sends the notice anew.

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

Returns `(status, body)`; raises [`HttpError`](#notices.channels.base.HttpError) (`.status`) on 4xx/5xx.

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
