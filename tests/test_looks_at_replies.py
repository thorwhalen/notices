"""An ignored sender is judged only on complete, acknowledged looks at the replies (#40)."""

from dataclasses import replace
from datetime import timedelta

import pytest
from notices import Notice
from notices.model import FEATURES, Event
from test_demote_edge_cases import START, _ask, _notifier

HOUR = timedelta(hours=1)


@pytest.fixture(autouse=True)
def _real_path(monkeypatch):
    monkeypatch.setenv("NOTICES_ALLOW_UNDER_TEST", "1")


def _fails(channel):
    def poll(receipts):
        raise ConnectionError("no network")

    channel.poll = poll


def _two_unanswered(nf, clock):
    for i in (1, 2):
        nf.send(_ask(i))
        clock.now += 2 * HOUR


def test_a_list_that_fails_at_every_poll_does_not_hold_up_another():
    nf, clock = _notifier(routes=[{"match": {"tier": 1}, "channels": ["phone"]}, {"match": {"tier": 3}, "channels": ["list"]}])  # fmt: skip
    nf.send(Notice.reminder("other", "On the list"))
    _fails(nf.channel("list"))
    _two_unanswered(nf, clock)
    nf.poll()
    assert nf.errors and nf.route(_ask(3)) == ["list"]


def test_a_list_that_fails_holds_up_what_is_judged_by_it():
    nf, clock = _notifier()
    _two_unanswered(nf, clock)
    _fails(nf.channel("phone"))
    nf.poll()
    assert nf.errors and nf.route(_ask(3)) == ["phone"]


def test_an_inbox_that_fails_holds_up_what_can_be_answered_there():
    nf, clock = _notifier()
    _two_unanswered(nf, clock)
    nf.inbox.poll = lambda cursor: (_ for _ in ()).throw(ConnectionError("no network"))
    nf.poll()
    assert nf.route(_ask(3)) == ["phone"]


def test_an_empty_poll_needs_no_acknowledgement():
    nf, clock = _notifier()
    _two_unanswered(nf, clock)
    assert nf.poll(commit=False) == []
    assert nf.route(_ask(3)) == ["list"]


def test_an_empty_poll_saves_its_time_and_not_the_place_in_the_inbox():
    nf, clock = _notifier()
    nf.inbox.poll = lambda cursor: ([], "further on")
    nf.poll(commit=False)
    assert nf.ledger.state()["read_at"] == START.isoformat()
    assert not nf.ledger.state().get("cursors")
    nf.ack()
    assert nf.ledger.state()["cursors"] == {"inbox": "further on"}


def test_replies_left_out_of_an_acknowledgement_are_not_silence():
    nf, clock = _notifier()
    _two_unanswered(nf, clock)
    for i in (1, 2):
        nf.channel("phone").act(f"n{i}", "done")
    first, second = nf.poll(commit=False)
    before = nf.ledger.state().get("read_at")
    nf.ack([first])
    assert nf.ledger.state().get("read_at") == before
    assert nf.route(_ask(3)) == ["phone"]
    nf.ack([second])
    assert nf.ledger.state()["read_at"] == clock.now.isoformat()
    assert nf.route(_ask(3)) == ["phone"], "both were answered"


def test_a_host_that_stopped_before_acknowledging_has_not_looked():
    nf, clock = _notifier()
    phone = nf.channel("phone")
    _two_unanswered(nf, clock)
    for i in (1, 2):
        phone.act(f"n{i}", "done")
    assert len(nf.poll(commit=False)) == 2  # and the host stops here
    phone.real = True  # read back a quarter of an hour apart
    nf._pending = None
    clock.now += timedelta(minutes=1)
    nf.poll()  # the inbox is read, the phone's list is not due
    assert nf.route(_ask(3)) == ["phone"]


@pytest.mark.parametrize("damage", ["notice", "receipts"])
def test_one_record_that_cannot_be_read_stops_no_send(damage):
    nf, clock = _notifier()
    _two_unanswered(nf, clock)
    nf.poll()
    nf.send(_ask(5))
    record = nf.ledger.store["n5"]
    nf.ledger.store["n5"] = {**record, damage: 5}
    got = nf.send(_ask(6))
    assert [r.channel for r in got] == ["list"], (
        "judged on the records that can be read"
    )


def test_a_copy_that_was_never_there_ends_no_streak():
    nf, clock = _notifier()
    phone = nf.channel("phone")
    _two_unanswered(nf, clock)
    nf.poll()
    send, silence = phone.send, RuntimeError("timed out")

    def no_answer(notice, **kw):
        raise silence

    phone.send = phone.find = no_answer
    assert nf.send(_ask(3), channels=["phone"])[0].status == "failed"
    assert nf.retract("n3")[0].status == "withdrawing"
    assert nf.route(_ask(4)) == ["list"]
    phone.send, phone.find = send, lambda notice: None
    assert [r.status for r in nf.tick()] == ["retracted"]
    assert nf.route(_ask(4)) == ["list"]


def test_a_reply_of_an_earlier_poll_counts_when_it_is_acknowledged():
    nf, clock = _notifier()
    _two_unanswered(nf, clock)
    for i in (1, 2):
        nf.channel("phone").act(f"n{i}", "done")
    replies = nf.poll(commit=False)
    nf._pending = None  # another process acknowledges them
    nf.ack(iter(replies))
    clock.now += HOUR
    nf.poll(commit=False)
    assert nf.route(_ask(3)) == ["phone"]


