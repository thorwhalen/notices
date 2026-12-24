"""Apple Calendar channel (macOS, through AppleScript; iCloud carries it to the phone).

A notice becomes an event in one calendar (setting ``calendar``, default ``"notices"``,
created if missing): summary is the title, it starts at ``at`` (else ``due``, else now)
and lasts ``notice.duration_min`` minutes, with one display alarm at the start. The
description ends with ``notices:<notice id>``; the handle is the event ``uid``. A calendar
has no completion state, so there is no read-back in v1.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta
from typing import Any, Callable

from notices.channels import base
from notices.channels._osascript import (
    access_problem,
    CHECK_TIMEOUT_S,
    date_lines,
    hint_for,
    is_gone,
    may_automate,
    on_macos,
    osascript,
    quote,
)
from notices.channels.base import Channel, CopyGone, no_links
from notices.model import Capabilities, Notice, Receipt, now_utc

#: The app this channel controls, as macOS names it.
APP_ID = "com.apple.iCal"
DFLT_CALENDAR = "notices"
DFLT_DURATION_MIN = 15
ID_PREFIX = "notices:"
#: Where a copy keeps the name of its calendar, in ``Receipt.raw``.
CALENDAR = "calendar"
#: The scripts' own error number for a calendar that is not there.
NO_CALENDAR = 9001
NOT_THERE = "the event is not in calendar {!r} any more"


class AppleCalendarChannel(Channel):
    """Calendar on this Mac. Settings: ``calendar``. ``run`` is the test seam."""

    plugin = "apple_calendar"
    real = True
    capabilities = Capabilities(
        features=frozenset(
            {"schedule", "update", "retract", "reliable_retract", "due", "lists"}
        ),
        exposure="private",
    )

    def __init__(
        self, name: str | None = None, *, run: Callable = base.run, **settings: Any
    ):
        super().__init__(name, **settings)
        self._run = run

    @property
    def calendar_name(self) -> str:
        return str(self.settings.get("calendar") or DFLT_CALENDAR)

    def access_problem(self, error: Exception) -> str | None:
        return access_problem(error)

    def access_granted(self) -> bool | None:
        # A substituted ``run`` is not this Mac: what macOS says does not apply to it.
        return may_automate(APP_ID) if self._run is base.run else None

    def _osa(self, script: str, *, timeout: float | None = None) -> str:
        kw = {} if timeout is None else {"timeout": timeout}
        return osascript(script, run=self._run, **kw)

    def send(self, notice: Notice, *, at=None, links=no_links) -> Receipt:
        handle = self._osa(send_script(notice, at=at, calendar=self.calendar_name))
        return self._receipt(notice, handle, self.calendar_name)

    def _receipt(self, notice: Notice, handle: str | None, calendar: str) -> Receipt:
        raw = {CALENDAR: calendar}
        return self.receipt(notice, handle=handle, notes=_notes(notice), raw=raw)

    def _calendar_of(self, receipt: Receipt) -> str:
        """The calendar a copy was made in, whatever the setting says now."""
        return receipt.raw.get(CALENDAR) or self.calendar_name

    def _on_event(self, receipt: Receipt, script: Callable[[str], str]) -> str:
        """Run ``script(calendar)`` where the copy is, and return that calendar: the one it
        was made in, else the one of the setting (renamed in the app and in the settings)."""
        made_in, now = self._calendar_of(receipt), self.calendar_name
        try:
            self._osa(script(made_in))
            return made_in
        except RuntimeError as e:
            if made_in == now or not _not_found(e):
                raise
            first = e
        try:
            self._osa(script(now))
            return now
        except RuntimeError as e:
            raise (first if _not_found(e) else e)

    def update(
        self, receipt: Receipt, notice: Notice, *, at=None, links=no_links
    ) -> Receipt:
        try:
            calendar = self._on_event(
                receipt,
                lambda c: update_script(receipt.handle, notice, at=at, calendar=c),
            )
        except RuntimeError as e:
            if not is_gone(e) or CALENDAR not in receipt.raw:
                raise
            raise CopyGone(NOT_THERE.format(self._calendar_of(receipt))) from e
        return self._receipt(notice, receipt.handle, calendar)

    def find(self, notice: Notice) -> str | None:
        return self._osa(find_script(notice.id, calendar=self.calendar_name)) or None

    def retract(self, receipt: Receipt, *, reason: str = "done") -> Receipt:
        try:
            self._on_event(
                receipt, lambda c: retract_script(receipt.handle, calendar=c)
            )
        except RuntimeError as e:
            # a copy of an older release does not say its calendar: it may be in another
            if not is_gone(e) or CALENDAR not in receipt.raw:
                raise
            return replace(
                receipt, notes=(NOT_THERE.format(self._calendar_of(receipt)),)
            )
        return receipt

    def check(self) -> dict[str, Any]:
        if not on_macos():
            return {"ok": False, "detail": "not macOS"}
        try:
            n = self._osa(
                timeout=CHECK_TIMEOUT_S,
                script='tell application "Calendar" to return count of calendars',
            )
        except Exception as e:  # noqa: BLE001 - check never raises
            return {"ok": False, "detail": hint_for(e)}
        return {
            "ok": True,
            "detail": f"Calendar readable ({n} calendars); {self.calendar_name!r} is created on first send. "
            "The first run may show a macOS Automation permission prompt.",
        }


def _not_found(error: Exception) -> bool:
    """Whether the event, or the calendar it was looked for in, is not there."""
    return is_gone(error) or f"({NO_CALENDAR})" in str(error)


def times(notice: Notice, *, at=None):
    """``(start, end)``: ``at``, else ``due``, else now; plus the duration."""
    start = at or notice.at or notice.due or now_utc()
    return start, start + timedelta(minutes=notice.duration_min or DFLT_DURATION_MIN)


def description_text(notice: Notice) -> str:
    lines = [notice.description] if notice.description else []
    lines.append(f"{ID_PREFIX}{notice.id}")
    return "\n".join(lines)


def _ensure_calendar(calendar: str) -> list[str]:
    return [
        f"  set cn to {quote(calendar)}",
        "  if not (exists calendar cn) then make new calendar with properties {name:cn}",
    ]


def send_script(notice: Notice, *, at=None, calendar: str = DFLT_CALENDAR) -> str:
    start, end = times(notice, at=at)
    props = f"summary:{quote(notice.title)}, start date:startD, end date:endD, description:{quote(description_text(notice))}"
    if notice.url:
        props += f", url:{quote(notice.url)}"
    return "\n".join(
        [
            date_lines("startD", start),
            date_lines("endD", end),
            'tell application "Calendar"',
            *_ensure_calendar(calendar),
            f"  set e to make new event at end of events of calendar cn with properties {{{props}}}",
            "  tell e to make new display alarm at end of display alarms with properties {trigger interval:0}",
            "  return uid of e",
            "end tell",
        ]
    )


def _find_event(handle: str | None, calendar: str) -> list[str]:
    """The lines that set ``e``. A calendar that is not there is an error of its own: the
    event may be in it still, under another name."""
    missing = f"Calendar has no calendar {quote(calendar)[1:-1]}"
    return [
        f'  if not (exists calendar {quote(calendar)}) then error "{missing}" number {NO_CALENDAR}',
        f"  set e to first event of calendar {quote(calendar)} whose uid is {quote(handle)}",
    ]


def find_script(notice_id: str, *, calendar: str = DFLT_CALENDAR) -> str:
    """The uid of the event whose description ends with this notice's line, or nothing."""
    line = quote(f"{ID_PREFIX}{notice_id}")
    return "\n".join(
        [
            'tell application "Calendar"',
            f"  set cn to {quote(calendar)}",
            '  if not (exists calendar cn) then return ""',
            f"  set found to uid of (events of calendar cn whose description ends with {line})",
            '  if found is {} then return ""',
            "  return last item of found",
            "end tell",
        ]
    )


def update_script(
    handle: str | None, notice: Notice, *, at=None, calendar: str = DFLT_CALENDAR
) -> str:
    start, end = times(notice, at=at)
    return "\n".join(
        [
            date_lines("startD", start),
            date_lines("endD", end),
            'tell application "Calendar"',
            *_find_event(handle, calendar),
            f"  set summary of e to {quote(notice.title)}",
            f"  set description of e to {quote(description_text(notice))}",
            "  set start date of e to startD",
            "  set end date of e to endD",
            f"  set url of e to {quote(notice.url) if notice.url else 'missing value'}",
            "  return uid of e",
            "end tell",
        ]
    )


def retract_script(handle: str | None, *, calendar: str = DFLT_CALENDAR) -> str:
    return "\n".join(
        [
            'tell application "Calendar"',
            *_find_event(handle, calendar),
            "  delete e",
            "end tell",
            'return "ok"',
        ]
    )


def _notes(notice: Notice) -> list[str]:
    if notice.actions:
        return [
            "actions dropped: Calendar has no buttons (the event's alarm is the reminder)"
        ]
    return []
