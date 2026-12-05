"""The macOS, Apple Reminders and Apple Calendar channels, with osascript faked.

Live round-trips (one per app) run only with ``NOTICES_LIVE_APPLE=1`` and use a
throwaway list/calendar named ``notices-test-<random>`` that is deleted afterwards.
"""

from __future__ import annotations

import os
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from notices import Notice
from notices.channels import apple_calendar as cal
from notices.channels import apple_reminders as rem
from notices.channels._osascript import date_lines, osascript, quote
from notices.channels.apple_calendar import AppleCalendarChannel
from notices.channels.apple_reminders import AppleRemindersChannel
from notices.channels.macos import MacosChannel
from notices.model import Receipt
from notices.testing import ChannelContract, FakeRun

AT = datetime(2026, 12, 5, 17, 30, 15, tzinfo=timezone.utc)
NASTY = 'He said "hi" \\ bye\nsecond line'
LIVE = pytest.mark.skipif(
    os.environ.get("NOTICES_LIVE_APPLE") != "1", reason="set NOTICES_LIVE_APPLE=1"
)


def _receipt(handle="rid-1", nid="n1", channel="x"):
    return Receipt(notice_id=nid, channel=channel, status="sent", handle=handle)


# --- shared helpers ----------------------------------------------------------------
def test_quote_escapes_quotes_backslashes_newlines():
    q = quote(NASTY)
    assert q == '"He said \\"hi\\" \\\\ bye" & linefeed & "second line"'
    assert quote(None) == '""'


def test_date_lines_use_local_components():
    local = AT.astimezone()
    s = date_lines("d", AT)
    assert f"set year of d to {local.year}" in s
    assert f"set month of d to {local.month}" in s
    assert f"set day of d to {local.day}" in s
    secs = local.hour * 3600 + local.minute * 60 + local.second
    assert f"set time of d to {secs}" in s
    assert s.index("set day of d to 1\n") < s.index("set month")


def test_osascript_sends_script_on_stdin():
    run = FakeRun(["  out \n"])
    assert osascript("return 1", run=run) == "out"
    assert (
        run.calls[0]["cmd"] == ["osascript", "-"]
        and run.calls[0]["input"] == "return 1"
    )


# --- macos ---------------------------------------------------------------------------
class TestMacos(ChannelContract):
    def make_channel(self):
        self.run = FakeRun()
        return MacosChannel(run=self.run, which=lambda n: "/x/terminal-notifier")


def test_macos_terminal_notifier_command():
    run = FakeRun()
    ch = MacosChannel(run=run, which=lambda n: "/x/tn")
    r = ch.send(Notice(id="a", title="T", description="B", url="https://e.com"))
    cmd = run.calls[0]["cmd"]
    assert (
        cmd[0] == "terminal-notifier"
        and "-open" in cmd
        and cmd[cmd.index("-group") + 1] == "a"
    )
    assert not any("url dropped" in n for n in r.notes)


def test_macos_osascript_fallback_notes_dropped_url(monkeypatch):
    monkeypatch.setattr(
        "notices.channels.macos.on_macos", lambda: True
    )  # CI runs on Linux
    run = FakeRun()
    ch = MacosChannel(run=run, which=lambda n: None)
    r = ch.send(Notice(id="a", title='T"q', url="https://e.com"))
    assert run.calls[0]["cmd"] == ["osascript", "-"]
    assert 'with title "T\\"q"' in run.calls[0]["input"]
    assert any("url dropped" in n for n in r.notes)
    assert "osascript" in ch.check()["detail"]


# --- reminders -----------------------------------------------------------------------
class TestReminders(ChannelContract):
    def make_channel(self):
        self.run = FakeRun(["x-apple-reminderkit://REM/1"])
        return AppleRemindersChannel(run=self.run)


def test_reminder_send_script_properties():
    run = FakeRun(["rid-9\n"])
    ch = AppleRemindersChannel(run=run, list="mine")
    n = Notice(
        id="n1",
        title=NASTY,
        description="desc",
        at=AT,
        urgency="urgent",
        url="https://e.com",
    )
    r = ch.send(n)
    s = run.calls[0]["input"]
    assert r.handle == "rid-9"
    assert 'set ln to "mine"' in s and "priority:1" in s
    assert (
        "set remind me date of r to remindD" in s and "set due date of r to dueD" in s
    )
    assert '\\"hi\\" \\\\ bye" & linefeed' in s
    assert rem.body_text(n).splitlines()[
        -1
    ] == "notices:n1" and "https://e.com" in rem.body_text(n)


def test_reminder_plain_todo_has_no_dates_and_priority_map():
    s = rem.send_script(Notice(id="n", title="t", urgency="low"))
    assert "remind me date" not in s and "priority:9" in s
    assert "priority:5" in rem.send_script(Notice(id="n", title="t"))


def test_reminder_snooze_noted_done_not():
    ch = AppleRemindersChannel(run=FakeRun(["i"]))
    r = ch.send(Notice.reminder("n", "t"))
    assert any("snooze" in n for n in r.notes) and not any("done" in n for n in r.notes)


def test_reminder_retract_done_completes_cancel_deletes():
    run = FakeRun(["ok"])
    ch = AppleRemindersChannel(run=run)
    ch.retract(_receipt(), reason="done")
    ch.retract(_receipt(), reason="cancel")
    assert "set completed of r to true" in run.calls[0]["input"]
    assert "delete r" in run.calls[1]["input"]


