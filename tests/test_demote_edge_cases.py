"""Demotion and the notification hook at their edges (#26): what could be replied to, what
ends a streak, when silence counts, and a report whose predecessor cannot be withdrawn."""

import json
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from notices import Action, Notice, Notifier, tools
from notices.channels.recording import RecordingChannel
from notices.demote import REPLIABLE, UNSEEN
from notices.ledger import JsonFiles, Ledger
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
    nf, clock = _notifier(features=NO_READBACK, tiers=[{"match": {"urgency": "low"}, "tier": 3}])
    _send(nf, clock, _ask(1))
    _lose_a_copy_to_another(nf, clock, 2)
    assert _send(nf, clock, _ask(3)) == ["phone"], "nobody had the time to ignore the second"
    assert _send(nf, clock, _ask(4)) == ["list"], "the first and the third had no reply"


def test_an_answered_notice_ends_it_though_its_copy_was_replaced_later():
    nf, clock = _notifier(tiers=[{"match": {"urgency": "low"}, "tier": 3}])
    _send(nf, clock, _ask(1))
    nf.send(_ask(2))
    nf.ledger.save_state({**nf.ledger.state(), "answered": ["n2"]})
    nf.retract("n2", reason="replaced")
    assert nf.ledger.receipts("n2")["phone"].raw[UNSEEN] is True
    clock.now += timedelta(hours=2)
    nf.poll()
    _send(nf, clock, _ask(3))
    assert _send(nf, clock, _ask(4)) == ["phone"], "one in a row, not two"


@pytest.mark.parametrize("features", [FEATURES, NO_READBACK])
def test_a_copy_replaced_before_a_reply_was_looked_for_was_not_ignored(features):
    """Its reply, on the list or in the inbox, may have come and cannot be told any more."""
    nf, clock = _notifier(features=features)
    for i in (1, 2):
        nf.send(_ask(i))
        clock.now += timedelta(hours=2)
        [gone] = nf.retract(f"n{i}", reason="replaced")
        assert gone.raw[UNSEEN] is True
        nf.poll()
    assert _send(nf, clock, _ask(3)) == ["phone"]


def test_a_reply_on_a_list_that_waits_for_a_withdrawal_may_be_lost():
    nf, clock = _notifier()
    nf.send(_ask(1)), nf.send(_ask(2)), nf.send(_ask(9))
    mend = _stuck(nf.channel("phone"))
    for i in (1, 2):
        nf.retract(f"n{i}", reason="replaced")
    clock.now += timedelta(hours=2)
    nf.poll()  # the list is read for the last one only
    mend()
    assert [r.raw.get(UNSEEN) for r in nf.tick()] == [True, True]


def test_a_copy_without_a_time_was_not_ignored():
    nf, clock = _notifier()
    nf.send(_ask(1))
    record = nf.ledger.store["n1"]
    record["receipts"]["phone"]["at"] = None
    nf.ledger.store["n1"] = record
    clock.now += timedelta(hours=2)
    nf.poll()
    assert nf.retract("n1", reason="replaced")[0].raw[UNSEEN] is True


def test_a_withdrawn_copy_keeps_its_marks_and_what_its_channel_says():
    nf, _ = _notifier()
    nf.send(_ask(1))
    phone = nf.channel("phone")
    phone.retract = lambda prev, reason: replace(prev, raw={"tier": 9, "etag": "new"})
    [gone] = nf.retract("n1", reason="replaced")
    assert (gone.raw["tier"], gone.raw["etag"]) == (1, "new")


def test_a_channel_is_told_the_first_reason_again():
    nf, _ = _notifier()
    nf.send(_ask(1))
    mend = _stuck(nf.channel("phone"))
    nf.retract("n1", reason="done")
    mend()
    told, works = [], nf.channel("phone").retract
    nf.channel("phone").retract = lambda prev, reason: told.append(reason) or works(prev, reason=reason)
    nf.retract("n1", reason="replaced")
    assert told == ["done"], "a to-do is completed, not deleted"


