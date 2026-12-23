"""Demotion and the notification hook at their edges (#26): what could be replied to, what
ends a streak, when silence counts, and a report whose predecessor cannot be withdrawn."""

import json
from datetime import datetime, timedelta, timezone

import pytest

from notices import Action, Notice, Notifier, tools
from notices.channels.recording import RecordingChannel
from notices.demote import REPLIABLE, UNSEEN
from notices.ledger import Ledger
from notices.model import FEATURES, Capabilities

START = datetime(2026, 1, 5, 9, tzinfo=timezone.utc)
NO_READBACK = FEATURES - {"readback"}


class Clock:
    def __init__(self):
        self.now = START

    def __call__(self):
        return self.now


class Inbox:
    real = False

    def __init__(self, link="https://inbox.invalid/x"):
        self._link = link

    def poll(self, cursor):
        return [], cursor

    def link(self, token, kind, value=None):
        return self._link


def _notifier(*, features=FEATURES, max_actions=None, inbox=None, after=2, **settings):
    clock = Clock()
    channels = {name: RecordingChannel(name) for name in ("phone", "list")}
    for channel in channels.values():
        channel.capabilities = Capabilities(features=features, exposure="local", max_actions=max_actions)
    base = {
        "default": ["list"],
        "routes": [{"match": {"tier": 1}, "channels": ["phone"]}],
        "demote": {"after": after, "within": "1h"},
    }
    ledger = Ledger({})
    nf = Notifier({**base, **settings}, ledger=ledger, channels=channels, clock=clock, inbox=inbox or Inbox())
    return nf, clock


def _ask(i, **kw):
    return Notice.reminder(f"n{i}", f"Approve {i}", urgency="urgent", project="app", **kw)


def _send(nf, clock, notice, *, poll=True):
    got = nf.send(notice)
    clock.now += timedelta(hours=2)
    if poll:
        nf.poll()
    return [r.channel for r in got]


# --------------------------------------------------------- what could be replied to

LOOK = Action("view", label="Look", url="https://a.example")
DONE = Action("done")


@pytest.mark.parametrize(
    ("features", "actions", "link", "repliable"),
    [
        (NO_READBACK, (LOOK, DONE), "https://i.invalid/x", True),
        (NO_READBACK, (LOOK, LOOK, DONE), "https://i.invalid/x", False),  # no room left for Done
        (NO_READBACK, (DONE,), None, False),  # the inbox makes no link for it
        (NO_READBACK - {"actions"}, (DONE,), "https://i.invalid/x", False),
        (FEATURES, (LOOK, LOOK, DONE), None, True),  # read back: no button needed
        (FEATURES, (LOOK,), "https://i.invalid/x", False),
    ],
)
def test_a_copy_can_be_replied_to_only_with_the_buttons_it_got(features, actions, link, repliable):
    nf, _ = _notifier(features=features, max_actions=2, inbox=Inbox(link))
    [got] = nf.send(Notice("n", "t", actions=actions, urgency="urgent", project="app"))
    assert bool(got.raw.get(REPLIABLE)) is repliable


# --------------------------------------------------------------- what ends a streak


def _lose_a_copy_to_another(nf, clock, i):
    """Notice ``i`` interrupts, then ranks quieter: its copy is withdrawn as replaced."""
    nf.send(_ask(i))
    nf.send(Notice.reminder(f"n{i}", f"Approve {i}", urgency="low", project="app"))
    assert nf.ledger.receipts(f"n{i}")["phone"].status == "retracted"
    clock.now += timedelta(hours=2)
    nf.poll()


def test_a_copy_that_was_replaced_does_not_end_the_streak():
    nf, clock = _notifier(tiers=[{"match": {"urgency": "low"}, "tier": 3}])
    _send(nf, clock, _ask(1))
    _lose_a_copy_to_another(nf, clock, 2)
    assert _send(nf, clock, _ask(3)) == ["list"], "two in a row had no reply"


