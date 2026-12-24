"""The plugin contract: what a channel implements, and the helpers every plugin shares.

A channel is a small class. It declares :class:`~notices.model.Capabilities` honestly
(what it really does, not what the service could do) and implements ``send``; the other
operations are optional and raise :class:`Unsupported` by default, which the facade
reads as "this channel cannot". The facade, not the plugin, decides *whether* to call:
it checks capabilities, holds real sends under a test run, redacts for public relays,
and turns any exception into a failed receipt. A plugin only translates.

Each operation returns a :class:`~notices.model.Receipt` (the facade fills in status,
fingerprint and time) or, for ``poll``, :class:`~notices.model.Event` objects.

``links`` is how a plugin makes a button that comes back: ``links(notice_id, kind,
value)`` returns a URL that, when opened or requested, puts an event in the reply inbox
(or ``None`` when no inbox is configured, in which case the plugin leaves the button out
and says so in ``notes``).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Callable, Iterable, Mapping

from notices.model import Capabilities, Event, Notice, Receipt

#: ``links(notice_id, kind, value) -> url | None``
LinkMaker = Callable[[str, str, "str | None"], "str | None"]


def no_links(notice_id: str, kind: str, value: str | None = None) -> None:
    return None


class Unsupported(NotImplementedError):
    """This channel cannot do this operation."""


class CopyGone(RuntimeError):
    """The copy to change is not there any more: the person deleted it in the app.

    Raised by :meth:`Channel.update`; the notifier then sends the notice anew."""


class HttpError(RuntimeError):
    """A 4xx or 5xx answer; ``status`` is the HTTP code, the message carries the body."""

    def __init__(self, message: str, *, status: int):
        super().__init__(message)
        self.status = status


class Channel:
    """Base class for channels. Subclasses set ``plugin``, ``capabilities`` and ``send``.

    ``real`` says whether the channel reaches outside the process; real channels are held
    by the facade under a test run. ``settings`` are this instance's configuration (from
    ``[channels.<name>]``), with secret references left unresolved until used.
    """

    plugin: str = ""
    real: bool = True
    capabilities: Capabilities = Capabilities()

    def __init__(self, name: str | None = None, **settings: Any):
        self.name = name or self.plugin
        self.settings: Mapping[str, Any] = settings

    # --- the operations ------------------------------------------------------------
    def send(self, notice: Notice, *, at=None, links: LinkMaker = no_links) -> Receipt:
        """Deliver ``notice`` now, or schedule it for ``at`` (only if it can schedule)."""
        raise Unsupported(f"{self.plugin}: send")

    def update(
        self, receipt: Receipt, notice: Notice, *, at=None, links: LinkMaker = no_links
    ) -> Receipt:
        """Change the copy ``receipt`` points at to say ``notice``."""
        raise Unsupported(f"{self.plugin}: update")

    def amend(self, receipt: Receipt, notice: Notice) -> Receipt:
        """Change the words of the copy ``receipt`` points at, and nothing else: no new
        alert, its times and its done mark left as they are (only with ``amend``)."""
        raise Unsupported(f"{self.plugin}: amend")

    def retract(self, receipt: Receipt, *, reason: str = "done") -> Receipt:
        """Withdraw the copy from the person's attention (``reason``: done, cancel, replaced)."""
        raise Unsupported(f"{self.plugin}: retract")

    def poll(self, receipts: Iterable[Receipt]) -> Iterable[Event]:
        """What the person did to these copies, as events (only with ``readback``)."""
        return ()

    def check(self) -> dict[str, Any]:
        """Is this channel set up? ``{"ok": bool, "detail": str}``; never sends anything."""
        return {"ok": True, "detail": "no setup needed"}

    def access_problem(self, error: Exception) -> str | None:
        """Why ``error`` means this channel may not be used at all (access refused, or a
        permission prompt left unanswered), else ``None``. The notifier then leaves the
        channel alone for a while instead of asking again on every call."""
        return None

    def access_granted(self) -> bool | None:
        """Whether the OS says, without asking the person anything, that this channel may be
        used: ``None`` when it cannot say. ``True`` turns an unanswered call from "a prompt
        is probably waiting" into "the app is slow", which is left alone far less long: say
        it only in a channel that has :meth:`find`, or each retry could leave another copy."""
        return None

    def find(self, notice: Notice) -> str | None:
        """The handle of an open copy of ``notice`` already on this channel, else ``None``.
        Asked only after a send that got no answer; a channel that cannot tell says ``None``."""
        return None

    def _find_ticked(self, notice: Notice, since: datetime) -> str | None:
        """The handle of a copy of ``notice`` made after ``since`` that the person has already
        ticked, else ``None``. Asked after :meth:`find` found none; not part of the contract."""
        return None

    # --- helpers for plugins -------------------------------------------------------
    def receipt(
        self, notice: Notice, *, handle: str | None = None, notes=(), raw=None
    ) -> Receipt:
        return Receipt(
            notice_id=notice.id,
            channel=self.name,
            status="sent",
            handle=handle,
            notes=tuple(notes),
            raw=dict(raw or {}),
        )

    def action_buttons(
        self, notice: Notice, links: LinkMaker, *, limit: int | None = None
    ):
        """``[(action, url)]`` for the notice's actions, and the notes on what was dropped.

        A ``view`` action uses its own url; the others need a reply link. Actions beyond
        ``limit`` (the channel's maximum) are dropped, and the drop is noted.
        """
        buttons, notes = [], []
        for action in notice.actions:
            url = (
                action.url
                if action.kind == "view"
                else links(notice.id, action.kind, action.value)
            )
            if url is None:
                notes.append(
                    f"action {action.label!r} dropped: no reply inbox configured"
                )
                continue
            buttons.append((action, url))
        if limit is not None and len(buttons) > limit:
            notes.append(
                f"{len(buttons) - limit} action(s) dropped: {self.plugin} shows at most {limit}"
            )
            buttons = buttons[:limit]
        return buttons, notes

    def __repr__(self) -> str:
        return f"<{type(self).__name__} {self.name!r}>"


