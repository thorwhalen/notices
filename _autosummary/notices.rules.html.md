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

Matchers test the notice’s `kind`, `project`, `urgency`, `tags` (a tag matcher
matches when any tag matches) and its `tier`. A value matches by equality, a list by any of
its items, and a string with `*` as a glob. `during` names an interval: the rule
applies only while the clock is inside it. Intervals are `{"times": ["22:00-07:30"],
"weekdays": ["sat", "sun"], "tz": "Europe/Paris"}`; a time range may cross midnight, and
`tz` (an IANA zone; default: this machine’s zone) says whose clock the times are on, which
matters on a server running in UTC. The facade judges a route at the time the notice is
meant to arrive, not when it was sent.

A **tier** says how much a notice may interrupt ([`tier_of()`](#notices.rules.tier_of)): 1 interrupt, 2 inbox,
3 digest, 0 drop. It only matters where a route matches on it. Without tier rules it follows
urgency (`high`/`urgent` 1, `normal` 2, `low`/`min` 3). Tier rules, shaped like
routes, set it by what the notice is:

```default
{"match": {"kind": "idle-prompt"}, "tier": 0}
{"match": {"kind": "deploy-alarm"}, "tier": 1}
{"match": {"project": "client-*"}, "tier": 3, "during": "night"}
```

Tier 1 is only for something the person can act on: a notice with no action and no `url`
gets 2 instead, whatever asked for 1. The tier delivers nothing by itself: give each its
route (`match = { tier = 1 }`), and `channels = []` for the tier to be dropped.

```pycon
>>> from notices.model import Notice
>>> rules = [{"match": {"kind": "errand"}, "channels": ["reminders"], "continue": True},
...          {"match": {"urgency": ["high", "urgent"]}, "channels": ["phone"]}]
>>> route(Notice("a", "buy milk", kind="errand", urgency="high"), rules, default=["mac"])
['reminders', 'phone']
>>> route(Notice("b", "ping"), rules, default=["mac"])
['mac']
>>> by_tier = [{"match": {"tier": 1}, "channels": ["phone"]},
...            {"match": {"tier": 0}, "channels": []}]
>>> quiet = [{"match": {"kind": "idle-prompt"}, "tier": 0}]
>>> route(Notice("c", "Deploy failed", urgency="high", url="https://x.test/run"),
...       by_tier, default=["mac"])
['phone']
>>> route(Notice("d", "waiting", kind="idle-prompt"), by_tier, tiers=quiet, default=["mac"])
[]
```

### Module Attributes

| [`MATCHABLE`](#notices.rules.MATCHABLE)            | The notice fields a matcher may test.                      |
|-----------------------------------------------------------------------|------------------------------------------------------------|
| [`TIERS`](#notices.rules.TIERS)                | 1 interrupt, 2 inbox, 3 digest, 0 drop.                    |
| [`DFLT_TIER_OF_URGENCY`](#notices.rules.DFLT_TIER_OF_URGENCY) | The tier of a notice no tier rule matched, by its urgency. |

### Functions

| [`asked_tier`](#notices.rules.asked_tier)(notice[, tiers, intervals, now])     | The tier the rules (or the urgency) ask for, before asking whether one could act on it.                                      |
|--------------------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------|
| [`check_tier_rules`](#notices.rules.check_tier_rules)([tiers, routes, intervals])    | Raise [`RuleError`](#notices.rules.RuleError) for any tier rule, or route tier matcher, that cannot work. |
| [`in_interval`](#notices.rules.in_interval)(interval, when)                     | Whether `when` falls inside a named interval, read on the interval's `tz` clock.                                             |
| [`matches`](#notices.rules.matches)(notice, match, \*[, tier])              | Whether every matcher in `match` holds for `notice` (`tier`: its tier).                                                      |
| [`route`](#notices.rules.route)(notice[, rules, default, intervals, ...]) | The channel names for `notice`, in order, without duplicates.                                                                |
| [`tier_of`](#notices.rules.tier_of)(notice[, tiers, intervals, now])        | The notice's tier: the first tier rule that matches, else by urgency.                                                        |

### Exceptions

| [`RuleError`](#notices.rules.RuleError)   | A rule or interval that cannot be read; raised before anything is sent.   |
|--------------------------------------------------------------|---------------------------------------------------------------------------|

### notices.rules.DFLT_TIER_OF_URGENCY *= {'high': 1, 'low': 3, 'min': 3, 'normal': 2, 'urgent': 1}*

The tier of a notice no tier rule matched, by its urgency.

### notices.rules.MATCHABLE *= ('kind', 'project', 'urgency', 'tags', 'tier')*

The notice fields a matcher may test.

### *exception* notices.rules.RuleError

Bases: [`ValueError`](https://docs.python.org/3/builtins/exceptions.html#ValueError)

A rule or interval that cannot be read; raised before anything is sent.

### notices.rules.TIERS *= (0, 1, 2, 3)*

1 interrupt, 2 inbox, 3 digest, 0 drop.

* **Type:**
  How much a notice may interrupt

### notices.rules.asked_tier(notice, tiers=(), `*`, intervals=None, now=None)

The tier the rules (or the urgency) ask for, before asking whether one could act on it.

* **Return type:**
  [`int`](https://docs.python.org/3/builtins/functions.html#int)

### notices.rules.check_tier_rules(tiers=(), routes=(), `*`, intervals=None)

Raise [`RuleError`](#notices.rules.RuleError) for any tier rule, or route tier matcher, that cannot work.

Every rule is checked, not only the ones a notice happens to reach.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

### notices.rules.in_interval(interval, when)

Whether `when` falls inside a named interval, read on the interval’s `tz` clock.

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### notices.rules.matches(notice, match, `*`, tier=None)

Whether every matcher in `match` holds for `notice` (`tier`: its tier).

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### notices.rules.route(notice, rules=(), `*`, default=(), intervals=None, now=None, tiers=(), tier=None)

The channel names for `notice`, in order, without duplicates.

`tier`: the tier to match on, when the caller ranked the notice itself.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### notices.rules.tier_of(notice, tiers=(), `*`, intervals=None, now=None)

The notice’s tier: the first tier rule that matches, else by urgency.

```pycon
>>> tier_of(Notice("a", "PR landed"))
2
>>> tier_of(Notice("b", "Look!", urgency="urgent"))  # nothing to act on
2
>>> tier_of(Notice.reminder("c", "Approve it", urgency="urgent"))
1
```

* **Return type:**
  [`int`](https://docs.python.org/3/builtins/functions.html#int)
