"""What a channel plugin must pass, and the fakes to test with, shipped with the core.

A plugin's test module subclasses :class:`ChannelContract` and says how to build the
channel with its transport faked::

    from notices.testing import ChannelContract, FakeHttp

    class TestNtfy(ChannelContract):
        def make_channel(self):
            self.http = FakeHttp()
            return NtfyChannel("t", topic="test-topic", opener=self.http)

pytest then runs every ``test_*`` method of the contract against it, plus the plugin's own
tests. The contract checks the promises the facade relies on: declared capabilities are in
the vocabulary, ``send`` returns a receipt for the right notice with a handle, the optional
operations exist exactly when declared, dropped actions are noted rather than silent, and
``check`` never raises. :func:`no_network` makes any real socket connection an error, so a
test that forgot to fake its transport fails instead of notifying someone (with a
``BaseException``, :class:`ForbiddenInTest`, that no ``except Exception`` hides).
"""

from __future__ import annotations

import contextlib
import json
import socket
from typing import Any
from unittest import mock

from notices.channels.base import Channel, Unsupported
from notices.model import FEATURES, Action, Notice, Receipt


class ForbiddenInTest(BaseException):
    """Raised by :func:`no_network` for a connection or process a test must have faked.

    A ``BaseException`` on purpose: the facade turns every ``Exception`` from a channel
    into a failed receipt, so a test that asserts ``not ok`` would pass after a forbidden
    connection. This one goes through ``except Exception``.
    """


_LOOPBACK = ("127.0.0.1", "::1", "localhost")


@contextlib.contextmanager
def no_network():
    """Within this block, a non-loopback connection or any new process raises
    :class:`ForbiddenInTest` (a ``BaseException``, so ``except Exception`` cannot swallow it).

    So a plugin test that forgot to fake its transport (``opener=``) or its helper command
    (``run=``) fails instead of pushing to a phone or creating a real reminder. Covered:
    ``socket.connect`` and ``connect_ex``, ``subprocess`` (``run``, ``Popen`` and what
    calls them), ``os.system``, ``os.posix_spawn``/``posix_spawnp`` and the asyncio
    subprocess helpers.
    """
    import asyncio
    import os
    import subprocess

    real_connect, real_connect_ex = socket.socket.connect, socket.socket.connect_ex

    def forbid_process(*args, **kwargs):
        raise ForbiddenInTest(
            f"a test tried to start a process: {args[0] if args else kwargs}"
        )

    async def forbid_process_async(*args, **kwargs):
        forbid_process(*args, **kwargs)

    def loopback(address) -> bool:
        host = address[0] if isinstance(address, tuple) else address
        return host in _LOOPBACK

    def guarded(self, address):
        if loopback(address):
            return real_connect(self, address)
        raise ForbiddenInTest(f"a test tried to reach the network: {address!r}")

    def guarded_ex(self, address):
        if loopback(address):
            return real_connect_ex(self, address)
        raise ForbiddenInTest(f"a test tried to reach the network: {address!r}")

    patches = [
        mock.patch.object(socket.socket, "connect", guarded),
        mock.patch.object(socket.socket, "connect_ex", guarded_ex),
        mock.patch.object(subprocess, "run", forbid_process),
        mock.patch.object(subprocess, "Popen", forbid_process),
        mock.patch.object(os, "system", forbid_process),
        mock.patch.object(asyncio, "create_subprocess_exec", forbid_process_async),
        mock.patch.object(asyncio, "create_subprocess_shell", forbid_process_async),
    ]
    patches += [
        mock.patch.object(os, name, forbid_process)
        for name in ("posix_spawn", "posix_spawnp")
        if hasattr(os, name)
    ]
    with contextlib.ExitStack() as stack:
        for patch in patches:
            stack.enter_context(patch)
        yield


class _Resp:
    def __init__(self, status: int, body: bytes):
        self.status, self._body = status, body

    def read(self) -> bytes:
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class FakeHttp:
    """An ``opener`` for :func:`notices.channels.base.http` that records requests.

    ``responses`` is a list of ``(status, body)`` returned in order (the last one repeats);
    ``body`` may be bytes, str or any JSON-able value.
    """

    def __init__(self, responses: list[tuple[int, Any]] | None = None):
        self.requests: list[dict[str, Any]] = []
        self.responses = list(responses or [(200, {"id": "fake-1"})])

    def __call__(self, request, timeout=None):
        data = request.data
        self.requests.append(
            {
                "method": request.get_method(),
                "url": request.full_url,
                "headers": dict(request.header_items()),
                "data": data.decode() if isinstance(data, bytes) else data,
            }
        )
        status, body = self.responses[
            min(len(self.requests) - 1, len(self.responses) - 1)
        ]
        if not isinstance(body, bytes):
            body = (body if isinstance(body, str) else json.dumps(body)).encode()
        return _Resp(status, body)


class FakeRun:
    """A stand-in for :func:`notices.channels.base.run`: records commands, returns canned output."""

    def __init__(self, outputs: list[str] | None = None):
        self.calls: list[dict[str, Any]] = []
        self.outputs = list(outputs or [""])

    def __call__(self, cmd, *, input=None, timeout=30):
        self.calls.append({"cmd": list(cmd), "input": input})
        return self.outputs[min(len(self.calls) - 1, len(self.outputs) - 1)]


def sample_notice(**overrides) -> Notice:
    base = dict(
        id="contract-1",
        title="Contract test",
        description="from notices.testing",
        actions=(Action("done"), Action("snooze", value="1h")),
        reveal=True,
    )
    return Notice(**{**base, **overrides})


def fake_links(notice_id: str, kind: str, value: str | None = None) -> str:
    return f"https://inbox.invalid/{notice_id}/{kind}/{value or ''}"


class ChannelContract:
    """Mixin of tests every channel must pass. Subclass it as ``Test<Plugin>``."""

    def make_channel(self) -> Channel:  # pragma: no cover - the subclass provides it
        raise NotImplementedError("a contract test must define make_channel()")

    def _channel(self) -> Channel:
        return self.make_channel()

    def test_capabilities_are_in_the_vocabulary(self):
        caps = self._channel().capabilities
        assert caps.features <= FEATURES
        assert self._channel().plugin, "a plugin needs a 'plugin' id"

    def test_send_returns_a_receipt_for_the_notice(self):
        with no_network():
            receipt = self._channel().send(sample_notice(), links=fake_links)
        assert isinstance(receipt, Receipt)
        assert receipt.notice_id == "contract-1"

    def test_optional_operations_match_the_declared_features(self):
        channel = self._channel()
        with no_network():
            receipt = channel.send(sample_notice(), links=fake_links)
            for feature, call in (
                (
                    "update",
                    lambda: channel.update(
                        receipt, sample_notice(title="changed"), links=fake_links
                    ),
                ),
                ("retract", lambda: channel.retract(receipt, reason="done")),
            ):
                if feature in channel.capabilities:
                    assert isinstance(call(), Receipt), (
                        f"{feature} must return a Receipt"
                    )
                else:
                    try:
                        call()
                    except Unsupported:
                        pass
                    else:
                        raise AssertionError(
                            f"{feature} works but is not declared in capabilities"
                        )

    def test_dropped_actions_are_noted(self):
        channel = self._channel()
        if "actions" not in channel.capabilities:
            return
        with no_network():
            receipt = channel.send(sample_notice(), links=lambda *a: None)
        assert any("dropped" in n for n in receipt.notes), (
            "actions without links must be noted"
        )

    def test_check_never_raises(self):
        with no_network():
            result = self._channel().check()
        assert isinstance(result, dict) and "ok" in result
