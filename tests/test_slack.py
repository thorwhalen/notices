"""The Slack channel, with the HTTP transport faked."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from notices import Notice, Notifier
from notices.channels.slack import SlackChannel
from notices.model import Action
from notices.testing import ChannelContract, FakeHttp, fake_links, sample_notice

OK_POST = (200, {"ok": True, "ts": "1700000000.000100", "channel": "C123"})
OK_SCHED = (
    200,
    {"ok": True, "scheduled_message_id": "Q123", "channel": "C123", "post_at": 1},
)
T = datetime(2026, 12, 25, 9, 0, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def _token(monkeypatch):
    monkeypatch.setenv("SLACK_BOT_TOKEN", "xoxb-test")


def make(responses=None, **settings):
    http = FakeHttp(responses or [OK_POST])
    return SlackChannel("slack", to="C123", opener=http, **settings), http


def body(req) -> dict:
    return json.loads(req["data"])


class TestSlackContract(ChannelContract):
    def make_channel(self):
        self.http = FakeHttp([OK_POST])
        return SlackChannel("slack", to="C123", opener=self.http)


def test_blocks_have_url_buttons():
    ch, http = make()
    ch.send(sample_notice(url="https://example.org/x"), links=fake_links)
    req = http.requests[0]
    assert req["url"].endswith("chat.postMessage")
    assert req["headers"]["Authorization"] == "Bearer xoxb-test"
    b = body(req)
    assert b["text"] == "Contract test"
    assert b["blocks"][0]["text"]["text"].startswith("*Contract test*")
    assert "<https://example.org/x|Open>" in b["blocks"][0]["text"]["text"]
    buttons = b["blocks"][1]["elements"]
    assert [e["url"] for e in buttons] == [
        "https://inbox.invalid/contract-1/done/",
        "https://inbox.invalid/contract-1/snooze/1h",
    ]
    assert buttons[0]["text"]["text"] == "Done"
    assert len({e["action_id"] for e in buttons}) == 2
    assert b["metadata"] == {
        "event_type": "notices_notice",
        "event_payload": {"notice_id": "contract-1"},
    }


def test_view_action_uses_its_own_url_and_extra_actions_are_dropped():
    ch, http = make()
    actions = (Action("view", url="https://v.example"),) + tuple(
        Action("snooze", value=f"{i}h") for i in range(6)
    )
    receipt = ch.send(sample_notice(actions=actions), links=fake_links)
    assert (
        body(http.requests[0])["blocks"][1]["elements"][0]["url"] == "https://v.example"
    )
    assert len(body(http.requests[0])["blocks"][1]["elements"]) == 5
    assert any("dropped" in n for n in receipt.notes)


def test_urgency_marks_but_never_pings():
    ch, http = make()
    ch.send(sample_notice(title="a <!channel> & b", urgency="urgent"))
    text = body(http.requests[0])["blocks"][0]["text"]["text"]
    assert text.startswith(":rotating_light: ")
    assert "<!channel>" not in text and "&lt;!channel&gt; &amp; b" in text


def test_scheduled_send_uses_schedule_message_without_metadata():
    ch, http = make([OK_SCHED])
    receipt = ch.send(sample_notice(), at=T, links=fake_links)
    req = http.requests[0]
    assert req["url"].endswith("chat.scheduleMessage")
    assert body(req)["post_at"] == int(T.timestamp())
    assert "metadata" not in body(req)
    assert receipt.handle == "C123:sched:Q123"


def test_update_posted_uses_chat_update():
    ch, http = make()
    r = ch.send(sample_notice())
    ch.update(r, sample_notice(title="new"))
    req = http.requests[1]
    assert req["url"].endswith("chat.update")
    assert body(req)["ts"] == "1700000000.000100" and body(req)["channel"] == "C123"


def test_update_scheduled_reschedules_with_a_new_handle():
    ch, http = make(
        [
            OK_SCHED,
            (200, {"ok": True}),
            (200, {"ok": True, "scheduled_message_id": "Q999"}),
        ]
    )
    r = ch.send(sample_notice(), at=T)
    new = ch.update(r, sample_notice(title="new"), at=T + timedelta(hours=1))
    assert [q["url"].rsplit("/", 1)[1] for q in http.requests] == [
        "chat.scheduleMessage",
        "chat.deleteScheduledMessage",
        "chat.scheduleMessage",
    ]
    assert body(http.requests[1])["scheduled_message_id"] == "Q123"
    assert new.handle == "C123:sched:Q999"


def test_retract_done_edits_rather_than_deletes():
    ch, http = make()
    r = ch.send(sample_notice(title="Pay rent"))
    ch.retract(r, reason="done")
    req = http.requests[1]
    assert req["url"].endswith("chat.update")
    assert "~Pay rent~" in body(req)["text"] and "Done" in body(req)["text"]
    assert all(b["type"] != "actions" for b in body(req)["blocks"])


def test_retract_other_reasons_delete_and_scheduled_is_cancelled():
    ch, http = make()
    r = ch.send(sample_notice())
    ch.retract(r, reason="cancel")
    assert http.requests[1]["url"].endswith("chat.delete")
    ch2, http2 = make([OK_SCHED, (200, {"ok": True})])
    ch2.retract(ch2.send(sample_notice(), at=T), reason="done")
    assert http2.requests[1]["url"].endswith("chat.deleteScheduledMessage")


def test_ok_false_raises():
    ch, _ = make([(200, {"ok": False, "error": "channel_not_found"})])
    with pytest.raises(RuntimeError, match="channel_not_found"):
        ch.send(sample_notice())


def test_user_id_opens_a_dm_once():
    http = FakeHttp(
        [
            (200, {"ok": True, "channel": {"id": "D777"}}),
            (200, {"ok": True, "ts": "1.1", "channel": "D777"}),
        ]
    )
    ch = SlackChannel("slack", to="U42", opener=http)
    ch.send(sample_notice())
    ch.send(sample_notice())
    urls = [q["url"].rsplit("/", 1)[1] for q in http.requests]
    assert urls == ["conversations.open", "chat.postMessage", "chat.postMessage"]
    assert body(http.requests[1])["channel"] == "D777"


def test_check_reports_missing_token(monkeypatch):
    monkeypatch.delenv("SLACK_BOT_TOKEN")
    assert SlackChannel("s", to="C1").check()["ok"] is False
    monkeypatch.setenv("SLACK_BOT_TOKEN", "x")
    assert SlackChannel("s", to="C1").check()["ok"] is True


def test_notifier_end_to_end(monkeypatch):
    monkeypatch.setenv("NOTICES_ALLOW_UNDER_TEST", "1")
    ch, http = make([OK_POST])
    nf = Notifier({"default": ["slack"]}, ledger={}, channels={"slack": ch})
    [r] = nf.send(Notice("n1", "Water plants", reveal=True))
    assert r.status == "sent" and r.handle == "C123:1700000000.000100"
    [r2] = nf.retract("n1")
    assert r2.status == "retracted"
    assert http.requests[-1]["url"].endswith("chat.update")
    assert "Water plants" in body(http.requests[-1])["text"]


def test_notifier_turns_ok_false_into_a_failed_receipt(monkeypatch):
    monkeypatch.setenv("NOTICES_ALLOW_UNDER_TEST", "1")
    ch, _ = make([(200, {"ok": False, "error": "invalid_auth"})])
    nf = Notifier({"default": ["slack"]}, ledger={}, channels={"slack": ch})
    [r] = nf.send(Notice("n2", "x", reveal=True))
    assert r.status == "failed" and "invalid_auth" in r.error
