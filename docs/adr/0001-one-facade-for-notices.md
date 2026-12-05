---
status: accepted
date: 2026-12-05
---

# ADR-0001: One small facade for notices, with channels as plugins and the obligation kept elsewhere

## Context

Programs that need to reach a person (a reminder system, a monitoring check, an agent that finished its work) each end up with their own few lines of ntfy, `osascript` or Slack webhook code. A survey of several projects found repeated ad hoc ntfy code, each copy with its own priority words, its own way of finding the secret topic and its own privacy rule. None of them could update or withdraw a notification after sending it, and none could hear back when the person tapped "Done".

The need: one interface that can send, schedule, update and withdraw a notice on several channels (ntfy, Apple Reminders, Apple Calendar, macOS notifications, Slack, Google Calendar to start), read back what the person did, and choose channels by rules. It must be light enough that someone who wants only one channel installs almost nothing. The system of record for the underlying obligation (in the first consumer, an openloops `Loop`) stays outside this package.

Research behind this decision, with references: [standards and routing](../research/2026-12-05-standards-and-routing.md), [libraries and plugin patterns](../research/2026-12-05-libraries-and-plugin-patterns.md), [channel affordances](../research/2026-12-05-channel-affordances.md).

## Decision

### 1. No single standard covers the surface; adopt one per layer

| Layer | Adopted | Where it shows |
|---|---|---|
| The notice's fields | JSCalendar (RFC 8984) names where they overlap: `title`, `description`, `due`; the notice `id` is the replace key, as Web Push's `Topic` and the Notifications API's `tag` | `notices.model.Notice` |
| Urgency | ntfy's five levels with neutral names: `min`, `low`, `normal`, `high`, `urgent` | `URGENCIES`; each plugin maps them |
| A tap coming back | A CloudEvents 1.0 shape: `id`, `source`, `type`, `subject`, `time`, `data`; `source` + `id` is the idempotency key | `notices.model.Event`, `Event.to_cloudevent()` |
| Routing | Prometheus Alertmanager's routing tree, one level deep: matchers, first match wins, `continue` for fan-out, named time intervals | `notices.rules.route` |
| Sync state | A projection record per (notice, channel), in the spirit of CalDAV sync (RFC 6578): the system of record wins; a channel may only report Done, Snooze, Drop or "dismissed" | `notices.ledger`, `Notifier.poll` |

iCalendar VTODO/VALARM (RFC 5545, RFC 9074) is the interchange form a future CalDAV channel would write; it is not the internal format. No library offers update, retract and inbound actions over several channels: Apprise, the largest multi-service sender, returns only a boolean, so at most it becomes one optional fallback channel later.

### 2. The package

