"""An app that is only slow to answer is not mistaken for one that waits on a permission.

On a busy machine a scripted call can time out though access was granted long ago. Reading
every silence as an unanswered prompt stopped the channel for hours.
"""

from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone

import pytest

from notices import Notice
from notices.base import Notifier
from notices.channels import _osascript
from notices.channels import apple_calendar, apple_reminders
from notices.channels.apple_calendar import AppleCalendarChannel
from notices.channels.apple_reminders import AppleRemindersChannel, find_script

T0 = datetime(2026, 12, 18, 16, 0, tzinfo=timezone.utc)
SILENCE = RuntimeError("osascript timed out after 60s")
MIN = timedelta(minutes=1)


@pytest.fixture(autouse=True)
def _real_path(monkeypatch):
    monkeypatch.setenv("NOTICES_ALLOW_UNDER_TEST", "1")


class Todo(AppleRemindersChannel):
    """Reminders whose answers and permission the test sets."""

    replies: list = []
    granted: bool | None = None
    calls = 0

    def _osa(self, script, *, timeout=None):
        self.calls += 1
        reply = self.replies.pop(0) if self.replies else "x-apple-reminder://1"
        if isinstance(reply, Exception):
            raise reply
        return reply

    def access_granted(self):
        if isinstance(self.granted, Exception):
            raise self.granted
        return self.granted


def _kit(granted, *replies):
    todo, clock = Todo("todo", list="Loops"), [T0]
    todo.granted, todo.replies = granted, list(replies)
    nf = Notifier({"default": ["todo"]}, ledger={}, channels={"todo": todo},
                  clock=lambda: clock[0])  # fmt: skip
    return nf, todo, clock


def _send(nf, id):
    return nf.send(Notice.reminder(id=id, title="Call the bank"))[0]


def test_a_slow_app_is_tried_again_in_minutes_and_not_on_every_call():
    nf, todo, clock = _kit(True, SILENCE)
    assert _send(nf, "n1").status == "failed"
    assert "slow" in nf.errors[0] and "permission prompt" not in nf.errors[0]
    clock[0] = T0 + MIN
    assert _send(nf, "n2").error.startswith("skipped: slow") and todo.calls == 1
    clock[0] = T0 + 5 * MIN
    assert _send(nf, "n3").status == "sent" and nf.blocked() == {}


@pytest.mark.parametrize("granted", [None, False, OSError("no such service")])
def test_an_access_that_is_not_surely_granted_keeps_the_long_pause(granted):
    nf, todo, clock = _kit(granted, SILENCE)
    _send(nf, "n1")
    clock[0] = T0 + timedelta(hours=5)
    assert _send(nf, "n2").status == "failed" and todo.calls == 1


def test_a_program_that_is_allowed_leaves_the_pause_of_one_that_is_not():
    nf, todo, clock = _kit(None, SILENCE)
    _send(nf, "n1")
    [pause] = nf.blocked().values()
    todo.granted = True  # another program, one macOS allows, on the same ledger
    clock[0] = T0 + MIN
    assert _send(nf, "n2").status == "sent"
    todo.replies = [SILENCE]
    clock[0] = T0 + 2 * MIN
    _send(nf, "n3")  # its own slow moment does not shorten the other's pause either
    todo.granted, calls = None, todo.calls
    for minute in range(10, 350, 5):
        clock[0] = T0 + minute * MIN
        assert _send(nf, f"m{minute}").status == "failed"
    assert todo.calls == calls and nf.ledger.state()["access_blocked"] == {
        "todo": pause
    }


def test_the_pause_doubles_while_the_app_stays_slow():
    nf, todo, clock = _kit(True, *[SILENCE] * 99)
    for minute in range(6 * 60):
        clock[0] = T0 + minute * MIN
        _send(nf, f"n{minute}")
    assert todo.calls <= 7, "5, 10, 20... minutes apart"
    todo.replies = []
    clock[0] = T0 + timedelta(hours=13)
    assert _send(nf, "last").status == "sent" and nf.blocked() == {}


