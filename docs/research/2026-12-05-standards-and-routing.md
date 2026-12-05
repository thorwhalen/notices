# Notifications facade: standards, routing-rule formats and sync semantics

Research date: 2026-12-05. Claims marked (verified) were read in the primary source during this research; claims marked (not re-verified) come from prior knowledge and should be checked before they are relied on.

## Summary and recommendation

There is no single dominant standard that covers the whole surface (reminder data model, delivery to a channel, update and retract, actions, read-back). The surface splits into four layers, and each layer has a good standard or a well-documented de facto model, so the facade should adopt per layer and synthesise only the glue.

1. **Obligation (loop) data model: adopt JSCalendar Task (RFC 8984) field names, with iCalendar VTODO as the interchange form.** JSCalendar is the same model as VTODO and VALARM in JSON, and it has the fields we need: `uid`, `updated`, `sequence`, `progress`, `progressUpdated`, `due`, `relatedTo`, and `alerts` with `acknowledged` [1][2]. The VALARM snooze and acknowledgement extensions (RFC 9074) give the interchange form for Done and Snooze [3]. Do not adopt the iCalendar text syntax as the internal format.
2. **Channel callbacks (a user tapped Done in a channel): use a CloudEvents 1.0 envelope** (`id`, `source`, `type`, `subject`, `time`), and treat `source` + `id` as the idempotency key, which the spec requires to be unique per distinct event [4]. CloudEvents is only an envelope; it does not define the reminder payload.
3. **Delivery semantics (replace, expire, urgency): model them on Web Push (RFC 8030) and the WHATWG Notifications API**, which already name the three things every channel needs: a replace key (`Topic` / `tag`), a lifetime (`TTL` / `expire_timeout`), and an urgency (very-low to high) [5][6]. Map these per channel; do not invent new names.
4. **Routing rules: an Alertmanager-shaped tree.** Matchers, first-match by default, an explicit `continue` for fan-out, named time intervals for quiet hours, and inhibit rules for suppression [7]. Grafana copied it faithfully [8]. Courier's `single` and `all` methods and channel fallback are the right extension for "fallback" semantics, which Alertmanager lacks [9]. Do not copy Novu or Knock; their preference models are per-subscriber opt-out grids, a different problem.
5. **Idempotency and sync:** one `Idempotency-Key` style key per projection call (the IETF draft is still only an Internet-Draft, so adopt the semantics, not a normative reference) [10]; per-projection opaque change tokens modelled on RFC 6578 sync tokens [11]; `sequence` plus `updated` for conflict detection; and a deliberate, documented conflict policy (see section 4).

What to synthesise ourselves: the **projection record** (loop id, channel, channel-native id, last pushed `sequence`, last seen channel state, sync token), the **channel capability table** (which of send, schedule, replace, retract, actions, read-back each plugin supports), and the **rule schema** itself, which is a small subset of Alertmanager plus `fallback`.

## 1. Standards that touch the data model and delivery

### Coverage table

