# notices.channels.ntfy

ntfy: push notifications to a phone through an ntfy server (ntfy.sh or self-hosted).

The best “send and tap” channel: priorities, up to three action buttons, server-side
scheduling, and update / retract by *sequence id*. The notice id is turned into an
ntfy-safe sequence id ([`sequence_id()`](#notices.channels.ntfy.sequence_id)), so [`NtfyChannel.update()`](#notices.channels.ntfy.NtfyChannel.update) and
[`NtfyChannel.retract()`](#notices.channels.ntfy.NtfyChannel.retract) address the same message the first send created.

Settings (all keyword arguments, all optional):

- `topic`: a secret reference (see [`notices.secrets`](notices.secrets.html.md#module-notices.secrets)), default `env:NTFY_TOPIC`.
  A topic on a public server is a shared secret: anyone who knows it can read it. It is
  resolved when sending, never when constructing.
- `server`: default `$NTFY_URL`, else `https://ntfy.sh`. It may be under a sub-path
  (`https://host.example/ntfy`).
- `token`: a secret reference for an access token, sent as a Bearer token. It is the one
  way to give a token: with ntfy’s `?auth=` in `server` a message cannot be withdrawn.
- `exposure`: `public` (default: the facade redacts unless `Notice.reveal`) or
  `private` for a self-hosted server only you can read.
- `reliable_retract`: set `True` only when you have verified that on your server a
  DELETE stops a scheduled message. Measured on ntfy.sh on 2026-11-19: the DELETE is
  acknowledged but the scheduled original is delivered anyway.
- `opener`: the test seam passed to [`notices.channels.base.http()`](notices.channels.base.html.md#notices.channels.base.http).

Limits, declared in `NtfyChannel.capabilities` rather than hidden:

- scheduling reaches at most 3 days ahead (the server default); the facade defers
  anything further and sends it from `tick`;
- retracting a *scheduled* message is not reliable on ntfy.sh (see above);
- whether the iOS app honours update, clear, delete and every action type is unverified.

Reference: `docs/research/2026-12-05-channel-affordances.md` section 1, and
[https://docs.ntfy.sh/publish/](https://docs.ntfy.sh/publish/).

### Module Attributes

| [`SERVER_ENV`](#notices.channels.ntfy.SERVER_ENV)       | The environment variable that names the ntfy server where settings name none.                                                             |
|-------------------------------------------------------------------|-------------------------------------------------------------------------------------------------------------------------------------------|
| [`SCHEDULE_HORIZON`](#notices.channels.ntfy.SCHEDULE_HORIZON) | ntfy.sh's server-side maximum delay is 3 days; stay a little inside it.                                                                   |
| [`CLEAR`](#notices.channels.ntfy.CLEAR)            | The `value` of a `view` action whose tap also dismisses the notification.                                                                 |
| [`PRIORITY`](#notices.channels.ntfy.PRIORITY)         | ntfy's priority levels, one to one with [`notices.model.URGENCIES`](notices.model.html.md#notices.model.URGENCIES). |
| [`MIN_DELAY`](#notices.channels.ntfy.MIN_DELAY)        | ntfy refuses a delay shorter than this; anything closer is sent now.                                                                      |
| [`BASE_FEATURES`](#notices.channels.ntfy.BASE_FEATURES)    | The features always declared; `reliable_retract` is added by the setting.                                                                 |

### Functions

| [`ntfy_server`](#notices.channels.ntfy.ntfy_server)([server])   | `server` as given, else `$NTFY_URL`, else `https://ntfy.sh`; no trailing slash.       |
|--------------------------------------------------------------------------|---------------------------------------------------------------------------------------|
| [`sequence_id`](#notices.channels.ntfy.sequence_id)(notice_id)  | An ntfy-safe sequence id for a notice id: a hash, so the id never shows on the relay. |

### Classes

| [`NtfyChannel`](#notices.channels.ntfy.NtfyChannel)([name, topic, server, token, ...])   | Publish notices to an ntfy topic; see the module docstring for settings and limits.   |
|---------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------|

### notices.channels.ntfy.BASE_FEATURES *= ('schedule', 'update', 'retract', 'actions', 'urgency')*

The features always declared; `reliable_retract` is added by the setting.

### notices.channels.ntfy.CLEAR *= 'clear'*

The `value` of a `view` action whose tap also dismisses the notification. A reply
button always does.

### notices.channels.ntfy.MIN_DELAY *= datetime.timedelta(seconds=10)*

ntfy refuses a delay shorter than this; anything closer is sent now.

### *class* notices.channels.ntfy.NtfyChannel(name=None, `*`, topic='env:NTFY_TOPIC', server=None, token=None, exposure='public', reliable_retract=False, opener=None, \*\*settings)

Bases: [`Channel`](notices.channels.base.html.md#notices.channels.base.Channel)

Publish notices to an ntfy topic; see the module docstring for settings and limits.

#### check()

Whether the topic resolves. Never sends and never raises.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

#### retract(receipt, `*`, reason='done')

`DELETE /<topic>/<sequence_id>`; `reason` is ignored by ntfy.

* **Return type:**
  [`Receipt`](notices.model.html.md#notices.model.Receipt)

#### send(notice, \*, at=None, links=<function no_links>)

Publish now, or with a `delay` timestamp when `at` is given.

* **Return type:**
  [`Receipt`](notices.model.html.md#notices.model.Receipt)

#### update(receipt, notice, \*, at=None, links=<function no_links>)

Publish again under the same sequence id, which replaces the message.

* **Return type:**
  [`Receipt`](notices.model.html.md#notices.model.Receipt)

### notices.channels.ntfy.PRIORITY *= {'high': 4, 'low': 2, 'min': 1, 'normal': 3, 'urgent': 5}*

ntfy’s priority levels, one to one with [`notices.model.URGENCIES`](notices.model.html.md#notices.model.URGENCIES).

### notices.channels.ntfy.SCHEDULE_HORIZON *= datetime.timedelta(days=2, seconds=86100)*

ntfy.sh’s server-side maximum delay is 3 days; stay a little inside it.

### notices.channels.ntfy.SERVER_ENV *= 'NTFY_URL'*

The environment variable that names the ntfy server where settings name none.

### notices.channels.ntfy.ntfy_server(server=None)

`server` as given, else `$NTFY_URL`, else `https://ntfy.sh`; no trailing slash.

The one place that decides which server a channel and the reply inbox talk to. Which
server is *private* is not decided here: `exposure` stays `public` (the facade
redacts) until the settings say `private`, because guessing wrong reveals text.

```pycon
>>> ntfy_server("https://ntfy.example/")
'https://ntfy.example'
```

A setting wins over `$NTFY_URL`; a value without `http://` or `https://` is refused.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### notices.channels.ntfy.sequence_id(notice_id)

An ntfy-safe sequence id for a notice id: a hash, so the id never shows on the relay.

```pycon
>>> sid = sequence_id("owner/repo#12")
>>> sid.startswith("n") and len(sid) == 21 and sid.isalnum()
True
>>> sequence_id("a b/c") != sequence_id("a_b/c")
True
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)