def test_a_send_that_got_no_answer_is_looked_for_before_another_is_made():
    nf, todo, clock = _kit(True, SILENCE)
    made = []
    todo.find = lambda notice: "x-apple-reminder://7"
    todo.update = lambda receipt, notice, **kw: made.append(receipt.handle) or receipt
    _send(nf, "n1")
    clock[0] = T0 + MIN
    assert (
        _send(nf, "n1").status == "failed"
    )  # paused: still not known to be out or not
    clock[0] = T0 + 6 * MIN
    got = _send(nf, "n1")
    assert (got.status, got.handle, made) == ("sent", "x-apple-reminder://7", ["x-apple-reminder://7"])  # fmt: skip
    assert "may_be_out" not in got.raw and todo.calls == 1, "no second reminder"


def test_a_send_that_never_arrived_is_made_again():
    nf, todo, clock = _kit(True, SILENCE, "", "", "x-apple-reminder://2")
    _send(nf, "n1")
    clock[0] = T0 + 6 * MIN
    assert _send(nf, "n1").handle == "x-apple-reminder://2" and todo.calls == 4


def test_the_search_is_for_the_whole_id_among_open_reminders():
    script = find_script("loop-1", list_name="Loops")
    assert (
        'body ends with "notices:loop-1"' in script and "completed is false" in script
    )


@pytest.mark.parametrize("until", ["zzz", "2099", 5, None])
def test_a_damaged_pause_never_breaks_a_send(until):
    nf, todo, clock = _kit(None)
    nf.ledger.save_state(
        {"access_blocked": {"todo": {"why": "x", "since": "y", "until": until}}}
    )
    assert _send(nf, "n1").status in ("sent", "failed")


@pytest.mark.parametrize("entry", ["zzz", {}, {"until": "2099"}, {"why": "x", "since": "y", "until": "2099", "tries": "x"}])  # fmt: skip
@pytest.mark.parametrize("kind", ["access_blocked", "access_slow"])
def test_a_pause_that_is_not_one_counts_as_none(kind, entry):
    nf, todo, clock = _kit(None)
    nf.ledger.save_state({kind: {"todo": entry}})
    assert _send(nf, "n1").status == "sent" and nf.blocked() == {}
    nf.ledger.save_state({kind: "zzz"})
    todo.replies = [SILENCE]
    assert _send(nf, "n2").status == "failed" and "todo" in nf.blocked()


def test_macos_not_answering_in_time_is_unknown(monkeypatch):
    monkeypatch.setattr(_osascript, "on_macos", lambda: True)
    monkeypatch.setattr(_osascript, "_ask_permission", lambda app: time.sleep(1) or 0)
    assert _osascript.may_automate("x", timeout=0.01) is None


def test_macos_is_asked_only_by_a_channel_that_runs_on_it_and_can_find_its_copy(
    monkeypatch,
):
    asked = []
    monkeypatch.setattr(
        apple_reminders, "may_automate", lambda app: asked.append(app) or True
    )
    fake = AppleRemindersChannel("x", run=lambda *a, **k: "")
    assert fake.access_granted() is None and asked == []
    assert AppleRemindersChannel("x").access_granted() is True and len(asked) == 1
    monkeypatch.setattr(
        apple_calendar, "may_automate", lambda app: asked.append(app) or True
    )
    assert AppleCalendarChannel("x").access_granted() is True and len(asked) == 2


def test_a_search_that_keeps_failing_never_stops_the_reminder():
    nf, todo, clock = _kit(True, SILENCE)
    searches = []

    def find(notice):
        searches.append(notice.id)
        raise SILENCE

    todo.find = find
    _send(nf, "n1")
    clock[0] = T0 + 5 * MIN
    assert "looking for the earlier copy" in _send(nf, "n1").error
    clock[0] = T0 + 6 * MIN
    assert _send(nf, "n1").error.startswith("skipped: slow"), (
        "not in the same slow spell"
    )
    clock[0] = T0 + 15 * MIN
    assert _send(nf, "n1").status == "failed"
    clock[0] = T0 + 35 * MIN
    assert _send(nf, "n1").status == "sent" and _send(nf, "other").status == "sent"
    assert searches == ["n1", "n1"]


def test_elsewhere_than_on_a_mac_nothing_is_known(monkeypatch):
    monkeypatch.setattr(_osascript, "on_macos", lambda: False)
    assert _osascript.may_automate("com.apple.reminders") is None