def test_without_demotion_a_copy_is_not_marked_unseen():
    nf, clock = _notifier(demote={})
    nf.send(_ask(1, at=clock.now + timedelta(hours=1)))
    assert UNSEEN not in nf.retract("n1", reason="replaced")[0].raw


def test_a_real_retraction_still_ends_it():
    nf, clock = _notifier(features=NO_READBACK, tiers=[{"match": {"urgency": "low"}, "tier": 3}])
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


def test_a_reply_that_may_have_gone_with_a_replaced_copy_is_not_silence():
    """The person ticked both off, and both were replaced before the list was read."""
    nf, clock = _notifier(tiers=[{"match": {"urgency": "low"}, "tier": 3}])
    for i in (1, 2):
        nf.send(_ask(i))
        nf.send(Notice.reminder(f"n{i}", f"Approve {i}", urgency="low", project="app"))
        assert nf.ledger.receipts(f"n{i}")["phone"].raw[UNSEEN] is True
    clock.now += timedelta(hours=2)
    nf.poll()
    assert _send(nf, clock, _ask(3)) == ["phone"]


def test_a_list_read_after_the_window_says_the_replaced_copy_was_ignored():
    nf, clock = _notifier(tiers=[{"match": {"urgency": "low"}, "tier": 3}])
    for i in (1, 2):
        _send(nf, clock, _ask(i))
        nf.send(Notice.reminder(f"n{i}", f"Approve {i}", urgency="low", project="app"))
        assert UNSEEN not in nf.ledger.receipts(f"n{i}")["phone"].raw
    assert _send(nf, clock, _ask(3)) == ["list"]


def test_a_copy_that_came_while_it_could_not_be_withdrawn_was_seen():
    nf, clock = _notifier(features=NO_READBACK)
    nf.send(_ask(1, at=clock.now + timedelta(hours=1)))
    mend = _stuck(nf.channel("phone"))
    [left] = nf.retract("n1", reason="replaced")
    assert left.status == "withdrawing" and left.raw[UNSEEN] is True
    clock.now += timedelta(hours=5)
    nf.poll()  # its buttons still work: the inbox was looked at, and holds no reply
    mend()
    [gone] = nf.tick()
    assert gone.status == "retracted" and UNSEEN not in gone.raw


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
    assert _send(nf, clock, _ask(3)) == ["phone"]


def test_lists_read_at_different_times_do_not_hold_each_other_up(monkeypatch):
    """Two lists, never both due in one poll: what counts is when each was read last."""
    monkeypatch.setenv("NOTICES_ALLOW_UNDER_TEST", "1")
    nf, clock = _notifier(routes=[{"match": {"tier": 1}, "channels": ["phone", "list"]}])
    for name in ("phone", "list"):
        _real(nf.channel(name))
    nf.send(_ask(1)), nf.send(_ask(2))
    state = nf.ledger.state()
    state["readback_at"] = {"phone": START.isoformat(), "list": (START + timedelta(minutes=8)).isoformat()}
    nf.ledger.save_state(state)
    for _ in range(16):
        clock.now += timedelta(minutes=5)
        nf.poll()
    assert [r.channel for r in nf.send(_ask(3))] == ["list"]


@pytest.mark.parametrize("inbox", [Inbox(), None])
def test_replies_that_are_not_acknowledged_yet_are_not_silence(inbox):
    """A host settles the replies of ``poll(commit=False)`` one by one, and may send meanwhile."""
    nf, clock = _notifier()
    nf.inbox = inbox
    phone = nf.channel("phone")
    phone.capabilities = Capabilities(features=FEATURES - {"actions"}, exposure="local")
    _send(nf, clock, Notice("earlier", "read back, long ago"))
    nf.send(_ask(1)), nf.send(_ask(2))
    for i in (1, 2):
        phone.act(f"n{i}", "done")
    clock.now += timedelta(hours=2)
    assert {e.subject for e in nf.poll(commit=False)} == {"n1", "n2"}
    assert nf.route(_ask(3)) == ["phone"]
    nf.ack()
    assert nf.route(_ask(3)) == ["phone"]


