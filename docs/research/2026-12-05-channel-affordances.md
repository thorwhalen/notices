# Channel affordances for a loop-to-channel notifications facade

Date: 2026-12-05. Scope: six channels (ntfy, Apple Reminders, macOS notifications, Slack, Google Calendar and Tasks, Apple Calendar), judged on what a two-way sync of reminder-like "loops" needs. Items marked **[unverified]** were not confirmed against an official page in this pass and come from background knowledge or secondary sources.

## Summary

- Only two channels can round-trip a loop's state with a stable id and no public endpoint: **Apple Reminders** (local EventKit on the Mac, iCloud carries it to the phone) and **Google Tasks/Calendar** (polling with sync tokens or `updatedMin`). Both pay for it with an OAuth or TCC setup step.
- **ntfy** is the best "send and tap" channel: it has scheduling (3 days max server-side), priorities, action buttons, and, in recent server versions, update, clear and delete by sequence id. Its only read-back is the action button's HTTP call or the subscribe stream, so "done" and "snooze" are buttons we define, not user edits.
- **Slack** gives rich buttons without a public endpoint through Socket Mode, and `chat.update`/`chat.delete`, but its built-in reminders API is effectively retired and scheduled messages cannot carry metadata. Treat it as a notification and action surface, not a store.
- **macOS notifications** and **Apple Calendar** are weak as two-way channels: notifications from a CLI have no reliable actions; Calendar has alarms but no completion state. Apple Reminders is the right Apple path for obligations; Calendar only fits time-boxed events.
- The recurring design consequence: our system of record owns the schedule (a tick that fires sends), channels hold a copy plus our loop id, and read-back is a mix of polling (Reminders, Google) and callbacks (ntfy actions, Slack Socket Mode).

### Capability matrix

"Yes" means native and verified; "DIY" means we implement it above the channel.

| Capability | ntfy | Apple Reminders (EventKit) | macOS notification | Slack | Google Calendar | Google Tasks | Apple Calendar (EventKit / CalDAV) |
|---|---|---|---|---|---|---|---|
| Send now | Yes | Create item | Yes | Yes | Create event | Create task | Create event |
| Schedule later (channel-side) | Yes, 10 s to 3 days (configurable) | Yes (due date and alarm, device fires) | No (DIY) | Yes, up to 120 days, 30 per 5 min per channel | Yes (event time plus reminder override) | Date-only due, no alarm API | Yes (event plus alarm) |
| Update in place | Yes, same sequence id | Yes | No (DIY) | Yes, `chat.update` | Yes, `patch` | Yes | Yes |
| Retract or delete | Yes, delete and clear | Yes | Remove delivered via API only for own app | Yes, `chat.delete`, `chat.deleteScheduledMessage` | Yes | Yes | Yes |
| Buttons | `view`, `http`, `broadcast` (Android), `copy`; max 3 | None | Only with a signed app bundle or `alerter` | Block Kit buttons | None | None | None |
| How a click reaches us | HTTP call from the client; or subscribe stream | n/a | Process exit value or app callback | Socket Mode websocket, or public request URL | n/a | n/a | n/a |
| Due date or alarm | Delay only | Yes, due components and alarms | Fires at send | Message only (reminders API retired) | Yes, popup or email overrides | Due date only (no time) | Yes, alarms |
| Lists, grouping, threads | Topics; sequence ids | Lists (calendars) | Thread identifier | Threads, channels | Calendars | Task lists, subtasks | Calendars |
| Priority | 1 to 5 | 0 to 9 (1 high, 9 low) | Interruption level (app bundle) | None (DIY via emoji, channel) | None (colour) | None | None |
| Recurrence | None (DIY) | Yes, recurrence rules | None | None | Yes, RRULE | None | Yes |
| Read back user changes | Subscribe stream, poll `since=` | Store-changed notification, re-query | None | Interactivity payloads, events | `syncToken`, `events.watch` | `updatedMin` poll | EventKit re-query; CalDAV `sync-collection` |
| Stable id and metadata | Sequence id, tags | Item identifiers; notes or url as stash | None | `metadata` on posts (not scheduled) | `extendedProperties.private` | None (notes field) | url, notes; UID |
| Setup for one person | Pick a topic (token optional) | One TCC prompt | None | Create app, install, tokens | OAuth client, consent | Same OAuth client | TCC prompt, or app-specific password |
| Needs public endpoint | No | No | No | No with Socket Mode | Only for `events.watch` | No | No |