| Standard | Covers | Does not cover | Verdict |
|---|---|---|---|
| iCalendar RFC 5545 (VTODO, VALARM, RRULE) | A to-do component and its alarms in a text format: due, completion, status, priority, relations, recurrence, alarm triggers. | Delivery to a channel, channel feedback, snooze and acknowledgement (added later by RFC 9074), routing. | Adopt the vocabulary, not the syntax. |
| RFC 9074 VALARM extensions | `UID` on alarms, `ACKNOWLEDGED` (UTC time an alarm was last sent or acknowledged), `RELATED-TO` between alarms with `RELTYPE=SNOOZE`, `PROXIMITY` triggers [3]. | Which channel shows the alarm; who acknowledged. | Adopt for the Done and Snooze semantics. |
| RFC 7986 (iCalendar new properties) | Extra properties such as COLOR, IMAGE, CONFERENCE, NAME, REFRESH-INTERVAL (not re-verified). | Nothing notification-specific that RFC 9074 does not already cover. | Ignore for v1. |
| CalDAV RFC 4791, scheduling RFC 6638 | Storing and querying calendar objects, including VTODO, over WebDAV, with ETags per resource (not re-verified). RFC 6638 is invitation scheduling between people. | Notification delivery; there is no push in the core protocol. | Use as a transport for the Apple/Google-style calendar plugins; do not model on it. |
| Sync-collection RFC 6578 | Incremental sync: an opaque token, the changed members, removed members reported as 404, a new token; invalid tokens force a full resync; truncation reported as 507 [11]. | Conflict resolution; it only says what changed. | Model our per-channel change tokens on it. |
| JSCalendar RFC 8984 | JSON model of Event and Task, `Alert` objects (`trigger` as `OffsetTrigger`, `AbsoluteTrigger` or preserved `UnknownTrigger`; `action` of `display` or `email`; `acknowledged`), `relatedTo` map, `progress`, `sequence`, `updated` [2]. | Delivery, channels, routing. | **The best fit for our internal field names.** |
| JMAP Calendars / Tasks | Sync of calendar data over JMAP. Calendars draft is at version 36, dated 2026-12-01, IESG state "RFC Ed Queue", no RFC number yet [12]. The Calendars draft says it does not cover tasks (VTODO) [12]. The newest Tasks draft I could find is `-06` from March 2023; I could not confirm a later one [13]. | Tasks are not standardised in JMAP. | Do not depend on it. Watch it. |
| CloudEvents 1.0 | Event envelope: required `id`, `source`, `specversion`, `type`; optional `subject`, `time`, `datacontenttype`, `dataschema`. "`source` + `id` is unique for each distinct event" [4]. | The payload (`data`) schema, delivery guarantees. | Adopt as callback envelope. |
| Web Push RFC 8030 | `TTL` (required, seconds), `Urgency` (very-low, low, normal, high; default normal), `Topic` (replaces an outstanding message with the same topic on the same subscription; 32 URL-safe chars; messages without a topic are never replaced; the replacement overwrites the old TTL and urgency), delivery receipts via `Prefer: respond-async` and a 202 [5]. Note VAPID (RFC 8292) is application-server identification and adds no message semantics (not re-verified). | Actions and buttons (those live in the Notifications API, not the push protocol). | Borrow the three field names. |
| WHATWG Notifications API | `tag` (same non-empty tag and origin replaces the older notification), `renotify`, `actions` (`action` name plus `title`), `requireInteraction`, `silent`, `timestamp`; `notificationclick` carries the action name; `notificationclose` fires only on user dismissal [6]. A Living Standard, last updated 2026-11-12 [6]. | Scheduling and routing. | Borrow `tag`, `actions`, `silent`. |
| Freedesktop Notifications spec | `Notify(app_name, replaces_id, app_icon, summary, body, actions, hints, expire_timeout)`; `replaces_id` of 0 means new, nonzero replaces atomically; actions are a flat list of (id, label) pairs; `expire_timeout` -1 server decides, 0 never; signals `NotificationClosed(id, reason)` with reasons expired, dismissed, closed by call, undefined, and `ActionInvoked(id, action_key)` [14]. | Scheduling, anything cross-device. | Best model for the *lifecycle* (replace, close with a reason, action callback). |
| Apple UNNotification | Categories bundle actions, `threadIdentifier` groups notifications, a request identifier replaces a pending one. I could not read the Apple page body (JavaScript-rendered), so this is (not re-verified); treat as a model only [15]. | | Model only. |

### Gaps in the standards, found by sceptical reading

