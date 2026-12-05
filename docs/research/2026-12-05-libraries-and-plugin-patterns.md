# Notifications facade: existing libraries, plugin patterns, contract testing

Research date: 2026-12-05. Figures (stars, release dates, licences, dependency lists) were read from the GitHub API and PyPI JSON on that date; where I could not verify something against a primary source it is marked "not verified".

## Summary and recommendation

**No existing Python library is the thing we want.** I searched PyPI and the web for a multi-channel reminder/notification facade with routing, update/retract, actions with callbacks and calendar/reminder channels. What exists falls in three groups. (a) Send-only fan-out libraries: Apprise (mature, ~18k stars), `notifiers`, and a handful of small recent ones (`xnotify` [9], `notifyall` [10], a different `notifykit` [11], `contriwork-notifications` [12]), none with a message-handle/update/retract model or action callbacks. (b) Single-channel clients with rich features (ntfy clients, `desktop-notifier`, `slack_sdk`). (c) Hosted/open-core notification infrastructure (Novu, Knock, Courier, SuprSend, Engagespot) that is JS/SaaS-shaped and workflow-oriented. The gap is real: a facade where *capabilities are first-class* and *a sent item has a lifecycle*.

**Recommendation in brief:**

1. **Core with zero runtime dependencies** (stdlib only: dataclasses, `typing.Protocol`, `importlib.metadata`, `zoneinfo`, `json`). Each channel is a **separate distribution** (`notify-ntfy`, `notify-macos`, `notify-slack`, `notify-gcal`, ...) living in one monorepo, discovered through **one entry-point group** with lazy `.load()`. Do not use pluggy: our contract is "one object per channel", not "many hooks per event", and pluggy's strengths (hook multiplicity, `firstresult`, wrappers) buy us nothing here.
2. **Plugin contract = one small class per channel** with a declared `capabilities` frozenset and a base method set (`send`, plus optional `update`, `retract`, `schedule`, `poll`/`listen` for responses), where optional methods are **`runtime_checkable` Protocols** gated by capability flags. Sending returns a **`Receipt`** (channel, opaque handle, capabilities actually used, warnings) so later `update`/`retract` and action callbacks have something to address.
3. **Apprise: wrap as one optional fallback plugin** (`notify-apprise`, "any Apprise URL"), declaring only the capabilities Apprise can honestly provide (send, title/body, attachments, tags). Do not depend on it from the core, and do not model our contract on its `bool`-returning `notify()`.
4. **Study, not depend:** Novu's provider interfaces and workflow/subscriber/preference vocabulary; `desktop-notifier`'s `get_capabilities()` and callback model (also usable as the macOS plugin's engine, with caveats below).
5. **Ship a conformance suite in the core** (`notify.testing`) that every plugin runs against itself, plus a built-in recording `FakeChannel`, and block sockets in tests by default (`pytest-socket`).

## Part 1: existing libraries and platforms

### 1.1 Comparison table

Licence column is the SPDX id GitHub reported from the LICENSE file, cross-checked with PyPI metadata. "Core deps" are the PyPI `Requires-Dist` entries without extras.

| Project | Licence | Maturity (2026-12-05) | Core install deps | Update/retract | Actions/callbacks | Scheduling | Verdict |
|---|---|---|---|---|---|---|---|
| [Apprise](https://github.com/caronc/apprise) [1] | BSD-2-Clause | v2.3.0 (2026-11-20), ~17.9k stars, one dominant maintainer, active daily | requests, urllib3, requests-oauthlib, click, markdown, PyYAML, certifi (8 incl. tzdata on Windows) | No: `notify()` returns `bool`, no message id | Per-service send-time options only (e.g. its ntfy plugin passes `X-Actions`); no callback channel | No | Wrap as one fallback plugin |
| [notifiers](https://github.com/liiight/notifiers) [2] | MIT | v2.0.0 (2026-10-10), ~2.7k stars | click, pydantic 2, requests | No | No | No | Study only; Apprise covers its niche |
| [desktop-notifier](https://github.com/samschott/desktop-notifier) [3] | MIT | v6.3.0 (2026-11-29), ~160 stars, one maintainer, very active | bidict, immutabledict, packaging, plus per-OS: rubicon-objc (macOS), dbus-fast (Linux), winrt-* (Windows); Python >=3.11 | README does not document clear/replace (not verified in code) | Yes: multiple buttons, one reply field, callbacks for button/reply/click/dismiss | Mentions scheduling as best effort (warns if impossible) | Use as engine inside the macOS/desktop plugin, optional extra |
| pync [4] | MIT | 2.0.3, last release 2018 | none | No | Click action only | No | Avoid (unmaintained, wraps `terminal-notifier`) |
| [plyer](https://github.com/kivy/plyer) [5] | MIT | 2.1.0 (2022-11-12), repo still touched | none | No | No | No | Avoid (stale release) |
| ntfy clients: `python-ntfy` [6], `aiontfy` [7] | not verified (PyPI gave no licence string) | 0.11.5 (2026-11-10); 0.8.6 (2026-10-23) | not checked | Server supports updating/deleting by sequence id and scheduled delivery [8] | Server supports action buttons; callbacks need our own HTTP endpoint or subscribing | Yes (server `Delay`) | Do not depend: a 60-line `urllib` client is enough for the plugin |
| [slack_sdk](https://github.com/slackapi/python-slack-sdk) [13] | MIT | v3.49.0 (2026-12-04), ~4k stars, Slack-official | **none** (Socket Mode is pluggable; extras for aiohttp/websockets) | Yes (`chat.update`, `chat.delete`) | Yes (Block Kit buttons; interactivity via Socket Mode) | Yes (`chat.scheduleMessage`) | Depend, as the Slack plugin's own dependency |
| [caldav](https://github.com/python-caldav/caldav) [14] | GPL-3.0-or-later OR Apache-2.0 (dual, per PyPI; GitHub API reported the repo as Apache-2.0) | 3.7.0 (2026-10-29), active | lxml, niquests, icalendar, dnspython, recurring-ical-events, dateutil, pyyaml, ... (heavy) | Yes (CalDAV PUT/DELETE) | n/a | VTODO/VEVENT with VALARM | Depend, inside the Apple/other-CalDAV plugin only |
| [icalendar](https://github.com/collective/icalendar) [15] | BSD-2-Clause | 7.3.2 (2026-11-20), ~1.2k stars | python-dateutil, typing-extensions, tzdata | n/a (format library) | n/a | VALARM | Depend inside calendar plugins |
| [ical](https://github.com/allenporter/ical) [16] | Apache-2.0 | 14.3.1 (2026-10-20), ~50 stars (Home Assistant's calendar lib) | pydantic>=2.10, dateutil, tzdata | n/a | n/a | n/a | Study; heavier than icalendar |
| [todoman](https://github.com/pimutils/todoman) [17] | ISC | 4.7.0 (2026-04-20) | click, urwid, icalendar, ... (CLI app) | n/a | n/a | due dates | Study its VTODO handling; not a library to depend on |
| [vdirsyncer](https://github.com/pimutils/vdirsyncer) [18] | BSD-3-Clause per PyPI (GitHub API reports NOASSERTION; read the file before redistributing) | 0.21.0 (2026-09-04), ~1.9k stars | aiohttp, aiostream, click, tenacity, ... | n/a | n/a | n/a | Study for two-way sync/conflict handling; do not embed |
| [gcsa](https://github.com/kuzmoyev/google-calendar-simple-api) [19] | MIT | 2.7.0 (2026-07-14), ~680 stars | google-api-python-client, google-auth-oauthlib, beautiful_date, tzlocal, dateutil | Yes (events CRUD) | Reminders on events | Yes | Depend inside the Google Calendar plugin (lighter to write against than raw discovery client) |
| pyobjc EventKit [20] | licence not verified from the file (GitHub API returned none; the project describes itself as MIT-style) | v13.1 (2026-11-24) | pyobjc-framework-EventKit + Cocoa | Yes | Completion is readable (`isCompleted`) | Alarms | Optional macOS-only dependency; needs Reminders permission (TCC) |
| [reminders-cli](https://github.com/keith/reminders-cli) [21] | MIT | 2.5.1, last release 2024-05-07 | Swift binary | Complete/edit/delete | Can mark complete; JSON output | Due dates | Study |
| [remindctl](https://github.com/steipete/remindctl) [22] | MIT | v0.3.9 (2026-10-21), ~430 stars | Swift binary | `edit`, `complete`, `delete`, `export` (json/csv) | Reads completions via list/export | Due dates | Best CLI candidate if we shell out rather than use EventKit |

Each Part-1 verdict above was reached from metadata plus the documents I fetched. I did not run these libraries, so behaviours not read from docs or source are marked "not verified".

### 1.2 Apprise in detail (the most relevant)

- **Plugin model.** A service plugin is a subclass of `NotifyBase`, registered by being found under `apprise/plugins/` (about 200 files there) and declaring URL schemes plus a `templates`/`template_tokens` description; `parse_url()` turns a URL into constructor kwargs and `url()` serialises back [1]. Discovery is **a directory scan at import, not entry points**. A runtime-dependency declaration (`runtime_deps`, `RequirementsSpec`) exists in the base class, and Apprise supports custom plugin files via a configurable path.
- **Contract shape.** `NotifyBase.notify()` and `async_notify()` return `bool` [1]. There is no message id, no response object, no update or delete verb. Attachments and tags exist; tags are an Apprise-level routing filter (`tag=` with AND/OR expressions), the closest thing to routing in this space.
- **Actions.** Some plugins pass service options through the URL (its ntfy plugin sends an `X-Actions` header) so buttons can be shown, but nothing returns the user's response to the caller.
- **Cost.** Core install pulls 7 packages (requests, urllib3, requests-oauthlib, click, markdown, PyYAML, certifi); the "all-plugins" extra adds `cryptography` and more.
- **Fallback plugin verdict: yes.** `notify-apprise` would take `Message(title, body, attachments, tags)` and a URL, and declare capabilities `{send, attachments}` only. That gives "any Apprise URL" reach (100+ services) at zero cost to the core. The limit is honest: no receipts, so no update/retract through that route.

### 1.3 desktop-notifier on macOS (CLI / unbundled Python)

From the project README [3]: it uses `UNUserNotificationCenter` on macOS 10.14+; that API "only allows signed executables to send desktop notifications"; a python.org framework build is signed, a Homebrew Python is not (manual signing "should" work); frozen apps need at least an ad-hoc signature; macOS needs a running CFRunLoop (asyncio alone is not enough). Features: multiple action buttons, a single reply field, callbacks for button/reply/click/dismiss/clear, and runtime `DesktopNotifier.get_capabilities()`, with unsupported options silently ignored. I did **not** test it on macOS 14/15 here; that test should be the first task for the macOS plugin. Practical consequences: the macOS plugin must treat "Python is not signed / user denied permission" as a reportable channel state, not a crash; callbacks only fire while a process with a run loop is alive (so a short CLI send cannot receive Done/Snooze; those need a small long-lived listener, or the buttons must open a URL that hits our own endpoint). For reminders, EventKit (pyobjc) or `remindctl` is the better target than a notification.

### 1.4 Prior art for the domain model (not dependencies)

Novu is open core: MIT for the core, a commercial licence for the enterprise folders [23]; GitHub's licence detector reports NOASSERTION, ~40k stars, very active. Knock, Courier, SuprSend and Engagespot are hosted services; I read none of their docs in this pass, so the following is from general knowledge of the products and Novu's repo and should be confirmed before it is cited: they converge on the same vocabulary.

| Concept | What it is there | Take for our model |
|---|---|---|
| Subscriber / recipient | A person with per-channel addresses (email, phone, device token, Slack id) | Our `Recipient` can be thin: a channel-qualified address string; do not build user management |
| Workflow / step | Ordered steps (in-app, email, delay, digest) triggered by an event | Our "schedule + escalate to another channel" is a tiny workflow; keep it out of v1, but leave `Message` serialisable so it can be one later |
| Channel vs provider | Channel = kind (sms, chat, push); provider = vendor adapter behind it | Our "channel plugin" conflates both; fine, since each of ours is one vendor |
| Provider interface | Typed per channel kind (`ISmsProvider`, `IChatProvider`, ...) with `sendMessage(options)` returning an id/date | Confirms the minimal contract: `send(message) -> receipt` where receipt carries the provider id. This is the part to copy |
| Preferences | Per-subscriber, per-channel/workflow opt-in | Out of scope; a routing rule table in the facade is enough |
| Inbox | Persistent in-app feed with read/archive state | This *is* a lifecycle (unread, done, snoozed); our `Receipt` + response events are the lightweight analogue |

Novu's provider-per-channel-kind interfaces are the right shape, with one correction for us: they have no capability negotiation (a provider either implements the kind's interface or not), which is the part we need to add.

## Part 2: plugin architecture patterns

| Option | How it works | Fit |
|---|---|---|
| `importlib.metadata` entry points [24] | Plugin dist declares `[project.entry-points."notify.channels"] ntfy = "notify_ntfy:NtfyChannel"`; the core calls `entry_points(group=...)` and `.load()` on demand | Stdlib, zero deps, the packaging-native mechanism. Cost: `entry_points()` scans installed metadata (CPython made it about 10x faster in 3.10 [25]); `.load()` imports the plugin only when used. Entry points with extras fall back to slower paths, so avoid declaring extras on them |
| pluggy [26] | MIT, zero deps, Python >=3.10, 1.7.0 | Hookspecs/hookimpls, many implementations per hook, `firstresult`, wrappers. Excellent for "N plugins react to an event" (pytest, tox, datasette). We have "pick the channel for this message": a dict lookup, not a hook call |
| Simon Willison's `llm` [27] | Uses pluggy with entry-point group `llm`; hooks `register_models`, `register_commands`, `register_tools`, etc. | Good example of *how plugins register objects into the core*: a hook passes a `register` callback and the plugin calls it with instances. It also shows pluggy as a dependency for a core that already has 14 of them. We can get the same ergonomics with an entry point that returns the class |
| Apprise-style directory scan [1] | Import every module under a package path | Monolith only; no third-party installable plugins without a path hack |
| Extras instead of separate distributions | `pip install notify[slack]` | Fine for the first-party set, but it forces core releases for every channel fix and cannot express third-party plugins; OK as a convenience alias that just pulls the plugin dists |

**Monorepo with many distributions** is a proven layout: OpenTelemetry's contrib repo ships dozens of instrumentation distributions from one repository [28], the `llm-*` and `datasette-*` ecosystems are separate repos per plugin, and Apprise chose one wheel with many plugins and optional extras for dependencies. For us: one repo, one directory per distribution, each with its own `pyproject.toml`, released independently (or in lockstep if simpler). Third parties then copy the layout.

**Capability negotiation patterns.**

1. A `capabilities: frozenset[str]` class attribute (or a `Capability` enum) such as `{"send","update","retract","schedule","actions","due","list","calendar_event","attachments"}`. Cheap, introspectable, and serialisable for a CLI "what can this channel do?" page. `desktop-notifier.get_capabilities()` [3] is precedent.
2. `runtime_checkable` Protocols (`Updatable`, `Retractable`, `Schedulable`, `ResponseSource`) for the optional verbs, so type checkers verify implementers and the facade uses `isinstance`. Caveat: `isinstance` on a runtime Protocol only checks that method *names* exist, not signatures, so it must be backed by the capability set and the conformance suite.
3. **Policy for unsupported features** (the design decision that avoids both lowest-common-denominator and silent loss): the message carries typed optional fields (`actions`, `due`, `list`, `event`); the facade compares them to the channel's capabilities and, per a `strict`/`degrade` mode, either raises `UnsupportedFeature` or sends degraded and records the dropped fields in the `Receipt.warnings`. `desktop-notifier` silently ignores, which we should not copy as the default.

**Recommendation (lightest that works):** entry points, one group (`notify.channels`), lazy `.load()`, class-level `capabilities` plus Protocols, separate distributions in a monorepo, with a `notify[all]` meta-extra for convenience. Reserve pluggy for a later hook surface (e.g. "on_response" observers) if it appears; adding it later does not change the channel contract.

## Part 3: contract testing for plugins

How others do it:

- **fsspec** ships reusable abstract test classes in the library itself (`fsspec/tests/abstract/`: `common.py`, `copy.py`, `get.py`, `mv.py`, `open.py`, `pipe.py`, `put.py`) [29]. A backend's test module subclasses them and provides a fixture for the filesystem under test. This is the model to copy.
- OpenTelemetry keeps exporters and instrumentations under test with shared fixtures and in-memory exporters; each contrib package has its own tests in the same monorepo [28] (from the repo layout; I did not audit its test internals).
- A dol-style store test is the same idea: one generic mapping-contract suite run against every store.

**Proposed design:**

1. `notify.testing.ChannelContract`, a pytest base class (or a function `run_contract(channel_factory)`), parameterised by the channel's declared capabilities. It asserts: (a) `capabilities` is a subset of the known vocabulary; (b) every declared verb exists and every undeclared verb raises `UnsupportedFeature` rather than succeeding silently; (c) `send` returns a `Receipt` with a stable handle; (d) `update`/`retract` on that handle behave as declared; (e) unsupported message fields follow the strict/degrade policy; (f) action responses, if declared, arrive as `Response` events carrying the receipt handle; (g) idempotency of retract; (h) the message and receipt round-trip through JSON.
2. **`FakeChannel`** (built in): records every send/update/retract in a list, can simulate responses ("user pressed Done"), and itself passes the contract. All facade-level tests use it, so core tests need no network and no OS.
3. **Each plugin tests the transport, not the world.** Real HTTP is replaced by one of: a local fake server (for ntfy and Slack, a tiny `http.server` fixture), or recorded cassettes (`vcrpy` [30], MIT, v9.4.2). For macOS plugins, put the OS call behind a one-function seam (`_post(payload)`), and fake that seam; the single real-OS test is marked `@pytest.mark.live` and skipped unless `NOTIFY_LIVE=1`.
4. **Never send for real by accident.** Use `pytest-socket` [31] (MIT, 0.8.1) with `--disable-socket --allow-unix-socket` by default in the plugin template's `conftest.py` (loopback allowed for the fake servers via `--allow-hosts=127.0.0.1`). Add an autouse fixture that fails if a channel is constructed with real credentials from the environment, and make `live` tests require an explicit env var plus a dedicated test target (a throwaway ntfy topic, a sandbox Slack channel). Cassettes must be scrubbed of tokens (`filter_headers`).
5. Ship a **plugin cookiecutter** whose generated test file already imports `ChannelContract`; a plugin without it is visibly incomplete.

## Concrete recommendation

**Dependencies.** Core: zero runtime dependencies (stdlib only; Python >=3.10 to match pluggy/pytest/importlib.metadata behaviour; `typing_extensions` only if a needed typing feature requires it). Optional: `pytest-socket`, `vcrpy` as dev/test extras of the core's `testing` module. Per plugin, own dependency only:

| Plugin distribution | Own dependencies | Notes |
|---|---|---|
| `notify-ntfy` | none (stdlib `urllib`) | Covers publish, delay, update/delete by sequence id, action buttons [8]; callbacks via subscribing to a response topic |
| `notify-macos` | `desktop-notifier` (macOS extra) and/or `pyobjc-framework-EventKit`, or shell out to `remindctl` | Reminders with due dates and completion read-back via EventKit or remindctl; notifications with buttons via desktop-notifier. Signing and TCC prompts reported as channel state |
| `notify-slack` | `slack_sdk` (no transitive deps) | Block Kit buttons, `chat.update`/`delete`, scheduled messages, Socket Mode for action callbacks |
| `notify-gcal` | `gcsa` | Events and reminders; no push-back of completions |
| `notify-caldav` (Apple Calendar/iCloud and others) | `caldav`, `icalendar` | Mind caldav's dual licence when redistributing |
| `notify-apprise` | `apprise` | Fallback: "any Apprise URL" |

**Plugin contract shape.** In the core: frozen dataclasses `Message` (title, body, plus optional typed `actions`, `due`, `list`, `event`, `attachments`, `tags`, `when`), `Action` (id, label, optional URL), `Receipt` (channel, handle, used capabilities, warnings), `Response` (receipt handle, action id, timestamp, optional text). A `Channel` base class with `name`, `capabilities`, and `send(message) -> Receipt`; optional Protocols `Updatable.update(receipt, message)`, `Retractable.retract(receipt)`, `Schedulable`, `ResponseSource.poll()/listen()`. The facade owns routing, strict/degrade policy and the receipt store; channels stay stateless where possible.

**Discovery.** `importlib.metadata.entry_points(group="notify.channels")`; list names without loading; `.load()` on first use; a configuration URL or `channel:address` string selects the channel (plus an explicit `register()` function for in-process and test channels). A broken plugin is reported by name and skipped, never breaking unrelated channels.

**Packaging layout.** One monorepo: `core/` (dist `notify`, zero deps, contains `notify.testing`), `plugins/<name>/` (dist `notify-<name>`, entry point and its own tests), a plugin template, and a meta-extra `notify[ntfy,slack,...]` that just depends on the plugin dists. Third parties publish `notify-*` dists with the same entry-point group.

**Open items to verify next:** desktop-notifier on macOS 14/15 from an unbundled Python (actual signing/permission behaviour, and whether clearing/replacing a delivered notification is possible); EventKit write/read of completions without a signed app; Novu/Knock/Courier docs for the concept table; licence text of pyobjc and vdirsyncer; ntfy client licences.

## REFERENCES

1. [caronc/apprise (repo, LICENSE, `NotifyBase` source, pyproject)](https://github.com/caronc/apprise)
2. [liiight/notifiers](https://github.com/liiight/notifiers)
3. [samschott/desktop-notifier (README: macOS, signing, capabilities)](https://github.com/samschott/desktop-notifier)
4. [pync on PyPI](https://pypi.org/project/pync/)
5. [kivy/plyer](https://github.com/kivy/plyer)
6. [python-ntfy on PyPI](https://pypi.org/project/python-ntfy)
7. [aiontfy on PyPI](https://pypi.org/project/aiontfy/)
8. [ntfy documentation: publishing, updating and deleting notifications](https://docs.ntfy.sh/publish/)
9. [xnotify on PyPI](https://pypi.org/project/xnotify/)
10. [notifyall on PyPI](https://pypi.org/project/notifyall)
11. [jsleekr-notifykit on PyPI](https://pypi.org/project/jsleekr-notifykit/)
12. [contriwork-notifications on PyPI](https://pypi.org/project/contriwork-notifications/)
13. [slackapi/python-slack-sdk](https://github.com/slackapi/python-slack-sdk)
14. [python-caldav/caldav](https://github.com/python-caldav/caldav)
15. [collective/icalendar](https://github.com/collective/icalendar)
16. [allenporter/ical](https://github.com/allenporter/ical)
17. [pimutils/todoman](https://github.com/pimutils/todoman)
18. [pimutils/vdirsyncer](https://github.com/pimutils/vdirsyncer)
19. [kuzmoyev/google-calendar-simple-api (gcsa)](https://github.com/kuzmoyev/google-calendar-simple-api)
20. [ronaldoussoren/pyobjc](https://github.com/ronaldoussoren/pyobjc)
21. [keith/reminders-cli](https://github.com/keith/reminders-cli)
22. [steipete/remindctl](https://github.com/steipete/remindctl)
23. [novuhq/novu (README licence section)](https://github.com/novuhq/novu)
24. [importlib.metadata documentation](https://docs.python.org/3/library/importlib.metadata.html)
25. [CPython bpo-44246: entry points performance improvements](https://mail.python.org/pipermail/python-checkins/2021-May/170740.html)
26. [pytest-dev/pluggy](https://github.com/pytest-dev/pluggy)
27. [simonw/llm (hookspecs and plugin model)](https://github.com/simonw/llm)
28. [open-telemetry/opentelemetry-python-contrib](https://github.com/open-telemetry/opentelemetry-python-contrib)
29. [fsspec/filesystem_spec: `fsspec/tests/abstract`](https://github.com/fsspec/filesystem_spec/tree/master/fsspec/tests/abstract)
30. [kevin1024/vcrpy](https://github.com/kevin1024/vcrpy)
31. [miketheman/pytest-socket](https://github.com/miketheman/pytest-socket)
