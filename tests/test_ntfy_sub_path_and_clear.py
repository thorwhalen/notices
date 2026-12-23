"""A server under a sub-path, and a link button that also dismisses the notification (#34)."""

import json

import pytest

from notices.channels.ntfy import NtfyChannel
from notices.inbox import NtfyInbox
from notices.model import Action, Notice
from notices.testing import FakeHttp, fake_links, sample_notice


def _channel(**kw):
    fake = FakeHttp()
    return NtfyChannel("t", topic="test-topic", opener=fake, **kw), fake


@pytest.mark.parametrize(
    ("server", "posted_to"),
    [
        ("https://host.example/ntfy", "https://host.example/ntfy/"),
        ("https://host.example/ntfy/", "https://host.example/ntfy/"),
        ("https://host.example/a/b", "https://host.example/a/b/"),
        ("http://127.0.0.1:8080/ntfy", "http://127.0.0.1:8080/ntfy/"),
        # the root of a host is the same request with or without the slash
        ("https://host.example", "https://host.example"),
        ("https://host.example:8443/", "https://host.example:8443"),
        ("http://[::1]:8080/ntfy", "http://[::1]:8080/ntfy/"),
        # a query stays what it was: the slash is the path's
        ("https://host.example/ntfy?auth=abc", "https://host.example/ntfy/?auth=abc"),
        ("https://host.example/?auth=abc", "https://host.example/?auth=abc"),
        ("https://host.example?auth=abc", "https://host.example?auth=abc"),
    ],
)
def test_a_message_is_posted_to_the_root_of_the_server(server, posted_to):
    ch, fake = _channel(server=server)
    ch.update(ch.send(sample_notice()), sample_notice(title="changed"))
    assert [r["url"] for r in fake.requests] == [posted_to] * 2


def test_the_server_named_by_the_environment_is_read_the_same_way(monkeypatch):
    monkeypatch.setenv("NTFY_URL", "https://host.example/ntfy")
    ch, fake = _channel()
    ch.send(sample_notice())
    assert fake.requests[0]["url"] == "https://host.example/ntfy/"


def test_the_other_addresses_under_a_sub_path_have_one_slash():
    ch, fake = _channel(server="https://host.example/ntfy/")
    receipt = ch.send(sample_notice())
    ch.retract(receipt)
    assert fake.requests[-1]["url"] == f"https://host.example/ntfy/test-topic/{receipt.handle}"
    link = NtfyInbox("replies", server="https://host.example/ntfy/").link("ref", "done")
    assert link.startswith("https://host.example/ntfy/replies/publish?")


def test_a_view_action_dismisses_the_notification_only_when_asked():
    ch, fake = _channel()
    plain = Action("view", url="https://v.example")
    clearing = Action("view", label="Read", value="clear", url="https://w.example")
    ch.send(sample_notice(actions=(plain, clearing)), links=fake_links)
    assert json.loads(fake.requests[0]["data"])["actions"] == [
        {"action": "view", "label": "Open", "url": "https://v.example"},
        {"action": "view", "label": "Read", "url": "https://w.example", "clear": True},
    ]


def test_asking_for_it_later_is_a_change_and_is_kept_in_the_ledger():
    def notice(value):
        return Notice("n", "t", actions=(Action("view", value=value, url="https://v.example"),))

    assert notice("clear").fingerprint() != notice(None).fingerprint()
    assert Notice.from_dict(notice("clear").to_dict()).actions[0].value == "clear"
