# notices.channels.macos

macOS notification-banner channel: send only, never leaves the machine.

Uses `terminal-notifier` when it is on `PATH` (it can open a URL on click and
replaces a banner that shares a `-group`), else `osascript`’s `display notification`
(no click action, so a notice url is dropped and the receipt says so). The facade holds
real sends under a test run; this plugin only translates.

### Classes

| [`MacosChannel`](#notices.channels.macos.MacosChannel)([name, run, which])   | Banner on this Mac.   |
|-------------------------------------------------------------------------------------|-----------------------|

### *class* notices.channels.macos.MacosChannel(name=None, \*, run=<function run>, which=<function which>, \*\*settings)

Bases: [`Channel`](notices.channels.base.html.md#notices.channels.base.Channel)

Banner on this Mac. Settings: none. `run` is the test seam (also `which`).

#### check()

Is this channel set up? `{"ok": bool, "detail": str}`; never sends anything.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

#### send(notice, \*, at=None, links=<function no_links>)

Deliver `notice` now, or schedule it for `at` (only if it can schedule).

* **Return type:**
  [`Receipt`](notices.model.html.md#notices.model.Receipt)
