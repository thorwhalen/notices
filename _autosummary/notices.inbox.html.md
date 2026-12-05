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
[`NtfyInbox`](#notices.inbox.NtfyInbox) is the default.

### Functions

| [`decode`](#notices.inbox.decode)(line)   | `(kind, ref, value)` from an inbox line, or None if it is not ours.   |
|-----------------------------------------------------------------|-----------------------------------------------------------------------|
| `encode`(kind, ref[, value])                                    |                                                                       |

### Classes

| [`NtfyInbox`](#notices.inbox.NtfyInbox)(topic, \*[, server, token, opener])   | An ntfy topic used as the reply inbox.   |
|--------------------------------------------------------------------------------------------------|------------------------------------------|

### *class* notices.inbox.NtfyInbox(topic, , server='https://ntfy.sh', token=None, opener=None)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

An ntfy topic used as the reply inbox. `topic` is a secret reference.

### notices.inbox.decode(line)

`(kind, ref, value)` from an inbox line, or None if it is not ours.

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`None`](https://docs.python.org/3/builtins/constants.html#None)] | [`None`](https://docs.python.org/3/builtins/constants.html#None)
