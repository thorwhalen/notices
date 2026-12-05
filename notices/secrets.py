"""One way to name a secret in configuration: a reference, resolved on use.

A channel's settings never hold a token or a topic directly unless the caller wrote it
there. They hold a reference that says where to find it:

- ``env:NAME``: the environment variable ``NAME``;
- ``keychain:SERVICE`` or ``keychain:SERVICE/ACCOUNT``: the macOS login Keychain
  (``security find-generic-password -s SERVICE [-a ACCOUNT] -w``);
- ``file:PATH``: the first line of a file (``~`` expanded);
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
        path = Path(ref[5:]).expanduser()
        value = (
            path.read_text().splitlines()[0].strip() or None
            if path.is_file() and path.read_text().strip()
            else None
        )
        where = f"the file {path}"
    else:
        return ref
    if value is None and required:
        raise MissingSecret(f"{what}: nothing found in {where}")
    return value