def test_one_list_that_is_refused_does_not_count_for_the_others(monkeypatch):
    monkeypatch.setenv("NOTICES_ALLOW_UNDER_TEST", "1")
    nf, clock = _notifier()
    nf.send(Notice("old", "on the list", actions=(DONE,)))
    monkeypatch.setattr(nf, "_held_off", lambda name: "skipped: blocked" if name == "list" else None)
    assert [_send(nf, clock, _ask(i)) for i in range(1, 4)] == [["phone"], ["phone"], ["list"]]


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
    _send(nf, clock, _ask(2))
    assert _send(nf, clock, _ask(3)) == ["phone"]


def test_a_skipped_list_with_nothing_to_reply_to_holds_nothing_up(monkeypatch):
    monkeypatch.setenv("NOTICES_ALLOW_UNDER_TEST", "1")
    nf, clock = _notifier()
    _real(nf.channel("list"))
    nf.send(Notice("plain", "for the list"))
    _send(nf, clock, _ask(1)), _send(nf, clock, _ask(2), poll=False)
    monkeypatch.setattr(nf, "_held_off", lambda name: "skipped: blocked" if name == "list" else None)
    nf.poll()
    assert [r.channel for r in nf.send(_ask(3))] == ["list"]


@pytest.mark.parametrize("polled_again", [True, False])
@pytest.mark.parametrize("features", [FEATURES, NO_READBACK])
def test_a_clock_that_was_a_year_ahead_leaves_nothing_behind(features, polled_again):
    nf, clock = _notifier(features=features)
    right, clock.now = clock.now, clock.now + timedelta(days=365)
    nf.poll()
    clock.now = right
    if polled_again:
        nf.poll()
    for i in range(4):
        clock.now += timedelta(minutes=1)
        assert [r.channel for r in nf.send(_ask(i))] == ["phone"], "nobody had an hour to answer"


def test_a_list_read_in_the_future_is_read_again_now(monkeypatch):
    monkeypatch.setenv("NOTICES_ALLOW_UNDER_TEST", "1")
    nf, clock = _notifier()
    _real(nf.channel("phone"))
    nf.send(_ask(1))
    nf.ledger.save_state({**nf.ledger.state(), "readback_at": {"phone": (clock.now + timedelta(days=9)).isoformat()}})
    nf.poll()
    assert nf.ledger.state()["readback_at"]["phone"] == clock.now.isoformat()


@pytest.mark.parametrize("demote", [{}, {"after": 2, "within": "1h"}])
@pytest.mark.parametrize("damage", [{"readback_at": [1]}, {"readback_at": {"phone": 5}}, {"read_at": 5}, {"readback_at": "x"}])
def test_a_damaged_state_stops_no_poll(monkeypatch, demote, damage):
    monkeypatch.setenv("NOTICES_ALLOW_UNDER_TEST", "1")
    nf, _ = _notifier(demote=demote)
    _real(nf.channel("phone"))
    nf.send(_ask(1))
    nf.ledger.save_state({**nf.ledger.state(), **damage})
    nf.poll()
    assert not nf.errors
    nf.send(_ask(2))
    monkeypatch.setattr(nf, "_held_off", lambda name: "skipped: blocked")
    nf.ledger.save_state({**nf.ledger.state(), **damage})
    nf.poll()


class NoSecret(Inbox):
    def __init__(self):
        self.asked = 0

    def link(self, token, kind, value=None):
        self.asked += 1
        raise RuntimeError("the secret is missing")


