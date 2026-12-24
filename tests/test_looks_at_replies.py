"""An ignored sender is judged only on complete, acknowledged looks at the replies (#40)."""

from datetime import timedelta

import pytest
from notices import Notice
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