def test_a_real_retraction_still_ends_it():
    nf, clock = _notifier(tiers=[{"match": {"urgency": "low"}, "tier": 3}])
    _send(nf, clock, _ask(1))
    _lose_a_copy_to_another(nf, clock, 2)
    nf.retract("n2")
    assert _send(nf, clock, _ask(3)) == ["phone"]


@pytest.mark.parametrize("status", ["scheduled", "deferred"])
def test_a_copy_replaced_before_it_arrived_was_not_ignored(status):
    nf, clock = _notifier()
    if status == "deferred":
        nf.channel("phone").capabilities = Capabilities(features=FEATURES - {"schedule"}, exposure="local")
    _send(nf, clock, _ask(1))
    [later] = nf.send(_ask(2, at=clock.now + timedelta(hours=1)))
    assert later.status == status
    [gone] = nf.retract("n2", reason="replaced")
    assert gone.raw[UNSEEN] is True
    clock.now += timedelta(hours=5)
    nf.poll()
    assert _send(nf, clock, _ask(3)) == ["phone"], "one notice went unanswered, not two"


# ------------------------------------------------------------- when silence counts


def _real(channel):
    """A channel that is read back at most every quarter of an hour."""
    channel.real = True


def test_silence_does_not_count_while_a_list_that_could_hold_a_reply_is_not_read(monkeypatch):
    monkeypatch.setenv("NOTICES_ALLOW_UNDER_TEST", "1")
    nf, clock = _notifier()
    _real(nf.channel("phone"))
    nf.poll()
    _send(nf, clock, _ask(1)), _send(nf, clock, _ask(2), poll=False)
    monkeypatch.setattr(nf, "_held_off", lambda name: "skipped: blocked" if name == "phone" else None)
    nf.poll()  # the inbox is read, the phone's list is not
    monkeypatch.undo()
    monkeypatch.setenv("NOTICES_ALLOW_UNDER_TEST", "1")
    assert [r.channel for r in nf.send(_ask(3))] == ["phone"]
    nf.poll()
    assert [r.channel for r in nf.send(_ask(4))] == ["list"], "now both windows were looked at"


def test_a_list_never_read_says_nothing(monkeypatch):
    nf, clock = _notifier()
    _send(nf, clock, _ask(1), poll=False), _send(nf, clock, _ask(2), poll=False)
    _real(nf.channel("phone"))  # under a test run it is not read
    nf.poll()
    assert nf.ledger.state().get("read_at") is None


def test_lists_read_at_different_times_do_not_hold_each_other_up(monkeypatch):
    """Two lists, never both due in one poll: what counts is when each was read last."""
    monkeypatch.setenv("NOTICES_ALLOW_UNDER_TEST", "1")
    nf, clock = _notifier(routes=[{"match": {"tier": 1}, "channels": ["phone", "list"]}])
    for name in ("phone", "list"):
        _real(nf.channel(name))
    nf.send(_ask(1))
    state = nf.ledger.state()
    state["readback_at"] = {"phone": START.isoformat(), "list": (START + timedelta(minutes=8)).isoformat()}
    nf.ledger.save_state(state)
    seen = []
    for _ in range(12):
        clock.now += timedelta(minutes=5)
        nf.poll()
        seen.append(nf.ledger.state()["read_at"])
    assert seen == sorted(seen), "it never goes back"
    assert clock.now - datetime.fromisoformat(seen[-1]) <= timedelta(minutes=15)


def test_a_list_that_fails_quietly_again_is_not_a_look(monkeypatch):
    monkeypatch.setenv("NOTICES_ALLOW_UNDER_TEST", "1")
    nf, clock = _notifier()
    phone = nf.channel("phone")
    _send(nf, clock, _ask(1), poll=False)

    def refused(receipts):
        raise PermissionError("not allowed")

    phone.poll, phone.access_problem = refused, lambda error: "access refused"
    nf.poll()
    assert nf.errors
    clock.now += timedelta(days=1)
    nf.poll()
    assert not nf.errors, "it is said once"
    assert nf.ledger.state().get("read_at") is None