def test_an_inbox_without_its_secret_fails_the_copies_not_the_send():
    inbox = NoSecret()
    nf, _ = _notifier(features=NO_READBACK, inbox=inbox, routes=[{"match": {"tier": 1}, "channels": ["phone", "list"]}])
    got = {r.channel: r for r in nf.send(_ask(1))}
    assert {name: r.status for name, r in got.items()} == {"phone": "failed", "list": "failed"}, "each says so itself"
    assert "secret" in got["phone"].error and not got["phone"].raw.get(REPLIABLE)


def test_no_secret_is_read_for_a_copy_that_a_test_run_does_not_send():
    inbox = NoSecret()
    nf, _ = _notifier(features=NO_READBACK, inbox=inbox)
    _real(nf.channel("phone"))
    [got] = nf.send(_ask(1))
    assert got.status == "held" and inbox.asked == 0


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


def test_a_channel_that_never_withdraws_fills_no_ledger(monkeypatch):
    monkeypatch.setenv("NOTICES_ALLOW_UNDER_TEST", "1")
    nf, clock = _hook_notifier()
    phone, asked = nf.channel("phone"), []

    def refused(*a, **k):
        asked.append(1)
        raise OSError("405")

    phone.retract = refused
    for n in range(12):
        clock.now += timedelta(hours=25)
        before = len(asked)
        assert _hook(nf, message=f"Allow {n}?")["receipts"][0]["status"] == "sent"
        assert len(asked) - before <= 1, "the older ones are left to tick"
    assert len(phone.outbox) == 12
    assert len(nf.ledger.ids()) <= tools.MAX_STUCK + 2
    before = len(asked)
    nf.tick()
    assert len(asked) - before <= tools.MAX_STUCK


def _statuses(nf):
    return [r.status for i in nf.ledger.ids() for r in nf.ledger.receipts(i).values()]


def test_the_oldest_is_given_up_and_its_record_says_so(monkeypatch):
    monkeypatch.setenv("NOTICES_ALLOW_UNDER_TEST", "1")
    nf, clock = _hook_notifier()
    _stuck(nf.channel("phone"))
    _stuck(nf.channel("list"))  # where the reports of the night go
    first = _hook(nf)["id"]
    for n in range(tools.MAX_STUCK):
        clock.now += timedelta(hours=9)
        _hook(nf, message=f"Allow {n}?")
    assert "orphaned" not in _statuses(nf)
    clock.now += timedelta(hours=1)
    _hook(nf, message="last")
    [gone] = nf.ledger.receipts(first).values()
    assert gone.status == "orphaned" and "given up" in gone.notes[0]
    assert _statuses(nf).count("orphaned") == 1


def test_a_short_outage_gives_nothing_up(monkeypatch):
    monkeypatch.setenv("NOTICES_ALLOW_UNDER_TEST", "1")
    nf, clock = _hook_notifier()
    mend = _stuck(nf.channel("phone"))
    for n in range(8):
        clock.now += timedelta(minutes=1)
        _hook(nf, message=f"Allow {n}?")
    mend()
    nf.tick()
    assert _statuses(nf) == ["retracted"] * 7 + ["sent"]


def test_a_test_run_gives_nothing_up():
    nf, clock = _hook_notifier()
    _stuck(nf.channel("phone"))
    for n in range(8):
        clock.now += timedelta(hours=25)
        _hook(nf, message=f"Allow {n}?")
    assert "orphaned" not in _statuses(nf)


_PHONE = {"notice_id": "x", "channel": "phone", "status": "sent"}
_NOTICE = Notice("x", "t").to_dict()


