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
    nf.send(Notice("a", "PR landed", urgency="low", project="x", url="https://x.test/1"))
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


def test_refuses_a_public_relay_and_a_digest_target():
    nf, store, phone = _setup()
    nf.send(Notice("a", "x", urgency="low"))
    with pytest.raises(ValueError, match="another digest"):
        send_digest(nf, "digest")
    phone.capabilities = Capabilities(features=FEATURES, exposure="public")
    with pytest.raises(ValueError, match="public relay"):
        send_digest(nf, "phone")
    assert list(store) == ["a"]
    send_digest(nf, "phone", reveal=True)
    assert "- x" in phone.outbox[0]["notice"].description
