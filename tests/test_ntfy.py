"""Tests for the ntfy channel: the plugin contract plus its own translation rules.

Every test fakes the transport with :class:`notices.testing.FakeHttp`; none reaches the
network.
"""

import json
from datetime import datetime, timedelta, timezone

import pytest

from notices import Notifier
from notices.channels.ntfy import SCHEDULE_HORIZON, NtfyChannel, sequence_id
from notices.model import Action, Notice
from notices.secrets import MissingSecret
from notices.testing import ChannelContract, FakeHttp, fake_links, sample_notice

TOPIC = "test-topic"


def _channel(**kw):
    fake = FakeHttp()
    return NtfyChannel("t", topic=TOPIC, opener=fake, **kw), fake


def _body(fake, i=-1):
    return json.loads(fake.requests[i]["data"])


class TestNtfyContract(ChannelContract):
    def make_channel(self):
        self.http = FakeHttp()
        return NtfyChannel("t", topic=TOPIC, opener=self.http)


def test_priority_mapping():
    ch, fake = _channel()
    for urgency, expected in zip(
        ("min", "low", "normal", "high", "urgent"), (1, 2, 3, 4, 5)
    ):
        ch.send(sample_notice(urgency=urgency))
        assert _body(fake)["priority"] == expected


def test_publish_shape():
    ch, fake = _channel()
    ch.send(sample_notice(tags=("a",), kind="reminder", url="https://x.example/y"))
    req, body = fake.requests[0], _body(fake)
    assert req["method"] == "POST" and req["url"] == "https://ntfy.sh"
    assert body["topic"] == TOPIC and body["title"] == "Contract test"
    assert body["message"] == "from notices.testing"
    assert body["tags"] == ["a", "reminder"] and body["click"] == "https://x.example/y"
    assert body["sequence_id"] == sequence_id("contract-1")


def test_message_falls_back_to_title():
    ch, fake = _channel()
    ch.send(sample_notice(description=""))
    assert _body(fake)["message"] == "Contract test"


def test_actions_become_get_http_actions_with_clear():
    ch, fake = _channel()
    receipt = ch.send(sample_notice(), links=fake_links)
    actions = _body(fake)["actions"]
    assert len(actions) == 2
    for a in actions:
        assert a["action"] == "http" and a["method"] == "GET" and a["clear"] is True
        assert a["url"].startswith("https://inbox.invalid/contract-1/")
    assert receipt.notes == ()


def test_view_action_and_action_limit():
    ch, fake = _channel()
    many = tuple(Action("snooze", value=f"{i}h") for i in range(4))
    receipt = ch.send(
        sample_notice(actions=(Action("view", url="https://v.example"),) + many),
        links=fake_links,
    )
    actions = _body(fake)["actions"]
    assert len(actions) == 3 and actions[0] == {
        "action": "view",
        "label": "Open",
        "url": "https://v.example",
    }
    assert any("dropped" in n for n in receipt.notes)


def test_schedule_sends_delay_timestamp():
    ch, fake = _channel()
    at = datetime.now(timezone.utc) + timedelta(hours=2)
    ch.send(sample_notice(), at=at)
    assert _body(fake)["delay"] == str(int(at.timestamp()))
    ch.send(sample_notice())
    assert "delay" not in _body(fake)


def test_capabilities():
    ch, _ = _channel()
    caps = ch.capabilities
    assert {"schedule", "update", "retract", "actions", "urgency"} <= caps.features
    assert "reliable_retract" not in caps and caps.horizon == SCHEDULE_HORIZON
    assert (
        caps.horizon < timedelta(days=3)
        and caps.max_actions == 3
        and caps.exposure == "public"
    )
    ch2, _ = _channel(reliable_retract=True, exposure="private")
    assert (
        "reliable_retract" in ch2.capabilities
        and ch2.capabilities.exposure == "private"
    )


def test_update_reuses_the_sequence_id():
    ch, fake = _channel()
    first = ch.send(sample_notice())
    second = ch.update(first, sample_notice(title="changed"))
    assert second.handle == first.handle == sequence_id("contract-1")
    assert _body(fake, 0)["sequence_id"] == _body(fake, 1)["sequence_id"]
    assert _body(fake, 1)["title"] == "changed"


def test_retract_issues_delete_to_the_right_url():
    ch, fake = _channel(server="https://ntfy.example/")
    receipt = ch.send(sample_notice())
    ch.retract(receipt, reason="done")
    req = fake.requests[-1]
    assert req["method"] == "DELETE"
    assert req["url"] == f"https://ntfy.example/{TOPIC}/{receipt.handle}"


def test_token_is_sent_as_bearer(monkeypatch):
    monkeypatch.setenv("NTFY_TEST_TOKEN", "tk_secret")
    ch, fake = _channel(token="env:NTFY_TEST_TOKEN")
    ch.send(sample_notice())
    assert fake.requests[0]["headers"]["Authorization"] == "Bearer tk_secret"


def test_no_redaction_in_the_plugin():
    ch, fake = _channel()
    ch.send(sample_notice(reveal=False, title="secret title"))
    assert _body(fake)["title"] == "secret title"  # redaction is the facade's job


def test_sequence_id_is_ntfy_safe_and_collision_free():
    ids = ["loop 1", "loop/1", "loop_1", "x" * 200, "é"]
    seqs = [sequence_id(i) for i in ids]
    assert len(set(seqs)) == len(ids)
    for s in seqs:
        assert 1 <= len(s) <= 64 and all(c.isalnum() or c in "_-" for c in s)


def test_missing_topic_raises_helpful_error(monkeypatch):
    monkeypatch.delenv("NTFY_TOPIC", raising=False)
    fake = FakeHttp()
    ch = NtfyChannel("t", opener=fake)  # constructing never fails
    with pytest.raises(MissingSecret, match="NTFY_TOPIC"):
        ch.send(sample_notice())
    assert fake.requests == []
    result = ch.check()
    assert result["ok"] is False and "NTFY_TOPIC" in result["detail"]


def test_check_ok_when_topic_resolves(monkeypatch):
    monkeypatch.setenv("NTFY_TOPIC", "abc")
    ch = NtfyChannel("t", opener=FakeHttp())
    assert ch.check()["ok"] is True


def test_notifier_end_to_end(monkeypatch):
    monkeypatch.setenv("NOTICES_ALLOW_UNDER_TEST", "1")
    ch, fake = _channel()
    notifier = Notifier({"default": ["t"]}, ledger={}, channels={"t": ch})

    [receipt] = notifier.send(
        Notice("e2e-1", "Hidden title", description="hidden text")
    )
    assert receipt.status == "sent" and receipt.handle != sequence_id(
        "e2e-1"
    )  # an alias: id untraceable
    assert (
        _body(fake)["title"] == "Update"
    )  # redacted for the public relay: neutral, it may announce a resolved notice
    assert "hidden text" not in fake.requests[0]["data"]

    [updated] = notifier.send(
        Notice("e2e-1", "Hidden title", description="hidden text", reveal=True)
    )
    assert updated.handle == receipt.handle and len(fake.requests) == 2
    assert _body(fake)["title"] == "Hidden title"

    [gone] = notifier.retract("e2e-1")
    assert gone.status == "retracted" and fake.requests[-1]["method"] == "DELETE"


def test_notifier_holds_real_send_under_test_run():
    ch, fake = _channel()
    [receipt] = Notifier({"default": ["t"]}, ledger={}, channels={"t": ch}).send(
        Notice("h-1", "x")
    )
    assert receipt.status == "held" and fake.requests == []
