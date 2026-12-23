---
name: notices
description: >-
  Send, schedule, update or withdraw a notification or reminder on any channel (ntfy phone push, Apple Reminders, Apple Calendar, a macOS banner, Slack, Google Calendar) through one command, and read back what the person did (Done, Snooze). Use whenever code or an agent needs to tell a person something or remind them at a time: "notify me", "push to my phone", "put it in Apple Reminders", "add it to my calendar", "send me a Slack DM when", "remind me at", "which channel should this go to", "routing rules for notifications", "did they tap Done". Also use before writing any direct ntfy, osascript, Slack webhook or calendar API call: route it through notices instead. Not for conversations with people (email threads, chat replies): that is correspond.
---

# notices

One interface over notification channels. A **notice** has a stable `id`; sending it again is a no-op, sending it changed updates every copy, `retract` withdraws every copy, and `poll` returns what the person did.

## Commands

```bash
notices channels                                   # what is configured, capabilities, setup check
notices route --kind errand --urgency high         # which channels the rules pick (sends nothing)
notices send "Title" --id my-key --at 2h --reminder [--channel a,b] [--dry-run]
notices send "Title" --id my-key --at 3h --reminder   # same id: moves every copy (snooze)
notices retract my-key --reason done
notices poll                                       # new events: done / snooze / cancel / dismissed
notices tick                                       # sends what was held back; schedule it every minute
notices status my-key                              # the notice and its copies
```

Times: ISO 8601 (local if no offset) or `10m`, `2h`, `1d`. Results are JSON; read each receipt's `status` (`sent`, `scheduled`, `deferred`, `held`, `failed`) and its `notes` (what a channel dropped) before telling the person it worked.

## Rules for agents

- **Use a meaningful `--id`** (a loop id, an issue ref) whenever the notice may be updated or withdrawn later; a retry with the same id never sends twice.
- **`--dry-run` first** when the routing is new to you; it prints the plan per channel.
- **Never put secrets in a notice.** Channel secrets are references in the settings file (`env:`, `keychain:`, `file:`), never arguments.
- **Give something to tap**: put the addresses of what the notice is about in `private_links` (Python: `Link(url, "The plan")`). They come first in the text on private channels and never reach a public relay. To correct the words of a notice already out, `Notifier.amend(notice)` changes them without alerting again.
- **Public relays get no content** unless `--reveal`: ntfy.sh shows "A reminder is due" (or "Update" for a notice without reply actions; `redacted_title` sets a safe one of your own). Do not add `--reveal` for anything private.
- **The system of record decides.** `poll` returns events; apply them to the obligation in your system of record (for example openloops) and then `retract` or re-`send`. Do not treat a notice as the record.
- Under pytest nothing real is sent (`held`); a test opts in with `NOTICES_ALLOW_UNDER_TEST=1` and a faked transport (`notices.testing`).

## Settings

`~/.local/share/notices/config.toml` (or `$NOTICES_HOME`): `default`, `[channels.<name>]` (with `plugin`), `[[routes]]` (`match`, `channels`, `continue`, `during`), `[intervals.<name>]`, `[inbox]` (the private reply topic for buttons). The README has a full example; the design is `docs/adr/0001-one-facade-for-notices.md`.
