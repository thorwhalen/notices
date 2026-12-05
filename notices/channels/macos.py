"""macOS notification-banner channel: send only, never leaves the machine.

Uses ``terminal-notifier`` when it is on ``PATH`` (it can open a URL on click and
replaces a banner that shares a ``-group``), else ``osascript``'s ``display notification``
(no click action, so a notice url is dropped and the receipt says so). The facade holds
real sends under a test run; this plugin only translates.
"""

from __future__ import annotations

import shutil
from typing import Any, Callable

from notices.channels import base
from notices.channels._osascript import on_macos, quote
from notices.channels.base import Channel, no_links
from notices.model import Capabilities, Notice, Receipt

TERMINAL_NOTIFIER = "terminal-notifier"


class MacosChannel(Channel):
    """Banner on this Mac. Settings: none. ``run`` is the test seam (also ``which``)."""

    plugin = "macos"
    real = True
    capabilities = Capabilities(features=frozenset(), exposure="local")

    def __init__(
        self,
        name: str | None = None,
        *,
        run: Callable = base.run,
        which: Callable[[str], str | None] = shutil.which,
        **settings: Any,
    ):
        super().__init__(name, **settings)
        self._run, self._which = run, which

    def _backend(self) -> str:
        return TERMINAL_NOTIFIER if self._which(TERMINAL_NOTIFIER) else "osascript"

    def send(self, notice: Notice, *, at=None, links=no_links) -> Receipt:
        notes: list[str] = []
        if notice.actions:
            notes.append("actions dropped: macos banners have no buttons")
        backend = self._backend()
        if backend == TERMINAL_NOTIFIER:
            cmd = [
                TERMINAL_NOTIFIER,
                "-title",
                notice.title,
                "-message",
                _body(notice),
                "-group",
                notice.id,
            ]
            if notice.url:
                cmd += ["-open", notice.url]
            self._run(cmd)
        else:
            if notice.url:
                notes.append(
                    "url dropped: osascript banners cannot open a link (install terminal-notifier)"
                )
            self._run(["osascript", "-"], input=_display_script(notice))
        return self.receipt(
            notice, handle=notice.id, notes=notes, raw={"backend": backend}
        )

    def check(self) -> dict[str, Any]:
        if not on_macos():
            return {"ok": False, "detail": "not macOS"}
        return {"ok": True, "detail": f"darwin; backend: {self._backend()}"}


def _body(notice: Notice) -> str:
    return notice.description or notice.title


def _display_script(notice: Notice) -> str:
    return (
        f"display notification {quote(_body(notice))} with title {quote(notice.title)}"
    )