- **No standard names the notification lifecycle.** The closest are the Freedesktop signals (`ActionInvoked`, `NotificationClosed` with a reason) [14]. The facade should define its own small event vocabulary: `sent`, `delivered`, `acknowledged` (maps to RFC 9074 `ACKNOWLEDGED`, JSCalendar `acknowledged`), `snoozed`, `completed`, `dismissed`, `retracted`, `expired`. Use CloudEvents `type` values for them, reverse-DNS prefixed as the spec recommends [4].
- **Snooze has two valid encodings.** iCalendar RFC 9074 represents a snooze as a new alarm related to the original with `RELTYPE=SNOOZE` [3]. JSCalendar Alert has `acknowledged` but, in the part of RFC 8984 I read, no explicit snooze relation; its `relatedTo` is defined for objects with relation keys `first`, `next`, `child`, `parent` [2]. Recommendation: store a snooze as a new `AbsoluteTrigger` alert on the loop plus a `snoozedFrom` pointer to the original alert id, serialised to RFC 9074 on export. This is our own small extension; mark it as such.
- **`progress` in JSCalendar Task** has values `needs-action`, `in-process`, `completed`, `failed`, `cancelled` plus vendor values [2]. That is the loop status enum to use. The RFC 5545 VTODO `STATUS` list (NEEDS-ACTION, COMPLETED, IN-PROCESS, CANCELLED) is from memory (not re-verified; the fetch truncated before section 3.8.1.11).
- **No "retract" in any calendar standard.** A retraction is a delete (CalDAV DELETE, which RFC 6578 reports as a 404 member [11]) or `STATUS:CANCELLED`. In Web Push, a retract is a replace with the same `Topic`; in ntfy it is `DELETE /topic/sequence_id` [16]; in Freedesktop it is `CloseNotification`. The facade's `retract` verb must be a capability each plugin maps differently.
- **ntfy specifics (verified from the publish docs):** replacing a scheduled message uses the same sequence id; cancelling is `DELETE /<topic>/<sequence_id>`; scheduling accepts timestamps, durations and natural language, with a minimum delay of 10 seconds and a maximum of 3 days; up to three actions of type `view`, `broadcast` (Android only), `http` (default POST) and `copy`, with `clear=true` to dismiss after the action; priorities 1 to 5 [16]. Two consequences: ntfy `http` actions are the only way to get a Done callback without a custom app, so the facade needs an HTTP endpoint that receives them, and the 3-day scheduling cap means the facade, not ntfy, must hold long-dated schedules. I did not read the section on updating after delivery (truncated), so how a delivered message is updated is (not re-verified).

## 2. Routing-rule formats in the wild

### Alertmanager (Prometheus), the model to follow

A tree of routes. Every alert enters at the root (no matchers); children are tried in order; "if `continue` is set to false, it stops after the first matching child"; with `continue: true` evaluation proceeds to later siblings. If no child matches, the node itself handles the alert. Fields: `receiver`, `group_by`, `matchers`, `continue` (default false, not inherited), `group_wait`, `group_interval`, `repeat_interval`, `mute_time_intervals`, `active_time_intervals` (neither inherited; not allowed on the root), `routes`. Inhibit rules have `source_matchers`, `target_matchers` and `equal`. Time intervals are named and have `times` (HH:MM, start inclusive, end exclusive), `weekdays` (ranges like `monday:friday`), `days_of_month`, `months`, `years` and an IANA `location` (default UTC) [7].

```yaml
route:
  receiver: default
  routes:
    - receiver: db-pager
      matchers: ['service=~"mysql|cassandra"']
    - receiver: dev-pager
      matchers: ['service="inhouse"']
      mute_time_intervals: [offhours]
      continue: true
    - receiver: oncall-pager
      matchers: ['service="inhouse"']
      active_time_intervals: [offhours]
```

Note the idiom: a quiet-hours *swap* is expressed as two sibling routes, one muted and one active in the same interval. Mute means "route but do not send", so mute does not fall through to another receiver; that is why the swap needs the `continue`.

### Grafana notification policies

