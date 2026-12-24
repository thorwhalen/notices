"""Google Calendar channel: a notice becomes an event with a popup reminder at its start.

Setup for one person:

1. In Google Cloud Console create a project and enable the *Google Calendar API*.
2. Configure the OAuth consent screen, then **publish it** (status "In production"). In
   "Testing" status Google expires refresh tokens after 7 days. An unverified production
   app only shows a warning screen, which is fine for yourself.
3. Create an OAuth client of type *Desktop app*; keep its client id and secret.
4. Run :func:`authorize` once (it opens a browser and listens on a loopback port) and store
   the refresh token it returns, e.g. in the macOS Keychain.
5. Point the settings at them: ``client_id``, ``client_secret``, ``refresh_token`` are secret
   references (defaults ``env:GOOGLE_CLIENT_ID``, ``env:GOOGLE_CLIENT_SECRET``,
   ``env:GOOGLE_REFRESH_TOKEN``).

Settings: ``calendar`` (default ``primary``), the three secret references,
``links_in_description`` (default ``False``), ``opener`` (test seam), ``clock`` (test seam).

Why action links stay out of the description by default: calendar and mail scanners may
prefetch any link in an event, and a prefetched "Done" link would fire the Done. Set
``links_in_description=True`` only if you accept that. Without links, the event has no
buttons; ``readback`` reports a deleted event as ``dismissed``.

The handle is the Google event id. The notice id is kept in the description
(``notices:<id>``) and in ``extendedProperties.private.notices_id``.
"""

from __future__ import annotations

import json
import secrets as _stdlib_secrets
import threading
import time
import urllib.parse
import webbrowser
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any, Callable, Iterable

from notices import secrets
from notices.channels.base import Channel, CopyGone, LinkMaker, http, no_links
from notices.model import Capabilities, Event, Notice, Receipt, now_utc

API = "https://www.googleapis.com/calendar/v3/calendars/"
TOKEN_URL = "https://oauth2.googleapis.com/token"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
SCOPE = "https://www.googleapis.com/auth/calendar.events"
DFLT_CALENDAR = "primary"
DFLT_DURATION_MIN = 15
POPUP_MINUTES_BEFORE = 0
TOKEN_SKEW_S = 60  # refresh this long before the token really expires
AUTH_TIMEOUT_S = 300
GONE_STATUSES = (404, 410)
#: Where a copy keeps the id of its calendar, in ``Receipt.raw``.
CALENDAR = "calendar"
GONE_SUFFIX = ":gone"
REMINDERS = {
    "useDefault": False,
    "overrides": [{"method": "popup", "minutes": POPUP_MINUTES_BEFORE}],
}


def _is_gone(error: Exception) -> bool:
    return getattr(error, "status", None) in GONE_STATUSES


