"""The projections ledger: which copies of which notice exist where.

The ledger is delivery state, not the truth about the obligation: the caller's system of
record owns that, and the ledger can be rebuilt from it by sending again. What it knows is
what an outbox knows: for each notice id, the notice last sent, one
:class:`~notices.model.Receipt` per channel, and the notice's reply token (the opaque part
of its Done / Snooze links). That is what makes a second ``send`` of the same notice a
no-op, a changed one an update of every copy, and a ``retract`` reach every copy.

It sits on any ``MutableMapping[str, dict]``: a ``dict`` in tests, JSON files under the
data folder by default (:class:`JsonFiles`). The facade's own bookkeeping (the inbox
cursor, the events already returned) is a second mapping, so it never mixes with notices.

Why not ``dol``: the library has no dependencies, and :class:`JsonFiles` is the one store
it needs; ``Notifier(ledger=...)`` takes any ``MutableMapping``, a ``dol`` store included.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import secrets
import tempfile
import threading
import time
import warnings
from collections.abc import MutableMapping
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Iterator, Mapping

from notices.model import LIVE_STATUSES, Notice, Receipt, aware

#: How many returned event keys are kept for de-duplication.
MAX_SEEN = 5000
#: A safe file stem keeps this many readable characters before the hash.
_STEM_CHARS = 48
#: How long ``lock()`` waits for another process before raising ``TimeoutError``.
DFLT_LOCK_TIMEOUT = 120.0


def data_dir() -> Path:
    """``$NOTICES_HOME`` or ``~/.local/share/notices``.

    Refuses what would silently become another folder: an empty or ``/`` ``$HOME`` (the default
    would be ``/.local/share/notices``, which reads as "no settings") and a ``~user`` the
    machine does not know. Both say what was wrong.
    """
    home = os.environ.get("NOTICES_HOME")
    if home:
        try:
            return Path(home).expanduser()
        except RuntimeError as e:  # ``~nosuchuser``: no passwd entry
            raise ValueError(f"NOTICES_HOME={home!r}: {e}") from e
    home_var = os.environ.get("HOME")  # unset is fine: expanduser asks the passwd file
    if home_var is not None and home_var.strip() in ("", "/") and os.name == "posix":
        raise ValueError(
            f"HOME is {home_var!r}, so the default settings folder "
            "(~/.local/share/notices) would be /.local/share/notices: set HOME or "
            "NOTICES_HOME"
        )
    try:
        return Path("~/.local/share/notices").expanduser()
    except RuntimeError as e:
        raise ValueError(f"cannot find the home folder for the settings: {e}") from e


class JsonFiles(MutableMapping):
    """A ``MutableMapping[str, dict]`` over one JSON file per key in a folder.

    File names are a readable prefix of the key plus a hash of the whole key, so two keys
    never share a file; each file also stores its key, checked on read. Writes go to a
    unique temporary file, are flushed to disk, then renamed into place. ``lock()`` is a
    folder-wide exclusive lock for read-modify-write sequences across processes.
    """

    def __init__(self, rootdir: str | Path, *, lock_timeout: float = DFLT_LOCK_TIMEOUT):
        self.rootdir = Path(rootdir).expanduser()
        self.lock_timeout = lock_timeout
        self._held = threading.local()

    def _path(self, key: str) -> Path:
        safe = "".join(c if c.isalnum() or c in "-_." else "_" for c in key)[
            :_STEM_CHARS
        ]
        digest = hashlib.sha256(key.encode()).hexdigest()[:12]
        return self.rootdir / f"{safe}-{digest}.json"

    @staticmethod
    def _read(path: Path) -> dict | None:
        try:
            return json.loads(path.read_text())
        except (OSError, ValueError) as e:
            warnings.warn(
                f"notices: skipping unreadable ledger file {path.name}: {e}",
                stacklevel=3,
            )
            return None

    def __getitem__(self, key: str) -> dict:
        path = self._path(key)
        data = self._read(path) if path.is_file() else None
        if not isinstance(data, dict) or data.get("key") != key:
            raise KeyError(key)
        return {k: v for k, v in data.items() if k != "key"}

    def __setitem__(self, key: str, value: Mapping) -> None:
        self.rootdir.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.rootdir, prefix=".tmp-", suffix=".json")
        try:
            with os.fdopen(fd, "w") as f:
                json.dump({"key": key, **value}, f, indent=1, default=str)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self._path(key))
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
            raise

    def __delitem__(self, key: str) -> None:
        self[key]  # raises KeyError if absent or not this key's file
        self._path(key).unlink()

    def _files(self):
        return sorted(self.rootdir.glob("*.json")) if self.rootdir.is_dir() else []

    def __iter__(self) -> Iterator[str]:
        for path in self._files():
            if path.name.startswith(".tmp-"):
                continue
            data = self._read(path)
            if isinstance(data, dict) and isinstance(data.get("key"), str):
                yield data["key"]

    def __len__(self) -> int:
        return sum(1 for _ in self)

    @contextlib.contextmanager
    def lock(self):
        """An exclusive lock on the folder (``fcntl.flock``; a no-op where unavailable).

        Re-entrant within a thread, so a host may hold it around several calls. Waits at
        most ``lock_timeout`` seconds for another process, then raises ``TimeoutError``.
        """
        depth = getattr(self._held, "depth", 0)
        if depth:
            self._held.depth = depth + 1
            try:
                yield
            finally:
                self._held.depth -= 1
            return
        self.rootdir.mkdir(parents=True, exist_ok=True)
        try:
            import fcntl
        except ImportError:  # pragma: no cover - not POSIX
            yield
            return
        with open(self.rootdir / ".lock", "w") as f:
            deadline = time.monotonic() + self.lock_timeout
            while True:
                try:
                    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() > deadline:
                        raise TimeoutError(
                            f"notices: another process has held {self.rootdir} for {self.lock_timeout:.0f} s"
                        ) from None
                    time.sleep(0.05)
            self._held.depth = 1
            try:
                yield
            finally:
                self._held.depth = 0
                fcntl.flock(f, fcntl.LOCK_UN)


def json_files(rootdir: str | Path | None = None) -> JsonFiles:
    return JsonFiles(rootdir or data_dir() / "projections")


class Ledger:
    """Notices, their receipts and reply tokens over a mapping, plus the facade's state."""

    def __init__(
        self,
        store: MutableMapping[str, Any] | None = None,
        *,
        state: MutableMapping[str, Any] | None = None,
    ):
        self.store = {} if store is None else store
        self.state_store = {} if state is None else state

    def lock(self):
        lock = getattr(self.store, "lock", None)
        return lock() if lock else contextlib.nullcontext()

    def _rec(self, notice_id: str) -> dict:
        try:
            return self.store[notice_id]
        except KeyError:
            return {}

    def notice(self, notice_id: str) -> Notice | None:
        rec = self._rec(notice_id)
        return Notice.from_dict(rec["notice"]) if rec else None

    def receipts(self, notice_id: str) -> dict[str, Receipt]:
        return {
            ch: Receipt.from_dict(r)
            for ch, r in self._rec(notice_id).get("receipts", {}).items()
        }

    def token(self, notice_id: str) -> str:
        """The notice's reply token: the stored one, or a new one (saved if a record exists)."""
        rec = self._rec(notice_id)
        if rec.get("token"):
            return rec["token"]
        token = secrets.token_urlsafe(9)
        if rec:
            self.store[notice_id] = {**rec, "token": token}
        return token

    def record(
        self,
        notice: Notice,
        receipts: Mapping[str, Receipt],
        *,
        token: str | None = None,
    ) -> None:
        """Store the notice and merge ``receipts`` over the ones already held."""
        rec = dict(self._rec(notice.id))
        merged = {
            **rec.get("receipts", {}),
            **{ch: r.to_dict() for ch, r in receipts.items()},
        }
        self.store[notice.id] = {
            "notice": notice.to_dict(),
            "receipts": merged,
            "token": token or rec.get("token") or self.token(notice.id),
        }

    def ids(self) -> list[str]:
        return list(self.store)

    def by_token(self, token: str) -> str | None:
        """The notice id a reply token belongs to."""
        for notice_id in self.ids():
            if self._rec(notice_id).get("token") == token:
                return notice_id
        return None

    def prune(self, *, before: datetime) -> list[str]:
        """Forget notices with no live copy whose last copy is older than ``before``."""
        dropped = []
        for notice_id in self.ids():
            receipts = self.receipts(notice_id).values()
            if any(r.status in LIVE_STATUSES for r in receipts):
                continue
            times = [t for t in (when(r.at) for r in receipts) if t is not None]
            if times and max(times) < before:
                with contextlib.suppress(KeyError):
                    del self.store[notice_id]
                dropped.append(notice_id)
        return dropped

    # --- the facade's own state -----------------------------------------------------
    def state(self) -> dict[str, Any]:
        try:
            return dict(self.state_store["state"])
        except KeyError:
            return {"seen": [], "cursors": {}}

    def save_state(self, state: Mapping[str, Any]) -> None:
        """Save ``state``; its ``seen`` keys are added to the ones already stored."""
        state = dict(state)
        stored = self.state().get("seen", [])
        added = [k for k in state.get("seen", []) if k not in set(stored)]
        state["seen"] = (list(stored) + added)[-MAX_SEEN:]
        self.state_store["state"] = state


def when(text: str | None) -> datetime | None:
    """An aware datetime from a stored time, or None if missing or unreadable."""
    try:
        return aware(text) if text else None
    except (AttributeError, TypeError, ValueError):
        return None


#: How long a copy stays worth reading back or keeping in the ledger (default).
DFLT_KEEP = timedelta(days=30)
