"""A send that got no answer may have arrived: withdrawing it, and a copy ticked meanwhile (#37)."""

import json
from datetime import datetime, timedelta, timezone

import pytest

from notices import Notice, Notifier, tools
from notices.channels import apple_calendar, apple_reminders
from notices.channels.apple_calendar import AppleCalendarChannel
from notices.channels.apple_reminders import AppleRemindersChannel
from notices.channels.recording import RecordingChannel
from notices.model import FEATURES, Capabilities

T0 = datetime(2026, 1, 5, 9, tzinfo=timezone.utc)
SILENCE = RuntimeError("osascript timed out after 60s")
MIN = timedelta(minutes=1)


@pytest.fixture(autouse=True)
def _real_path(monkeypatch):
    monkeypatch.setenv("NOTICES_ALLOW_UNDER_TEST", "1")


class Slow(RecordingChannel):
    """A channel whose next sends get no answer, and which can look for its copies."""

    real = True  # so it is left alone for a while after a silence

    def __init__(self, name="todo", *, features=FEATURES):
        super().__init__(name)
        self.capabilities = Capabilities(features=features, exposure="local")
        self.silent, self.open, self.ticked, self.looks = 1, None, None, 0

    def send(self, notice, **kw):
        if self.silent:
            self.silent -= 1
            raise SILENCE
        return super().send(notice, **kw)

    def find(self, notice):
        self.looks += 1
        if isinstance(self.open, Exception):
            raise self.open
        return self.open

    def _find_ticked(self, notice, since):
        made, handle = self.ticked or (None, None)
        return handle if made and made >= since else None

    def access_problem(self, error):
        return "no answer" if error is SILENCE else None

    def access_granted(self):
        return True

    @property
    def ops(self):
        return [(o["op"], o.get("handle")) for o in self.outbox]


def _kit(**kw):
    todo, clock = Slow(**kw), [T0]
    nf = Notifier({"default": ["todo"]}, ledger={}, channels={"todo": todo}, clock=lambda: clock[0])  # fmt: skip
    return nf, todo, clock


def _status(nf, id="n1"):
    return nf.ledger.receipts(id)["todo"]


def _call(id="n1", **kw):
    return Notice.reminder(id=id, title="Call the bank", **kw)


def test_a_copy_that_arrived_unseen_is_withdrawn():
    nf, todo, clock = _kit()
    assert nf.send(_call())[0].status == "failed"
    todo.open, clock[0] = "rec-9", T0 + 6 * MIN
    [got] = nf.retract("n1")
    assert (got.status, got.handle) == ("retracted", "rec-9")
    assert todo.ops == [("retract", "rec-9")]
    assert "may_be_out" not in _status(nf).raw


def test_a_send_that_never_arrived_has_nothing_to_withdraw():
    nf, todo, clock = _kit()
    nf.send(_call())
    clock[0] = T0 + 6 * MIN
    assert nf.retract("n1") == [] and todo.ops == []
    assert _status(nf).status == "failed" and "may_be_out" not in _status(nf).raw
    assert nf.retract("n1") == [] and todo.looks == 1


def test_a_send_that_was_refused_is_not_looked_for():
    nf, todo, clock = _kit()
    todo.send = lambda notice, **kw: (_ for _ in ()).throw(ValueError("no such list"))
    nf.send(_call())
    assert nf.retract("n1") == [] and todo.looks == 0


def test_while_the_channel_is_left_alone_the_withdrawal_waits_for_the_next_tick():
    nf, todo, clock = _kit()
    nf.send(_call())
    todo.open, clock[0] = "rec-9", T0 + MIN  # still in the pause after the silence
    [got] = nf.retract("n1", reason="cancelled")
    assert got.status == "withdrawing" and todo.looks == 0
    clock[0] = T0 + 6 * MIN
    assert [r.status for r in nf.tick()] == ["retracted"]
    assert todo.outbox == [{"op": "retract", "handle": "rec-9", "reason": "cancelled"}]


def test_a_search_that_fails_is_tried_again():
    nf, todo, clock = _kit()
    nf.send(_call())
    todo.open, clock[0] = SILENCE, T0 + 6 * MIN
    assert nf.retract("n1")[0].status == "withdrawing"
    todo.open, clock[0] = None, T0 + timedelta(hours=1)
    assert [r.status for r in nf.tick()] == ["retracted"] and todo.ops == []
    assert nf.tick() == []


def test_a_deferred_copy_whose_send_got_no_answer_is_looked_for_too():
    nf, todo, clock = _kit(features=FEATURES - {"schedule"})
    nf.send(_call(at=T0 + 10 * MIN))
    assert _status(nf).status == "deferred"
    clock[0] = T0 + 11 * MIN
    nf.tick()
    assert _status(nf).status == "deferred" and "may_be_out" in _status(nf).raw
    todo.open, clock[0] = "rec-9", T0 + 20 * MIN
    assert nf.retract("n1")[0].status == "retracted"
    assert todo.ops == [("retract", "rec-9")]