Same tree, same matcher operators (`=`, `!=`, `=~`, `!~`, ANDed), "Only the deepest matching policy handles the alert", stop after first match unless "Continue matching siblings" is set, child policies inherit contact point and timing options from the parent [8]. (The fetched page did not cover mute timings; not re-verified.)

### PagerDuty Event Orchestration

Three layers: global rules (run first, any action except routing), routing rules (one per service plus a catch-all that by default creates a suppressed alert), service rules. Within a rule set the first matching rule wins; for repeated actions the last evaluated wins. Actions include suppress, set priority, override escalation policy, set severity, webhooks [17]. Escalation here is an *escalation policy* referenced by name, not part of the rule.

### Courier

A request carries a `routing` object. The page shows `{"method": "single", "channels": ["email"]}`; `single` sends on the first channel that works and `all` sends on every channel (the page I read did not define `all`; that meaning comes from the linked docs, not re-verified). Provider failures trigger a fallback to the next provider [9].

### Novu and Knock (preferences, not routing)

Novu: a workflow is a list of steps, each a channel step (email, in-app, SMS, push, chat) with its own template; a step runs only if the subscriber has the contact field or credentials; subscribers can opt out per channel; "critical" workflows ignore preferences; delay and digest are steps [18]. Knock: a `PreferenceSet` is a JSON object saying which channels, categories or workflows a user has opted out of; the engine evaluates it before sending [19]. I could not read Knock's schema (the page did not include it), so its field names are (not re-verified). Both are *recipient opt-out* models for many recipients. We have one recipient, so the useful idea to take is only Novu's "critical overrides preferences".

### Recommended minimal rule format

Take Alertmanager's tree, drop grouping and repeat timers (not needed for single-owner loops), and add three things Alertmanager lacks: `fallback`, `escalate_after` and `retract`-awareness.

```yaml
route:                        # root matches every loop
  channels: [ntfy]            # default projection
  routes:
    - matchers: ['urgency="critical"']
      channels: [ntfy, slack] # fan-out is just a list
      continue: false
    - matchers: ['kind="reminder"', 'project=~"home|health"']
      channels: [apple_reminders]
      continue: true          # also fall to the next sibling
    - matchers: ['kind="meeting"']
      channels: [google_calendar]
      active_time_intervals: [work_hours]
      fallback: [ntfy]        # used when the channel is down or inactive
    - matchers: ['urgency!="critical"']
      channels: [ntfy]
      mute_time_intervals: [night]   # deferred to next active time, not dropped
      escalate_after: 2h             # if not acknowledged, re-project on `escalate_to`
      escalate_to: [slack]
time_intervals:
  - name: night
    time_intervals: [{times: [{start_time: "22:00", end_time: "07:00"}], location: Europe/Paris}]
inhibit_rules:
  - source_matchers: ['kind="incident"']
    target_matchers: ['kind="reminder"']
    equal: [project]
```

Design decisions with reasons:
- **First match by default, `continue` opt-in**, because both Alertmanager and Grafana made that choice and users already know it [7][8].
- **Fan-out is a list inside one route**, plus `continue` across routes. Two mechanisms are enough; Courier's `method: all|single` can be spelled `channels` (all) and `fallback` (ordered alternatives).
- **Quiet hours: define the semantics explicitly.** Alertmanager's mute drops the notification for that route during the interval (the alert is re-sent later by the repeat timer) [7]. For one-shot loops a drop is a loss, so our `mute_time_intervals` should mean *defer to the next instant outside the interval*, with critical urgency bypassing (Novu's "critical" idea [18]). This deviation from the Alertmanager meaning must be documented; reuse the interval syntax unchanged.
- **Escalation is an unacknowledged-timer, not a separate system**: the loop's `acknowledged` (JSCalendar) is the stop condition [2].
- **Evaluate rules as pure data over a flat label map** (`kind`, `project`, `urgency`, plus `local_time` computed at evaluation), as Alertmanager evaluates over labels, so the rules can be tested without any channel.

## 3. Sync and reconciliation semantics

