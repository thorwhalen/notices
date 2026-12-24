# notices.channels.google_calendar

Google Calendar channel: a notice becomes an event with a popup reminder at its start.

Setup for one person:

1. In Google Cloud Console create a project and enable the *Google Calendar API*.
2. Configure the OAuth consent screen, then **publish it** (status “In production”). In
   “Testing” status Google expires refresh tokens after 7 days. An unverified production
   app only shows a warning screen, which is fine for yourself.
3. Create an OAuth client of type *Desktop app*; keep its client id and secret.
4. Run [`authorize()`](#notices.channels.google_calendar.authorize) once (it opens a browser and listens on a loopback port) and store
   the refresh token it returns, e.g. in the macOS Keychain.
5. Point the settings at them: `client_id`, `client_secret`, `refresh_token` are secret
   references (defaults `env:GOOGLE_CLIENT_ID`, `env:GOOGLE_CLIENT_SECRET`,
   `env:GOOGLE_REFRESH_TOKEN`).

Settings: `calendar` (default `primary`), the three secret references,
`links_in_description` (default `False`), `opener` (test seam), `clock` (test seam).

Why action links stay out of the description by default: calendar and mail scanners may
prefetch any link in an event, and a prefetched “Done” link would fire the Done. Set
`links_in_description=True` only if you accept that. Without links, the event has no
buttons; `readback` reports a deleted event as `dismissed`.

The handle is the Google event id. The notice id is kept in the description
(`notices:<id>`) and in `extendedProperties.private.notices_id`.

### Module Attributes

| [`CALENDAR`](#notices.channels.google_calendar.CALENDAR)   | Where a copy keeps the id of its calendar, in `Receipt.raw`.   |
|-------------------------------------------------------------|----------------------------------------------------------------|

### Functions

| [`authorize`](#notices.channels.google_calendar.authorize)(client_id, client_secret, \*[, ...])   | Run the installed-app OAuth flow once and return the refresh token.                 |
|---------------------------------------------------------------------------------------------------|-------------------------------------------------------------------------------------|
| [`build_auth_url`](#notices.channels.google_calendar.build_auth_url)(client_id, redirect_uri, state)   | The consent URL; `access_type=offline` and `prompt=consent` ensure a refresh token. |
| [`exchange_code`](#notices.channels.google_calendar.exchange_code)(client_id, client_secret, ...)     | Trade the authorization code for tokens; return the refresh token.                  |

### Classes

| [`GoogleCalendarChannel`](#notices.channels.google_calendar.GoogleCalendarChannel)([name])   | Creates, moves and deletes Google Calendar events; reads back deletions.   |
|----------------------------------------------------------------------------------|----------------------------------------------------------------------------|

### notices.channels.google_calendar.CALENDAR *= 'calendar'*

Where a copy keeps the id of its calendar, in `Receipt.raw`.

### *class* notices.channels.google_calendar.GoogleCalendarChannel(name=None, \*\*settings)

Bases: [`Channel`](notices.channels.base.html.md#notices.channels.base.Channel)

Creates, moves and deletes Google Calendar events; reads back deletions.

#### check()

Is this channel set up? `{"ok": bool, "detail": str}`; never sends anything.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

#### poll(receipts)

A `dismissed` event for each copy the person deleted from their calendar.

* **Return type:**
  [`Iterable`](https://docs.python.org/3/library/typing.html#typing.Iterable)[[`Event`](notices.model.html.md#notices.model.Event)]

#### retract(receipt, `*`, reason='done')

Withdraw the copy from the person’s attention (`reason`: done, cancel, replaced).

* **Return type:**
  [`Receipt`](notices.model.html.md#notices.model.Receipt)

#### send(notice, \*, at=None, links=<function no_links>)

Deliver `notice` now, or schedule it for `at` (only if it can schedule).

* **Return type:**
  [`Receipt`](notices.model.html.md#notices.model.Receipt)

#### update(receipt, notice, \*, at=None, links=<function no_links>)

Change the copy `receipt` points at to say `notice`.

* **Return type:**
  [`Receipt`](notices.model.html.md#notices.model.Receipt)

### notices.channels.google_calendar.authorize(client_id, client_secret, `*`, port=0, open_browser=True, timeout=300, opener=None, on_url=None)

Run the installed-app OAuth flow once and return the refresh token.

Listens on `127.0.0.1:<port>` (`0`: any free port) for Google’s redirect. The URL to
visit goes to the browser when `open_browser` and to `on_url` if given (so a caller
can print it). The token is returned, never printed: store it (e.g. in the Keychain).

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### notices.channels.google_calendar.build_auth_url(client_id, redirect_uri, state)

The consent URL; `access_type=offline` and `prompt=consent` ensure a refresh token.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### notices.channels.google_calendar.exchange_code(client_id, client_secret, code, redirect_uri, `*`, opener=None)

Trade the authorization code for tokens; return the refresh token.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)
