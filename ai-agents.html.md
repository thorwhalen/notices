# For AI agents

`notices` ships artifacts for coding agents alongside its code. This page lists
them, says where each lives in the repository, and points at the
machine-readable copies of this documentation.

## Skills

Skills are folders holding a `SKILL.md` (the [Agent Skills](https://agentskills.io) format): a description that tells an agent when to use it and a body with the procedure. Install one into your agent with `gh skill` (any host: `--agent claude-code`, `copilot`, `cursor`, `codex`, `gemini`), or use the copy bundled in the wheel.

### `notices`

Send, schedule, update or withdraw a notification or reminder on any channel (ntfy phone push, Apple Reminders, Apple Calendar, a macOS banner, Slack, Google Calendar) through one command, and read back what the person did (Done, Snooze). Use whenever code or an agent needs to tell a person something or remind them at a time: “notify me”, “push to my phone”, “put it in Apple Reminders”, “add it to my calendar”, “send me a Slack DM when”, “remind me at”, “which channel should this go to”, “routing rules for notifications”, “did they tap Done”. Also use before writing any direct ntfy, osascript, Slack webhook or calendar API call: route it through notices instead. Not for conversations with people (email threads, chat replies): that is correspond.

```bash
gh skill install thorwhalen/notices notices --agent claude-code
```

Source: [`skills/notices`](https://github.com/thorwhalen/notices/tree/HEAD/skills/notices).

## Machine-readable documentation

This site publishes the same documentation in forms that fit an agent’s context window:

- [`llms.txt`](https://thorwhalen.github.io/notices/llms.txt): an index of every page with a one-line description ([llms.txt](https://llmstxt.org) format)
- [`notices.md`](https://thorwhalen.github.io/notices/notices.md): the whole documentation as one Markdown file
- `<page>.html.md`: a rendered Markdown twin of every page, advertised from each page’s `<head>` with `<link rel="alternate" type="text/markdown">`
- [`objects.inv`](https://thorwhalen.github.io/notices/objects.inv): the Sphinx inventory: a symbol-to-URL index (`sphobjinv convert plain objects.inv -`)
