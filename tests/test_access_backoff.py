"""A channel the OS will not let us use is left alone for a while, and said once.

Asking an app that waits on an unanswered permission prompt every minute piles up
permission requests and stalls every caller for the osascript timeout each time.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from notices import Notice
from notices.base import Notifier
from notices.channels.apple_reminders import AppleRemindersChannel
from notices.openloops import OpenloopsDelivery

T0 = datetime(2026, 12, 18, 16, 0, tzinfo=timezone.utc)


class Osa:
    """A fake ``run`` for osascript: answers from ``replies`` in turn (an Exception is raised)."""

    def __init__(self, *replies):
        self.replies, self.calls = list(replies), 0

    def __call__(self, cmd, *, input=None, timeout=None):
        self.calls += 1
        reply = self.replies.pop(0) if self.replies else ""
        if isinstance(reply, Exception):
            raise reply
        return reply


PROMPT = RuntimeError("osascript timed out after 60s")


@pytest.fixture(autouse=True)
def _real_path(monkeypatch):
    monkeypatch.setenv("NOTICES_ALLOW_UNDER_TEST", "1")


def _notifier(run, clock):
    channel = AppleRemindersChannel("todo", run=run, list="Loops")
    return Notifier({"default": ["todo"]}, channels={"todo": channel}, clock=lambda: clock[0])


def test_a_refused_channel_is_called_once_then_left_alone_and_said_once():
    run, clock = Osa(PROMPT), [T0]
    nf = _notifier(run, clock)
    [first] = nf.send(Notice.reminder(id="n1", title="Call the bank"))
    assert run.calls == 1 and first.status == "failed"
    assert nf.newly_blocked == ["todo"] and any("permission prompt" in e for e in nf.errors)
    clock[0] = T0 + timedelta(minutes=1)
    nf2 = _notifier(run, clock)  # the next tick: a new process, same ledger
    [again] = nf2.send(Notice.reminder(id="n2", title="Pay the rent"))
    assert run.calls == 1, "no osascript call while the channel is blocked"
    assert again.error.startswith("skipped: no answer") and nf2.newly_blocked == []
    assert nf2.blocked()["todo"]["since"] == T0.isoformat()


def test_read_back_is_skipped_while_blocked_and_tried_again_after_the_backoff():
    run, clock = Osa("x-apple-reminder://1", PROMPT, ""), [T0]
    nf = _notifier(run, clock)
    nf.send(Notice.reminder(id="n1", title="Call the bank"))  # a live copy to read back
    nf.poll()
    assert run.calls == 2 and "todo" in nf.blocked()
    clock[0] = T0 + timedelta(hours=1)
    nf.poll()
    assert run.calls == 2, "still within the backoff: not read"
    clock[0] = T0 + timedelta(hours=7)
    nf.poll()
    assert run.calls == 3 and nf.blocked() == {}, "one try after the backoff; it worked"


def test_openloops_hears_of_a_newly_blocked_channel_once():
    run, clock = Osa(PROMPT), [T0]
    delivery = OpenloopsDelivery(_notifier(run, clock))
    assert delivery.problems() == []
    delivery.nf.send(Notice.reminder(id="n1", title="Call the bank"))
    [line] = delivery.problems()
    assert line.startswith("todo: no answer: a permission prompt") and "left alone until" in line


def test_a_real_channel_is_read_back_at_most_every_readback_every():
    run, clock = Osa("x-apple-reminder://1", "", "", ""), [T0]
    nf = _notifier(run, clock)
    nf.send(Notice.reminder(id="n1", title="Call the bank"))
    nf.poll()
    clock[0] = T0 + timedelta(minutes=5)
    nf.poll()
    assert run.calls == 2, "read once; five minutes later it is not read again"
    clock[0] = T0 + timedelta(minutes=16)
    nf.poll()
    assert run.calls == 3
