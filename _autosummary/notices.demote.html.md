# notices.demote

Demoting a sender whose interrupting notices go unanswered, so the channel is not tuned out.

A **sender** is what a notice says it is about: its `kind` and `project` (a notice with
neither has no sender and is never demoted). When the last `after` tier 1 notices from one
sender got no reply within `within`, its next tier 1 notice is ranked 2. One reply (or the
sender retracting one, which means it was dealt with elsewhere) ends the streak; a copy
withdrawn only because another took its place does not.

Silence only counts where a reply was possible and has been looked for: a copy with a reply
action (Done, Snooze) that got a button reaching the reply inbox or that can be read back,
and a `poll` that looked where the reply would be (the inbox, or that list) after its
window closed. So a host that never polls demotes
nothing, and a notice answered by opening its link alone is not judged.

Off unless the settings say so:

```default
[demote]
after = 3        # unanswered in a row
within = "1d"    # how long a reply is waited for: 30m, 2h, 1d
```

### Module Attributes

| [`TIER`](#notices.demote.TIER)            | the tier a copy was sent with, and whether it was demoted to it.                                              |
|------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------|
| [`REPLIABLE`](#notices.demote.REPLIABLE)       | Set on a copy that could be replied to.                                                                       |
| [`WITHDRAW_REASON`](#notices.demote.WITHDRAW_REASON) | Why a copy was withdrawn, and the reason that means another copy took its place.                              |
| [`UNSEEN`](#notices.demote.UNSEEN)          | it was withdrawn before the time it was to arrive, or before a reply was looked for at the end of its window. |
| [`NOT_SENT`](#notices.demote.NOT_SENT)        | nobody got it.                                                                                                |

### Functions

| [`is_ignored`](#notices.demote.is_ignored)(notice, records, \*, after, ...[, ...])   | Whether `notice`'s sender has left `after` tier 1 notices in a row unanswered.   |
|-------------------------------------------------------------------------------------------------------|----------------------------------------------------------------------------------|
| [`read_settings`](#notices.demote.read_settings)(raw)                                   | `{"after": int, "within": timedelta}` from a `[demote]` section, or None (off).  |
| `sender_of`(notice)                                                                                   |                                                                                  |

### notices.demote.NOT_SENT *= 'not_sent'*

nobody got it.

* **Type:**
  Set on a withdrawn copy whose send failed and which was never found

### notices.demote.REPLIABLE *= 'repliable'*

Set on a copy that could be replied to.

### notices.demote.TIER *= 'tier'*

the tier a copy was sent with, and whether it was demoted to it.

* **Type:**
  Keys of `Receipt.raw`

### notices.demote.UNSEEN *= 'unseen'*

it was withdrawn before
the time it was to arrive, or before a reply was looked for at the end of its window.

* **Type:**
  Set on a replaced copy that nobody can be said to have ignored

### notices.demote.WITHDRAW_REASON *= 'withdraw_reason'*

Why a copy was withdrawn, and the reason that means another copy took its place.

### notices.demote.is_ignored(notice, records, `*`, after, within, answered, read_at, looked_at=None)

Whether `notice`’s sender has left `after` tier 1 notices in a row unanswered.

`records` are the ledger’s notices and receipts, `answered` the ids that got a
reply, `read_at` when replies were last looked for; `looked_at` says it for one
copy instead (`None`: never).

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### notices.demote.read_settings(raw)

`{"after": int, "within": timedelta}` from a `[demote]` section, or None (off).

```pycon
>>> read_settings({}) is None, read_settings({"after": 2})["after"]
(True, 2)
```

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)] | [`None`](https://docs.python.org/3/builtins/constants.html#None)