## 1. ntfy

Sources: the publishing docs [1], the FAQ [2].

**Send and format.** HTTP `POST`/`PUT` to `/<topic>`, either plain body with headers or a JSON publish to the root URL. Headers and aliases: `X-Title`, `X-Priority` (aliases `Priority`, `prio`, `p`), `X-Tags` (`Tags`, `ta`), `X-Click` (`Click`), `X-Attach`, `X-Filename`, `X-Actions`. Priorities are 1 (min) to 5 (max/urgent); 4 and 5 produce pop-over notifications on Android, 1 and 2 are silent [1]. Tags that match emoji short codes become emoji; other tags are shown as text, which makes tags a usable place for a loop id or category.

**Scheduling.** `X-Delay` (aliases `Delay`, `X-At`, `At`, `X-In`, `In`) with a duration, a timestamp or natural text; `X-Timezone` for time zones. The server holds the message and delivers it later. Limits on a default server: minimum 10 seconds, maximum 3 days, both configurable through `message-delay-limit` [1]. A reminder beyond 3 days therefore needs our own scheduler to publish when it comes within range (or a self-hosted server with the limit raised). Scheduled messages sit in the server cache, so the server must keep its cache across restarts (a file-backed cache).

**Update, clear, delete.** Per the current docs, "updates, clears and deletes" all address a notification through a shared **sequence id** [1]:

- Update: publish again to `POST /<topic>/<sequence_id>`, or `POST /<topic>` with `X-Sequence-ID` (aliases `Sequence-ID`, `SID`), or the `sequence-id` query parameter, or `sequence_id` in a JSON publish. Without a custom id you can reuse the id the server returned on the first publish.
- Clear (mark read and dismiss): `PUT /<topic>/<sequence_id>/clear` (alias `/read`); emits a `message_clear` event.
- Delete: `DELETE /<topic>/<sequence_id>`, or `GET /<topic>/<sequence_id>/delete` for limited clients; emits `message_delete`. A deleted sequence can be revived by publishing the same id again.
- The same `DELETE` cancels a scheduled message before delivery; publishing again to the same id replaces a scheduled message [1].
- Gotcha: the docs state that existing messages are not rewritten in the server's message cache. After delivery, an update leaves both messages in the cache; clients apply the update to what they display. A client that connects later with `since=all` sees both plus the control events, so our reader must fold by sequence id [1].
- Version: a news report ties this feature to ntfy 2.16 [3]; a Cloudron changelog lists it under a different number, and the release notes snippets I saw conflicted on the current version. **[unverified: exact server version; check `ntfy` release notes before depending on it, and verify it against the self-hosted version you run]**. Android apps added support in 1.22.x [4]; **iOS app support for update, clear and delete is unverified**; I found only a crash fix for deleting notifications in the iOS release notes [3].

**Actions.** Up to three per message [1]. Types: `view` (open a URL), `http` (the client sends an HTTP request when tapped, with method, headers, body, and optional `clear=true`), `broadcast` (Android intent only), `copy` (web app and Android only) [1]. The `http` action is the click-back path: the phone calls our endpoint directly, so **receiving taps requires a public HTTPS URL** (or a URL on the same network as the phone). To avoid a public endpoint, the `http` action can instead publish to another ntfy topic that we subscribe to. This works with the ntfy server's own URL as the target (for example a `POST` to `https://<server>/<reply-topic>` with a body of `done:<loop-id>`), which then arrives on our subscribe stream. This is the cleanest pattern for us: the Linux server already has a public HTTPS domain. **Which actions the iOS app supports is unverified.** The FAQ calls the iOS app "very bare bones" and points to a known-issues page [2].

