# notices.channels.recording

A channel that sends nothing and remembers everything: for tests, demos and dry runs.

It declares every feature, so the facade exercises every path through it. `outbox`
holds what was sent, updated and retracted; `act()` simulates the person tapping a
button, and the next `poll` returns that as an event.

### Classes

| [`RecordingChannel`](#notices.channels.recording.RecordingChannel)([name])   |    |
|-----------------------------------------------------------------------------|----|

### *class* notices.channels.recording.RecordingChannel(name=None, \*\*settings)

Bases: [`Channel`](notices.channels.base.html.md#notices.channels.base.Channel)

#### act(notice_id, kind, value=None)

Simulate the person acting on a copy; returned by the next `poll`.

* **Return type:**
  [`Event`](notices.model.html.md#notices.model.Event)

#### amend(receipt, notice)

Change the words of the copy `receipt` points at, and nothing else: no new
alert, its times and its done mark left as they are (only with `amend`).

* **Return type:**
  [`Receipt`](notices.model.html.md#notices.model.Receipt)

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