def test_a_withdrawal_that_waits_and_a_new_send_make_one_copy():
    nf, todo, clock = _kit()
    nf.send(_call())
    clock[0] = T0 + MIN
    nf.retract("n1")
    todo.open, clock[0] = "rec-9", T0 + 6 * MIN
    [got] = nf.send(_call())
    assert (got.status, got.handle) == ("sent", "rec-9")
    assert todo.ops == [("update", "rec-9")]


def test_a_copy_ticked_before_the_retry_is_not_made_again():
    nf, todo, clock = _kit()
    nf.send(_call())
    todo.ticked, clock[0] = (T0, "rec-9"), T0 + 6 * MIN
    [got] = nf.send(_call())
    assert (got.status, got.handle) == ("sent", "rec-9") and todo.ops == []
    todo.act("n1", "done")
    assert [(e.subject, e.type) for e in nf.poll()] == [("n1", "done")]


def test_one_ticked_in_an_earlier_life_of_the_id_does_not_count():
    nf, todo, clock = _kit()
    nf.send(_call())
    todo.ticked, clock[0] = (T0 - timedelta(days=30), "old"), T0 + 6 * MIN
    nf.send(_call())
    assert [op for op, _ in todo.ops] == ["send"]


def test_the_time_kept_is_that_of_the_first_send_without_an_answer():
    nf, todo, clock = _kit()
    todo.silent = 2
    nf.send(_call())
    clock[0] = T0 + 6 * MIN
    nf.send(_call())
    assert _status(nf).raw["may_be_out_since"] == T0.isoformat()
    clock[0] = T0 + 60 * MIN
    assert "may_be_out_since" not in nf.send(_call())[0].raw


def test_a_ticked_copy_does_not_stand_for_other_words():
    nf, todo, clock = _kit()
    nf.send(_call())
    todo.ticked, clock[0] = (T0, "rec-9"), T0 + 6 * MIN
    [got] = nf.send(Notice.reminder(id="n1", title="Call the bank again"))
    assert got.handle != "rec-9" and [op for op, _ in todo.ops] == ["send"]


def test_nor_for_another_time():
    nf, todo, clock = _kit()
    nf.send(_call(at=T0 + 60 * MIN))
    todo.ticked, clock[0] = (T0, "rec-9"), T0 + timedelta(days=20)
    [got] = nf.send(_call(at=T0 + timedelta(days=21)))
    assert got.status == "scheduled" and got.handle != "rec-9"


def test_nor_when_the_words_changed_while_the_channel_was_left_alone():
    nf, todo, clock = _kit()
    nf.send(_call())
    clock[0] = T0 + MIN
    new = Notice.reminder(id="n1", title="Call the bank again")
    assert nf.send(new)[0].error.startswith("skipped")
    todo.ticked, clock[0] = (T0, "rec-9"), T0 + 6 * MIN
    assert nf.send(new)[0].handle != "rec-9"


def test_a_deferred_copy_moved_to_tomorrow_still_comes():
    nf, todo, clock = _kit(features=FEATURES - {"schedule"})
    nf.send(_call(at=T0 + 10 * MIN))
    clock[0] = T0 + 11 * MIN
    nf.tick()
    todo.ticked = (T0 + 11 * MIN, "rec-9")
    nf.send(_call(at=T0 + timedelta(days=1)))
    clock[0] = T0 + timedelta(days=1, minutes=1)
    assert [r.status for r in nf.tick()] == ["sent"]
    assert [op for op, _ in todo.ops] == ["send"]


@pytest.mark.parametrize("words", ["Allow Bash?", "Allow Write?"])
def test_each_report_of_the_hook_is_sent(words):
    nf, todo, clock = _kit()
    report = {"hook_event_name": "Notification", "session_id": "s", "cwd": "/w/app", "notification_type": "permission_prompt"}  # fmt: skip
    with tools.using(nf):
        tools.hook(json.dumps({**report, "message": "Allow Bash?"}))
        todo.ticked, clock[0] = (T0, "rec-9"), T0 + timedelta(hours=5)
        got = tools.hook(json.dumps({**report, "message": words}))
    assert got["receipts"][0]["status"] == "sent"
    assert [op for op, _ in todo.ops] == ["send"]


def test_a_search_that_never_answers_stops_no_other_notice():
    nf, todo, clock = _kit()
    nf.send(Notice("n", "Call"))
    todo.open = SILENCE
    nf.retract("n")
    failed = 0
    for i in range(40):
        clock[0] += 6 * 60 * MIN
        nf.tick()
        [got] = nf.send(Notice(f"other-{i}", "Something else"))
        failed += got.status == "failed"
    assert failed <= 2 and todo.looks == 2
    [copy] = nf.ledger.receipts("n").values()
    assert copy.status == "retracted" and "it stays" in copy.notes[0]
    assert nf.retract("n") == []


