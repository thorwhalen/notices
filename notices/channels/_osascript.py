"""Shared helpers for the Apple channels: run AppleScript, quote strings, build dates.

Three things every script here needs, kept in one place so each is right once:

* :func:`osascript` runs a script through ``osascript -`` (the script goes on stdin, so
  there is no argument-length or shell-quoting trouble). The ``run`` argument is the test
  seam and defaults to :func:`notices.channels.base.run`.
* :func:`quote` turns any Python string into an AppleScript string literal, safe against
  quotes, backslashes and newlines.
* :func:`date_lines` builds an AppleScript date from numeric components set on
  ``current date``, never by parsing a localized date string, so it works under any
  system language or region.

>>> quote('say "hi"\\n')
'"say \\\\"hi\\\\"" & linefeed & ""'
>>> from datetime import datetime
>>> print(date_lines("d", datetime(2026, 12, 5, 9, 30, 15)))
set d to current date
set day of d to 1
set year of d to 2026
set month of d to 12
set day of d to 5
set time of d to 34215
"""

from __future__ import annotations

import re
import threading
import sys
from datetime import datetime
from typing import Callable

from notices.channels import base

#: Seconds before an osascript call is abandoned (Reminders can be slow on big lists).
OSASCRIPT_TIMEOUT_S = 60

#: Separator between fields in the lines a script returns (a tab cannot occur in an id).
FIELD_SEP = "\t"

_ESCAPES = {"\\": "\\\\", '"': '\\"'}


def on_macos() -> bool:
    return sys.platform == "darwin"


def quote(text: str | None) -> str:
    """An AppleScript string expression for ``text`` (newlines become ``linefeed``)."""
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    parts = ["".join(_ESCAPES.get(c, c) for c in line) for line in text.split("\n")]
    return " & linefeed & ".join(f'"{p}"' for p in parts)


def date_lines(var: str, when: datetime) -> str:
    """AppleScript that sets ``var`` to ``when`` (as local wall time), locale-independent.

    An aware ``when`` is converted to the local zone first. The day is set to 1 before the
    month so that, say, setting February while today is the 31st cannot overflow.
    """
    local = when.astimezone() if when.tzinfo else when
    seconds = local.hour * 3600 + local.minute * 60 + local.second
    return "\n".join(
        [
            f"set {var} to current date",
            f"set day of {var} to 1",
            f"set year of {var} to {local.year}",
            f"set month of {var} to {local.month}",
            f"set day of {var} to {local.day}",
            f"set time of {var} to {seconds}",
        ]
    )


def osascript(
    script: str,
    *,
    run: Callable = base.run,
    timeout: float = OSASCRIPT_TIMEOUT_S,
) -> str:
    """Run AppleScript ``script``; return its stripped stdout (raises ``RuntimeError``)."""
    return run(["osascript", "-"], input=script, timeout=timeout).strip()


def hint_for(error: Exception) -> str:
    """Add the manual step to an osascript error that means 'not authorized'."""
    text = str(error)
    if "-1743" in text or "not authorized" in text.lower():
        return (
            f"{text} (grant Automation access: System Settings > Privacy & Security > "
            "Automation, allow this terminal/app to control the target app)"
        )
    if "timed out" in text:
        return (
            f"{text}: macOS is probably showing a permission prompt on screen; click Allow, "
            "then check again"
        )
    return text


def access_problem(error: Exception) -> str | None:
    """``error`` from an osascript call as an access problem: refused (-1743, "not
    authorized") or no answer (a timeout: a permission prompt is probably waiting), else ``None``.

    >>> access_problem(RuntimeError("execution error: Not authorized to send Apple events (-1743)"))
    'access refused (System Settings > Privacy & Security > Automation)'
    >>> access_problem(RuntimeError("osascript timed out after 60s"))
    'no answer: a permission prompt is probably waiting on screen'
    >>> access_problem(RuntimeError("Can't get list")) is None
    True
    """
    text = str(error)
    if (
        "-1743" in text
        or "not authorized" in text.lower()
        or "not allowed" in text.lower()
    ):
        return "access refused (System Settings > Privacy & Security > Automation)"
    if "timed out" in text:
        return "no answer: a permission prompt is probably waiting on screen"
    return None


#: AppleScript's codes for an object that is not there: "can't get", "invalid index".
_NOT_THERE = re.compile(r"\(-(?:1728|1719)\)\s*$")


def is_gone(error: Exception) -> bool:
    """Whether ``error``, from a script that asks for one reminder or event, means the person
    deleted it. Read from the code, since the words follow the system's language.

    >>> is_gone(RuntimeError('osascript failed (1): 62:75: execution error: Reminders got an '
    ...                      'error: Can’t get reminder id "x-apple-reminder://1". (-1728)'))
    True
    >>> is_gone(RuntimeError("osascript timed out after 60s"))
    False
    """
    return _NOT_THERE.search(str(error)) is not None


#: What macOS answers when this process may already control the app ("noErr"), or may not.
_GRANTED = {0: True, -1743: False}
#: How long :func:`may_automate` waits for that answer on a busy machine.
ASK_TIMEOUT_S = 2


def may_automate(bundle_id: str, *, timeout: float = ASK_TIMEOUT_S) -> bool | None:
    """Whether this program may already control the app ``bundle_id``: ``True``, ``False``
    (refused), or ``None`` when macOS cannot say: never asked, no answer in time, not a
    Mac, or the app is not running (macOS answers only for one that is).
    It never shows a prompt, so it can be asked at any time.

    >>> may_automate("com.example.no-such-app") is None
    True
    """
    if not on_macos():
        return None
    said: list[int] = []
    ask = threading.Thread(
        target=lambda: said.append(_ask_permission(bundle_id)), daemon=True
    )
    ask.start()
    ask.join(timeout)
    return _GRANTED.get(said[0]) if said else None


def _ask_permission(bundle_id: str) -> int:
    """macOS's own status for "may this program control that app", with asking turned off."""
    import ctypes as c

    class Desc(c.Structure):
        _pack_ = 2
        _fields_ = [("type", c.c_uint32), ("handle", c.c_void_p)]

    def code(four: str) -> int:
        return int.from_bytes(four.encode(), "big")

    unknown = -1
    try:
        lib = c.CDLL("/System/Library/Frameworks/CoreServices.framework/CoreServices")
        make, ask, drop = (
            lib.AECreateDesc,
            lib.AEDeterminePermissionToAutomateTarget,
            lib.AEDisposeDesc,
        )
    except (OSError, AttributeError):
        return unknown
    make.argtypes = [c.c_uint32, c.c_char_p, c.c_long, c.POINTER(Desc)]
    ask.argtypes = [c.POINTER(Desc), c.c_uint32, c.c_uint32, c.c_ubyte]
    drop.argtypes = [c.POINTER(Desc)]
    make.restype, ask.restype, drop.restype = c.c_int16, c.c_int32, c.c_int16
    target, name = Desc(), bundle_id.encode()
    if make(code("bund"), name, len(name), c.byref(target)):
        return unknown
    try:
        return ask(c.byref(target), code("****"), code("****"), 0)
    finally:
        drop(c.byref(target))


#: How long ``check()`` waits for an Apple app (a pending permission prompt never answers).
CHECK_TIMEOUT_S = 8