**Read back.** Subscribe with `GET /<topic>/json` (a long-lived JSON stream), `/sse`, `/ws`, or poll with `?poll=1&since=<id|time|all>`. Events carry an `event` field (`message`, `message_delete`, `message_clear`, `open`, `keepalive`). There is no per-user "completed" state: anything the user does has to be a button we defined.

**Auth.** A public topic name is a shared secret on ntfy.sh. For real use, self-host (or reserve a topic with an account) and use access tokens or basic auth; a server you control is a natural host. Rate limits on ntfy.sh: a 60-request burst, then one request per 10 seconds per visitor, with fast IP bans for abuse [2]. Self-hosting removes this.

**iOS delivery.** On a self-hosted server, instant iOS delivery relies on forwarding a poll request through ntfy.sh (`upstream-base-url`), because the iOS app cannot hold a connection in the background; the FAQ describes instant delivery as an Android feature [2]. The upstream forwarding is documented elsewhere in the ntfy configuration page **[unverified here]**.

**Ack and snooze.** Ack: an `http` action with `clear=true` that posts `done:<id>`. Snooze: one or more buttons ("1h", "tomorrow") that post `snooze:<id>:1h`; our worker then republishes with a new `At`.

## 2. Apple Reminders

**Local path (EventKit).** `EKReminder` is an `EKCalendarItem` with `title`, `notes`, `url`, `alarms`, `priority`, `dueDateComponents`, `startDateComponents`, `completed`/`completionDate`, `calendar` (the list) and recurrence rules. Access from Python is through pyobjc's EventKit bindings; `requestFullAccessToRemindersWithCompletion:` is the macOS 14 and later call, replacing `requestAccessToEntityType:` **[unverified: confirm against Apple's EventKit docs]**. The TCC prompt is attributed to the responsible process, so a script run from a terminal triggers a prompt for the terminal app, and a launchd job needs its own grant; running headless on a server is not possible. Granting once is a manual step per host app, and `NSRemindersFullAccessUsageDescription` is needed for a bundled app **[unverified]**.

**Alternatives.** AppleScript or JXA through `osascript` can create and complete reminders but is slow and weak on dates, alarms and url; the url field is not exposed well. The Shortcuts CLI (`shortcuts run`) can drive Reminders actions but has coarse inputs. Third-party command-line tools such as keith/reminders-cli wrap EventKit in Swift **[unverified: capabilities and maintenance status]**. For a Python facade, pyobjc EventKit is the most complete route.

**Read back.** `EKEventStoreChangedNotification` fires when the store changes, but it needs a running process with a run loop and does not say what changed; the pattern is to re-fetch all reminders and diff against our last snapshot. Completions can be fetched with `predicateForCompletedRemindersWithCompletionDate:...`, incomplete ones with `predicateForIncompleteRemindersWithDueDateStarting:...`. Both are asynchronous fetches. Changes made on the iPhone arrive after iCloud sync, so latency is seconds to minutes.

**Stable ids.** `calendarItemIdentifier` is local to the device store and may change; `calendarItemExternalIdentifier` is the server-side id and is the better cross-device key, though Apple notes it can differ in odd cases **[unverified]**. We should keep our own mapping of loop id to item id, and also stash the loop id in the item itself: the `url` property (for example `loop://<id>`) is the least visible place; `notes` also works but the user can edit it.

**Server side.** There is no official iCloud Reminders API. CalDAV access to iCloud Reminders was removed for lists upgraded in iOS 13 and macOS Catalina; third-party CalDAV clients stop seeing upgraded lists [5][6]. I found no official Apple statement, only vendor FAQs, so treat as secondary-sourced. Consequence: the Linux server cannot reach Reminders; only a Mac with iCloud can.

**Phone behaviour.** Reminders created on the Mac sync to the iPhone and the alarms fire on the phone; that is the point of this channel. Priority is 0 (none), 1 to 4 high, 5 medium, 6 to 9 low in EventKit **[unverified mapping]**. Recurrence is native (`EKRecurrenceRule`).