@pytest.mark.parametrize("ticking", [True, False])
def test_reports_go_out_when_only_the_search_gets_no_answer(ticking):
    nf, todo, clock = _kit()
    report = {"hook_event_name": "Notification", "session_id": "s", "cwd": "/w/app", "notification_type": "permission_prompt", "message": "Allow Bash?"}  # fmt: skip
    todo.silent, todo.open = 4, SILENCE
    lost = 0
    for _ in range(60):
        clock[0] += 7 * 60 * MIN
        if ticking:
            nf.tick()
        with tools.using(nf):
            said = tools.hook(json.dumps(report))
        lost += said["receipts"][-1]["status"] == "failed"
    assert lost <= 12


def test_a_ticked_copy_does_not_stand_for_a_new_send_after_a_withdrawal():
    nf, todo, clock = _kit()
    nf.send(Notice("n", "Call"))
    todo.ticked = (T0, "old")
    nf.retract("n")
    clock[0] += MIN
    nf.send(Notice("n", "Call"))
    clock[0] += 60 * MIN
    [got] = nf.send(Notice("n", "Call"))
    assert got.status == "sent" and todo.ops[-1][0] == "send"


def test_nor_for_the_same_words_on_another_day():
    nf, todo, clock = _kit()
    nf.send(Notice("n", "Call"))
    todo.ticked = (T0, "old")
    clock[0] += 25 * 60 * MIN
    nf.send(Notice("n", "Call"))
    assert todo.ops[-1][0] == "send"


def test_a_deferred_copy_whose_channel_is_gone_is_withdrawn_once():
    nf, todo, clock = _kit(features=FEATURES - {"schedule"})
    nf.send(Notice("n", "Call", at=T0 + MIN))
    clock[0] += 2 * MIN
    nf.tick()
    del nf._channels["todo"]
    [got] = nf.retract("n")
    assert got.status == "retracted" and nf.retract("n") == []


def test_many_searches_that_never_answer_stop_few_other_notices():
    nf, todo, clock = _kit()
    for i in range(10):
        todo.silent = 1
        nf.send(_call(f"n{i}"))
        clock[0] += 7 * 60 * MIN  # past the pause
    todo.open = SILENCE
    for i in range(10):
        nf.retract(f"n{i}")
    failed = 0
    for minute in range(24 * 60):
        clock[0] += MIN
        nf.tick()
        if minute % 30 == 0:
            [got] = nf.send(Notice(f"other-{minute}", "Something else"))
            failed += got.status == "failed"
    assert failed <= 5, "of 48"


def test_a_new_send_during_a_withdrawal_is_routed_by_its_own_time():
    todo, phone, clock = Slow(), RecordingChannel("phone"), [T0]
    rules = [{"match": {}, "channels": ["todo"], "during": "early"}]
    early = {"early": {"times": ["08:00-10:00"], "tz": "UTC"}}
    nf = Notifier({"default": ["phone"], "routes": rules, "intervals": early}, ledger={}, channels={"todo": todo, "phone": phone}, clock=lambda: clock[0])  # fmt: skip
    nf.send(_call())
    todo.open = SILENCE
    clock[0] += 6 * MIN
    assert [r.status for r in nf.retract("n1")] == ["withdrawing"]
    clock[0] = T0 + timedelta(hours=3)
    assert nf.route(_call()) == ["phone"]


def test_given_up_is_final():
    nf, todo, clock = _kit()
    nf.send(_call())
    todo.open, clock[0] = RuntimeError("something else"), T0 + 6 * MIN
    nf.retract("n1")
    for _ in range(40):
        clock[0] += timedelta(hours=1)
        nf.tick()
    assert _status(nf).status == "retracted" and "it stays" in _status(nf).notes[0]
    assert nf.retract("n1") == [] and nf.tick() == []


def test_a_channel_that_is_gone_is_reported_once():
    nf, todo, clock = _kit()
    nf.send(_call())
    nf._channels.clear()
    assert [r.status for r in nf.retract("n1")] == ["orphaned"]
    assert nf.retract("n1") == []


# ------------------------------------------------------------------------ the scripts


def _scripts(channel_class, reply=""):
    channel, seen = channel_class("x"), []
    channel._osa = lambda script, **kw: seen.append(script) or reply
    return channel, seen


def test_reminders_looks_for_a_ticked_copy_made_since():
    channel, seen = _scripts(AppleRemindersChannel, "x-apple-reminder://3")
    assert channel._find_ticked(_call(), T0) == "x-apple-reminder://3"
    assert "completed is true" in seen[0] and "creation date ≥ sinceD" in seen[0]
    assert 'body ends with "notices:n1"' in seen[0]
    assert seen[0].index("sinceD to") < seen[0].index("tell application")


def test_the_calendar_finds_its_event_by_the_last_line():
    channel, seen = _scripts(AppleCalendarChannel, "UID-1")
    assert channel.find(_call()) == "UID-1"
    assert 'description ends with "notices:n1"' in seen[0]
    assert _scripts(AppleCalendarChannel)[0].find(_call()) is None


@pytest.mark.parametrize("module", [apple_reminders, apple_calendar])
def test_the_line_looked_for_is_the_line_written(module):
    script = module.find_script('a"b')
    assert 'ends with "notices:a\\"b"' in script
