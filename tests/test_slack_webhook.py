"""The Slack incoming-webhook channel, with the HTTP transport faked."""

from __future__ import annotations

import io
import json
import traceback
import urllib.error

import pytest

from notices.channels import make_channel
from notices.channels.slack_webhook import SECTION_MAX, SlackWebhookChannel
from notices.testing import ChannelContract, FakeHttp, fake_links, sample_notice

URL = "https://hooks.slack.com/services/T000/B000/s3cr3t"


@pytest.fixture(autouse=True)
def _url(monkeypatch):
    monkeypatch.setenv("SLACK_WEBHOOK_URL", URL)


class TestSlackWebhookContract(ChannelContract):
    def make_channel(self):
        self.http = FakeHttp([(200, b"ok")])
        return SlackWebhookChannel("hook", opener=self.http)


def make(**settings):
    http = FakeHttp([(200, b"ok")])
    return SlackWebhookChannel("hook", opener=http, **settings), http


def test_posts_to_the_webhook_and_keeps_the_url_out_of_the_receipt():
    channel, http = make()
    receipt = channel.send(sample_notice(description="a <!channel> & b"))
    [req] = http.requests
    assert req["url"] == URL
    assert "&lt;!channel&gt; &amp; b" in json.loads(req["data"])["text"]
    assert "s3cr3t" not in repr(receipt)


def test_long_text_is_split_when_buttons_need_blocks():
    channel, http = make()
    channel.send(sample_notice(description="x" * (2 * SECTION_MAX)), links=fake_links)
    blocks = json.loads(http.requests[0]["data"])["blocks"]
    assert blocks[-1]["type"] == "actions"
    assert all(len(b["text"]["text"]) <= SECTION_MAX for b in blocks[:-1])


@pytest.mark.parametrize(
    "error",
    [
        urllib.error.HTTPError(URL, 404, "no", {}, io.BytesIO(b"no_service")),
        ValueError(f"bad url {URL}"),
    ],
)
def test_a_failure_never_shows_the_url(error):
    def opener(request, timeout):
        raise error

    with pytest.raises(Exception) as caught:
        SlackWebhookChannel("hook", opener=opener).send(sample_notice())
    assert "s3cr3t" not in str(caught.value)
    assert caught.value.__cause__ is None and caught.value.__context__ is None
    assert "s3cr3t" not in "".join(traceback.format_exception(caught.value))


def test_refuses_another_host_without_sending_or_showing_it():
    channel, http = make(url="https://hooks.slack.com.evil.example/s3cr3t")
    with pytest.raises(ValueError) as caught:
        channel.send(sample_notice())
    assert http.requests == [] and "s3cr3t" not in str(caught.value)
    assert channel.check()["ok"] is False


def test_is_a_builtin_plugin():
    assert isinstance(make_channel("slack_webhook"), SlackWebhookChannel)


def test_a_hostile_url_cannot_ping_the_channel():
    channel, http = make()
    channel.send(sample_notice(url="https://x.example/><!channel"))
    assert "<!channel" not in json.loads(http.requests[0]["data"])["text"]
    receipt = channel.send(sample_notice(url="!channel"))
    assert "!channel" not in json.loads(http.requests[1]["data"])["text"]
    assert any("url left out" in note for note in receipt.notes)


def test_long_text_is_never_cut_inside_an_entity_and_stays_within_slack_limits():
    from notices.channels.slack_webhook import MAX_SECTIONS, SECTION_MAX, _sections

    text = ("&amp;" * 700) + "x"
    pieces = _sections(text)
    assert "".join(pieces) == text and all(len(p) <= SECTION_MAX for p in pieces)
    assert all(not p.endswith(("&", "&a", "&am", "&amp")) for p in pieces)
    assert MAX_SECTIONS == 49