**Ack and snooze.** Ack: the user ticks the reminder; we see `completed` on the next diff. Snooze: the user uses the system snooze, which the API does not report (**unverified**); expressed from our side by changing the due date or adding an alarm. A snooze initiated by the user in the app is only visible if the due date changes.

## 3. macOS notifications

- `osascript -e 'display notification ...'` posts a banner attributed to Script Editor; no actions, no click callback, and its sound and subtitle are limited. Good for "send now" only.
- `UNUserNotificationCenter` is the modern API and supports actionable categories, but it requires an app with a bundle identifier and, in practice, code signing; a bare Python process cannot register one **[unverified: ad-hoc signing may suffice]**.
- `terminal-notifier` (open source) sends via a small app bundle and supports a click action (open URL, run a command) and grouping; it is archived or lightly maintained **[unverified]**. `alerter` supports action buttons and a reply field, and prints the user's choice to stdout, which makes it the best "actionable from a CLI" tool **[unverified: still works on current macOS; verify before committing]**. The Python library `desktop-notifier` wraps the native centre with buttons and replies and ships its own bundle **[unverified]**.
- No scheduling, no update-in-place except via notification identifiers within an app bundle, no read-back beyond the action result. The caller's scheduler must fire at the right time, so this channel only works while the Mac is awake and our process is running.

## 4. Slack

**Setup for one person.** Create a Slack app in your workspace, add bot scopes (`chat:write`, `im:write`, and for reading `im:history`), install it, and keep the bot token. Messages to yourself go through a DM channel opened with `conversations.open` or by posting to your user id. For buttons without a public endpoint, enable Socket Mode and use an app-level token (`xapp-`, scope `connections:write`); the app opens a websocket and receives interactivity payloads and events over it [7]. **[unverified here: confirm in the Socket Mode docs; Socket Mode apps cannot be listed in the public directory, which does not matter for one user.]** The alternative is a request URL, which needs public HTTPS.

**Send, update, delete.** `chat.postMessage`, `chat.update` and `chat.delete` by `channel` plus message `ts` (the message id). Block Kit gives buttons (`actions` block) and an `action_id` plus `value` where we put the loop id. Threads via `thread_ts`.

**Scheduling.** `chat.scheduleMessage` with `post_at` up to **120 days** ahead (`time_too_far` beyond); Tier 3 rate limit; at most 30 scheduled messages per 5 minutes to the same channel [8]. Cancel with `chat.deleteScheduledMessage` using the returned `scheduled_message_id`. The docs carry a bug alert: messages scheduled with `metadata` will not post, so a scheduled message cannot carry the link-back metadata [8]. Workaround: keep the mapping `scheduled_message_id` to loop id on our side, or schedule ourselves and post at fire time with metadata.

**Metadata.** Messages posted with `chat.postMessage` can carry `metadata` (`event_type`, `event_payload`), visible to the posting app; the update and read APIs return it for the app's own messages. `metadata_must_be_sent_from_app` appears in the error list [8]. Good for a stable id.

**Reminders API.** `reminders.add` and its siblings are still listed, but the docs carry a retirement notice: "Retirement of API methods for interfacing with reminders began March 2023, and as such have become degraded or useless"; the `user` argument is no longer supported; the documented scope is a user token with `reminders:write` [9]. Do not build on it. Slack's own "/remind" cannot be read back by apps.

**Read back.** Interactivity payloads (button clicks) arrive over Socket Mode or the request URL; `message` events via the Events API (Socket Mode works for those too). Emoji reactions (`reaction_added`) make a cheap "done" gesture. There is no snooze primitive: a "Snooze 1h" button handled by us.

**Rate limits.** Tiered per method; `chat.postMessage` is about one message per second per channel with bursts **[unverified]**.

## 5. Google Calendar and Google Tasks