def test_one_record_that_cannot_be_read_stops_no_poll():
    nf, clock = _notifier()
    nf.send(_ask(1)), nf.send(_ask(2))
    nf.ledger.store["n2"] = {**nf.ledger.store["n2"], "receipts": 5}
    nf.channel("phone").act("n1", "done")
    assert [e.subject for e in nf.poll()] == ["n1"]


@pytest.mark.parametrize(
    "damage",
    [
        {"receipts": 5},
        {"notice": 5},
        {"receipts": {"phone": 5}},
        {"receipts": {"phone": {"notice_id": "n2", "channel": "phone", "status": []}}},
    ],
)
def test_one_record_that_cannot_be_read_loses_no_other_reply(damage):
    nf, clock = _notifier()
    nf.send(_ask(1)), nf.send(_ask(2))
    tokens = {i: nf.ledger.token(f"n{i}") for i in (1, 2)}
    good = nf.ledger.store["n2"]
    nf.ledger.store["n2"] = {**good, **damage}
    lines = [
        Event(id=f"m{i}", source="inbox", type="done", subject=tokens[i], time="")
        for i in (2, 1)
    ]
    nf.inbox.poll = lambda cursor: (lines, "further on")
    assert [e.subject for e in nf.poll()] == ["n1"]
    assert any(line.startswith("inbox: ") for line in nf.errors)
    assert not nf.ledger.state().get("read_at"), "not a complete look"
    nf.ledger.store["n2"] = good
    assert [e.subject for e in nf.poll()] == ["n2"], "read again, and n1 not twice"
    assert nf.ledger.state()["cursors"] == {"inbox": "further on"}


@pytest.mark.parametrize("commit", [True, False])
@pytest.mark.parametrize("damaged", [True, False])
def test_a_reply_ignored_once_does_not_answer_a_later_copy(damaged, commit):
    nf, clock = _notifier()
    nf.send(_ask(1)), nf.send(_ask(2))
    lines = [
        Event(
            id=f"m{i}", source="inbox", type="done", subject=nf.ledger.token(i), time=""
        )
        for i in ("n2", "n1")
    ]
    if damaged:  # the place in the inbox does not move
        nf.ledger.store["n2"] = {**nf.ledger.store["n2"], "receipts": 5}
    else:
        nf.retract("n2")
    nf.inbox.poll = lambda cursor: (lines, "further on")
    nf.retract("n1")
    assert nf.poll(commit=commit) == [] and nf.errors
    clock.now += HOUR
    nf.send(_ask(1))
    assert nf.poll(commit=commit) == [], "nobody answered the new copy"


def _inbox_says(nf, notice_id):
    line = Event(
        id="m1",
        source="inbox",
        type="done",
        subject=nf.ledger.token(notice_id),
        time="",
    )
    nf.inbox.poll = lambda cursor: ([] if cursor else [line], "further on")


def test_a_reply_to_a_copy_whose_send_failed_is_returned_once_it_is_sent():
    nf, clock = _notifier()
    phone = nf.channel("phone")
    send = phone.send

    def arrives_but_says_no(notice, **kw):
        send(notice, **kw)
        raise ConnectionError("reset")

    phone.send = arrives_but_says_no
    assert [r.status for r in nf.send(_ask(1))] == ["failed"]
    _inbox_says(nf, "n1")
    assert nf.poll(commit=False) == [], "no copy is known to be out"
    phone.send = send
    nf.send(_ask(1))
    assert [e.subject for e in nf.poll(commit=False)] == ["n1"]


@pytest.mark.parametrize("status", ["failed", "orphaned"])
def test_a_reply_that_could_not_be_used_yet_comes_back(status):
    nf, clock = _notifier()
    nf.send(_ask(1))
    _inbox_says(nf, "n1")
    assert [e.subject for e in nf.poll(commit=False)] == ["n1"]
    live = nf.ledger.store["n1"]
    [copy] = nf.ledger.receipts("n1").values()
    nf.ledger.record(
        nf.ledger.notice("n1"), {copy.channel: replace(copy, status=status)}
    )
    assert nf.poll(commit=False) == []
    nf.ledger.store["n1"] = live
    assert [e.subject for e in nf.poll(commit=False)] == ["n1"]


def test_a_reply_is_read_back_whatever_else_its_record_says():
    nf, clock = _notifier()
    nf.send(_ask(1))
    record = nf.ledger.store["n1"]
    nf.ledger.store["n1"] = {**record, "notice": {**record["notice"], "at": "soon"}}
    nf.channel("phone").act("n1", "done")
    assert [e.subject for e in nf.poll()] == ["n1"]


def test_a_record_whose_copies_cannot_be_read_is_reported_by_poll():
    nf, clock = _notifier()
    nf.send(_ask(1))
    nf.ledger.store["n1"] = {**nf.ledger.store["n1"], "receipts": 5}
    assert nf.poll() == [] and "read back n1" in nf.errors[0]


def test_a_deferred_copy_that_was_never_there_ends_no_streak():
    nf, clock = _notifier(features=FEATURES - {"schedule"})
    phone = nf.channel("phone")
    _two_unanswered(nf, clock)
    nf.poll()

    def no_answer(notice, **kw):
        raise RuntimeError("timed out")

    phone.send, phone.find = no_answer, lambda notice: None
    nf.send(_ask(3, at=clock.now + HOUR), channels=["phone"])
    clock.now += HOUR
    nf.tick()
    assert [r.status for r in nf.retract("n3")] == ["retracted"]
    assert nf.route(_ask(4)) == ["list"]
