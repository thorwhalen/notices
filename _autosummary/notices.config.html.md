# notices.config

Settings: channels, routes, tiers, intervals and the reply inbox, from one TOML file.

The file is `$NOTICES_HOME/config.toml` (default `~/.local/share/notices/config.toml`).
Every part is optional; with no file at all, the default route is the `ntfy` channel
with its topic from `$NTFY_TOPIC`. An example:

```default
default = ["phone"]

[channels.phone]
plugin = "ntfy"
topic = "keychain:my-ntfy-topic"       # a secret reference (see notices.secrets)

[channels.todo]
plugin = "apple_reminders"
list = "Loops"

[inbox]
topic = "keychain:my-notices-inbox"

[[routes]]
match = { kind = "errand" }
channels = ["todo"]
continue = true

[[routes]]
match = { urgency = ["high", "urgent"] }
channels = ["phone"]

[[tiers]]                              # how much it may interrupt (notices.rules)
match = { kind = "idle-prompt" }
tier = 0

[demote]                               # off by default (notices.demote)
after = 3

[intervals.work]
times = ["09:00-18:00"]
weekdays = ["mon", "tue", "wed", "thu", "fri"]
```

A host that owns its own settings (openloops, for example) passes the same structure as a
mapping (`settings=`) instead of a file.

### Module Attributes

| [`REQUIRE_SETTINGS_ENV`](#notices.config.REQUIRE_SETTINGS_ENV)   | Set to `1` where a missing settings file means something is wrong (an unmounted folder), not "use the defaults".   |
|-------------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------|

### Functions

| `config_path`()                                                 |                                                      |
|-----------------------------------------------------------------|------------------------------------------------------|
| [`load`](#notices.config.load)([source]) | Settings as a plain dict with every section present. |

### Exceptions

| [`ConfigError`](#notices.config.ConfigError)   | A settings file or mapping that cannot be used; raised before anything is sent.   |
|----------------------------------------------------------------|-----------------------------------------------------------------------------------|

### *exception* notices.config.ConfigError

Bases: [`ValueError`](https://docs.python.org/3/builtins/exceptions.html#ValueError)

A settings file or mapping that cannot be used; raised before anything is sent.

### notices.config.REQUIRE_SETTINGS_ENV *= 'NOTICES_REQUIRE_SETTINGS'*

Set to `1` where a missing settings file means something is wrong (an unmounted
folder), not “use the defaults”.

### notices.config.load(source=None)

Settings as a plain dict with every section present.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]