def is_real_send_allowed() -> bool:
    """False in a test run that has not opted in; the facade holds real sends then.

    pytest sets ``PYTEST_CURRENT_TEST`` for each test; a suite can set
    ``NOTICES_UNDER_TEST=1`` for the whole session. ``NOTICES_ALLOW_UNDER_TEST=1`` is the
    explicit opt-in for a test that fakes the transport and wants the real path.
    """
    import os

    if os.environ.get("NOTICES_ALLOW_UNDER_TEST") == "1":
        return True
    return not (
        os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("NOTICES_UNDER_TEST")
    )


def http(
    method: str,
    url: str,
    *,
    data: bytes | None = None,
    headers: Mapping[str, str] | None = None,
    timeout: float = 15,
    opener: Callable | None = None,
) -> tuple[int, bytes]:
    """One HTTP request with the standard library; ``opener`` is the test seam.

    Returns ``(status, body)``; raises :class:`HttpError` (``.status``) on 4xx/5xx.
    """
    import urllib.error
    import urllib.request

    request = urllib.request.Request(
        url, data=data, method=method, headers=dict(headers or {})
    )
    open_ = opener or urllib.request.urlopen
    try:
        with open_(request, timeout=timeout) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors="replace")[:300]
        raise HttpError(
            f"{method} {url.split('?')[0]} -> HTTP {e.code}: {body}", status=e.code
        ) from e


def run(cmd: list[str], *, input: str | None = None, timeout: float = 30) -> str:
    """Run a helper command; return stdout, raise ``RuntimeError`` with stderr on failure."""
    import subprocess

    try:
        out = subprocess.run(
            cmd, input=input, capture_output=True, text=True, timeout=timeout
        )
    except subprocess.TimeoutExpired as e:
        raise RuntimeError(f"{cmd[0]} timed out after {timeout}s") from e
    if out.returncode != 0:
        raise RuntimeError(
            f"{cmd[0]} failed ({out.returncode}): {out.stderr.strip()[:300]}"
        )
    return out.stdout