| Mechanism | What the source says | Use in the facade |
|---|---|---|
| Idempotency-Key header | Active Internet-Draft `draft-ietf-httpapi-idempotency-key-header-09`, updated 2026-11-21, intended Standards Track, not an RFC. Opaque unique key (UUID recommended); same key with a different payload is 422; a retry while the first is in flight is 409; fingerprinting optional [10]. | Derive the key deterministically: `loop_id + channel + sequence` for a send, so a retry after a crash never double-notifies. Expose it to plugins whose APIs accept one (Slack and others differ; not verified per channel). |
| CloudEvents `source` + `id` | Producer must make the pair unique per distinct event [4]. | Idempotency of inbound callbacks: record seen `(source, id)` and drop duplicates. |
| RFC 6578 sync tokens | Opaque token; empty token means full listing; deletions reported as 404 members; servers may invalidate tokens and the client falls back to a full resync [11]. | One token per (channel, collection). On invalid token, full resync and diff against the projection records. |
| ETag (CalDAV) | Per-resource version for conditional writes (not re-verified in this session). | Use `If-Match` on updates to Apple/Google calendars; a 412 means re-read and reconcile. |
| iCalendar SEQUENCE / LAST-MODIFIED | In JSCalendar, `sequence` starts at 0, "increases by one for each change" (except participant-only changes), and exists so iTIP can identify which version a message refers to; `updated` is the last-modified time [2]. | `sequence` orders *our* edits to a loop; `updated` is a tie-breaker only (clocks lie). Store the last pushed `sequence` in each projection record. |
| vdirsyncer | A conflict is an item changed on both sides since last sync; default `conflict_resolution` is an error with no change; options are `a wins`, `b wins` or an external command; "never attempts to automatically merge the two versions"; a status directory records state to tell new from deleted [20]. | Whole-item policy is the established norm for CalDAV-class tools. |
| Todoist / Google Tasks | Not fetched in this research. (not re-verified): my recollection is that both are server-authoritative with last-writer-wins on the server. | Do not rely on this; check before implementing those plugins. |
| todoman | Not fetched; it reads local vdir files and relies on vdirsyncer for sync (not re-verified). | |

### Recommended policy

1. **System of record wins for identity and content; channels may change only a small whitelist of fields**: `progress` (Done), `acknowledged`, a snooze (new alert time), and optionally the title. Everything else edited in a channel is ignored and overwritten on the next projection. This turns a general two-way merge problem into a bounded set of *commands*, which also fits what notification channels can express (an action button cannot edit a description).
2. **Channel changes are events, not state diffs.** An inbound Done is a CloudEvent `…loop.completed` handled idempotently, applied to the loop with `progressUpdated` set, then projected outward (retract elsewhere). Only the calendar and reminder plugins, which expose editable state, need state diffing, using sync tokens and ETags.
3. **Conflicts on whitelisted fields: last writer wins by `progressUpdated` / `acknowledged` time, with completion beating non-completion** (a Done is never undone by a stale snooze). Per-field merge for these few fields is trivial because they are independent. For anything outside the whitelist, follow vdirsyncer's norm: no silent merge, surface the conflict. This is our synthesis, not a standard.
4. **Keep a projection record per (loop, channel)**: channel-native id, last pushed `sequence`, last seen channel snapshot hash, sync token. Without it, deletion cannot be told from "never created", which is the exact reason vdirsyncer keeps a status directory [20].

## 4. What to adopt and what to synthesise

