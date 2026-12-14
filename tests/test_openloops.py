"""openloops' reminders through notices, end to end: openloops' own remind and tick
against a real Notifier over a recording channel (skipped when openloops is absent)."""

from datetime import datetime, timedelta, timezone

import pytest

R = pytest.importorskip("openloops.remind")
if not hasattr(R, "apply_replies"):  # an openloops older than its replies seam
    pytest.skip("openloops without remind replies", allow_module_level=True)

from notices import Notifier  # noqa: E402
from notices.channels.recording import RecordingChannel  # noqa: E402
from notices.openloops import OpenloopsDelivery  # noqa: E402

NOW = datetime(2026, 12, 5, 15, 0, tzinfo=timezone.utc)
SETTINGS = R.RemindSettings(tz="UTC", morning="09:00")


def _kit():
    rec = RecordingChannel("rec")
    nf = Notifier({"default": ["rec"]}, ledger={}, channels={"rec": rec})
    return rec, dict(store={}, deliver=OpenloopsDelivery(nf), settings=SETTINGS)


def test_a_reminder_goes_out_with_its_title_and_done_on_it_closes_the_loop():
    rec, kit = _kit()
    lid = R.remind("Call the bank", in_="2h", now=NOW, **kit)["id"]
    sent = rec.outbox[-1]
    assert sent["op"] == "send" and sent["notice"].title == "Call the bank"
    assert sent["notice"].id == lid and sent["notice"].reveal is False

    rec.act(lid, "done")
    out = R.tick(now=NOW + timedelta(minutes=1), **kit)
    assert out["replies"]["counts"] == {"done": 1}
    assert kit["store"][lid].state == "completed"
    assert rec.outbox[-1] == {
        "op": "retract",
        "handle": sent["handle"],
        "reason": "done",
    }
    assert R.tick(now=NOW + timedelta(minutes=2), **kit)["replies"]["counts"] == {}


def test_snooze_on_a_copy_moves_the_loop_and_updates_that_copy_in_place():
    rec, kit = _kit()
    lid = R.remind("Water the plants", in_="2h", now=NOW, **kit)["id"]
    rec.act(lid, "snooze", "tomorrow")
    R.tick(now=NOW + timedelta(minutes=1), **kit)
    assert kit["store"][lid].remind_at == "2026-12-06T09:00:00Z"
    ops = [m["op"] for m in rec.outbox]
    assert ops == ["send", "update"]  # the same copy moved, not withdrawn and re-sent


def test_what_openloops_says_a_public_relay_may_show_becomes_the_redacted_copy():
    from types import SimpleNamespace

    rec = RecordingChannel("rec")
    d = OpenloopsDelivery(Notifier({"default": ["rec"]}, ledger={}, channels={"rec": rec}))
    loop = SimpleNamespace(id="loop-9", title="Call Dr Smith", list="next", due=None, project=None,
                           contexts=(), reveal=False, source=None, state="submitted")  # fmt: skip
    public = {"title": "Reminder: next", "text": "Tap to open it (9)", "url": "https://b/#needs?loop=loop-9"}
    d.now(loop, title="Call Dr Smith", text="Call Dr Smith", public=public)
    n = rec.outbox[-1]["notice"]
    assert n.title == "Call Dr Smith"  # the private copy keeps the real title
    r = n.redacted()
    assert (r.title, r.description, r.url) == ("Reminder: next", "Tap to open it (9)", "https://b/#needs?loop=loop-9")
    other = SimpleNamespace(**{**vars(loop), "id": "loop-10"})
    d.now(other, title="Call Dr Smith", text="Call Dr Smith")  # without `public`: as before
    assert rec.outbox[-1]["notice"].redacted().url is None
