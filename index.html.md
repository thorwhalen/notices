# notices

One small interface for notifications and reminders over many channels: send, schedule, update and withdraw a notice, and read back what the person did (Done, Snooze). No dependencies in the library; each channel is a plugin.

```bash
pip install notices
notices send "Kettle is on" --channel macos                 # a banner on this Mac, no setup
NTFY_TOPIC=my-secret-topic notices send "Back up the server" --at 2h --reminder
```

```python
from notices import Notice, send, retract, poll

send(Notice.reminder("call-bank", "Call the bank", at="2026-12-08T09:30", due="2026-12-08T17:00"))
send(Notice.reminder("call-bank", "Call the bank", at="2026-12-08T11:00"))  # same id: every copy moves
for event in poll():          # taps on Done / Snooze, completed Apple Reminders, ...
    print(event.type, event.subject, event.data)    # subject: the notice id
retract("call-bank")          # withdraw every copy, everywhere
```

## What it does

A `Notice` is what to tell someone and when: `id`, `title`, `description`, `at` (when it should reach them), `due` (a deadline), `urgency` (`min` … `urgent`), `kind`, `project` and `tags` (for routing), `url`, `actions` (Done, Snooze, Drop, Open), and `reveal` (whether a public relay may show the title; without it the relay sees “Update”, or “A reminder is due” for a notice with Done / Snooze, or your own safe-to-publish `redacted_title`).

A `Notifier` sends it to the channels the routing rules pick, and keeps a ledger of the copies:

- **Idempotent.** Sending the same notice again does nothing. Sending a changed one (same `id`) updates every copy in place where the channel can, and otherwise withdraws and re-sends.
- **Scheduled where the channel can hold it**, and held back otherwise: `notices tick` (run it every minute) sends what is due.
- **Reworded without a second alert** with `amend(notice)`: the title, text and links of the copies change where a channel can do that silently (Apple Reminders); times stay, and a channel that would alert again keeps its old words.
- **Withdrawn everywhere** with `retract(id)`. A copy the person already deleted counts as withdrawn; a withdrawal that fails is tried again by `tick`; one that failed in 24 different hours is given up once the time of the copy has passed, and that is said once.
- **Two-way.** Buttons publish to a private reply topic; `poll()` returns what the person did as events. Channels with their own state (Apple Reminders) are read back directly.
- **Honest.** Every receipt says what was dropped (a channel without buttons, a public relay that only gets “a reminder is due”), and a failed channel is a `failed` receipt, not a crash.

## Channels

| Channel                                   | Plugin            | Schedule               | Update   | Withdraw       | Buttons      | Reads back          | Setup                   |
|-------------------------------------------|-------------------|------------------------|----------|----------------|--------------|---------------------|-------------------------|
| ntfy (phone push)                         | `ntfy`            | up to 3 days           | yes      | yes (see note) | up to 3      | via the reply topic | a topic name            |
| Apple Reminders                           | `apple_reminders` | yes (the device fires) | yes      | yes            | the checkbox | completion          | one macOS permission    |
| Apple Calendar                            | `apple_calendar`  | yes                    | yes      | yes            | no           | no                  | one macOS permission    |
| macOS notification                        | `macos`           | no (held back)         | no       | no             | no           | no                  | none                    |
| Slack                                     | `slack`           | up to 120 days         | yes      | yes            | yes          | via the reply topic | a bot token             |
| Slack webhook                             | `slack_webhook`   | no (held back)         | no       | no             | yes          | via the reply topic | an incoming-webhook URL |
| Google Calendar                           | `google_calendar` | yes                    | yes      | yes            | no           | deletion            | an OAuth client         |
| Daily digest (collects, delivers nothing) | `digest`          | no (held back)         | yes      | yes            | no           | no                  | none                    |

`notices channels` shows what is configured and whether each channel is set up. On ntfy.sh, a scheduled message that was cancelled may still arrive; set `schedule = "tick"` on that channel to have `notices tick` send it at the time instead.

## Settings

One TOML file, `~/.local/share/notices/config.toml` (or `$NOTICES_HOME/config.toml`). Every part is optional. Where a missing file must mean something is wrong (a folder on a mount that is not there yet), set `NOTICES_REQUIRE_SETTINGS=1` and a missing file is an error. An empty or `/` `$HOME` is refused rather than turned into `/.local/share/notices`. Where a ntfy channel or the reply inbox names no `server`, `$NTFY_URL` is used, then `https://ntfy.sh`; the server’s `exposure` stays `public` (the text is redacted) until the settings say `private`.