**Auth.** Create a Google Cloud project, enable the Calendar and Tasks APIs, create a Desktop OAuth client, and run the consent flow once. While the consent screen is in **Testing** status, authorizations expire seven days after consent, and a refresh token issued then also expires; moving to **In production** removes the 7-day limit, per Google's support text quoted in search results [10]. Community reports describe an app stuck in Testing (publish disabled) and tokens minted before the switch keeping the limit; regenerate the token after publishing **[secondary-sourced]**. Calendar scope `calendar.events` is a sensitive scope, so an unverified production app shows a warning screen and has a user cap, which is fine for one person **[unverified]**. A service account cannot see a personal calendar unless it is shared with it.

**Calendar API.** `events.insert`, `patch`, `delete`. `reminders: {useDefault:false, overrides:[{method:"popup"|"email", minutes:N}]}` gives alarms (popups on the phone through the Calendar app). `extendedProperties.private` is a key-value map for our loop id, searchable with `privateExtendedProperty=key=value` on `events.list` **[unverified: confirm the query parameter]**. Recurrence through `recurrence: ["RRULE:..."]`. Events have no "completed" state; model done as deleting the event, changing its title/colour, or a status flag in `extendedProperties`. Google's newer Tasks-in-Calendar integration shows tasks in the Calendar UI but they are Tasks objects.

**Read back.** Two options: (1) `events.list` with `syncToken` (incremental; returns changed and deleted events since the last token; a `410 Gone` means do a full resync), polling from a Mac or server; (2) `events.watch` push notifications to an HTTPS endpoint, which needs a public URL, a verified domain and periodic channel renewal **[unverified details]**. For one person, polling every minute or two is simpler.

**Google Tasks API.** Fields: `title`, `notes`, `due`, `status` (`needsAction` or `completed`), `completed`, `updated`, `parent`, links [11]. **`due` is date-only: the time portion is discarded on write and cannot be read** [11]; there is no alarm API, so Tasks cannot fire a time-of-day reminder itself. The docs page I fetched mentions no push or webhook; the list method's `updatedMin` and `showCompleted`/`showDeleted`/`showHidden` parameters are the polling route **[unverified: confirm on the `tasks.list` reference]**. There is no metadata field; stash the loop id in `notes` or in an own mapping. A Tasks app on the phone shows the task by date only.

**Ack and snooze.** Tasks: user ticks it, we see `status=completed`. Snooze: our side moves `due` (date granularity) or, for Calendar, moves the event time.

## 6. Apple Calendar

- **Local (EventKit)** on the Mac: `EKEvent` has `title`, `notes`, `url`, `startDate`, `endDate`, `alarms` (`EKAlarm` with `relativeOffset` or `absoluteDate`), recurrence rules, and the same store-changed notification as Reminders. Same TCC prompt model (`requestFullAccessToEvents`). Alarms fire on all devices signed in to iCloud. There is no completion concept.
- **Server side (Linux)**: iCloud Calendar still supports **CalDAV** with an app-specific password, so a Linux process can create, update and delete events and poll with `sync-collection` (RFC 6578) or ctag/etag **[unverified: confirm against current iCloud behaviour]**. A Python `caldav` library handles it. This is the only Apple path from the Linux server. (Reminders do not have this, see section 2 [5][6].)
- Which path where: Mac available, use EventKit (richer, no password); Linux only, use CalDAV. Use VALARM in the iCalendar body for alarms and the `UID` as the stable id; `X-` properties are not guaranteed to round-trip through iCloud **[unverified]**, so keep the mapping on our side.
- Recommendation: use Apple Calendar only for events with a start time, and Apple Reminders for obligations.

## Acknowledge and snooze, per channel

| Channel | Ack looks like | Snooze looks like |
|---|---|---|
| ntfy | `http` action, `clear=true`, posts `done:<id>` to a reply topic | Several buttons, each posting `snooze:<id>:<delta>`; we republish with a new `At` |
| Apple Reminders | Item completed (poll diff) | Due date changed by user; or we change it. System snooze is not visible to us **[unverified]** |
| macOS notification | `alerter` prints the button; otherwise none | Same, DIY |
| Slack | Button or a reaction | A button; we reschedule |
| Google Calendar | No native state; delete or mark in extended properties | Move the event |
| Google Tasks | `status=completed` | Change `due` (date only) |
| Apple Calendar | None | Move the event |

