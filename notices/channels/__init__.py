"""The channel registry: built-in plugins by name, plus any installed through entry points.

A plugin is named by a string (``"ntfy"``) and found as ``"module:Factory"``. The built-in
ones are listed in :data:`BUILTIN` and imported only when used, so ``import notices``
never imports a channel. A third-party package adds a channel by declaring an entry point
in the group :data:`ENTRY_POINT_GROUP`::

    [project.entry-points."notices.channels"]
    telegram = "notices_telegram:TelegramChannel"
"""

from __future__ import annotations

from importlib import import_module
from typing import Any, Mapping

from notices.channels.base import Channel, Unsupported

ENTRY_POINT_GROUP = "notices.channels"

BUILTIN: dict[str, str] = {
    "ntfy": "notices.channels.ntfy:NtfyChannel",
    "macos": "notices.channels.macos:MacosChannel",
    "apple_reminders": "notices.channels.apple_reminders:AppleRemindersChannel",
    "apple_calendar": "notices.channels.apple_calendar:AppleCalendarChannel",
    "slack": "notices.channels.slack:SlackChannel",
    "slack_webhook": "notices.channels.slack_webhook:SlackWebhookChannel",
    "google_calendar": "notices.channels.google_calendar:GoogleCalendarChannel",
    "recording": "notices.channels.recording:RecordingChannel",
    "digest": "notices.channels.digest:DigestChannel",
}


class UnknownPlugin(LookupError):
    """No channel plugin by that name; the message lists the ones there are."""


def plugins() -> dict[str, str]:
    """Every plugin name and where it lives: built-in first, then entry points."""
    found = {**BUILTIN, **_REGISTERED}
    try:
        from importlib.metadata import entry_points

        for ep in entry_points(group=ENTRY_POINT_GROUP):
            found.setdefault(ep.name, ep.value)
    except Exception:  # a broken third-party distribution must not break the built-ins
        pass
    return found


def load_plugin(plugin: str) -> type[Channel]:
    known = plugins()
    if plugin not in known:
        raise UnknownPlugin(f"no channel plugin {plugin!r}; known: {sorted(known)}")
    module, _, attr = known[plugin].partition(":")
    return getattr(import_module(module), attr)


_REGISTERED: dict[str, str] = {}


def register_channel(name: str, ref: str) -> None:
    """Add a plugin at run time, as ``"module:Factory"`` (the entry-point form)."""
    if ":" not in ref:
        raise ValueError(f"a plugin reference is 'module:Factory', not {ref!r}")
    _REGISTERED[name] = ref


def make_channel(name: str, settings: Mapping[str, Any] | None = None) -> Channel:
    """A channel instance called ``name``; ``settings['plugin']`` picks the plugin (default: ``name``)."""
    settings = dict(settings or {})
    plugin = settings.pop("plugin", name)
    return load_plugin(plugin)(name, **settings)


__all__ = [
    "BUILTIN",
    "Channel",
    "ENTRY_POINT_GROUP",
    "UnknownPlugin",
    "Unsupported",
    "load_plugin",
    "make_channel",
    "plugins",
    "register_channel",
]
