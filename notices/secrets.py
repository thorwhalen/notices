"""One way to name a secret in configuration: a reference, resolved on use.

A channel's settings never hold a token or a topic directly unless the caller wrote it
there. They hold a reference that says where to find it:

- ``env:NAME``: the environment variable ``NAME``;
- ``keychain:SERVICE`` or ``keychain:SERVICE/ACCOUNT``: the macOS login Keychain
  (``security find-generic-password -s SERVICE [-a ACCOUNT] -w``);
- ``file:PATH``: the first line of a file (``~`` expanded; an error names the path as
  written, never the expanded one);
- anything else: the literal value.

>>> resolve("plain-value")
'plain-value'
>>> import os; os.environ["NOTICES_DOCTEST"] = "x1"; resolve("env:NOTICES_DOCTEST")
'x1'
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

#: Helper processes never hang their caller.
SUBPROCESS_TIMEOUT_S = 15


class MissingSecret(LookupError):
    """A secret reference that resolved to nothing; the message says where it looked."""


def _keychain(service: str, account: str | None) -> str | None:
    if not shutil.which("security"):
        return None
    cmd = ["security", "find-generic-password", "-s", service, "-w"]
    if account:
        cmd[3:3] = ["-a", account]
    try:
        out = subprocess.run(
            cmd, capture_output=True, text=True, timeout=SUBPROCESS_TIMEOUT_S
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return (out.stdout.strip() or None) if out.returncode == 0 else None


#: A secret file is one short line; this many bytes are read, never a whole stream.
_MAX_SECRET_BYTES = 4096


def _first_line(written: str) -> str | None:
    """The first line of the regular file ``written`` names (stripped), or ``None`` when it
    is missing, unreadable, not a regular file, empty or its first line is blank.

    The error that follows says "nothing found" without the path it expanded to.
    """
    try:
        path = Path(written).expanduser()
        if not path.is_file():  # a folder, a FIFO or /dev/zero is never read
            return None
        with path.open(encoding="utf-8", errors="replace") as f:
            text = f.read(_MAX_SECRET_BYTES)
    except (OSError, ValueError, RuntimeError):  # RuntimeError: ``~nosuchuser``
        return None
    lines = text.splitlines()
    return (lines[0].strip() or None) if lines else None


def resolve(
    ref: str | None, *, required: bool = True, what: str = "secret"
) -> str | None:
    """The value a reference names; raise :class:`MissingSecret` if required and absent."""
    if ref is None or ref == "":
        value, where = None, "(no reference given)"
    elif ref.startswith("env:"):
        name = ref[4:]
        value, where = os.environ.get(name) or None, f"the environment variable {name}"
    elif ref.startswith("keychain:"):
        service, _, account = ref[9:].partition("/")
        value = _keychain(service, account or None)
        where = f"the macOS Keychain item {service!r}"
    elif ref.startswith("file:"):
        # The reference as written (``file:~/...``) is what a message may show: the
        # expanded absolute path names the account and lands in history and receipts.
        written = ref[5:]
        value, where = _first_line(written), f"the file {written}"
    else:
        return ref
    if value is None and required:
        raise MissingSecret(f"{what}: nothing found in {where}")
    return value