def test_a_skipped_list_with_nothing_to_reply_to_holds_nothing_up(monkeypatch):
    monkeypatch.setenv("NOTICES_ALLOW_UNDER_TEST", "1")
    nf, clock = _notifier()
    _real(nf.channel("list"))
    nf.send(Notice("plain", "for the list"))
    _send(nf, clock, _ask(1)), _send(nf, clock, _ask(2), poll=False)
    monkeypatch.setattr(nf, "_held_off", lambda name: "skipped: blocked" if name == "list" else None)
    nf.poll()
    assert nf.ledger.state()["read_at"] == clock.now.isoformat()


# ------------------------------------------------------------------------ the hook


def _hook(nf, **more):
    payload = {
        "hook_event_name": "Notification", "session_id": "s", "cwd": "/w/app",
        "notification_type": "permission_prompt", "message": "Allow Bash?", **more,
    }  # fmt: skip
    with tools.using(nf):
        return tools.hook(json.dumps(payload))


def _hook_notifier():
    nf, clock = _notifier(
        demote={},
        tiers=[{"match": {"kind": "permission-prompt"}, "tier": 3, "during": "night"}],
        intervals={"night": {"times": ["22:00-07:00"], "tz": "UTC"}},
    )
    return nf, clock


def _stuck(channel):
    """The channel fails to withdraw; returns what puts it right."""
    works = channel.retract

    def fails(*a, **k):
        raise OSError("down")

    channel.retract = fails
    return lambda: setattr(channel, "retract", works)


def test_a_report_is_sent_though_the_one_before_cannot_be_withdrawn():
    nf, clock = _hook_notifier()
    nf.channel("list").capabilities = Capabilities(features=FEATURES - {"update"}, exposure="local")
    clock.now = START.replace(hour=23)
    first = _hook(nf)
    assert [r["channel"] for r in first["receipts"]] == ["list"]
    mend = _stuck(nf.channel("list"))
    clock.now += timedelta(hours=13)
    second = _hook(nf, message="Allow Edit?")
    assert [(r["channel"], r["status"]) for r in second["receipts"]] == [("phone", "sent")], "ranked at its own time"
    assert second["id"] != first["id"]
    assert nf.ledger.receipts(first["id"])["list"].status == "withdrawing", "still known, and tried again"
    third = _hook(nf, message="Allow Write?")
    assert third["id"] == second["id"], "its copy was withdrawn, so the id is free"
    mend()
    nf.tick()
    assert nf.ledger.receipts(first["id"])["list"].status == "retracted"
    assert _hook(nf)["id"] == first["id"]
    live = [i for i in nf.ledger.ids() if any(r.live for r in nf.ledger.receipts(i).values())]
    assert live == [first["id"]], "one report is out, the last"


def test_reports_that_cannot_be_withdrawn_each_keep_an_id():
    nf, _ = _hook_notifier()
    _stuck(nf.channel("phone"))
    ids = [_hook(nf, message=f"Allow {n}?")["id"] for n in range(3)]
    assert len(set(ids)) == 3
    assert [o["notice"].description for o in nf.channel("phone").outbox] == ["Allow 0?", "Allow 1?", "Allow 2?"]


# --------------------------------------------------------------- one scan a send


def test_a_first_send_reads_the_whole_ledger_once(monkeypatch):
    nf, clock = _notifier(routes=[{"match": {"tier": 1}, "channels": ["phone", "list"]}])
    for i in range(3):
        _send(nf, clock, _ask(i), poll=False)
    scans, ids = [], nf.ledger.ids
    monkeypatch.setattr(nf.ledger, "ids", lambda: scans.append(1) or ids())
    nf.send(_ask(9))
    assert len(scans) == 1
    nf.send(_ask(10))
    assert len(scans) == 2, "nothing is remembered from one send to the next"
