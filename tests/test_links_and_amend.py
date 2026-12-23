"""Links on a notice, and changing a copy's words without telling the person again.

What it pins: private links go first in a private channel's text and never to a public
relay, even when the title is revealed (the relay gets the loop's own page, no more);
``amend`` changes title and text on channels that can do it quietly, leaves the others,
the times and the done mark alone, sends nothing new, and does not hide that a copy was
already behind; and openloops' delivery maps ``links`` and ``page`` onto both.
"""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from notices import Capabilities, FEATURES, Link, Notice, Notifier
from notices.channels import apple_reminders as rem
from notices.channels.apple_reminders import AppleRemindersChannel
from notices.channels.ntfy import NtfyChannel
from notices.channels.recording import RecordingChannel
from notices.openloops import OpenloopsDelivery
from notices.testing import FakeHttp, FakeRun

T0 = datetime(2026, 12, 23, 9, 0, tzinfo=timezone.utc)
ISSUE = "https://github.com/acme/secret/issues/12"
PAGE = "https://board.example/#needs?loop=ab12cd"


def _channel(name, *, exposure, without=()):
    channel = RecordingChannel(name)
    channel.capabilities = Capabilities(
        features=FEATURES - set(without), exposure=exposure
    )
    return channel


def _kit(clock=lambda: T0):
    """A private to-do list that can be amended, and a public relay that cannot."""
    todo = _channel("todo", exposure="private")
    phone = _channel("phone", exposure="public", without=("amend",))
    nf = Notifier(
        {"default": ["todo", "phone"]},
        ledger={},
        channels={"todo": todo, "phone": phone},
        clock=clock,
    )
    return nf, todo, phone


@pytest.mark.parametrize("reveal", [False, True])
def test_a_private_link_reaches_the_private_channel_first_and_never_the_relay(reveal):
    nf, todo, phone = _kit()
    receipts = nf.send(
        Notice("n1", "Call Dr Smith", "Back again.", reveal=reveal, redacted_url=PAGE,
               private_links=(Link(ISSUE, "The questions"), {"url": PAGE}))
    )  # fmt: skip
    text = todo.outbox[-1]["notice"].description
    assert text.splitlines() == [f"The questions: {ISSUE}", PAGE, "Back again."]
    assert ISSUE not in repr(phone.outbox[-1]["notice"])
    assert "acme" not in repr(phone.outbox[-1]["notice"])
    [on_phone] = [r for r in receipts if r.channel == "phone"]
    assert any("2 private link(s) withheld: public relay" in n for n in on_phone.notes)


def test_a_banner_on_this_machine_is_told_what_it_loses():
    mac = _channel("mac", exposure="local")
    nf = Notifier(
        {"default": ["mac"]}, ledger={}, channels={"mac": mac}, clock=lambda: T0
    )
    [r] = nf.send(Notice("n1", "t", private_links=(Link(ISSUE),)))
    assert ISSUE not in repr(mac.outbox[-1]["notice"])
    assert any("withheld" in n for n in r.notes)


def test_a_link_is_an_https_address_and_survives_the_ledger():
    for bad in ("http://x.example", "javascript:alert(1)", "https://x.example/a b"):
        with pytest.raises(ValueError, match="https"):
            Link(bad)
    n = Notice("n1", "t", private_links=(Link(ISSUE, "Two\nlines"),))
    assert n.private_links[0].line() == f"Two lines: {ISSUE}"
    assert Notice.from_dict(n.to_dict()) == n


def test_a_notice_without_links_keeps_its_stored_fingerprint():
    n = Notice("n1", "t", "d", url="https://x.example")
    assert "private_links" not in n._shown()
    assert n.with_links_in_text().fingerprint() == n.fingerprint()