def test_reminder_update_clears_missing_dates():
    s = rem.update_script("rid", Notice(id="n", title="t"))
    assert "set remind me date of r to missing value" in s and 'reminder id "rid"' in s


def test_reminder_poll_done_dismissed_and_open():
    out = "a\ttrue\nb\tfalse\n"
    run = FakeRun([out])
    ch = AppleRemindersChannel(run=run, list="L")
    events = list(
        ch.poll([_receipt("a", "na"), _receipt("b", "nb"), _receipt("gone", "ng")])
    )
    got = {e.subject: e for e in events}
    assert set(got) == {"na", "ng"} and len(run.calls) == 1
    assert (
        got["na"].type == "done"
        and got["na"].id == "a:completed"
        and got["na"].source == "apple_reminders:L"
    )
    assert got["ng"].type == "dismissed"
    assert list(ch.poll([])) == []


def test_reminder_check_reports_permission_hint(monkeypatch):
    monkeypatch.setattr("notices.channels.apple_reminders.on_macos", lambda: True)

    def boom(cmd, **kw):
        raise RuntimeError("osascript failed (1): not authorized (-1743)")

    d = AppleRemindersChannel(run=boom).check()
    assert d["ok"] is False and "Automation" in d["detail"]


# --- calendar ------------------------------------------------------------------------
class TestCalendar(ChannelContract):
    def make_channel(self):
        self.run = FakeRun(["UID-1"])
        return AppleCalendarChannel(run=self.run)


def test_calendar_send_script_properties_and_duration():
    run = FakeRun(["UID-7"])
    ch = AppleCalendarChannel(run=run, calendar="cal")
    n = Notice(
        id="n1",
        title=NASTY,
        description="d",
        at=AT,
        url="https://e.com",
        duration_min=45,
    )
    r = ch.send(n)
    s = run.calls[0]["input"]
    assert r.handle == "UID-7"
    assert (
        'set cn to "cal"' in s
        and 'url:"https://e.com"' in s
        and "trigger interval:0" in s
    )
    assert 'notices:n1"' in s and '\\"hi\\"' in s
    start, end = cal.times(n)
    assert end - start == timedelta(minutes=45)
    assert cal.times(Notice(id="x", title="t", at=AT))[1] - AT == timedelta(
        minutes=cal.DFLT_DURATION_MIN
    )


def test_calendar_start_falls_back_to_due():
    due = AT + timedelta(days=1)
    assert cal.times(Notice(id="x", title="t", due=due))[0] == due


def test_calendar_update_and_retract_by_uid():
    assert 'whose uid is "U"' in cal.update_script(
        "U", Notice(id="n", title="t", at=AT)
    )
    assert "delete e" in cal.retract_script("U")


# --- live (opt in) -------------------------------------------------------------------
def _throwaway() -> str:
    return f"notices-test-{uuid.uuid4().hex[:8]}"


@LIVE
def test_live_reminders_roundtrip():
    name = _throwaway()
    ch = AppleRemindersChannel(list=name)
    try:
        r = ch.send(
            Notice(
                id="live-1", title="live test", at=datetime.now() + timedelta(days=1)
            )
        )
        assert r.handle
        assert list(ch.poll([r])) == []
        ch.update(r, Notice(id="live-1", title="live test 2"))
        ch.retract(r, reason="done")
        assert [e.type for e in ch.poll([r])] == ["done"]
        ch.retract(r, reason="cancel")
        assert [e.type for e in ch.poll([r])] == ["dismissed"]
    finally:
        osascript(f'tell application "Reminders" to delete list {quote(name)}')


@LIVE
def test_live_calendar_roundtrip():
    name = _throwaway()
    ch = AppleCalendarChannel(calendar=name)
    try:
        r = ch.send(
            Notice(
                id="live-2", title="live test", at=datetime.now() + timedelta(days=1)
            )
        )
        assert r.handle
        ch.update(
            r,
            Notice(
                id="live-2", title="live test 2", at=datetime.now() + timedelta(days=2)
            ),
        )
        ch.retract(r)
        count = osascript(
            f'tell application "Calendar" to return count of events of calendar {quote(name)}'
        )
        assert count == "0"
    finally:
        osascript(f'tell application "Calendar" to delete calendar {quote(name)}')


@pytest.mark.parametrize("factory", [AppleRemindersChannel, AppleCalendarChannel])
def test_a_working_apple_check_reports_ok_quickly(factory, monkeypatch):
    plugin = factory.__module__.rsplit(".", 1)[-1]
    monkeypatch.setattr(f"notices.channels.{plugin}.on_macos", lambda: True)
    run = FakeRun(["3"])
    result = factory(run=run).check()
    assert result["ok"] is True, result
    assert run.calls  # and it asked the app, with a short timeout


def test_a_timed_out_check_says_what_to_do(monkeypatch):
    monkeypatch.setattr("notices.channels.apple_calendar.on_macos", lambda: True)

    def hangs(cmd, **kw):
        raise RuntimeError(f"osascript timed out after {kw.get('timeout')}s")

    detail = AppleCalendarChannel(run=hangs).check()["detail"]
    assert "timed out after 8" in detail and "click Allow" in detail
