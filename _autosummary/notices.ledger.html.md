# notices.ledger

The projections ledger: which copies of which notice exist where.

The ledger is delivery state, not the truth about the obligation: the caller’s system of
record owns that, and the ledger can be rebuilt from it by sending again. What it knows is
what an outbox knows: for each notice id, the notice last sent, one
[`Receipt`](notices.model.html.md#notices.model.Receipt) per channel, and the notice’s reply token (the opaque part
of its Done / Snooze links). That is what makes a second `send` of the same notice a
no-op, a changed one an update of every copy, and a `retract` reach every copy.

It sits on any `MutableMapping[str, dict]`: a `dict` in tests, JSON files under the
data folder by default ([`JsonFiles`](#notices.ledger.JsonFiles)). The facade’s own bookkeeping (the inbox
cursor, the events already returned) is a second mapping, so it never mixes with notices.

Why not `dol`: the library has no dependencies, and [`JsonFiles`](#notices.ledger.JsonFiles) is the one store
it needs; `Notifier(ledger=...)` takes any `MutableMapping`, a `dol` store included.

### Module Attributes

| [`MAX_SEEN`](#notices.ledger.MAX_SEEN)          | How many returned event keys are kept for de-duplication.                    |
|--------------------------------------------------------------------|------------------------------------------------------------------------------|
| [`DFLT_LOCK_TIMEOUT`](#notices.ledger.DFLT_LOCK_TIMEOUT) | How long `lock()` waits for another process before raising `TimeoutError`.   |
| [`DFLT_KEEP`](#notices.ledger.DFLT_KEEP)         | How long a copy stays worth reading back or keeping in the ledger (default). |

### Functions

| [`data_dir`](#notices.ledger.data_dir)()   | `$NOTICES_HOME` or `~/.local/share/notices`.                            |
|---------------------------------------------------------------|-------------------------------------------------------------------------|
| `json_files`([rootdir])                                       |                                                                         |
| [`when`](#notices.ledger.when)(text)   | An aware datetime from a stored time, or None if missing or unreadable. |

### Classes

| [`JsonFiles`](#notices.ledger.JsonFiles)(rootdir, \*[, lock_timeout])   | A `MutableMapping[str, dict]` over one JSON file per key in a folder.             |
|-------------------------------------------------------------------------------------------|-----------------------------------------------------------------------------------|
| [`Ledger`](#notices.ledger.Ledger)([store, state])                   | Notices, their receipts and reply tokens over a mapping, plus the facade's state. |

### notices.ledger.DFLT_KEEP *= datetime.timedelta(days=30)*

How long a copy stays worth reading back or keeping in the ledger (default).

### notices.ledger.DFLT_LOCK_TIMEOUT *= 120.0*

How long `lock()` waits for another process before raising `TimeoutError`.

### *class* notices.ledger.JsonFiles(rootdir, `*`, lock_timeout=120.0)

Bases: [`MutableMapping`](https://docs.python.org/3/library/collections.abc.html#collections.abc.MutableMapping)

A `MutableMapping[str, dict]` over one JSON file per key in a folder.

File names are a readable prefix of the key plus a hash of the whole key, so two keys
never share a file; each file also stores its key, checked on read. Writes go to a
unique temporary file, are flushed to disk, then renamed into place. `lock()` is a
folder-wide exclusive lock for read-modify-write sequences across processes.

#### lock()

An exclusive lock on the folder (`fcntl.flock`; a no-op where unavailable).

Re-entrant within a thread, so a host may hold it around several calls. Waits at
most `lock_timeout` seconds for another process, then raises `TimeoutError`.

### *class* notices.ledger.Ledger(store=None, `*`, state=None)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Notices, their receipts and reply tokens over a mapping, plus the facade’s state.

#### by_token(token)

The notice id a reply token belongs to.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### prune(`*`, before)

Forget notices with no live copy whose last copy is older than `before`.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

#### record(notice, receipts, `*`, token=None)

Store the notice and merge `receipts` over the ones already held.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### save_state(state)

Save `state`; its `seen` keys are added to the ones already stored.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### token(notice_id)

The notice’s reply token: the stored one, or a new one (saved if a record exists).

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### notices.ledger.MAX_SEEN *= 5000*

How many returned event keys are kept for de-duplication.

### notices.ledger.data_dir()

`$NOTICES_HOME` or `~/.local/share/notices`.

Refuses what would silently become another folder: an empty or `/` `$HOME` (the default
would be `/.local/share/notices`, which reads as “no settings”) and a `~user` the
machine does not know. Both say what was wrong.

* **Return type:**
  [`Path`](https://docs.python.org/3/library/pathlib.html#pathlib.Path)

### notices.ledger.when(text)

An aware datetime from a stored time, or None if missing or unreadable.

* **Return type:**
  [`datetime`](https://docs.python.org/3/library/datetime.html#datetime.datetime) | [`None`](https://docs.python.org/3/builtins/constants.html#None)
