# notices.channels.digest

The daily digest: a channel that collects notices, and one summary that delivers them.

Route what can wait to it (`match = { tier = 3 }` with `channels = ["digest"]`); nothing
reaches the person then. [`send_digest()`](#notices.channels.digest.send_digest) (`notices digest NAME`, run once a day by
the same scheduler that runs `tick`) sends one notice listing what was collected to a real
channel, and forgets what it sent. A notice withdrawn before that, or one that has since reached
the person on another channel, is not mentioned.

### Module Attributes

| [`DIGEST_KIND`](#notices.channels.digest.DIGEST_KIND)   | What the summary notice is called and filed under (so routes and tiers can see it).    |
|----------------------------------------------------------------|----------------------------------------------------------------------------------------|
| [`TEXT_MAX`](#notices.channels.digest.TEXT_MAX)      | under what Slack, the channel with the longest messages, takes as plain text (40,000). |

### Functions

| [`send_digest`](#notices.channels.digest.send_digest)(notifier, to, \*[, channel])   | Send what `channel` collected as one notice on `to`; `[]` when nothing waits.   |
|---------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------|

### Classes

| [`DigestChannel`](#notices.channels.digest.DigestChannel)([name, store, path])   | Keeps each notice routed to it until [`send_digest()`](#notices.channels.digest.send_digest) lists them.   |
|---------------------------------------------------------------------------------------|-------------------------------------------------------------------------------------------------------------------|

### notices.channels.digest.DIGEST_KIND *= 'digest'*

What the summary notice is called and filed under (so routes and tiers can see it).

### *class* notices.channels.digest.DigestChannel(name=None, `*`, store=None, path=None, \*\*settings)

Bases: [`Channel`](notices.channels.base.html.md#notices.channels.base.Channel)

Keeps each notice routed to it until [`send_digest()`](#notices.channels.digest.send_digest) lists them.

`store` is any `MutableMapping[str, dict]`; by default JSON files under the data folder
(`path` moves them). With the default the channel counts as real, and as with the ledger a
test run that did not say where (`path` or `$NOTICES_HOME`) keeps it in memory.

#### items()

What is waiting, oldest first.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)]]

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

### notices.channels.digest.TEXT_MAX *= 30000*

under what Slack, the channel with the
longest messages, takes as plain text (40,000).

* **Type:**
  The most characters of lines in one summary

### notices.channels.digest.send_digest(notifier, to, `*`, channel='digest')

Send what `channel` collected as one notice on `to`; `[]` when nothing waits.

The collected items are forgotten only once `to` has taken the summary: after a failure
they are in the next one, and so are those beyond `TEXT_MAX` characters. A public relay
is refused unless every collected notice was sent with `reveal=True`: each notice keeps
its own choice.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`Receipt`](notices.model.html.md#notices.model.Receipt)]
