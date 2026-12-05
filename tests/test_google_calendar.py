"""The Google Calendar channel and the OAuth helper, with the HTTP transport faked."""

from __future__ import annotations

import json
import threading
import urllib.parse
import urllib.request
from datetime import datetime, timezone

import pytest

from notices import Notice, Notifier
from notices.channels import google_calendar as gc
from notices.channels.google_calendar import GoogleCalendarChannel
from notices.testing import ChannelContract, FakeHttp, fake_links, sample_notice

TOKEN = (200, {"access_token": "at-1", "expires_in": 3600})
EVENT = (200, {"id": "ev1", "status": "confirmed"})
T = datetime(2026, 12, 25, 9, 0, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def _creds(monkeypatch):
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "cid")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "csecret")
    monkeypatch.setenv("GOOGLE_REFRESH_TOKEN", "rtoken")


def make(responses=None, **settings):
    http = FakeHttp(responses or [TOKEN, EVENT])
    return GoogleCalendarChannel("gcal", opener=http, **settings), http


def body(req) -> dict:
    return json.loads(req["data"])


class TestGoogleCalendarContract(ChannelContract):
    def make_channel(self):
        self.http = FakeHttp([TOKEN, EVENT])
        return GoogleCalendarChannel("gcal", opener=self.http)


def test_token_request_uses_the_refresh_token():
    ch, http = make()
    ch.send(sample_notice())
    form = urllib.parse.parse_qs(http.requests[0]["data"])
    assert http.requests[0]["url"] == gc.TOKEN_URL
    assert form["grant_type"] == ["refresh_token"] and form["refresh_token"] == [
        "rtoken"
    ]
    assert http.requests[1]["headers"]["Authorization"] == "Bearer at-1"


def test_insert_body_fields_and_no_links_by_default():
    ch, http = make()
    n = sample_notice(url="https://example.org/x", duration_min=30)
    receipt = ch.send(n, at=T, links=fake_links)
    req = http.requests[1]
    assert req["method"] == "POST" and req["url"].endswith("/calendars/primary/events")
    b = body(req)
    assert b["summary"] == "Contract test"
    assert b["reminders"] == {
        "useDefault": False,
        "overrides": [{"method": "popup", "minutes": 0}],
    }
    assert b["extendedProperties"]["private"]["notices_id"] == "contract-1"
    assert "notices:contract-1" in b["description"]
    assert "inbox.invalid" not in b["description"]
    assert b["start"]["dateTime"] == T.isoformat()
    assert b["end"]["dateTime"] == "2026-12-25T09:30:00+00:00"
    assert b["source"] == {"title": "Contract test", "url": "https://example.org/x"}
    assert receipt.handle == "ev1"


def test_links_in_description_is_opt_in():
    ch, http = make(links_in_description=True)
    ch.send(sample_notice(), links=fake_links)
    assert (
        "https://inbox.invalid/contract-1/done/"
        in body(http.requests[1])["description"]
    )


def test_start_falls_back_to_due():
    ch, http = make()
    ch.send(sample_notice(due=T))
    assert body(http.requests[1])["start"]["dateTime"] == T.isoformat()


def test_token_is_cached_until_expiry():
    now = [1000.0]
    ch, http = make([TOKEN, EVENT, EVENT, TOKEN, EVENT], clock=lambda: now[0])
    ch.send(sample_notice())
    ch.send(sample_notice())
    assert sum(q["url"] == gc.TOKEN_URL for q in http.requests) == 1
    now[0] += 3600
    ch.send(sample_notice())
    assert sum(q["url"] == gc.TOKEN_URL for q in http.requests) == 2


def test_update_patches_the_event():
    ch, http = make()
    r = ch.send(sample_notice())
    ch.update(r, sample_notice(title="new"))
    assert http.requests[2]["method"] == "PATCH" and http.requests[2]["url"].endswith(
        "/events/ev1"
    )
    assert body(http.requests[2])["summary"] == "new"


def test_retract_deletes_and_404_is_fine():
    ch, http = make([TOKEN, EVENT, (204, b"")])
    r = ch.send(sample_notice())
    ch.retract(r)
    assert http.requests[2]["method"] == "DELETE"
    gone = FakeHttp([TOKEN, (404, b"")])
    # the real transport raises on 4xx; emulate it through a failing opener
    import urllib.error

    def opener(request, timeout=None):
        if request.get_method() == "DELETE":
            raise urllib.error.HTTPError(request.full_url, 404, "nf", {}, None)
        return gone(request, timeout)

    ch2 = GoogleCalendarChannel("gcal", opener=opener)
    from notices.model import Receipt

    out = ch2.retract(Receipt("n", "gcal", "sent", handle="ev1"))
    assert out.handle == "ev1"