- **Zero dependencies in the library.** The only dependency is `cw`, which builds the command line and is imported only by `__main__`. Every built-in channel uses the standard library (`urllib`, `osascript`), so installing `notices` costs nothing per channel. A channel that needs a heavy library (pyobjc EventKit, Slack Socket Mode) ships later as its own distribution and registers through the entry-point group `notices.channels`. No extras are declared until one is needed.
- **The facade (`Notifier`) is the one path.** It routes, plans, sends, updates, retracts, defers and polls. The honesty rules live there, so no entry point can skip them: real sends are held under a test run (pytest's `PYTEST_CURRENT_TEST` or `NOTICES_UNDER_TEST`, opt in with `NOTICES_ALLOW_UNDER_TEST=1`); a public relay gets a redacted copy unless the notice says `reveal`; a feature the channel lacks is dropped with a note on the receipt, never silently; a channel failure is a `failed` receipt, never an exception (configuration errors still raise, before anything is sent).
- **A channel only translates.** It declares `Capabilities` honestly (a subset of a fixed vocabulary: `schedule` with a `horizon`, `update`, `retract`, `reliable_retract`, `actions`, `due`, `urgency`, `lists`, `readback`, plus its `exposure`: public, private or local) and implements `send`, and optionally `update`, `retract`, `poll`, `check`. The shipped `notices.testing.ChannelContract` is the conformance suite every channel passes, with `FakeHttp`, `FakeRun` and `no_network()` so a test cannot notify anyone.
- **Send is idempotent and converging.** The ledger keeps, per notice id, the notice and one receipt per channel. Sending the same notice again does nothing; sending a changed one updates every live copy in place where the channel can, and otherwise withdraws and re-sends; a change also reaches copies on channels the rules no longer pick. `retract(id)` reaches every copy.
- **Scheduling is delegated when the channel can hold it, and kept otherwise.** A notice whose `at` is within the channel's horizon is handed to the channel (ntfy holds three days, Slack 120, Reminders and calendars without limit). Otherwise it is `deferred` in the ledger, and `notices tick` (run every minute by a scheduler such as whenthen) sends it on time. A channel setting `schedule = "tick"` forces deferral, which is the right choice for ntfy.sh, whose scheduled messages were measured (2026-11-19) to fire even after a successful DELETE.
- **The way back is a reply inbox, not a server.** Every action button is a link that publishes one line (`notices done <token>`) to a private ntfy topic; `GET https://ntfy.sh/<topic>/publish?message=...` publishes, as checked on 2026-12-05. ntfy's own `http` buttons, Slack URL buttons and any link share it, and `poll` reads it back. The token is a random string per notice, kept in the ledger: the notice id never travels, and `poll` accepts a line only if its token belongs to a notice that offered that action and still has a live copy. Knowing the topic is therefore not enough to close an arbitrary notice; holding one notice's link still allows acting on that notice, which is what a button is for. Channels with their own state are read directly: a completed Apple Reminder comes back as Done, a deleted calendar event as `dismissed`. Links are kept out of calendar descriptions by default, because mail and calendar scanners may open them.
- **The facade never decides what an event means.** `poll` returns events; the caller, which owns the obligation, applies Done or Snooze and then calls `retract` or `send` again. This keeps one system of record and makes the facade usable by callers other than openloops. `poll(commit=False)` followed by `ack()` gives at-least-once delivery for a caller that must not lose a Done.
- **The ledger is a cache of delivery state**, rebuildable from the system of record by sending again. It keeps the full notice because `tick` must send deferred ones and `status` shows them; it lives in the user's own data folder. Writes are atomic and flushed, a folder lock serialises read-modify-write across processes, each receipt is recorded as soon as its channel returns, and finished records are pruned after `keep` (30 days).
- **Nothing real happens under a test run**, and the ledger is not changed over a live copy by a held send; `poll` reads no real inbox or channel then.
- **Settings are one TOML file or a mapping** (`[channels.<name>]`, `[[routes]]`, `[intervals.<name>]`, `[inbox]`, `default`), under `~/.local/share/notices/` or `$NOTICES_HOME`. Secrets are references: `env:NAME`, `keychain:SERVICE[/ACCOUNT]`, `file:PATH`, or a literal.
- **Surfaces.** The Python API, the `notices` command (from the functions in `notices.tools`), and a shipped agent skill. The same functions can become an MCP server by string reference without the core importing MCP. No HTTP or front end.

### 3. Seams (v1 default, and the replacement that exists)

| Seam | v1 default | Replacement pointed at |
|---|---|---|
| `channels` | built-in plugins by name | third-party distributions via the entry-point group |
| `ledger` | JSON files, one per notice | a single-writer store on an always-on server |
| `settings` | `config.toml` | a host's own settings section passed as a mapping |
| `inbox` | an ntfy topic | an HTTPS endpoint or Slack Socket Mode listener |
| `clock` | the system clock | a fixed clock in tests |

Not seams, written directly: each channel's message formatting, the TOML loader, the secret-reference syntax, the inbox line format.

### 4. What was not reused, and why

The library has no dependencies, which rules out importing the components a larger host would use; each was weighed:

- **Storage:** `dol` stores fit the ledger seam (`ledger=` takes any `MutableMapping`), so a host can pass one; the default `JsonFiles` is the one small store the library needs.
- **Credentials:** `ocracy.kit`'s credential chain and correspond's settings resolver solve the same problem for API keys. `notices.secrets` adds file and Keychain references in one string syntax (`env:`, `keychain:`, `file:`); a reference source of this kind is a candidate for the shared credential chain.
- **Registry:** `xdol.Registry` was the alternative for plugins; a dict of `"module:Factory"` strings plus the entry-point group keeps the same naming convention and needs nothing.
- **CLI:** `cw` builds the command line from `notices.tools`; it has no dependencies of its own and is imported only by `__main__`.

The dependency arrow is one-way: `notices` never depends on correspond, openloops or any host; they import it. The one exception in kind is `notices.openloops`, the adapter openloops names as its channel (`notices.openloops:delivery`): it lives here so that openloops depends on nothing unpublished, takes the loop by duck typing, and imports openloops' `DeliveryError` lazily, only to raise the class openloops' tick catches. Installing or importing `notices` never pulls openloops in.

## Consequences

- **Relation to correspond.** correspond is a general facade for conversations (read, listen, send, edit, react, identity) and stays. Notification transports are a shared kernel: correspond's send-only ntfy, macOS and Apprise paths can delegate to `notices` channels over time, and Slack stays on both sides by intent (a conversation with a person there, an alert to the person here).
- **Relation to openloops.** openloops keeps the `Loop` record and its lifecycle. Its reminder channel is named in its settings (`{"remind": {"deliver": "notices.openloops:delivery"}}`); the adapter maps a loop to a `Notice` (`id` = loop id, `kind` = its list, `reveal`, `due`, Done and Snooze actions), and openloops' tick reads `replies()` (a `poll(commit=False)`), applies each, and acks what it applied. A snooze updates the same copy in place. The routing rules decide which channels a loop reaches.
- **What a channel cannot promise.** A pushed message already on a phone stays there; ntfy.sh may still deliver a cancelled scheduled message; macOS notifications have no buttons from a command line; Google Tasks has no time of day, which is why Google Calendar is the Google channel. Each is declared in the channel's capabilities and noted on receipts.
- **The reply topic is a secret.** Anyone who has it can mark a notice done or snooze it. It must differ from the push topic.
- **Known gaps, deliberately left out of v1:** quiet hours that defer rather than route away, escalation when a notice is not acknowledged, a fallback channel when one fails, recurrence (the caller re-sends), a JavaScript twin sharing a JSON Schema of the records.
- **Known limits of the v1 ledger:** it is per machine. A notice sent from one machine is retracted from that machine; a deferred Apple or macOS copy is sent only by a tick on the Mac. An always-on server tick with a single writer needs the `ledger=` seam to take a `Ledger` object with locking of its own (it already does) and receipts that name the host that must execute them; that is the next change to the ledger, not a change to callers.
