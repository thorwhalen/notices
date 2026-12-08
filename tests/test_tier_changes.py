"""A notice whose tier changes between sends, and the note on a demotion."""

from notices import Notice, Notifier
from notices.channels.recording import RecordingChannel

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
