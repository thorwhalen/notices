"""A notice whose tier changes between sends, and the note on a demotion."""

from datetime import datetime, timedelta, timezone

from notices import Notice, Notifier
from notices.channels.recording import RecordingChannel
from notices.model import FEATURES, Capabilities

SETTINGS = {
    "default": ["inbox"],
    "routes": [
        {"match": {"tier": 1}, "channels": ["phone"]},
        {"match": {"tier": 0}, "channels": []},
    ],
}
URL = "https://x.test/run"


def _setup():
    phone, inbox = RecordingChannel("phone"), RecordingChannel("inbox")
    nf = Notifier(SETTINGS, ledger={}, channels={"phone": phone, "inbox": inbox})
    return nf, phone, inbox


def _ops(channel):
    return [m["op"] for m in channel.outbox]


def test_a_quieter_notice_leaves_the_loud_channel():
    nf, phone, inbox = _setup()
    nf.send(Notice("a", "Deploy failed", urgency="high", url=URL))
    receipts = nf.send(Notice("a", "Deploy recovered", urgency="normal", url=URL))
    assert _ops(phone) == ["send", "retract"] and _ops(inbox) == ["send"]
    assert {r.channel: r.status for r in receipts} == {
        "phone": "retracted",
        "inbox": "sent",
    }
    nf.send(Notice("a", "Deploy recovered, again", urgency="normal", url=URL))
    assert _ops(phone) == ["send", "retract"]


def test_a_drop_to_tier_0_withdraws_and_sends_nothing():
    nf, phone, inbox = _setup()
    nf.send(Notice("a", "x", urgency="high", url=URL))
    nf.settings["tiers"] = [{"match": {"kind": "idle"}, "tier": 0}]
    nf.send(Notice("a", "x", urgency="high", url=URL, kind="idle"))
    assert _ops(phone) == ["send", "retract"] and _ops(inbox) == []


def test_a_louder_notice_keeps_updating_the_copies_it_had():
    nf, phone, inbox = _setup()
    nf.send(Notice("a", "slow", urgency="normal", url=URL))
    nf.send(Notice("a", "down", urgency="high", url=URL))
    assert _ops(phone) == ["send"] and _ops(inbox) == ["send", "update"]


def test_the_demotion_is_said_on_the_receipt():
    nf, phone, inbox = _setup()
    (receipt,) = nf.send(Notice("a", "Look!", urgency="urgent"))
    assert receipt.channel == "inbox"
    assert any("ranked tier 2" in note for note in receipt.notes)
    (receipt,) = nf.send(Notice("b", "Look!", urgency="urgent", url=URL))
    assert not any("ranked" in note for note in receipt.notes)


def test_a_channel_that_cannot_withdraw_is_updated_instead():
    nf, phone, inbox = _setup()
    phone.capabilities = Capabilities(features=FEATURES - {"retract"}, exposure="local")
    nf.send(Notice("a", "Deploy failed", urgency="high", url=URL))
    nf.send(Notice("a", "Deploy recovered", url=URL))
    assert _ops(phone) == ["send", "update"]


def test_a_failed_withdrawal_is_retried_for_the_same_reason():
    nf, phone, inbox = _setup()
    nf.send(Notice("a", "x", urgency="high", url=URL))
    real = phone.retract

    def down(receipt, *, reason="done"):
        raise RuntimeError("down")

    phone.retract = down
    nf.send(Notice("a", "y", url=URL))
    (retry,) = [s for s in nf.plan(Notice("a", "y", url=URL)) if s["op"] == "retract"]
    assert retry["why"].startswith("retry")
    phone.retract = real
    nf.tick()
    assert phone.outbox[-1]["reason"] == "replaced"
    assert _ops(phone) == ["send", "retract"]


def test_a_copy_not_yet_sent_is_simply_never_sent():
    nf, phone, inbox = _setup()
    phone.capabilities = Capabilities(
        features=FEATURES - {"schedule"}, exposure="local"
    )
    later = nf.clock() + timedelta(days=2)
    nf.send(Notice("a", "x", urgency="high", url=URL, at=later))
    nf.send(Notice("a", "x", url=URL, at=later))
    assert phone.outbox == []


def test_a_time_dependent_tier_does_not_withdraw_on_an_unchanged_send():
    nf, phone, inbox = _setup()
    noon = datetime(2030, 1, 1, 12, 0, tzinfo=timezone.utc)
    nf.settings["tiers"] = [{"match": {}, "tier": 3, "during": "night"}]
    nf.settings["intervals"] = {"night": {"times": ["22:00-07:00"], "tz": "UTC"}}
    nf.clock = lambda: noon
    notice = Notice("a", "x", urgency="high", url=URL)
    nf.send(notice)
    nf.clock = lambda: noon + timedelta(hours=12)
    nf.send(notice)
    assert _ops(phone) == ["send"]


def test_without_tiers_nothing_changes():
    phone, inbox = RecordingChannel("phone"), RecordingChannel("inbox")
    nf = Notifier(
        {
            "default": ["inbox"],
            "routes": [{"match": {"urgency": "high"}, "channels": ["phone"]}],
        },
        ledger={},
        channels={"phone": phone, "inbox": inbox},
    )
    nf.send(Notice("a", "x", urgency="high"))
    nf.send(Notice("a", "y"))
    assert _ops(phone) == ["send", "update"]


def test_a_quieter_notice_is_not_sent_again_where_it_can_be_neither_withdrawn_nor_updated():
    nf, phone, inbox = _setup()
    phone.capabilities = Capabilities(
        features=FEATURES - {"retract", "update"}, exposure="local"
    )
    nf.send(Notice("a", "x", urgency="high", url=URL))
    nf.settings["tiers"] = [{"match": {"kind": "idle"}, "tier": 0}]
    nf.send(Notice("a", "x", urgency="high", url=URL, kind="idle"))
    assert _ops(phone) == ["send"]


def test_a_deferred_copy_is_cancelled_when_the_notice_ranks_quieter():
    # the copy is still held here, so no retract or update is needed to stop it
    now = [datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)]
    phone, inbox = RecordingChannel("phone"), RecordingChannel("inbox")
    phone.capabilities = Capabilities(
        features=FEATURES - {"retract", "update", "schedule"}, exposure="local"
    )
    nf = Notifier(
        SETTINGS, ledger={}, channels={"phone": phone, "inbox": inbox}, clock=lambda: now[0]
    )
    later = now[0] + timedelta(minutes=30)
    nf.send(Notice("a", "x", urgency="high", url=URL, at=later))
    assert _ops(phone) == []
    nf.settings["tiers"] = [{"match": {"kind": "idle"}, "tier": 0}]
    nf.send(Notice("a", "x", urgency="high", url=URL, kind="idle", at=later))
    now[0] = later + timedelta(minutes=1)
    nf.tick()
    assert _ops(phone) == []
