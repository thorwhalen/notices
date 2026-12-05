# notices.rules

Routing: which channels a notice goes to, decided by an ordered list of rules.

The shape is Prometheus Alertmanager’s routing tree, flattened to one level: each rule has
matchers and a list of channels; the first rule that matches wins, unless it says
`continue = true`, in which case later rules are tried too and their channels added
(fan-out). When nothing matched, the default route applies.

A rule is a mapping (it comes from TOML or JSON):

```default
{"match": {"kind": "errand"}, "channels": ["reminders"], "continue": true}
{"match": {"urgency": ["high", "urgent"]}, "channels": ["phone"]}
{"match": {"project": "client-*"}, "channels": ["slack"], "during": "work"}
```

Matchers test the notice’s `kind`, `project`, `urgency` and `tags` (a tag matcher
matches when any tag matches). A value matches by equality, a list by any of
its items, and a string with `*` as a glob. `during` names an interval: the rule
applies only while the clock is inside it. Intervals are `{"times": ["22:00-07:30"],
"weekdays": ["sat", "sun"], "tz": "Europe/Paris"}`; a time range may cross midnight, and
`tz` (an IANA zone; default: this machine’s zone) says whose clock the times are on, which
matters on a server running in UTC. The facade judges a route at the time the notice is
meant to arrive, not when it was sent.

```pycon
>>> from notices.model import Notice
>>> rules = [{"match": {"kind": "errand"}, "channels": ["reminders"], "continue": True},
...          {"match": {"urgency": ["high", "urgent"]}, "channels": ["phone"]}]
>>> route(Notice("a", "buy milk", kind="errand", urgency="high"), rules, default=["mac"])
['reminders', 'phone']
>>> route(Notice("b", "ping"), rules, default=["mac"])
['mac']
```

### Module Attributes

| [`MATCHABLE`](#notices.rules.MATCHABLE)   | The notice fields a matcher may test.   |
|--------------------------------------------------------------|-----------------------------------------|

### Functions

| [`in_interval`](#notices.rules.in_interval)(interval, when)                     | Whether `when` falls inside a named interval, read on the interval's `tz` clock.   |
|--------------------------------------------------------------------------------------------------|------------------------------------------------------------------------------------|
| [`matches`](#notices.rules.matches)(notice, match)                          | Whether every matcher in `match` holds for `notice`.                               |
| [`route`](#notices.rules.route)(notice[, rules, default, intervals, now]) | The channel names for `notice`, in order, without duplicates.                      |

### Exceptions

| [`RuleError`](#notices.rules.RuleError)   | A rule or interval that cannot be read; raised before anything is sent.   |
|--------------------------------------------------------------|---------------------------------------------------------------------------|

### notices.rules.MATCHABLE *= ('kind', 'project', 'urgency', 'tags')*

The notice fields a matcher may test.

### *exception* notices.rules.RuleError

Bases: [`ValueError`](https://docs.python.org/3/builtins/exceptions.html#ValueError)

A rule or interval that cannot be read; raised before anything is sent.

### notices.rules.in_interval(interval, when)

Whether `when` falls inside a named interval, read on the interval’s `tz` clock.

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### notices.rules.matches(notice, match)

Whether every matcher in `match` holds for `notice`.

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### notices.rules.route(notice, rules=(), , default=(), intervals=None, now=None)

The channel names for `notice`, in order, without duplicates.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]
