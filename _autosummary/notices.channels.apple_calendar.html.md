# notices.channels.apple_calendar

Apple Calendar channel (macOS, through AppleScript; iCloud carries it to the phone).

A notice becomes an event in one calendar (setting `calendar`, default `"notices"`,
created if missing): summary is the title, it starts at `at` (else `due`, else now)
and lasts `notice.duration_min` minutes, with one display alarm at the start. The
description ends with `notices:<notice id>`; the handle is the event `uid`. A calendar
has no completion state, so there is no read-back in v1.

### Module Attributes

| [`CALENDAR`](#notices.channels.apple_calendar.CALENDAR)    | Where a copy keeps the name of its calendar, in `Receipt.raw`.   |
|--------------------------------------------------------------|------------------------------------------------------------------|
| [`NO_CALENDAR`](#notices.channels.apple_calendar.NO_CALENDAR) | The scripts' own error number for a calendar that is not there.  |

### Functions

| `description_text`(notice)                                               |                                                                |
|--------------------------------------------------------------------------|----------------------------------------------------------------|
| `retract_script`(handle, \*[, calendar])                                 |                                                                |
| `send_script`(notice, \*[, at, calendar])                                |                                                                |
| [`times`](#notices.channels.apple_calendar.times)(notice, \*[, at]) | `(start, end)`: `at`, else `due`, else now; plus the duration. |
| `update_script`(handle, notice, \*[, at, calendar])                      |                                                                |

### Classes

| [`AppleCalendarChannel`](#notices.channels.apple_calendar.AppleCalendarChannel)([name, run])   | Calendar on this Mac.   |
|--------------------------------------------------------------------------------------|-------------------------|

### *class* notices.channels.apple_calendar.AppleCalendarChannel(name=None, \*, run=<function run>, \*\*settings)

Bases: [`Channel`](notices.channels.base.html.md#notices.channels.base.Channel)

Calendar on this Mac. Settings: `calendar`. `run` is the test seam.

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

### notices.channels.apple_calendar.CALENDAR *= 'calendar'*

Where a copy keeps the name of its calendar, in `Receipt.raw`.

### notices.channels.apple_calendar.NO_CALENDAR *= 9001*

The scripts’ own error number for a calendar that is not there.

### notices.channels.apple_calendar.times(notice, `*`, at=None)

`(start, end)`: `at`, else `due`, else now; plus the duration.