def test_amend_changes_the_words_quietly_and_sends_nothing():
    nf, todo, phone = _kit()
    at = T0 + timedelta(hours=5)
    first = Notice("n1", "Call", "Call", at=at, urgency="high", reveal=True)
    nf.send(first)
    out = {r.channel: r for r in nf.amend(
        Notice("n1", "Call", "", at=T0 + timedelta(days=9), reveal=True, private_links=(Link(ISSUE),))
    )}  # fmt: skip
    assert [m["op"] for m in todo.outbox] == ["send", "amend"]
    amended = todo.outbox[-1]["notice"]
    assert amended.description == ISSUE
    assert (amended.at, amended.urgency) == (at, "high")  # as sent, not as asked
    assert [m["op"] for m in phone.outbox] == ["send"]  # it would have buzzed again
    assert "would alert again" in out["phone"].notes[0]
    assert nf.ledger.notice("n1").at == at
    nf.amend(Notice("n1", "Call", "", reveal=True, private_links=(Link(ISSUE),)))
    assert len(todo.outbox) == 2  # the same words again: nothing to do
    nf.send(
        Notice(
            "n1",
            "Call",
            "",
            at=at,
            urgency="high",
            reveal=True,
            private_links=(Link(ISSUE),),
        )
    )
    assert len(todo.outbox) == 2  # and a later send finds the copy up to date


def test_amend_of_something_never_sent_or_withdrawn_does_nothing():
    nf, todo, _ = _kit()
    assert nf.amend(Notice("n1", "Call")) == []
    nf.send(Notice("n1", "Call"))
    nf.retract("n1")
    ops = [m["op"] for m in todo.outbox]
    assert nf.amend(Notice("n1", "Call them")) == []
    assert [m["op"] for m in todo.outbox] == ops


def test_a_copy_that_was_behind_still_gets_its_new_time_after_an_amend():
    nf, todo, _ = _kit()
    nf.send(Notice("n1", "Call", at=T0 + timedelta(hours=1)))
    real, todo.update = todo.update, _boom
    later = Notice("n1", "Call", at=T0 + timedelta(hours=9))
    nf.send(later)  # the move fails: this copy stays at its old time
    todo.update = real
    nf.amend(Notice("n1", "Call the bank"))
    assert todo.outbox[-1]["op"] == "amend"
    n = len(todo.outbox)
    nf.amend(Notice("n1", "Call the bank"))
    assert len(todo.outbox) == n
    nf.send(Notice("n1", "Call the bank", at=T0 + timedelta(hours=9)))
    assert todo.outbox[-1]["op"] == "update"
    assert todo.outbox[-1]["at"] == T0 + timedelta(hours=9)


def _boom(*a, **k):
    raise RuntimeError("osascript timed out after 60s")


def test_a_failed_amend_is_reported_and_changes_no_record():
    nf, todo, _ = _kit()
    nf.send(Notice("n1", "Call"))
    before = nf.ledger.receipts("n1")
    todo.amend = _boom
    [todo_r, _] = nf.amend(Notice("n1", "Call the bank"))
    assert "amend failed" in todo_r.error and todo_r.live
    assert nf.ledger.receipts("n1") == before
    assert nf.ledger.notice("n1").title == "Call"


def test_an_amend_that_failed_on_one_channel_and_is_tried_again_leaves_it_up_to_date():
    todo, other = (
        _channel("todo", exposure="private"),
        _channel("other", exposure="private"),
    )
    nf = Notifier({"default": ["todo", "other"]}, ledger={},
                  channels={"todo": todo, "other": other}, clock=lambda: T0)  # fmt: skip
    nf.send(Notice("n1", "Call"))
    real, todo.amend = todo.amend, _boom
    nf.amend(Notice("n1", "Call the bank"))  # ``other`` changes, ``todo`` does not
    todo.amend = real
    nf.amend(Notice("n1", "Call the bank"))
    nf.send(Notice("n1", "Call the bank"))
    assert [m["op"] for m in todo.outbox] == ["send", "amend"]  # no update of its times


def test_a_failed_move_after_a_failed_amend_is_still_owed():
    todo, other = (
        _channel("todo", exposure="private"),
        _channel("other", exposure="private"),
    )
    nf = Notifier({"default": ["todo", "other"]}, ledger={},
                  channels={"todo": todo, "other": other}, clock=lambda: T0)  # fmt: skip
    nf.send(Notice("n1", "Call", at=T0 + timedelta(hours=1)))
    amend, update = todo.amend, todo.update
    todo.amend = todo.update = _boom
    nf.amend(Notice("n1", "Call the bank"))
    nf.send(Notice("n1", "Call the bank", at=T0 + timedelta(hours=9)))
    todo.amend, todo.update = amend, update
    nf.amend(Notice("n1", "Call them"))
    nf.send(Notice("n1", "Call them", at=T0 + timedelta(hours=9)))
    assert todo.outbox[-1]["op"] == "update" and todo.outbox[-1][
        "at"
    ] == T0 + timedelta(hours=9)