def test_other_delete_errors_propagate():
    import urllib.error

    def opener(request, timeout=None):
        if request.full_url == gc.TOKEN_URL:
            return FakeHttp([TOKEN])(request)
        raise urllib.error.HTTPError(request.full_url, 403, "no", {}, None)

    from notices.model import Receipt

    with pytest.raises(RuntimeError, match="403"):
        GoogleCalendarChannel("g", opener=opener).retract(
            Receipt("n", "g", "sent", handle="ev1")
        )


def test_poll_turns_cancelled_into_dismissed():
    ch, http = make([TOKEN, EVENT, (200, {"id": "ev1", "status": "cancelled"})])
    r = ch.send(sample_notice())
    http.responses = [TOKEN, (200, {"id": "ev1", "status": "confirmed"})]
    assert list(ch.poll([r])) == []
    http.responses = [TOKEN, (200, {"id": "ev1", "status": "cancelled"})]
    [ev] = list(ch.poll([r]))
    assert ev.type == "dismissed" and ev.subject == "contract-1" and ev.id == "ev1:gone"


def test_poll_404_is_dismissed():
    import urllib.error

    def opener(request, timeout=None):
        if request.full_url == gc.TOKEN_URL:
            return FakeHttp([TOKEN])(request)
        raise urllib.error.HTTPError(request.full_url, 404, "nf", {}, None)

    from notices.model import Receipt

    [ev] = list(
        GoogleCalendarChannel("g", opener=opener).poll(
            [Receipt("n1", "g", "sent", handle="ev9")]
        )
    )
    assert ev.id == "ev9:gone"


def test_check(monkeypatch):
    assert GoogleCalendarChannel("g").check()["ok"] is True
    monkeypatch.delenv("GOOGLE_REFRESH_TOKEN")
    assert "refresh_token" in GoogleCalendarChannel("g").check()["detail"]


def test_notifier_end_to_end(monkeypatch):
    monkeypatch.setenv("NOTICES_ALLOW_UNDER_TEST", "1")
    ch, http = make([TOKEN, EVENT, (204, b"")])
    nf = Notifier({"default": ["gcal"]}, ledger={}, channels={"gcal": ch})
    [r] = nf.send(Notice("n1", "Call Bob", at=T, reveal=True))
    assert r.status == "scheduled" and r.handle == "ev1"
    [r2] = nf.retract("n1")
    assert r2.status == "retracted" and http.requests[-1]["method"] == "DELETE"


# --- authorize ---------------------------------------------------------------------------
def test_auth_url_has_the_offline_consent_parameters():
    url = gc.build_auth_url("cid", "http://127.0.0.1:5555", "st")
    q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
    assert url.startswith(gc.AUTH_URL)
    assert (
        q["scope"] == [gc.SCOPE]
        and q["access_type"] == ["offline"]
        and q["prompt"] == ["consent"]
    )
    assert q["redirect_uri"] == ["http://127.0.0.1:5555"] and q["state"] == ["st"]


def test_exchange_code_returns_the_refresh_token():
    http = FakeHttp([(200, {"access_token": "a", "refresh_token": "r-1"})])
    assert (
        gc.exchange_code("cid", "sec", "the-code", "http://127.0.0.1:1", opener=http)
        == "r-1"
    )
    form = urllib.parse.parse_qs(http.requests[0]["data"])
    assert form["code"] == ["the-code"] and form["grant_type"] == ["authorization_code"]


def test_exchange_without_refresh_token_fails():
    with pytest.raises(RuntimeError, match="refresh_token"):
        gc.exchange_code(
            "c", "s", "x", "u", opener=FakeHttp([(200, {"access_token": "a"})])
        )


def test_authorize_full_flow_on_loopback():
    http = FakeHttp([(200, {"refresh_token": "r-2"})])

    def visit(url):  # play the browser: follow the redirect back to the loopback server
        q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        target = f"{q['redirect_uri'][0]}/?code=abc&state={q['state'][0]}"
        threading.Thread(
            target=lambda: urllib.request.urlopen(target, timeout=5).read()
        ).start()

    token = gc.authorize(
        "cid", "sec", open_browser=False, timeout=5, opener=http, on_url=visit
    )
    assert token == "r-2"
    assert urllib.parse.parse_qs(http.requests[0]["data"])["code"] == ["abc"]


def test_authorize_rejects_a_wrong_state():
    def visit(url):
        q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        target = f"{q['redirect_uri'][0]}/?code=abc&state=forged"
        threading.Thread(
            target=lambda: urllib.request.urlopen(target, timeout=5).read()
        ).start()

    with pytest.raises(RuntimeError, match="authorization failed"):
        gc.authorize(
            "cid", "sec", open_browser=False, timeout=5, opener=FakeHttp(), on_url=visit
        )