| Concern | Adopt | Synthesise |
|---|---|---|
| Loop fields | JSCalendar Task names: `uid`, `title`, `description`, `due`, `start`, `progress`, `progressUpdated`, `priority`, `categories`, `relatedTo`, `sequence`, `updated`, `alerts` [2] | A `kind`, `project` and `urgency` mapping from `priority`/`categories` for the rule labels |
| Interchange | VTODO + VALARM with RFC 9074 for Apple/Google calendar plugins [3] | Snooze pointer in JSON |
| Inbound events | CloudEvents envelope; `type` prefixed reverse-DNS [4] | The event type catalogue |
| Delivery hints | `topic` (replace key), `ttl`, `urgency` (RFC 8030 names) [5], `actions` as `{action, title}` (Notifications API) [6] | Per-plugin capability table |
| Rules | Alertmanager matchers, `continue`, `mute`/`active_time_intervals` syntax, inhibit rules [7] | `fallback`, `escalate_after`, defer-not-drop quiet hours |
| Idempotency | Idempotency-Key semantics [10]; `source`+`id` [4] | Deterministic key derivation |
| Sync | Sync-token pattern [11]; ETag conditional writes | Whitelisted-field policy, projection record |

## Unverified or limited items

- RFC 4791, RFC 6638, RFC 7986 and RFC 8292 were not fetched; statements about them are from prior knowledge.
- The RFC 5545 text was truncated before VTODO STATUS, VALARM ACTION and SEQUENCE; statements about them are from prior knowledge.
- Apple's UNNotification page did not render; the category, thread and replace semantics are unverified here.
- Knock preference schema, Courier `all` semantics, Grafana mute timings, and Todoist / Google Tasks / todoman conflict behaviour were not confirmed from primary sources.
- JMAP Tasks has no draft newer than March 2023 that I could find; this is an absence of evidence only.

## References

1. [RFC 5545: Internet Calendaring and Scheduling Core Object Specification (iCalendar)](https://www.rfc-editor.org/rfc/rfc5545.html)
2. [RFC 8984: JSCalendar](https://www.rfc-editor.org/rfc/rfc8984.html)
3. [RFC 9074: "VALARM" Extensions for iCalendar](https://www.rfc-editor.org/rfc/rfc9074.html)
4. [CloudEvents specification (core spec.md, main branch, "1.0.3-wip")](https://github.com/cloudevents/spec/blob/main/cloudevents/spec.md)
5. [RFC 8030: Generic Event Delivery Using HTTP Push](https://www.rfc-editor.org/rfc/rfc8030.html)
6. [WHATWG Notifications API Living Standard](https://notifications.spec.whatwg.org/)
7. [Prometheus Alertmanager configuration](https://prometheus.io/docs/alerting/latest/configuration/)
8. [Grafana notification policies](https://grafana.com/docs/grafana/latest/alerting/fundamentals/notifications/notification-policies/)
9. [Courier routing documentation](https://www.courier.com/docs/platform/sending/routing)
10. [IETF draft: The Idempotency-Key HTTP Header Field (httpapi, -09)](https://datatracker.ietf.org/doc/draft-ietf-httpapi-idempotency-key-header/)
11. [RFC 6578: Collection Synchronization for WebDAV](https://www.rfc-editor.org/rfc/rfc6578.html)
12. [IETF draft: JMAP for Calendars (datatracker)](https://datatracker.ietf.org/doc/draft-ietf-jmap-calendars/)
13. [IETF draft: JMAP for Tasks (-06, March 2023)](https://datatracker.ietf.org/doc/html/draft-ietf-jmap-tasks)
14. [Desktop Notifications Specification (freedesktop.org), protocol](http://specifications.freedesktop.org/notification/latest/protocol.html)
15. [Apple: UNNotificationCategory](https://developer.apple.com/documentation/usernotifications/unnotificationcategory)
16. [ntfy: publishing](https://docs.ntfy.sh/publish/)
17. [PagerDuty: Event Orchestration](https://docs.pagerduty.com/ai-automation/aiops/event-orchestration)
18. [Novu: workflows](https://docs.novu.co/platform/concepts/workflows)
19. [Knock: preferences](https://docs.knock.app/concepts/preferences)
20. [vdirsyncer configuration](https://vdirsyncer.pimutils.org/en/stable/config.html)
