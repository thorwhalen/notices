# notices.claude_code

Claude Code’s `Notification` hook as a sensor: its payload becomes a notice.

The runtime reports one kind of event with no importance, so the routing decides: the
payload’s `notification_type` becomes the notice’s `kind` (`permission-prompt`,
`idle-prompt`), which `[[tiers]]` and `[[routes]]` match on. One id per session and
kind, and each report is a new event however alike it reads: it replaces the copy before it.

In the runtime’s settings, with its own terminal notification turned off:

```default
{"hooks": {"Notification": [{"hooks": [{"type": "command", "command": "notices hook"}]}]}}
```

### Module Attributes

| [`BLOCKING`](#notices.claude_code.BLOCKING)   | only these are sent with a reply button and high urgency.   |
|-------------------------------------------------------------|-------------------------------------------------------------|

### Functions

| [`notice_from_hook`](#notices.claude_code.notice_from_hook)(payload)   | The notice for a `Notification` hook payload; None for any other event.   |
|------------------------------------------------------------------------------|---------------------------------------------------------------------------|

### notices.claude_code.BLOCKING *= ('permission-prompt', 'elicitation-dialog')*

only these are sent with a reply button and high urgency.

* **Type:**
  What a blocked session waits for

### notices.claude_code.notice_from_hook(payload)

The notice for a `Notification` hook payload; None for any other event.

```pycon
>>> n = notice_from_hook({"hook_event_name": "Notification", "session_id": "s1",
...     "notification_type": "permission_prompt", "message": "Allow Bash?", "cwd": "/a/app"})
>>> n.id, n.kind, n.project, n.urgency
('claude-code:s1:permission-prompt', 'permission-prompt', 'app', 'high')
>>> notice_from_hook({"hook_event_name": "Stop"}) is None
True
```

* **Return type:**
  [`Notice`](notices.model.html.md#notices.model.Notice) | [`None`](https://docs.python.org/3/builtins/constants.html#None)
