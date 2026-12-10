"""Demoting an ignored sender, and the Claude Code notification hook (#11)."""

import json
from datetime import datetime, timedelta, timezone

import pytest

from notices import Notice, Notifier, tools
from notices.channels.recording import RecordingChannel

START = datetime(2026, 1, 5, 9, tzinfo=timezone.utc)


class Clock:
    now = START

    def __call__(self):
        return self.now


def _notifier(**settings):
    clock = Clock()
    chs = {name: RecordingChannel(name) for name in ("phone", "list")}
    base = {
        "default": ["list"],
        "routes": [{"match": {"tier": 1}, "channels": ["phone"]}],
        "demote": {"after": 2, "within": "1h"},
    }
    nf = Notifier({**base, **settings}, ledger={}, channels=chs, clock=clock)
    return nf, clock


def _ask(i, **kw):
    kw.setdefault("project", "app")
    return Notice.reminder(f"n{i}", f"Approve {i}", urgency="urgent", **kw)


def _send(nf, clock, notice, *, poll=True):
    got = nf.send(notice)
    clock.now += timedelta(hours=2)
    if poll:
        nf.poll()
    return [r.channel for r in got]


def test_a_sender_ignored_twice_is_demoted_and_stays_so():
    nf, clock = _notifier()
    assert [_send(nf, clock, _ask(i)) for i in (1, 2)] == [["phone"], ["phone"]]
    third = nf.send(_ask(3))
    assert [r.channel for r in third] == ["list"]
    assert any("got no reply" in note for note in third[0].notes)
    clock.now += timedelta(hours=2)
    nf.poll()
    assert _send(nf, clock, _ask(4)) == ["list"]
    # Sent again unchanged, nothing reaches a channel it was not on.
    assert [r.channel for r in nf.send(_ask(1))] == ["phone"]
    assert [r.channel for r in nf.send(_ask(3))] == ["list"]


@pytest.mark.parametrize("other", [{"project": "else"}, {"kind": "deploy"}])
def test_another_sender_is_not_demoted(other):
    nf, clock = _notifier()
    _send(nf, clock, _ask(1)), _send(nf, clock, _ask(2))
    assert _send(nf, clock, _ask(3, **other)) == ["phone"]


def test_a_retraction_ends_the_streak():
    nf, clock = _notifier()
    _send(nf, clock, _ask(1)), _send(nf, clock, _ask(2))
    nf.retract("n2")
    assert _send(nf, clock, _ask(3)) == ["phone"]


def test_silence_does_not_count_until_replies_were_looked_for():
    nf, clock = _notifier()
    for i in (1, 2, 3):
        assert _send(nf, clock, _ask(i), poll=False) == ["phone"]


def test_off_by_default_and_a_bad_setting_is_refused():
    nf, clock = _notifier(demote={})
    assert [_send(nf, clock, _ask(i)) for i in range(5)] == [["phone"]] * 5
    with pytest.raises(ValueError, match="within"):
        _notifier(demote={"within": "soon"})


def test_the_hook_sends_each_permission_prompt_and_an_idle_one_once():
    nf, _ = _notifier(demote={}, tiers=[{"match": {"kind": "idle-prompt"}, "tier": 0}],
                      routes=[{"match": {"tier": 1}, "channels": ["phone"]},
                              {"match": {"tier": 0}, "channels": []}])
    payload = {"hook_event_name": "Notification", "session_id": "s", "cwd": "/w/app",
               "notification_type": "permission_prompt", "message": "Allow Bash?"}
    with tools.using(nf):
        first = tools.hook(json.dumps(payload))
        tools.hook(json.dumps(payload))
        idle = tools.hook(json.dumps({**payload, "notification_type": "idle_prompt"}))
    assert [r["channel"] for r in first["receipts"]] == ["phone"]
    ops = [o["op"] for o in nf.channel("phone").outbox]
    assert ops == ["send", "retract", "send"]
    assert idle["receipts"] == []