class GoogleCalendarChannel(Channel):
    """Creates, moves and deletes Google Calendar events; reads back deletions."""

    plugin = "google_calendar"
    real = True
    capabilities = Capabilities(
        features=frozenset(
            {
                "schedule",
                "update",
                "retract",
                "reliable_retract",
                "due",
                "lists",
                "readback",
            }
        ),
        horizon=None,
        exposure="private",
    )

    def __init__(self, name: str | None = None, **settings: Any):
        super().__init__(name, **settings)
        self._access: tuple[str, float] | None = None  # (token, expires_at)

    # --- auth and transport ------------------------------------------------------------
    def _now(self) -> float:
        return (self.settings.get("clock") or time.time)()

    def _secret(self, key: str, env: str, what: str) -> str:
        return secrets.resolve(self.settings.get(key, f"env:{env}"), what=what)

    def _access_token(self) -> str:
        """An access token from the refresh token, cached until shortly before expiry."""
        if self._access and self._access[1] > self._now():
            return self._access[0]
        form = urllib.parse.urlencode(
            {
                "client_id": self._secret(
                    "client_id", "GOOGLE_CLIENT_ID", "Google client id"
                ),
                "client_secret": self._secret(
                    "client_secret", "GOOGLE_CLIENT_SECRET", "Google client secret"
                ),
                "refresh_token": self._secret(
                    "refresh_token", "GOOGLE_REFRESH_TOKEN", "Google refresh token"
                ),
                "grant_type": "refresh_token",
            }
        ).encode()
        _, body = http(
            "POST",
            TOKEN_URL,
            data=form,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            opener=self.settings.get("opener"),
        )
        got = json.loads(body)
        self._access = (
            got["access_token"],
            self._now() + int(got.get("expires_in", 3600)) - TOKEN_SKEW_S,
        )
        return self._access[0]

    @property
    def _calendar(self) -> str:
        return self.settings.get("calendar", DFLT_CALENDAR)

    def _event_url(self, receipt: Receipt) -> str:
        """Where a copy is: in the calendar it was made in, whatever the setting says now."""
        return self._events_url(receipt.handle, receipt.raw.get(CALENDAR))

    def _events_url(
        self, event_id: str | None = None, calendar: str | None = None
    ) -> str:
        cal = urllib.parse.quote(calendar or self._calendar, safe="")
        url = f"{API}{cal}/events"
        return (
            url
            if event_id is None
            else f"{url}/{urllib.parse.quote(event_id, safe='')}"
        )

    def _call(self, method: str, url: str, body: dict | None = None) -> dict[str, Any]:
        _, raw = http(
            method,
            url,
            data=None if body is None else json.dumps(body).encode(),
            headers={
                "Authorization": f"Bearer {self._access_token()}",
                "Content-Type": "application/json; charset=utf-8",
            },
            opener=self.settings.get("opener"),
        )
        return json.loads(raw) if raw.strip() else {}

    # --- rendering ---------------------------------------------------------------------
    def _body(
        self, notice: Notice, at: datetime | None, links: LinkMaker
    ) -> tuple[dict, list[str]]:
        start = at or notice.at or notice.due or now_utc()
        end = start + timedelta(minutes=notice.duration_min or DFLT_DURATION_MIN)
        notes: list[str] = []
        parts = [notice.description] if notice.description else []
        if self.settings.get("links_in_description", False):
            buttons, notes = self.action_buttons(notice, links)
            parts += [f"{action.label}: {url}" for action, url in buttons]
        elif notice.actions:
            notes.append(
                "actions not shown: google_calendar keeps links out of the event"
            )
        parts.append(f"notices:{notice.id}")
        body: dict[str, Any] = {
            "summary": notice.title,
            "description": "\n\n".join(parts),
            "start": {"dateTime": start.isoformat()},
            "end": {"dateTime": end.isoformat()},
            "reminders": REMINDERS,
            "extendedProperties": {"private": {"notices_id": notice.id}},
        }
        if notice.url:
            body["source"] = {"title": notice.title, "url": notice.url}
        return body, notes

    # --- operations --------------------------------------------------------------------
    def send(self, notice: Notice, *, at=None, links: LinkMaker = no_links) -> Receipt:
        body, notes = self._body(notice, at, links)
        got = self._call("POST", self._events_url(), body)
        raw = {**got, CALENDAR: self._calendar}
        return self.receipt(notice, handle=got["id"], notes=notes, raw=raw)

    def update(
        self, receipt: Receipt, notice: Notice, *, at=None, links: LinkMaker = no_links
    ) -> Receipt:
        body, notes = self._body(notice, at, links)
        try:
            got = self._call("PATCH", self._event_url(receipt), body)
        except RuntimeError as e:
            # not found, for a copy of an older release: it may be in another calendar
            if not _is_gone(e) or (CALENDAR not in receipt.raw and e.status != 410):
                raise
            raise CopyGone("the event was deleted") from e
        if got.get("status") == "cancelled":  # a deleted event can still be changed
            raise CopyGone("the event was deleted")
        kept = {k: v for k, v in receipt.raw.items() if k == CALENDAR}
        raw = {**got, **kept}
        return self.receipt(notice, handle=receipt.handle, notes=notes, raw=raw)

    def retract(self, receipt: Receipt, *, reason: str = "done") -> Receipt:
        try:
            self._call("DELETE", self._event_url(receipt))
        except RuntimeError as e:
            if not _is_gone(e):
                raise
        return receipt

    def poll(self, receipts: Iterable[Receipt]) -> Iterable[Event]:
        """A ``dismissed`` event for each copy the person deleted from their calendar."""
        for r in receipts:
            if not r.handle:
                continue
            try:
                got = self._call("GET", self._event_url(r))
            except RuntimeError as e:
                if not _is_gone(e):
                    raise
                got = {"status": "cancelled"}
            if got.get("status") == "cancelled":
                yield Event(
                    id=f"{r.handle}{GONE_SUFFIX}",
                    source=f"notices/{self.name}",
                    type="dismissed",
                    subject=r.notice_id,
                    time=now_utc().isoformat(),
                )

    def check(self) -> dict[str, Any]:
        missing = []
        for key, env in (
            ("client_id", "GOOGLE_CLIENT_ID"),
            ("client_secret", "GOOGLE_CLIENT_SECRET"),
            ("refresh_token", "GOOGLE_REFRESH_TOKEN"),
        ):
            if (
                secrets.resolve(self.settings.get(key, f"env:{env}"), required=False)
                is None
            ):
                missing.append(key)
        if missing:
            return {
                "ok": False,
                "detail": f"missing: {', '.join(missing)} (run notices.channels.google_calendar.authorize)",
            }
        return {"ok": True, "detail": "credentials found (not tested against Google)"}


