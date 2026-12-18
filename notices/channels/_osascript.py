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


#: How long ``check()`` waits for an Apple app (a pending permission prompt never answers).
CHECK_TIMEOUT_S = 8