## What needs a public endpoint

- ntfy: the `http` action's target, unless it targets our own ntfy topic (then none; a self-hosted server is reachable anyway).
- Slack: none with Socket Mode.
- Google: only `events.watch`.
- Apple Reminders, Apple Calendar, macOS notifications: none.

## Recommendations for v1

| Channel | v1 route | What two-way means concretely | Biggest gotcha |
|---|---|---|---|
| ntfy | Raw HTTP (httpx) against a self-hosted server; subscribe stream in a worker | Loop to message by sequence id (the loop id itself); ack and snooze buttons post to a reply topic that we subscribe to; a user cannot edit the message | Update, clear and delete are recent; confirm server and iOS app versions, and fold the cached history by sequence id |
| Apple Reminders | pyobjc EventKit on the Mac | Loop to reminder with `url` stash; diff on store-changed plus a periodic full poll; completion, due changes and title edits flow back | TCC prompt must be granted to the actual host process; no server path; nothing for the Linux box |
| macOS notifications | `alerter` or `desktop-notifier` as send-only (actions optional) | None; fire at the right time from the scheduler | Needs the Mac awake and a signed app for real actions; keep optional |
| Slack | `slack_sdk` with Socket Mode; post at fire time with `metadata` | Loop to message `ts`; button and reaction events back; edit by `chat.update` | `chat.scheduleMessage` plus `metadata` does not post; do not use the reminders API |
| Google Calendar | `google-api-python-client` with `syncToken` polling | Loop to event via `extendedProperties.private`; times, title and deletion sync back; no completion | Keep the OAuth consent screen In production or the token dies in 7 days |
| Google Tasks | Same client | Loop to task by mapping; completion and due (date) sync back | Date-only due, no alarm; so it needs a pairing with ntfy or Calendar for time |
| Apple Calendar | `caldav` library from Linux, or EventKit on the Mac | Loop to event by UID; poll with sync-collection | Reminders are not reachable over CalDAV; the mapping must live with the caller |

Cross-cutting design notes: keep the loop id in every channel item where a field allows it (ntfy sequence id, Reminders `url`, Slack metadata, Google extended properties) and always in the caller's own mapping table too, because several channels drop or hide custom fields. Schedule on our side (a tick) and treat channel-side scheduling (ntfy delay, Slack `post_at`) as an optimisation for the Mac sleeping, bounded by 3 days and 120 days respectively. Do the reads by diff, since none of these channels gives a trustworthy change log except Google's sync token.

## REFERENCES

1. [ntfy: Publishing](https://docs.ntfy.sh/publish/) (fetched 2026-12-05; truncated pages read in two parts)
2. [ntfy: Frequently asked questions](https://docs.ntfy.sh/faq/)
3. [Linuxiac: Ntfy 2.16 released with notification updates and deletions](https://linuxiac.com/?p=205988) and [ntfy release notes](https://docs.ntfy.sh/releases/)
4. [ntfy-android v1.22.2 release](https://newreleases.io/project/github/binwiederhier/ntfy-android/release/v1.22.2)
5. [BusyMac: Reminders in iOS 13 and macOS Catalina drops support for CalDAV](https://support.busymac.com/blog/112990)
6. [DAVx5: iCloud tested-with notes](https://www.davx5.com/tested-with/icloud) and [Apple: Update the Reminders app in iOS 13 or later](https://support.apple.com/en-lamr/102457)
7. [Slack: Socket Mode](https://docs.slack.dev/apis/events-api/using-socket-mode) (cited from background knowledge, not fetched)
8. [Slack: chat.scheduleMessage](https://docs.slack.dev/reference/methods/chat.scheduleMessage)
9. [Slack: reminders.add](https://docs.slack.dev/reference/methods/reminders.add)
10. [Google: OAuth production readiness overview](https://developers.google.com/identity/protocols/oauth2/production-readiness/overview) and [Google Cloud Help: publishing status](https://support.google.com/cloud/answer/15549945)
11. [Google Tasks API: Tasks resource](https://developers.google.com/tasks/reference/rest/v1/tasks)