# --- one-time authorization (installed-app loopback flow) -----------------------------------
def build_auth_url(client_id: str, redirect_uri: str, state: str) -> str:
    """The consent URL; ``access_type=offline`` and ``prompt=consent`` ensure a refresh token."""
    query = urllib.parse.urlencode(
        {
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": SCOPE,
            "access_type": "offline",
            "prompt": "consent",
            "state": state,
        }
    )
    return f"{AUTH_URL}?{query}"


def exchange_code(
    client_id: str,
    client_secret: str,
    code: str,
    redirect_uri: str,
    *,
    opener: Callable | None = None,
) -> str:
    """Trade the authorization code for tokens; return the refresh token."""
    form = urllib.parse.urlencode(
        {
            "client_id": client_id,
            "client_secret": client_secret,
            "code": code,
            "redirect_uri": redirect_uri,
            "grant_type": "authorization_code",
        }
    ).encode()
    _, body = http(
        "POST",
        TOKEN_URL,
        data=form,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        opener=opener,
    )
    refresh = json.loads(body).get("refresh_token")
    if not refresh:
        raise RuntimeError(
            "google returned no refresh_token (revoke the app's access and retry)"
        )
    return refresh


def _loopback_server(port: int) -> tuple[HTTPServer, dict[str, str]]:
    """A one-shot HTTP server on 127.0.0.1 that records the redirect's query parameters."""
    got: dict[str, str] = {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            got.update(
                {
                    k: v[0]
                    for k, v in urllib.parse.parse_qs(
                        urllib.parse.urlparse(self.path).query
                    ).items()
                }
            )
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"Authorized. You can close this tab.")

        def log_message(self, *args):  # silence request logging
            pass

    return HTTPServer(("127.0.0.1", port), Handler), got


def authorize(
    client_id: str,
    client_secret: str,
    *,
    port: int = 0,
    open_browser: bool = True,
    timeout: float = AUTH_TIMEOUT_S,
    opener: Callable | None = None,
    on_url: Callable[[str], None] | None = None,
) -> str:
    """Run the installed-app OAuth flow once and return the refresh token.

    Listens on ``127.0.0.1:<port>`` (``0``: any free port) for Google's redirect. The URL to
    visit goes to the browser when ``open_browser`` and to ``on_url`` if given (so a caller
    can print it). The token is returned, never printed: store it (e.g. in the Keychain).
    """
    server, got = _loopback_server(port)
    server.timeout = timeout
    redirect_uri = f"http://127.0.0.1:{server.server_address[1]}"
    state = _stdlib_secrets.token_urlsafe(16)
    url = build_auth_url(client_id, redirect_uri, state)
    try:
        if on_url:
            on_url(url)
        if open_browser:
            threading.Thread(target=webbrowser.open, args=(url,), daemon=True).start()
        server.handle_request()
    finally:
        server.server_close()
    if got.get("state") != state or "code" not in got:
        raise RuntimeError(
            f"authorization failed: {got.get('error', 'no code received (timed out?)')}"
        )
    return exchange_code(
        client_id, client_secret, got["code"], redirect_uri, opener=opener
    )
