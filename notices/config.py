"""Settings: channels, routes, tiers, intervals and the reply inbox, from one TOML file.

The file is ``$NOTICES_HOME/config.toml`` (default ``~/.local/share/notices/config.toml``).
Every part is optional; with no file at all, the default route is the ``ntfy`` channel
with its topic from ``$NTFY_TOPIC``. An example::

    default = ["phone"]

    [channels.phone]
    plugin = "ntfy"
    topic = "keychain:my-ntfy-topic"       # a secret reference (see notices.secrets)

    [channels.todo]
    plugin = "apple_reminders"
    list = "Loops"

    [inbox]
    topic = "keychain:my-notices-inbox"

    [[routes]]
    match = { kind = "errand" }
    channels = ["todo"]
    continue = true

    [[routes]]
    match = { urgency = ["high", "urgent"] }
    channels = ["phone"]

    [[tiers]]                              # how much it may interrupt (notices.rules)
    match = { kind = "idle-prompt" }
    tier = 0

    [demote]                               # off by default (notices.demote)
    after = 3

    [intervals.work]
    times = ["09:00-18:00"]
    weekdays = ["mon", "tue", "wed", "thu", "fri"]

A host that owns its own settings (openloops, for example) passes the same structure as a
mapping (``settings=``) instead of a file.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Mapping

from notices.ledger import data_dir

try:
    import tomllib
except ImportError:  # Python 3.10
    import tomli as tomllib

DFLT_DEFAULT_ROUTE = ("ntfy",)
SECTIONS = ("default", "channels", "routes", "tiers", "intervals", "inbox", "demote")


#: Set to ``1`` where a missing settings file means something is wrong (an unmounted
#: folder), not "use the defaults".
REQUIRE_SETTINGS_ENV = "NOTICES_REQUIRE_SETTINGS"


def _require_settings() -> bool:
    return os.environ.get(REQUIRE_SETTINGS_ENV, "").strip().lower() in (
        "1",
        "true",
        "yes",
    )


class ConfigError(ValueError):
    """A settings file or mapping that cannot be used; raised before anything is sent."""


def config_path() -> Path:
    return data_dir() / "config.toml"


def load(source: str | Path | Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Settings as a plain dict with every section present."""
    if source is None or isinstance(source, (str, Path)):
        path = Path(source) if source else config_path()
        if not path.is_file() and not source and _require_settings():
            raise ConfigError(
                f"no settings file at {path} ({REQUIRE_SETTINGS_ENV} is set: an "
                "unmounted or empty settings folder is an error, not 'no settings')"
            )
        raw = tomllib.loads(path.read_text()) if path.is_file() else {}
    else:
        raw = dict(source)
    unknown = set(raw) - set(SECTIONS)
    if unknown:
        raise ConfigError(
            f"unknown settings sections {sorted(unknown)}; known: {SECTIONS}"
        )
    return {
        "default": list(
            raw.get("default", DFLT_DEFAULT_ROUTE)
        ),  # [] means: unmatched goes nowhere
        "channels": dict(raw.get("channels") or {}),
        "routes": list(raw.get("routes") or []),
        "tiers": list(raw.get("tiers") or []),
        "intervals": dict(raw.get("intervals") or {}),
        "inbox": dict(raw.get("inbox") or {}),
        "demote": dict(raw.get("demote") or {}),
    }
