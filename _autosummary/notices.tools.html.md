# notices.tools

The operations as plain functions: JSON-ready arguments in, JSON-ready dicts out.

This module is the single source for every surface. The command line (`notices <verb>`)
is generated from `_dispatch_funcs` by `cw`; an MCP server can be made from the
same functions by string reference (`py2mcp.mk_mcp_from_refs(["notices.tools:send", ...])`)
without the core importing MCP. Every parameter is JSON-able: the notifier they use is not
a parameter but a context ([`using()`](#notices.tools.using)), so no surface can expose it.

### Functions

| [`parse_time`](#notices.tools.parse_time)(text, \*[, now])                       | An aware datetime from ISO 8601 (naive is local time) or a relative `10m`/`2h`/`1d`.       |
|----------------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------------------|
| [`using`](#notices.tools.using)(notifier)                                   | Within this block, the tools use `notifier` (tests, hosts with their own settings).        |
| [`send`](#notices.tools.send)(title, \*[, id, description, at, due, ...])  | Send a notice (or schedule it with `at`).                                                  |
| [`retract`](#notices.tools.retract)(id, \*[, reason, channel])                | Withdraw every live copy of notice `id` (`reason`: done, cancel, snoozed).                 |
| [`poll`](#notices.tools.poll)()                                            | New Done / Snooze / dismissed events from the reply inbox and readable channels.           |
| [`tick`](#notices.tools.tick)()                                            | Send what was held back and is now due.                                                    |
| [`status`](#notices.tools.status)(id)                                        | A notice and its copies on every channel.                                                  |
| [`channels`](#notices.tools.channels)()                                        | The configured channels with their plugin, capabilities and setup check, and every plugin. |
| [`route`](#notices.tools.route)([title, kind, project, urgency, tags, ...]) | Which channels (and, when settings use tiers, which tier) a notice like this gets.         |
| [`digest`](#notices.tools.digest)(to, \*[, channel])                         | Send what the `digest` channel collected as one notice on `to`.                            |
| [`hook`](#notices.tools.hook)([payload])                                   | Send what a Claude Code `Notification` hook reports (JSON on stdin, or `payload`).         |

### notices.tools.channels()

The configured channels with their plugin, capabilities and setup check, and every plugin.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### notices.tools.digest(to, `*`, channel='digest')

Send what the `digest` channel collected as one notice on `to`. Run it daily.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### notices.tools.hook(payload=None)

Send what a Claude Code `Notification` hook reports (JSON on stdin, or `payload`).

It replaces the session’s last report of the same kind. When that one cannot be
withdrawn, `tick` tries again: schedule it, or the old copy stays.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### notices.tools.parse_time(text, `*`, now=None)

An aware datetime from ISO 8601 (naive is local time) or a relative `10m`/`2h`/`1d`.

* **Return type:**
  [`datetime`](https://docs.python.org/3/library/datetime.html#datetime.datetime) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### notices.tools.poll()

New Done / Snooze / dismissed events from the reply inbox and readable channels.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### notices.tools.retract(id, `*`, reason='done', channel=None)

Withdraw every live copy of notice `id` (`reason`: done, cancel, snoozed).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### notices.tools.route(title='routing test', `*`, kind=None, project=None, urgency='normal', tags=None, url=None, reminder=False)

Which channels (and, when settings use tiers, which tier) a notice like this gets.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### notices.tools.send(title, `*`, id=None, description='', at=None, due=None, urgency='normal', kind=None, project=None, tags=None, url=None, channel=None, reminder=False, reveal=False, redacted_title=None, redacted_text=None, redacted_url=None, dry_run=False)

Send a notice (or schedule it with `at`). Same `id` again: no-op, or an update.

`channel`: comma-separated channel names; omitted, the routing rules choose.
`reminder`: add Done / Snooze buttons. `reveal`: let a public relay show the title.
`redacted_title`: the title a public relay shows instead (published as it is);
`redacted_text` and `redacted_url` its text and the link a tap opens (as they are).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### notices.tools.status(id)

A notice and its copies on every channel.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### notices.tools.tick()

Send what was held back and is now due. Run it every minute (a whenthen job).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### notices.tools.using(notifier)

Within this block, the tools use `notifier` (tests, hosts with their own settings).

* **Return type:**
  [`Iterator`](https://docs.python.org/3/library/typing.html#typing.Iterator)[[`Notifier`](notices.base.html.md#notices.base.Notifier)]