@pytest.mark.parametrize("suffix", ["", ":2"])
@pytest.mark.parametrize(
    "record",
    [
        {"notice": _NOTICE, "receipts": {"phone": {"status": "sent"}}, "token": "t"},
        {"notice": _NOTICE, "receipts": {"phone": None}, "token": "t"},
        {"receipts": {"phone": _PHONE}},
        {"notice": {**_NOTICE, "urgency": "weird"}, "receipts": {"phone": _PHONE}},
        {"notice": _NOTICE, "receipts": {"phone": {**_PHONE, "status": "withdrawing", "at": 5}}, "token": "t"},
    ],
)
def test_a_damaged_record_stops_no_report(record, suffix):
    nf, _ = _hook_notifier()
    first = _hook(nf)["id"]
    nf.ledger.store[first + suffix] = record
    got = _hook(nf, message="b")
    assert got["receipts"][0]["status"] == "sent" and got["id"] != first + suffix


def test_a_damaged_record_that_is_to_be_given_up_stops_no_report(monkeypatch):
    monkeypatch.setenv("NOTICES_ALLOW_UNDER_TEST", "1")
    nf, clock = _hook_notifier()
    _stuck(nf.channel("phone"))
    first = _hook(nf)["id"]
    for n in range(tools.MAX_STUCK + 1):
        clock.now += timedelta(hours=1)
        _hook(nf, message=f"Allow {n}?")
    nf.ledger.store[first] = {k: v for k, v in nf.ledger.store[first].items() if k != "notice"}
    clock.now += timedelta(hours=24)
    assert _hook(nf, message="last")["receipts"][0]["status"] == "sent"


def test_a_time_that_is_none_is_the_oldest():
    nf, _ = _hook_notifier()
    _stuck(nf.channel("phone"))
    first = _hook(nf)["id"]
    _hook(nf, message="b")
    record = nf.ledger.store[first]
    record["receipts"]["phone"]["at"] = 5
    nf.ledger.store[first] = record
    assert _hook(nf, message="c")["receipts"][0]["status"] == "sent"


def test_a_file_that_is_no_record_is_passed_over(tmp_path):
    files = JsonFiles(tmp_path)
    files["a"] = {"notice": {}}
    (tmp_path / "junk.json").write_text("5")
    (tmp_path / "odd.json").write_text('{"key": 5}')
    assert list(files) == ["a"]


def test_the_ledger_is_locked_from_the_first_look_to_the_send(tmp_path, monkeypatch):
    nf, _ = _hook_notifier()
    nf.ledger.store = JsonFiles(tmp_path)
    _hook(nf)
    held, phone = [], nf.channel("phone")
    ids, send = nf.ledger.ids, phone.send
    depth = lambda: getattr(nf.ledger.store._held, "depth", 0)  # noqa: E731
    monkeypatch.setattr(nf.ledger, "ids", lambda: held.append(depth()) or ids())
    monkeypatch.setattr(phone, "send", lambda *a, **k: held.append(depth()) or send(*a, **k))
    _hook(nf, message="b")
    assert len(held) >= 2 and all(held)


def test_an_id_in_the_middle_that_was_pruned_hides_no_later_one():
    nf, _ = _hook_notifier()
    mend = _stuck(nf.channel("phone"))
    first, second = _hook(nf)["id"], _hook(nf, message="b")["id"]
    mend()
    nf.tick()
    del nf.ledger.store[first]
    assert _hook(nf, message="c")["id"] == first
    assert not any(r.live for r in nf.ledger.receipts(second).values()), "one report is out"


def test_a_real_retraction_that_failed_stays_one():
    nf, _ = _hook_notifier()
    _stuck(nf.channel("phone"))
    first = _hook(nf)["id"]
    nf.retract(first, reason="done")
    _hook(nf, message="b")
    nf.retract(first, reason="replaced")
    assert nf.ledger.receipts(first)["phone"].raw["withdraw_reason"] == "done"


def test_another_id_that_only_starts_the_same_is_left_alone():
    nf, _ = _hook_notifier()
    first = _hook(nf)["id"]
    nf.send(Notice(f"{first}:x", "mine"))
    _hook(nf, message="b")
    assert any(r.live for r in nf.ledger.receipts(f"{first}:x").values())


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
