"""A change that did not go out is reported; a copy that is gone is not asked for for ever."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from notices import Notice, Notifier
from notices.channels.apple_calendar import AppleCalendarChannel
from notices.channels.apple_reminders import AppleRemindersChannel
from notices.channels.digest import DigestChannel, send_digest
from notices.channels.google_calendar import GoogleCalendarChannel
from notices.channels.recording import RecordingChannel
from notices.channels.slack import SECTION_MAX, SlackChannel
from notices.channels.slack_webhook import SlackWebhookChannel
from notices.openloops import OpenloopsDelivery
from notices.testing import FakeHttp, fake_links, sample_notice

T0 = datetime(2026, 12, 24, 9, 0, tzinfo=timezone.utc)
HOUR = timedelta(hours=1)


@pytest.fixture(autouse=True)
def _real_path(monkeypatch):
    monkeypatch.setenv("NOTICES_ALLOW_UNDER_TEST", "1")
    monkeypatch.setenv("SLACK_BOT_TOKEN", "xoxb-test")


class Flaky(RecordingChannel):
    """Refuses every call while ``down``."""

    down = False

    def _do(self, op, *args, **kw):
        if self.down:
            raise RuntimeError("no network")
        return getattr(super(), op)(*args, **kw)

    def send(self, *args, **kw):
        return self._do("send", *args, **kw)

    def update(self, *args, **kw):
        return self._do("update", *args, **kw)

    def retract(self, *args, **kw):
        return self._do("retract", *args, **kw)


def _kit(*names, cls=Flaky):
    clock = [T0]
    channels = {name: cls(name) for name in names}
    nf = Notifier(
        {"default": list(names)}, ledger={}, channels=channels, clock=lambda: clock[0]
    )
    return nf, clock, *channels.values()


# --- a change that failed ----------------------------------------------------------------
def _loop(id="loop-1"):
    return SimpleNamespace(id=id, title="Call", list="next", due=None, project=None,
                           contexts=(), reveal=False, source=None, state="submitted")  # fmt: skip


def _snooze(delivery, at):
    delivery.schedule(_loop(), at=at, title="Call", text="Call")


def test_a_snooze_that_did_not_go_out_is_an_error_until_it_does():
    nf, _, rec = _kit("rec")
    delivery = OpenloopsDelivery(nf)
    _snooze(delivery, T0 + HOUR)
    rec.down = True
    for _ in range(2):
        with pytest.raises(RuntimeError, match="rec: update failed.*no network"):
            _snooze(delivery, T0 + 5 * HOUR)
    rec.down = False
    _snooze(delivery, T0 + 5 * HOUR)
    assert rec.outbox[-1]["at"] == T0 + 5 * HOUR


def test_a_snooze_that_is_taken_back_is_said_again():
    nf, _, rec = _kit("rec")
    delivery = OpenloopsDelivery(nf)
    _snooze(delivery, T0 + HOUR)
    rec.down = True
    with pytest.raises(RuntimeError):
        _snooze(delivery, T0 + 5 * HOUR)
    with pytest.raises(RuntimeError):  # what the copy says now is not known
        _snooze(delivery, T0 + HOUR)
    rec.down = False
    _snooze(delivery, T0 + HOUR)
    [receipt] = nf.ledger.receipts("loop-1").values()
    assert (receipt.status, receipt.error, receipt.attempts) == ("scheduled", None, 0)
    assert rec.outbox[-1]["op"] == "update" and rec.outbox[-1]["at"] == T0 + HOUR
    said = len(rec.outbox)
    _snooze(delivery, T0 + HOUR)
    assert len(rec.outbox) == said


def test_a_message_slack_dropped_in_a_failed_snooze_is_scheduled_again():
    refused = {"ok": False, "error": "ratelimited"}
    slack, http = _slack(HELD, {"ok": True}, refused, NOT_HELD, {**HELD, "scheduled_message_id": "Q2"})  # fmt: skip
    nf = _with(slack)
    nf.send(Notice("n", "Call", at=T0 + HOUR))
    [got] = nf.send(Notice("n", "Call", at=T0 + 5 * HOUR))
    assert "ratelimited" in got.error
    [got] = nf.send(Notice("n", "Call", at=T0 + HOUR))
    assert (got.handle, got.error) == ("C1:sched:Q2", None)


@pytest.mark.parametrize("words", ["Call", "Call Ada"])
def test_the_first_content_is_said_again_after_a_failed_change_and_an_amend(words):
    nf, _, rec = _kit("rec")
    nf.send(Notice("n", "Call", at=T0 + HOUR))
    rec.down = True
    nf.send(Notice("n", "Call", at=T0 + 5 * HOUR))
    rec.down = False
    nf.amend(Notice("n", words))
    for _ in range(2):
        nf.send(Notice("n", "Call", at=T0 + HOUR))
    assert [o["op"] for o in rec.outbox] == ["send", "amend", "update"]


def test_a_plugin_that_hands_back_the_old_receipt_is_not_told_for_ever():
    class Same(Flaky):
        def update(self, receipt, *args, **kw):
            super().update(receipt, *args, **kw)
            return receipt

    nf, _, rec = _kit("rec", cls=Same)
    nf.send(Notice("n", "Call", at=T0 + HOUR))
    rec.down = True
    nf.send(Notice("n", "Call", at=T0 + 5 * HOUR))
    rec.down = False
    nf.amend(Notice("n", "Call Ada"))
    for _ in range(3):
        nf.send(Notice("n", "Call Ada", at=T0 + 5 * HOUR))
    assert [o["op"] for o in rec.outbox] == ["send", "amend", "update"]


def test_a_copy_that_was_withdrawn_does_not_stand_for_the_one_that_failed():
    nf, _, old, new = _kit("old", "new")
    nf.settings["default"] = ["old"]
    delivery = OpenloopsDelivery(nf)
    _snooze(delivery, T0 + HOUR)
    nf.settings["default"] = ["new"]
    del nf._channels["old"]
    new.down = True
    with pytest.raises(RuntimeError, match="new: .*no network"):
        _snooze(delivery, T0 + 5 * HOUR)


def test_one_copy_that_says_it_is_enough():
    nf, _, a, b = _kit("a", "b")
    delivery = OpenloopsDelivery(nf)
    _snooze(delivery, T0 + HOUR)
    a.down = True
    _snooze(delivery, T0 + 5 * HOUR)
    assert b.outbox[-1]["at"] == T0 + 5 * HOUR


def test_a_deferred_copy_that_failed_once_is_not_reported_again():
    nf, clock, rec = _kit("rec")
    rec.settings = {"schedule": "local"}  # held here, sent by ``tick``
    delivery = OpenloopsDelivery(nf)
    _snooze(delivery, T0 + HOUR)
    rec.down, clock[0] = True, T0 + HOUR
    [late] = nf.tick()
    assert late.status == "deferred" and late.error
    _snooze(delivery, T0 + HOUR)  # ``tick`` tries again by itself


# --- a long text in Slack ----------------------------------------------------------------
def _slack(*answers):
    ok = (200, {"ok": True, "ts": "17.1", "channel": "C1"})
    http = FakeHttp([(200, a) if isinstance(a, dict) else a for a in answers] or [ok])
    return SlackChannel("slack", to="C1", opener=http), http


def _sent(http, n=-1):
    return json.loads(http.requests[n]["data"])


@pytest.mark.parametrize("links", [fake_links, None])
def test_a_long_text_is_split_and_nothing_of_it_is_lost(links):
    slack, http = _slack()
    text = "\n".join(f"- item {i} & more" for i in range(400))
    got = slack.send(
        sample_notice(description=text), **({"links": links} if links else {})
    )
    blocks = _sent(http)["blocks"]
    sections = [b["text"]["text"] for b in blocks if b["type"] == "section"]
    assert len(sections) > 1 and all(len(s) <= SECTION_MAX for s in sections)
    assert "".join(sections).endswith(text.replace("&", "&amp;"))
    assert [b["type"] for b in blocks].count("actions") == (1 if links else 0)
    assert not any("cut" in note for note in got.notes)


def test_a_text_too_long_for_blocks_goes_out_whole_as_plain_text():
    slack, http = _slack()
    text = "\n".join(f"- item {i}" for i in range(2000))
    slack.send(Notice("d", "2000 updates", description=text))
    assert _sent(http)["blocks"] == [] and _sent(http)["text"].endswith(text)
    got = slack.send(Notice("e", "many", description=text * 3))
    assert any("cut" in note for note in got.notes)


def test_a_text_too_long_for_blocks_is_cut_when_there_are_buttons_and_said():
    slack, http = _slack()
    got = slack.send(sample_notice(description="word " * 4000), links=fake_links)
    *sections, actions = _sent(http)["blocks"]
    assert actions["type"] == "actions"
    assert sum(len(s["text"]["text"]) for s in sections) <= 12_000
    assert any("cut" in note for note in got.notes)


def test_no_section_is_blank():
    slack, http = _slack()
    slack.send(Notice("n", "t", description="a" + " " * 7000 + "b"))
    assert all(b["text"]["text"].strip() for b in _sent(http)["blocks"])


def test_both_slack_channels_say_the_same(monkeypatch):
    monkeypatch.setenv("SLACK_WEBHOOK_URL", "https://hooks.slack.com/services/T/B/x")
    slack, http = _slack()
    hook_http = FakeHttp([(200, b"ok")])
    notice = sample_notice(description="word " * 1500, url="https://x.example/a")
    slack.send(notice, links=fake_links)
    SlackWebhookChannel("hook", opener=hook_http).send(notice, links=fake_links)
    assert _sent(http)["blocks"] == _sent(hook_http)["blocks"]


def test_a_long_digest_is_delivered_and_forgotten():
    slack, http = _slack()
    digest = DigestChannel("digest", store={})
    nf = Notifier(
        {"default": ["digest"]}, ledger={}, channels={"digest": digest, "slack": slack}
    )
    for i in range(100):
        nf.send(Notice(f"n{i}", f"Something happened somewhere, number {i:03}"))
    [receipt] = send_digest(nf, "slack")
    assert receipt.status == "sent" and digest.items() == []
    blocks = _sent(http)["blocks"]
    assert len(blocks) == 2 and all(
        len(b["text"]["text"]) <= SECTION_MAX for b in blocks
    )


def test_what_does_not_fit_in_a_digest_waits_for_the_next_one():
    slack, http = _slack(*[POSTED] * 5)
    digest = DigestChannel("digest", store={})
    nf = Notifier(
        {"default": ["digest"]}, ledger={}, channels={"digest": digest, "slack": slack}
    )
    for i in range(700):
        nf.send(Notice(f"n{i}", f"{i:03} " + "Something happened & " * 4))
    send_digest(nf, "slack")
    waiting = len(digest.items())
    assert 0 < waiting < 700
    text = _sent(http)["text"]
    assert len(text) < 40_000
    assert text.count("\n- ") == 700 - waiting
    assert f"({waiting} more in the next digest)" in text
    for _ in range(4):
        send_digest(nf, "slack")
    assert digest.items() == []
    sent = "".join(_sent(http, n)["text"] for n in range(len(http.requests)))
    assert all(f"\n- {i:03} " in sent for i in range(700))


# --- a copy that is gone -----------------------------------------------------------------
HELD = {"ok": True, "scheduled_message_id": "Q1"}
NOT_HELD = {"ok": False, "error": "invalid_scheduled_message_id"}
DELETED = {"ok": False, "error": "message_not_found"}
POSTED = {"ok": True, "ts": "17.1", "channel": "C1"}
#: What osascript prints for a reminder, and for an event, that was deleted.
NO_REMINDER = "osascript failed (1): 62:75: execution error: Reminders got an error: Can’t get reminder id \"x\". (-1728)"  # fmt: skip
NO_EVENT = "osascript failed (1): 9:80: execution error: Calendar got an error: Can’t get event 1 of calendar \"notices\" whose uid = \"x\". Ungültiger Index. (-1719)"  # fmt: skip


NO_CALENDAR = "osascript failed (1): 9:80: execution error: Calendar has no calendar notices (9001)"  # fmt: skip


def _apple(cls, *answers):
    """An Apple channel whose scripts answer these in turn (an exception is raised)."""
    left, scripts = list(answers), []

    def run(cmd, *, input=None, timeout=None):
        scripts.append(input)
        answer = left.pop(0) if left else "new-id"
        if isinstance(answer, Exception):
            raise answer
        return answer

    return cls("apple", run=run), scripts


def _with(channel, *, clock=None):
    clock = clock or [T0]
    return Notifier({"default": [channel.name]}, ledger={}, channels={channel.name: channel},
                    clock=lambda: clock[0])  # fmt: skip


def test_a_scheduled_message_that_slack_posted_is_withdrawn_once():
    slack, http = _slack(HELD, NOT_HELD)
    nf = _with(slack)
    nf.send(Notice("n", "Call", at=T0 + HOUR))
    [got] = nf.retract("n")
    assert got.status == "retracted" and "cannot withdraw" in got.notes[-1]
    asked = len(http.requests)
    assert nf.tick() == [] and len(http.requests) == asked


def test_a_change_after_slack_posted_it_is_a_new_message():
    slack, http = _slack(HELD, NOT_HELD, POSTED)
    nf = _with(slack)
    nf.send(Notice("n", "Call", at=T0 + HOUR))
    [got] = nf.send(Notice("n", "Call now"))
    assert (got.status, got.handle, got.error) == ("sent", "C1:17.1", None)
    assert "cannot withdraw" in got.notes[-1]


@pytest.mark.parametrize("reason", ["done", "cancel"])
def test_a_message_deleted_in_slack_is_withdrawn(reason):
    slack, _ = _slack(POSTED, DELETED)
    nf = _with(slack)
    nf.send(Notice("n", "Call"))
    [got] = nf.retract("n", reason=reason)
    assert got.status == "retracted" and got.error is None


def test_a_change_to_a_message_deleted_in_slack_is_posted_again():
    slack, _ = _slack(POSTED, DELETED, {**POSTED, "ts": "18.2"})
    nf = _with(slack)
    nf.send(Notice("n", "Call"))
    [got] = nf.send(Notice("n", "Call now"))
    assert (got.status, got.handle) == ("sent", "C1:18.2")


def test_another_refusal_by_slack_is_still_a_failure():
    slack, _ = _slack(POSTED, {"ok": False, "error": "ratelimited"})
    nf = _with(slack)
    nf.send(Notice("n", "Call"))
    [got] = nf.retract("n")
    assert got.status == "withdrawing" and "ratelimited" in got.error


@pytest.mark.parametrize("reason", ["done", "cancel"])
@pytest.mark.parametrize(
    "cls, gone",
    [(AppleRemindersChannel, NO_REMINDER), (AppleCalendarChannel, NO_EVENT)],
)
def test_a_copy_the_person_deleted_is_withdrawn(cls, gone, reason):
    apple, scripts = _apple(cls, "x", RuntimeError(gone))
    nf = _with(apple)
    nf.send(Notice("n", "Call"))
    [got] = nf.retract("n", reason=reason)
    assert got.status == "retracted" and got.error is None
    assert nf.tick() == [] and len(scripts) == 2


@pytest.mark.parametrize(
    "cls, gone",
    [(AppleRemindersChannel, NO_REMINDER), (AppleCalendarChannel, NO_EVENT)],
)
def test_a_change_to_a_copy_the_person_deleted_makes_it_again(cls, gone):
    apple, _ = _apple(cls, "x", RuntimeError(gone), "y")
    nf = _with(apple)
    nf.send(Notice("n", "Call"))
    [got] = nf.send(Notice("n", "Call at noon"))
    assert (got.status, got.handle, got.error) == ("sent", "y", None)


def test_a_reminder_made_again_without_an_answer_is_looked_for():
    late = RuntimeError("osascript timed out after 60s")
    apple, scripts = _apple(
        AppleRemindersChannel, "x", RuntimeError(NO_REMINDER), late, "y", "y"
    )
    clock = [T0]
    nf = _with(apple, clock=clock)
    nf.send(Notice("n", "Call"))
    [got] = nf.send(Notice("n", "Call at noon"))
    assert got.status == "failed" and "timed out" in got.error
    clock[0] = T0 + 7 * HOUR  # after the pause
    [got] = nf.send(Notice("n", "Call at noon"))
    assert (got.status, got.handle, got.error) == ("sent", "y", None)
    assert sum("make new reminder" in s for s in scripts) == 2


def test_a_calendar_that_is_not_there_is_no_deleted_event():
    apple, scripts = _apple(AppleCalendarChannel, "x", *[RuntimeError(NO_CALENDAR)] * 2)
    nf = _with(apple)
    nf.send(Notice("n", "Call"))
    [got] = nf.send(Notice("n", "Call at noon"))
    assert (got.status, got.handle) == ("sent", "x") and "no calendar" in got.error
    [got] = nf.retract("n")
    assert got.status == "withdrawing" and "no calendar" in got.error
    assert all(
        'if not (exists calendar "notices") then error' in s for s in scripts[1:]
    )


def test_an_event_of_an_older_release_may_be_in_another_calendar():
    apple, scripts = _apple(AppleCalendarChannel, "x", *[RuntimeError(NO_EVENT)] * 2)
    nf = _with(apple)
    nf.send(Notice("n", "Call"))
    del nf.ledger.store["n"]["receipts"]["apple"]["raw"]["calendar"]
    [got] = nf.send(Notice("n", "Call at noon"))
    assert (got.status, got.handle) == ("sent", "x") and "-1719" in got.error
    [got] = nf.retract("n")
    assert got.status == "withdrawing" and "-1719" in got.error


@pytest.mark.parametrize("first", [NO_CALENDAR, NO_EVENT])
def test_an_event_whose_calendar_was_renamed_is_found_under_the_new_name(first):
    apple, scripts = _apple(
        AppleCalendarChannel, "x", RuntimeError(first), "x", "x", "ok"
    )
    nf = _with(apple)
    nf.send(Notice("n", "Call"))
    apple.settings["calendar"] = "agenda"
    [got] = nf.send(Notice("n", "Call at noon"))
    assert (got.handle, got.error, got.raw["calendar"]) == ("x", None, "agenda")
    nf.send(Notice("n", "Call at one"))
    [got] = nf.retract("n")
    assert got.status == "retracted"
    asked = [
        "agenda" if 'of calendar "agenda" whose' in s else "notices"
        for s in scripts[1:]
    ]
    assert asked == ["notices", "agenda", "agenda", "agenda"]


def test_an_event_is_changed_in_the_calendar_it_was_made_in():
    apple, scripts = _apple(AppleCalendarChannel, "x", "x", "ok")
    nf = _with(apple)
    nf.send(Notice("n", "Call"))
    apple.settings["calendar"] = "work"
    nf.send(Notice("n", "Call at noon"))
    nf.retract("n")
    assert all('of calendar "notices" whose' in s for s in scripts[1:])


@pytest.mark.parametrize("cls", [AppleRemindersChannel, AppleCalendarChannel])
def test_another_failure_of_an_apple_app_is_still_one(cls):
    apple, _ = _apple(cls, "x", RuntimeError("execution error: no. (-10000)"))
    nf = _with(apple)
    nf.send(Notice("n", "Call"))
    [got] = nf.retract("n")
    assert got.status == "withdrawing" and "-10000" in got.error


def _google(answer):
    """A Google Calendar channel whose PATCH answers so, and the requests it made."""
    import io
    import urllib.error

    calls = []

    class Answer(io.BytesIO):
        status = 200

    def opener(request, timeout=None):
        method, url = request.get_method(), request.full_url
        if "oauth2" in url or "token" in url:
            return Answer(b'{"access_token": "t", "expires_in": 3600}')
        calls.append((method, url))
        if method == "PATCH" and isinstance(answer, int):
            raise urllib.error.HTTPError(url, answer, "gone", {}, io.BytesIO(b""))
        status = answer if method == "PATCH" else "confirmed"
        return Answer(json.dumps({"id": f"ev{len(calls)}", "status": status}).encode())

    keys = {"client_id": "a", "client_secret": "b", "refresh_token": "c"}
    return GoogleCalendarChannel("g", opener=opener, **keys), calls


@pytest.mark.parametrize("answer", [404, 410, "cancelled"])
def test_a_change_to_a_google_event_that_was_deleted_makes_it_again(answer):
    google, calls = _google(answer)
    nf = _with(google)
    [first] = nf.send(Notice("n", "Call", at=T0 + HOUR))
    [got] = nf.send(Notice("n", "Call", at=T0 + 2 * HOUR))
    assert got.error is None and got.handle not in (None, first.handle)
    assert "made again: the event was deleted" in got.notes


def test_a_google_event_is_changed_in_the_calendar_it_was_made_in():
    google, calls = _google("confirmed")
    nf = _with(google)
    nf.send(Notice("n", "Call", at=T0 + HOUR))
    google.settings["calendar"] = "work"
    nf.send(Notice("n", "Call", at=T0 + 2 * HOUR))
    nf.send(Notice("n", "Call", at=T0 + 3 * HOUR))
    nf.retract("n")
    assert [m for m, _ in calls] == ["POST", "PATCH", "PATCH", "DELETE"]
    assert all("/calendars/primary/" in url for _, url in calls)


def test_a_google_event_of_an_older_release_learns_its_calendar():
    google, calls = _google("confirmed")
    nf = _with(google)
    nf.send(Notice("n", "Call", at=T0 + HOUR))
    del nf.ledger.store["n"]["receipts"]["g"]["raw"]["calendar"]
    [got] = nf.send(Notice("n", "Call", at=T0 + 2 * HOUR))
    assert got.raw["calendar"] == "primary"


def test_a_google_event_of_an_older_release_may_be_in_another_calendar():
    google, calls = _google(404)
    nf = _with(google)
    nf.send(Notice("n", "Call", at=T0 + HOUR))
    del nf.ledger.store["n"]["receipts"]["g"]["raw"]["calendar"]
    [got] = nf.send(Notice("n", "Call", at=T0 + 2 * HOUR))
    assert "404" in got.error and [m for m, _ in calls] == ["POST", "PATCH"]


# --- a withdrawal that keeps failing -------------------------------------------------------
def test_a_withdrawal_is_given_up_after_a_day_of_tries_and_said_once():
    nf, clock, rec = _kit("rec")
    nf.send(Notice("n", "Call"))
    rec.down = True
    nf.retract("n")
    said, last = [], None
    for minute in range(1, 3 * 24 * 60, 10):
        clock[0] = T0 + timedelta(minutes=minute)
        got = nf.tick()
        said += nf.errors
        last = got[0] if got else last
    assert last.status == "retracted" and "cannot withdraw" in last.notes[0]
    assert "no network" in last.notes[0]
    [line] = said
    assert line.startswith("n: given up")
    assert last.raw["withdraw_reason"] == "done"


def test_the_hours_a_machine_slept_do_not_count():
    nf, clock, rec = _kit("rec")
    nf.send(Notice("n", "Call"))
    rec.down = True
    nf.retract("n")
    for minute in range(1, 40):  # more tries than the hours it takes to give up
        clock[0] = T0 + timedelta(minutes=minute)
        nf.tick()
    clock[0] = T0 + timedelta(days=3)
    [got] = nf.tick()
    assert got.status == "withdrawing" and nf.errors == []
    rec.down = False
    [got] = nf.tick()
    assert got.status == "retracted" and rec.outbox[-1]["op"] == "retract"


def test_a_copy_still_to_come_is_never_given_up():
    nf, clock, rec = _kit("rec")
    nf.send(Notice("n", "Call", at=T0 + timedelta(days=7)))
    rec.down = True
    nf.retract("n")
    for hour in range(1, 6 * 24):
        clock[0] = T0 + hour * HOUR
        [got] = nf.tick()
    assert got.status == "withdrawing" and nf.errors == []
    rec.down = False
    [got] = nf.tick()
    assert got.status == "retracted" and rec.outbox[-1]["op"] == "retract"


def test_a_channel_that_is_left_alone_uses_up_no_tries():
    apple, scripts = _apple(
        AppleRemindersChannel, "x", *[RuntimeError("Not authorized. (-1743)")] * 99
    )
    clock = [T0]
    nf = _with(apple, clock=clock)
    nf.send(Notice("n", "Call"))
    nf.retract("n")
    for minute in range(0, 2 * 24 * 60, 5):
        clock[0] = T0 + timedelta(minutes=minute)
        nf.tick()
    [got] = nf.ledger.receipts("n").values()
    assert got.status == "withdrawing" and got.attempts == len(scripts) - 1 < 10