```toml
default = ["phone"]

[channels.phone]
plugin = "ntfy"
topic = "keychain:my-ntfy-topic"     # env:NAME, keychain:SERVICE, file:PATH, or the value itself

[channels.todo]
plugin = "apple_reminders"
list = "Inbox"

[inbox]                               # where buttons report back; keep this topic secret
topic = "keychain:my-notices-inbox"

[[routes]]                            # first match wins; continue = true also tries the next
match = { kind = "errand" }
channels = ["todo"]
continue = true

[[routes]]
match = { urgency = ["high", "urgent"] }
channels = ["phone"]

[[routes]]
match = { project = "client-*" }
channels = ["slack"]
during = "work"

[[tiers]]                             # how much a notice may interrupt: 1, 2, 3, or 0
match = { kind = "idle-prompt" }
tier = 0

[intervals.work]
times = ["09:00-18:00"]
weekdays = ["mon", "tue", "wed", "thu", "fri"]
```

**Tiers** rank a notice by how much it may interrupt: 1 interrupt, 2 inbox, 3 digest, 0 drop. Without `[[tiers]]` rules the tier follows urgency (`high`/`urgent` 1, `normal` 2, `low`/`min` 3), and tier 1 is kept for what can be acted on (an action or a `url`); anything else is 2. A tier does nothing until a route matches it, for example `match = { tier = 1 }` to the phone, or `match = { tier = 0 }` with `channels = []`. As with any route change, sending a changed notice still updates the copies already out, even on a channel its new tier would not pick; withdraw it with `retract`.

**A daily digest** for what can wait: route a tier to the `digest` channel (`match = { tier = 3 }`, `channels = ["digest"]`) and run `notices digest NAME` once a day. It sends one notice listing what was collected to that channel. A notice that has since reached you on another channel is left out, and a public relay is refused unless every collected notice was sent with `reveal`.

When a notice is re-sent with a quieter tier, copies on channels its new route no longer picks are withdrawn rather than updated.

**Demoting what you ignore** is off until you ask for it: with a `[demote]` section (`after = 3`, `within = "1d"`), when the last three tier 1 notices of one sender (its `kind` and `project`) got no reply within a day, its next one is ranked 2. It judges only copies you could have replied to (buttons that reach the reply topic, or a list that is read back), and only once `notices poll` has run after the day passed. One reply, or the sender retracting a notice, ends it.

**Claude Code’s notifications** can go through the same routing: set `notices hook` as the command of its `Notification` hook. A permission prompt becomes a high-urgency `permission-prompt` notice, an idle prompt a low one of kind `idle-prompt` (drop it with a `tier = 0` rule). Each report replaces the one before it for that session and kind.

`notices route --kind errand --urgency high` shows which channels (and the tier, when your settings use tiers) a notice would reach, without sending.

## Command line

```bash
notices send TITLE [--at 10m|ISO] [--due ...] [--reminder] [--channel a,b] [--urgency high] [--kind ...] [--dry-run]
notices retract ID [--reason done|cancel]
notices poll        # new events, as JSON
notices tick        # send what is due; schedule it every minute
notices status ID   # a notice and its copies
notices channels    # configured channels, capabilities, setup check
notices digest NAME   # one summary of what the digest channel collected; run daily
```

## Where your data goes

- **ntfy.sh is a public relay**: anyone who knows a topic name can read it. `notices` sends a public relay only “A reminder is due” (with Done / Snooze buttons) or, for a notice without reply actions, “Update” (it may say something is over as well as something is wrong), unless you pass `reveal`. A `redacted_title` on the notice replaces both: it is published as it is, so write it to reveal nothing. (Before this change the no-actions title was “Something needs your attention”.) Use a long random topic, or run your own ntfy server and set `exposure = "private"` on that channel.
- **Links are private by default**: `private_links` (`Link(url, label)`, https only) open the text on a channel that is private to your account (Apple Reminders, Slack), one a line, where they can be tapped. A public relay or a banner never gets them, with or without `reveal`; the receipt says how many were withheld.
- **The reply topic acts as a password** for the buttons, and it appears inside the button links, so it travels with every push. Make it different from the push topic. A link only works for the notice it was made for.
- **Slack and Google Calendar** receive the full title and text (they are private to your account); Apple Reminders and Calendar keep it on your devices and in iCloud.
- **The ledger** (`~/.local/share/notices/`) keeps what was sent, so it can be updated or withdrawn; finished notices are pruned after 30 days.
- The software is provided as is (MIT), with no guarantee about any service’s handling of your data.

## Writing a channel

Subclass `notices.Channel`, declare `capabilities`, implement `send` (and `update`, `retract`, `poll` if the service can), and test it with `notices.testing.ChannelContract`. Register it in your package:

```toml
[project.entry-points."notices.channels"]
telegram = "notices_telegram:TelegramChannel"
```

The design and its reasons are in [docs/adr/0001-one-facade-for-notices.md](); the research behind it is in [docs/research/]().
