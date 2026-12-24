"""Apple Reminders channel (macOS, through AppleScript; iCloud carries it to the phone).

A notice becomes a reminder in one list (setting ``list``, default ``"notices"``, created
if missing). The device fires the alarm, so there is no scheduling horizon. The reminder's
body holds the text, the url and, last, ``notices:<notice id>``; an address in the body is
what the app shows as something to tap (its own URL field cannot be written by a script).
:meth:`AppleRemindersChannel.amend` changes the words alone, so nothing rings again. The native checkbox is Done, and
:meth:`AppleRemindersChannel.poll` reads completion back in ONE osascript call (Reminders
scripting is slow, so reads are batched over the whole list).

The first use triggers the macOS Automation prompt ("<terminal> wants to control
Reminders"); :meth:`check` is the call that surfaces it.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Callable, Iterable

from notices.channels import base
from notices.channels._osascript import (
    access_problem,
    CHECK_TIMEOUT_S,
    FIELD_SEP,
    date_lines,
    hint_for,
    is_gone,
    may_automate,
    on_macos,
    osascript,
    quote,
)
from notices.channels.base import Channel, CopyGone, no_links
from notices.model import Capabilities, Event, Notice, Receipt, now_utc

#: The app this channel controls, as macOS names it.
APP_ID = "com.apple.reminders"
DFLT_LIST = "notices"
ID_PREFIX = "notices:"

#: Reminders AppleScript priority: 0 none, 1 high, 5 medium, 9 low.
URGENCY_MAP = {"urgent": 1, "high": 1, "normal": 5, "low": 9, "min": 9}

#: Retract reasons that mean "finished" (mark completed) rather than "withdrawn" (delete).
COMPLETING_REASONS = frozenset({"done"})


class AppleRemindersChannel(Channel):
    """Reminders list on this Mac. Settings: ``list``. ``run`` is the test seam."""

    plugin = "apple_reminders"
    real = True
    capabilities = Capabilities(
        features=frozenset(
            {
                "schedule",
                "update",
                "retract",
                "reliable_retract",
                "due",
                "urgency",
                "lists",
                "readback",
                "amend",
            }
        ),
        exposure="private",
    )

    def __init__(
        self, name: str | None = None, *, run: Callable = base.run, **settings: Any
    ):
        super().__init__(name, **settings)
        self._run = run

    @property
    def list_name(self) -> str:
        return str(self.settings.get("list") or DFLT_LIST)

    def access_problem(self, error: Exception) -> str | None:
        return access_problem(error)

    def access_granted(self) -> bool | None:
        # A substituted ``run`` is not this Mac: what macOS says does not apply to it.
        return may_automate(APP_ID) if self._run is base.run else None

    def _osa(self, script: str, *, timeout: float | None = None) -> str:
        kw = {} if timeout is None else {"timeout": timeout}
        return osascript(script, run=self._run, **kw)

    # --- operations ----------------------------------------------------------------
    def send(self, notice: Notice, *, at=None, links=no_links) -> Receipt:
        handle = self._osa(send_script(notice, at=at, list_name=self._list_for(notice)))
        return self.receipt(notice, handle=handle, notes=_notes(notice))

    def update(
        self, receipt: Receipt, notice: Notice, *, at=None, links=no_links
    ) -> Receipt:
        try:
            self._osa(update_script(receipt.handle, notice, at=at))
        except RuntimeError as e:
            if not is_gone(e):
                raise
            raise CopyGone("the reminder was deleted") from e
        return self.receipt(notice, handle=receipt.handle, notes=_notes(notice))

    def find(self, notice: Notice) -> str | None:
        return self._osa(find_script(notice.id, list_name=self.list_name)) or None

    def _find_ticked(self, notice: Notice, since: datetime) -> str | None:
        script = find_script(notice.id, list_name=self.list_name, ticked_since=since)
        return self._osa(script) or None

    def amend(self, receipt: Receipt, notice: Notice) -> Receipt:
        self._osa(amend_script(receipt.handle, notice))
        return receipt

    def retract(self, receipt: Receipt, *, reason: str = "done") -> Receipt:
        script = retract_script(receipt.handle, complete=reason in COMPLETING_REASONS)
        try:
            self._osa(script)
        except RuntimeError as e:
            if not is_gone(e):
                raise
        return receipt

    def poll(self, receipts: Iterable[Receipt]) -> Iterable[Event]:
        receipts = [r for r in receipts if r.handle]
        if not receipts:
            return []
        out = self._osa(poll_script(self.list_name))
        return events_from_poll(
            out, receipts, source=f"apple_reminders:{self.list_name}"
        )

    def check(self) -> dict[str, Any]:
        if not on_macos():
            return {"ok": False, "detail": "not macOS"}
        try:
            n = self._osa(
                timeout=CHECK_TIMEOUT_S,
                script='tell application "Reminders" to return count of lists',
            )
        except Exception as e:  # noqa: BLE001 - check never raises
            return {"ok": False, "detail": hint_for(e)}
        return {
            "ok": True,
            "detail": f"Reminders readable ({n} lists); list {self.list_name!r} is created on first send. "
            "The first run may show a macOS Automation permission prompt.",
        }

    def _list_for(self, notice: Notice) -> str:
        # One channel, one list: a notice for another list goes to another channel
        # (routing picks it), so poll and retract always look in the right place.
        return self.list_name


# --- script builders (pure: tested without osascript) --------------------------------
def body_text(notice: Notice) -> str:
    """Description, then the url (unless the description has it), then the final
    ``notices:<id>`` line."""
    lines = [notice.description] if notice.description else []
    if notice.url and notice.url not in notice.description.split():
        lines.append(notice.url)
    lines.append(f"{ID_PREFIX}{notice.id}")
    return "\n".join(lines)


def _properties(notice: Notice) -> str:
    priority = URGENCY_MAP[notice.urgency]
    return f"name:{quote(notice.title)}, body:{quote(body_text(notice))}, priority:{priority}"


def _date_setters(notice: Notice, at) -> tuple[list[str], list[str]]:
    """(preamble lines building dates, ``set ... of r`` lines) for remind-me and due."""
    pre, sets = [], []
    remind = at or notice.at
    due = notice.due or remind
    for var, prop, when in (
        ("remindD", "remind me date", remind),
        ("dueD", "due date", due),
    ):
        if when is not None:
            pre.append(date_lines(var, when))
            sets.append(f"set {prop} of r to {var}")
        else:
            sets.append(f"set {prop} of r to missing value")
    return pre, sets


def send_script(notice: Notice, *, at=None, list_name: str = DFLT_LIST) -> str:
    pre, sets = _date_setters(notice, at)
    # a new reminder starts with no dates, so only the ones that exist are set
    sets = [s for s in sets if "missing value" not in s]
    return "\n".join(
        [
            *pre,
            'tell application "Reminders"',
            f"  set ln to {quote(list_name)}",
            "  if not (exists list ln) then make new list with properties {name:ln}",
            f"  set r to make new reminder at end of reminders of list ln with properties {{{_properties(notice)}}}",
            *[f"  {s}" for s in sets],
            "  return id of r",
            "end tell",
        ]
    )


def update_script(handle: str | None, notice: Notice, *, at=None) -> str:
    pre, sets = _date_setters(notice, at)
    return "\n".join(
        [
            *pre,
            'tell application "Reminders"',
            f"  set r to reminder id {quote(handle)}",
            f"  set name of r to {quote(notice.title)}",
            f"  set body of r to {quote(body_text(notice))}",
            f"  set priority of r to {URGENCY_MAP[notice.urgency]}",
            "  set completed of r to false",  # a changed notice is open again
            *[f"  {s}" for s in sets],
            "  return id of r",
            "end tell",
        ]
    )


def find_script(
    notice_id: str,
    *,
    list_name: str = DFLT_LIST,
    ticked_since: datetime | None = None,
) -> str:
    """The id of the open reminder whose body ends with this notice's line, or nothing; with
    ``ticked_since``, of the completed one made from that time on: an older one is from an
    earlier sending of the same id."""
    line = quote(f"{ID_PREFIX}{notice_id}")
    which = f"completed is false and body ends with {line}"
    if ticked_since:
        which = (
            f"completed is true and body ends with {line} and creation date ≥ sinceD"
        )
    return "\n".join(
        [
            *([date_lines("sinceD", ticked_since)] if ticked_since else []),
            'tell application "Reminders"',
            f"  set ln to {quote(list_name)}",
            '  if not (exists list ln) then return ""',
            f"  set found to id of (reminders of list ln whose {which})",
            '  if found is {} then return ""',
            "  return item 1 of found",
            "end tell",
        ]
    )


def amend_script(handle: str | None, notice: Notice) -> str:
    """Set the title and the body, and nothing else: no date, no priority, no done mark."""
    return "\n".join(
        [
            'tell application "Reminders"',
            f"  set r to reminder id {quote(handle)}",
            f"  set name of r to {quote(notice.title)}",
            f"  set body of r to {quote(body_text(notice))}",
            "  return id of r",
            "end tell",
        ]
    )


def retract_script(handle: str | None, *, complete: bool) -> str:
    action = "set completed of r to true" if complete else "delete r"
    return "\n".join(
        [
            'tell application "Reminders"',
            f"  set r to reminder id {quote(handle)}",
            f"  {action}",
            "end tell",
            'return "ok"',
        ]
    )


def poll_script(list_name: str) -> str:
    """One call: ``id<TAB>completed`` per reminder in the list (bulk property fetch)."""
    return "\n".join(
        [
            'tell application "Reminders"',
            f"  set ln to {quote(list_name)}",
            '  if not (exists list ln) then return ""',
            "  set ids to id of reminders of list ln",
            "  set cs to completed of reminders of list ln",
            "end tell",
            'set out to ""',
            "repeat with i from 1 to count of ids",
            f'  set out to out & (item i of ids) & "{FIELD_SEP}" & (item i of cs) & linefeed',
            "end repeat",
            "return out",
        ]
    )


def events_from_poll(
    output: str, receipts: Iterable[Receipt], *, source: str
) -> list[Event]:
    """Events for receipts whose reminder is completed (``done``) or gone (``dismissed``)."""
    state: dict[str, bool] = {}
    for line in output.splitlines():
        rid, _, completed = line.partition(FIELD_SEP)
        if rid:
            state[rid.strip()] = completed.strip().lower() == "true"
    now, events = now_utc().isoformat(), []
    for receipt in receipts:
        if receipt.handle not in state:
            kind, suffix = "dismissed", "missing"
        elif state[receipt.handle]:
            kind, suffix = "done", "completed"
        else:
            continue
        events.append(
            Event(
                id=f"{receipt.handle}:{suffix}",
                source=source,
                type=kind,
                subject=receipt.notice_id,
                time=now,
            )
        )
    return events


def _notes(notice: Notice) -> list[str]:
    snoozes = [a for a in notice.actions if a.kind == "snooze"]
    others = [a for a in notice.actions if a.kind not in ("done", "snooze", "view")]
    notes = []
    if snoozes:
        notes.append(
            "snooze actions dropped: Reminders has no buttons (use the app's own snooze)"
        )
    if others:
        notes.append(f"{len(others)} action(s) dropped: Reminders has no buttons")
    return notes
