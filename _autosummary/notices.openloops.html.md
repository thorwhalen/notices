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

| [`delivery`](#notices.openloops.delivery)()   | The factory openloops' settings name (`notices.openloops:delivery`).   |
|---------------------------------------------------------------|------------------------------------------------------------------------|

### Classes

| [`OpenloopsDelivery`](#notices.openloops.OpenloopsDelivery)([notifier, legacy_channel])   | openloops' `deliver`: schedule / now / cancel, and replies / ack.   |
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
([`notices.base.DFLT_ACCESS_BACKOFF`](notices.base.html.md#notices.base.DFLT_ACCESS_BACKOFF)) instead of asking again every tick.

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
  [`OpenloopsDelivery`](#notices.openloops.OpenloopsDelivery)