def test_a_real_channel_is_not_amended_under_a_test_run():
    run = FakeRun(["rid"])
    nf = Notifier(
        {"default": ["todo"]},
        ledger={},
        channels={"todo": AppleRemindersChannel("todo", run=run)},
    )
    nf.ledger.record(
        Notice("n1", "Call"),
        {"todo": AppleRemindersChannel("todo", run=run).receipt(Notice("n1", "Call"), handle="rid")},
    )  # fmt: skip
    [r] = nf.amend(Notice("n1", "Call the bank"))
    assert r.status == "held" and run.calls == []


# --- Apple Reminders ------------------------------------------------------------------
def test_the_amend_script_touches_the_words_and_nothing_else():
    s = rem.amend_script("rid", Notice("n1", "T", "D", at=T0, url="https://e.com"))
    assert "set name of r" in s and "set body of r" in s
    for untouched in ("date", "completed", "priority", "make new"):
        assert untouched not in s


def test_an_address_already_in_the_text_is_not_said_twice():
    n = Notice(
        "n1", "T", "Back.", url=PAGE, private_links=(Link(ISSUE), Link(PAGE, "Done"))
    )
    body = rem.body_text(n.with_links_in_text())
    assert body.splitlines() == [ISSUE, f"Done: {PAGE}", "Back.", "notices:n1"]


# --- openloops' delivery --------------------------------------------------------------
def _loop(**kw):
    base = dict(id="loop-20261214-ab12cd", title="Answer the questions", list="next",
                due=None, project=None, contexts=(), reveal=False, source=None,
                state="submitted")  # fmt: skip
    return SimpleNamespace(**{**base, **kw})


@pytest.mark.parametrize("reveal", [False, True])
def test_a_loop_shows_its_links_on_the_list_and_only_its_page_on_the_relay(reveal):
    nf, todo, phone = _kit()
    source = {"kind": "review", "url": "https://docs.example/private-doc"}
    OpenloopsDelivery(nf).now(
        _loop(reveal=reveal, source=source),
        title="Answer the questions",
        text="Back a 3rd time.",
        links=[{"url": ISSUE}],
        page=PAGE,
        public=None if reveal else {"title": "Reminder", "text": "Tap", "url": PAGE},
    )
    body = rem.body_text(todo.outbox[-1]["notice"]).splitlines()
    assert body == [ISSUE, f"Done or snooze: {PAGE}", "Back a 3rd time.",
                    "notices:loop-20261214-ab12cd"]  # fmt: skip
    seen = phone.outbox[-1]["notice"]
    assert seen.url == PAGE
    assert "acme" not in repr(seen) and "docs.example" not in repr(seen)


def test_the_relay_request_itself_holds_no_private_address():
    http = FakeHttp()
    phone = NtfyChannel("phone", topic="t", opener=http)
    nf = Notifier({"default": ["phone"]}, ledger={}, channels={"phone": phone})
    notice = OpenloopsDelivery._notice(
        _loop(reveal=True), at=None, title="Answer", text="", links=[{"url": ISSUE}], page=PAGE
    )  # fmt: skip
    phone.send(nf._prepare(phone, notice, "tok")[0])
    [req] = http.requests
    assert "acme" not in str(req) and "board.example" in str(req)


def test_an_openloops_that_gives_no_links_is_served_as_before():
    nf, todo, _ = _kit()
    source = {"url": "https://docs.example/d"}
    OpenloopsDelivery(nf).now(_loop(source=source), title="T", text="T")
    assert todo.outbox[-1]["notice"].url == "https://docs.example/d"


def test_the_delivery_amends_and_says_what_each_channel_did():
    nf, todo, phone = _kit()
    d = OpenloopsDelivery(nf)
    d.now(_loop(), title="T", text="T")
    rows = {
        r["channel"]: r
        for r in d.amend(_loop(), title="T", text="", links=[{"url": ISSUE}], page=PAGE)
    }
    assert rows["todo"]["amended"] is True and rows["phone"]["amended"] is False
    assert todo.outbox[-1]["notice"].description.startswith(ISSUE)
    again = {
        r["channel"]: r["amended"]
        for r in d.amend(_loop(), title="T", text="", links=[{"url": ISSUE}], page=PAGE)
    }
    assert again == {"todo": False, "phone": False}
