# notices.channels.apple_reminders

Apple Reminders channel (macOS, through AppleScript; iCloud carries it to the phone).

A notice becomes a reminder in one list (setting `list`, default `"notices"`, created
if missing). The device fires the alarm, so there is no scheduling horizon. The reminder’s
body holds the text, the url and, last, `notices:<notice id>`; an address in the body is
what the app shows as something to tap (its own URL field cannot be written by a script).
[`AppleRemindersChannel.amend()`](#notices.channels.apple_reminders.AppleRemindersChannel.amend) changes the words alone, so nothing rings again. The native checkbox is Done, and
[`AppleRemindersChannel.poll()`](#notices.channels.apple_reminders.AppleRemindersChannel.poll) reads completion back in ONE osascript call (Reminders
scripting is slow, so reads are batched over the whole list).

The first use triggers the macOS Automation prompt (“<terminal> wants to control
Reminders”); `check()` is the call that surfaces it.

### Module Attributes

| [`URGENCY_MAP`](#notices.channels.apple_reminders.URGENCY_MAP)        | 0 none, 1 high, 5 medium, 9 low.                                                        |
|---------------------------------------------------------------------|-----------------------------------------------------------------------------------------|
| [`COMPLETING_REASONS`](#notices.channels.apple_reminders.COMPLETING_REASONS) | Retract reasons that mean "finished" (mark completed) rather than "withdrawn" (delete). |

### Functions

| [`amend_script`](#notices.channels.apple_reminders.amend_script)(handle, notice)                   | Set the title and the body, and nothing else: no date, no priority, no done mark.              |
|-------------------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------|
| [`body_text`](#notices.channels.apple_reminders.body_text)(notice)                              | Description, then the url (unless the description has it), then the final `notices:<id>` line. |
| [`events_from_poll`](#notices.channels.apple_reminders.events_from_poll)(output, receipts, \*, source) | Events for receipts whose reminder is completed (`done`) or gone (`dismissed`).                |
| [`poll_script`](#notices.channels.apple_reminders.poll_script)(list_name)                         | One call: `id<TAB>completed` per reminder in the list (bulk property fetch).                   |
| `retract_script`(handle, \*, complete)                                                          |                                                                                                |
| `send_script`(notice, \*[, at, list_name])                                                      |                                                                                                |
| `update_script`(handle, notice, \*[, at])                                                       |                                                                                                |

### Classes

| [`AppleRemindersChannel`](#notices.channels.apple_reminders.AppleRemindersChannel)([name, run])   | Reminders list on this Mac.   |
|---------------------------------------------------------------------------------------|-------------------------------|

### *class* notices.channels.apple_reminders.AppleRemindersChannel(name=None, \*, run=<function run>, \*\*settings)

Bases: [`Channel`](notices.channels.base.html.md#notices.channels.base.Channel)

Reminders list on this Mac. Settings: `list`. `run` is the test seam.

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
  [`Receipt`](notices.model.html.md#notices.model.Receipt)

#### check()

Is this channel set up? `{"ok": bool, "detail": str}`; never sends anything.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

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
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`Event`](notices.model.html.md#notices.model.Event)]

### notices.channels.apple_reminders.poll_script(list_name)

One call: `id<TAB>completed` per reminder in the list (bulk property fetch).

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)
