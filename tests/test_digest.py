"""The digest channel and the one summary that delivers it."""

import pytest

from notices import Notice, Notifier
from notices.channels.digest import DigestChannel, send_digest
from notices.channels.recording import RecordingChannel
from notices.model import Capabilities, FEATURES
from notices.testing import ChannelContract


class TestDigestContract(ChannelContract):
    def make_channel(self):
        return DigestChannel("digest", store={})


def _setup():
    store, phone = {}, RecordingChannel("phone")
    nf = Notifier(
        {
            "default": ["phone"],
            "routes": [{"match": {"tier": 3}, "channels": ["digest"]}],
        },
        ledger={},
        channels={"digest": DigestChannel("digest", store=store), "phone": phone},
    )
    return nf, store, phone


def test_low_tier_waits_and_arrives_as_one_summary():
    nf, store, phone = _setup()
    nf.send(
        Notice("a", "PR landed", urgency="low", project="x", url="https://x.test/1")
    )
    nf.send(Notice("b", "Build done", urgency="low"))
    nf.send(Notice("c", "Gone", urgency="low"))
    nf.retract("c")
    assert phone.outbox == []
    assert [r.status for r in send_digest(nf, "phone")] == ["sent"]
    (sent,) = phone.outbox
    assert sent["notice"].title == "2 updates"
    assert sent["notice"].description == (
        "- PR landed (x) https://x.test/1\n- Build done"
    )
    assert store == {} and send_digest(nf, "phone") == []


def test_a_failed_summary_keeps_the_items():
    nf, store, phone = _setup()
    nf.send(Notice("a", "x", urgency="low"))
    phone.send = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("down"))
    assert [r.status for r in send_digest(nf, "phone")] == ["failed"]
    assert list(store) == ["a"]


def test_a_public_relay_keeps_each_notices_own_choice():
    nf, store, phone = _setup()
    with pytest.raises(ValueError, match="another digest"):
        send_digest(nf, "digest")
    phone.capabilities = Capabilities(features=FEATURES, exposure="public")
    nf.send(Notice("a", "open", urgency="low", reveal=True))
    nf.send(Notice("b", "private", urgency="low"))
    with pytest.raises(ValueError, match="public relay and 1 collected"):
        send_digest(nf, "phone")
    assert sorted(store) == ["a", "b"] and phone.outbox == []
    nf.retract("b")
    send_digest(nf, "phone")
    assert phone.outbox[0]["notice"].description == "- open"


def test_two_summaries_in_the_same_second_are_two_messages():
    nf, store, phone = _setup()
    frozen = nf.clock()
    nf.clock = lambda: frozen
    for key in ("a", "b"):
        nf.send(Notice(key, key, urgency="low"))
        send_digest(nf, "phone")
    assert [m["op"] for m in phone.outbox] == ["send", "send"]


def test_nothing_is_said_twice():
    nf, store, phone = _setup()
    nf.send(Notice("a", "x", urgency="low"))
    send_digest(nf, "phone")
    nf.send(Notice("a", "x", urgency="low", description="more"))
    assert store == {}
    nf.send(Notice("a", "x changed", urgency="low"))
    assert list(store) == ["a"]
    nf.send(Notice("b", "now urgent", urgency="low"))
    nf.send(Notice("b", "now urgent", urgency="high"), channels=["phone", "digest"])
    send_digest(nf, "phone")
    assert phone.outbox[-1]["notice"].description == "- x changed"
    assert store == {}


def test_a_test_run_does_not_touch_the_persons_digest(tmp_path, monkeypatch):
    monkeypatch.delenv("NOTICES_HOME", raising=False)
    monkeypatch.delenv("NOTICES_ALLOW_UNDER_TEST", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    assert DigestChannel("digest").store == {}
    channel = DigestChannel("digest", path=str(tmp_path / "d"))
    channel.send(Notice("a", "x"))
    nf = Notifier(
        {}, ledger={}, channels={"digest": channel, "phone": RecordingChannel("phone")}
    )
    send_digest(nf, "phone")
    assert list(channel.store) == ["a"]


def test_a_channel_removed_from_the_config_does_not_break_the_digest():
    store, ledger = {}, {}
    phone, mail = RecordingChannel("phone"), RecordingChannel("mail")
    settings = {
        "default": ["phone"],
        "routes": [{"match": {"tier": 3}, "channels": ["digest"]}],
    }
    nf = Notifier(
        settings,
        ledger=ledger,
        channels={"digest": DigestChannel("digest", store=store), "phone": phone},
    )
    nf.send(Notice("a", "x", urgency="low"), channels=["phone", "digest"])
    nf2 = Notifier(
        {**settings, "default": ["mail"]},
        ledger=ledger,
        channels={"digest": DigestChannel("digest", store=store), "mail": mail},
    )
    assert [r.status for r in send_digest(nf2, "mail")] == ["sent"]
