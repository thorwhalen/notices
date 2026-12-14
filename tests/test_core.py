"""The facade's promises, tested through the recording channel and small fakes."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from notices import Notice, Notifier
from notices.channels.base import Channel, Unsupported
from notices.channels.recording import RecordingChannel
from notices.config import ConfigError, load
from notices.inbox import NtfyInbox, decode, encode
from notices.ledger import Ledger
from notices.model import Action, Capabilities, Receipt
from notices.testing import ChannelContract, FakeHttp

T0 = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)


class Clock:
    def __init__(self, t=T0):
        self.t = t

    def __call__(self):
        return self.t


class SendOnly(Channel):
    """A channel with no update, no retract, no schedule: forces the fallback paths."""

    plugin = "sendonly"
    real = False
    capabilities = Capabilities(features=frozenset(), exposure="public")

    def __init__(self, name=None, **s):
        super().__init__(name, **s)
        self.sent = []

    def send(self, notice, *, at=None, links=None):
        self.sent.append(notice)
        return self.receipt(notice, handle=f"h{len(self.sent)}")


class Short(RecordingChannel):
    """Schedules, but only an hour ahead."""

    capabilities = Capabilities(
        features=RecordingChannel.capabilities.features,
        horizon=timedelta(hours=1),
        exposure="local",
    )


class Boom(RecordingChannel):
    def send(self, notice, *, at=None, links=None):
        raise RuntimeError("service down")


def make(clock=None, **channels):
    channels = channels or {"rec": RecordingChannel("rec")}
    return Notifier(
        {"default": list(channels)},
        ledger={},
        channels=channels,
        clock=clock or Clock(),
    )


def test_resend_is_idempotent_and_change_updates_in_place():
    rec = RecordingChannel("rec")
    nf = make(rec=rec)
    n = Notice("a", "first")
    nf.send(n)
    nf.send(n)
    assert [o["op"] for o in rec.outbox] == ["send"]
    nf.send(replace(n, title="second"))
    assert [o["op"] for o in rec.outbox] == ["send", "update"]
    assert rec.outbox[1]["handle"] == rec.outbox[0]["handle"]


def test_change_without_update_capability_replaces_and_notes():
    so = SendOnly("so")
    nf = make(so=so)
    nf.send(Notice("a", "first", reveal=True))
    (r,) = nf.send(Notice("a", "second", reveal=True))
    assert len(so.sent) == 2 and r.status == "sent"
    assert any("cannot withdraw" in note for note in r.notes)


def test_public_relay_gets_redacted_copy_unless_reveal():
    so = SendOnly("so")
    nf = make(so=so)
    (r,) = nf.send(Notice("a", "Call Dr Smith about results"))
    assert "Smith" not in so.sent[0].title
    assert any("withheld" in note for note in r.notes)
    nf.send(Notice("b", "Buy milk", reveal=True))
    assert so.sent[1].title == "Buy milk"


def test_dropped_actions_are_noted_not_silent():
    nf = make(so=SendOnly("so"))
    (r,) = nf.send(Notice.reminder("a", "x"))
    assert any("action(s) dropped" in note for note in r.notes)


def test_schedule_within_horizon_else_defer_then_tick():
    clock = Clock()
    short = Short("short")
    nf = make(clock, short=short)
    (r1,) = nf.send(Notice("soon", "soon", at=T0 + timedelta(minutes=30)))
    assert r1.status == "scheduled" and short.outbox[0]["at"] is not None
    (r2,) = nf.send(Notice("later", "later", at=T0 + timedelta(hours=5)))
    assert r2.status == "deferred" and len(short.outbox) == 1
    assert nf.tick() == []  # still too far
    clock.t = T0 + timedelta(hours=4, minutes=30)  # now within the 1 h horizon
    (r3,) = nf.tick()
    assert r3.status == "scheduled" and len(short.outbox) == 2


def test_deferred_on_a_channel_that_cannot_schedule_sends_at_time():
    clock = Clock()
    so = SendOnly("so")
    nf = make(clock, so=so)
    (r,) = nf.send(Notice("x", "x", at=T0 + timedelta(minutes=5), reveal=True))
    assert r.status == "deferred" and so.sent == []
    clock.t = T0 + timedelta(minutes=6)
    (r2,) = nf.tick()
    assert r2.status == "sent" and len(so.sent) == 1
    assert nf.tick() == []


def test_retract_reaches_every_copy_and_deferred_ones():
    clock = Clock()
    rec, so = RecordingChannel("rec"), SendOnly("so")
    nf = make(clock, rec=rec, so=so)
    nf.send(Notice("a", "x", at=T0 + timedelta(minutes=5)))
    out = {r.channel: r for r in nf.retract("a")}
    assert out["rec"].status == "retracted" and out["so"].status == "retracted"
    clock.t = T0 + timedelta(hours=1)
    assert nf.tick() == []  # the deferred copy was withdrawn
    assert rec.outbox[-1]["op"] == "retract"


def test_channel_failure_is_a_failed_receipt():
    nf = make(boom=Boom("boom"))
    (r,) = nf.send(Notice("a", "x"))
    assert r.status == "failed" and "service down" in r.error


def test_real_channel_is_held_under_test():
    class Real(RecordingChannel):
        real = True

    ch = Real("real")
    nf = make(real=ch)
    (r,) = nf.send(Notice("a", "x"))
    assert r.status == "held" and ch.outbox == []


def test_routing_rules_and_fanout():
    rec, so = RecordingChannel("rec"), SendOnly("so")
    nf = Notifier(
        {
            "default": ["so"],
            "routes": [
                {"match": {"kind": "errand"}, "channels": ["rec"], "continue": True},
                {"match": {"urgency": ["high", "urgent"]}, "channels": ["so"]},
            ],
        },
        ledger={},
        channels={"rec": rec, "so": so},
        clock=Clock(),
    )
    receipts = nf.send(Notice("a", "milk", kind="errand", urgency="high", reveal=True))
    assert sorted(r.channel for r in receipts) == ["rec", "so"]
    assert [r.channel for r in nf.send(Notice("b", "fyi", reveal=True))] == ["so"]


def test_a_change_reaches_copies_on_channels_no_longer_routed():
    rec, so = RecordingChannel("rec"), SendOnly("so")
    nf = make(rec=rec, so=so)
    nf.send(Notice("a", "x", reveal=True), channels=["rec", "so"])
    receipts = nf.send(Notice("a", "y", reveal=True), channels=["rec"])
    assert sorted(r.channel for r in receipts) == ["rec", "so"]


def test_poll_reads_back_and_deduplicates():
    rec = RecordingChannel("rec")
    nf = make(rec=rec)
    nf.send(Notice.reminder("a", "x"))
    rec.act("a", "snooze", "1h")
    (event,) = nf.poll()
    assert (event.type, event.subject, event.data) == ("snooze", "a", {"value": "1h"})
    assert nf.poll() == []
    assert event.to_cloudevent()["type"] == "notice.snooze"


def test_inbox_round_trip_through_fake_ntfy():
    line = encode("done", "loop-1")
    assert decode(line) == ("done", "loop-1", None)
    assert decode("someone else's message") is None
    fake = FakeHttp(
        [
            (
                200,
                "\n".join(
                    [
                        '{"id":"m1","time":1796466155,"event":"message","message":"notices done loop-1"}',
                        '{"id":"m2","time":1796466156,"event":"message","message":"hello"}',
                        '{"id":"m3","time":1796466157,"event":"message","message":"notices snooze loop-1 1h"}',
                    ]
                ),
            )
        ]
    )
    inbox = NtfyInbox("secret-topic", opener=fake)
    assert "secret-topic/publish?message=notices+done+loop-1" in inbox.link(
        "loop-1", "done"
    )
    events, cursor = inbox.poll()
    assert [(e.type, e.data) for e in events] == [
        ("done", {}),
        ("snooze", {"value": "1h"}),
    ]
    assert cursor == "m3" and "since=all" in fake.requests[0]["url"]


def test_actions_carry_inbox_links():
    rec = RecordingChannel("rec")

    class Inbox:
        def link(self, nid, kind, value=None):
            return f"https://x/{nid}/{kind}/{value}"

        def poll(self, cursor=None):
            return [], cursor

    nf = Notifier(
        {"default": ["rec"]},
        ledger={},
        channels={"rec": rec},
        inbox=Inbox(),
        clock=Clock(),
    )
    nf.send(Notice.reminder("a", "x"))
    urls = [url for _, url in rec.outbox[0]["buttons"]]
    assert len(urls) == 3 and urls[0].endswith("/done/None")
    assert (
        "/a/" not in urls[0]
    )  # the notice id never travels: the link carries an opaque token


def test_config_rejects_unknown_sections_and_unknown_channels():
    with pytest.raises(ConfigError):
        load({"chanels": {}})
    nf = Notifier({"default": ["nope"]}, ledger={}, clock=Clock())
    with pytest.raises(LookupError):
        nf.send(Notice("a", "x"))


def test_notice_validation_and_round_trip():
    with pytest.raises(ValueError):
        Notice("a", "x", urgency="extreme")
    with pytest.raises(ValueError):
        Action("view")
    n = Notice.reminder("a", "x", at=T0, tags=("t",))
    assert Notice.from_dict(n.to_dict()) == n
    assert Receipt.from_dict(
        Receipt("a", "c", "sent", notes=("n",)).to_dict()
    ).notes == ("n",)


def test_unsupported_default_operations():
    ch = SendOnly("so")
    with pytest.raises(Unsupported):
        ch.update(None, Notice("a", "x"))


class TestRecordingContract(ChannelContract):
    def make_channel(self):
        return RecordingChannel("rec")


# --- regressions from the adversarial review -------------------------------------------


def test_ids_that_sanitize_alike_never_share_a_ledger_file(tmp_path):
    from notices.ledger import JsonFiles

    store = JsonFiles(tmp_path)
    store["a/b"], store["a_b"] = {"v": 1}, {"v": 2}
    assert store["a/b"] == {"v": 1} and store["a_b"] == {"v": 2} and len(store) == 2
    rec = RecordingChannel("rec")
    nf = Notifier(
        {"default": ["rec"]},
        ledger=JsonFiles(tmp_path / "l"),
        channels={"rec": rec},
        clock=Clock(),
    )
    nf.send(Notice("owner/repo#12", "x"))
    assert nf.plan(Notice("owner_repo_12", "x"))[0]["op"] == "now"
    assert nf.retract("owner_repo_12") == []


def test_redaction_leaves_nothing_identifying():
    n = Notice.reminder(
        "owner/_private#12",
        "Call the lawyer",
        description="divorce",
        tags=("legal",),
        kind="errand",
        project="family",
        url="https://example.com/private",
        actions=(Action("done"), Action("view", url="https://example.com/x")),
    ).redacted()
    blob = str(n.to_dict())
    for word in ("lawyer", "divorce", "legal", "errand", "family", "example.com"):
        assert word not in blob
    assert [a.kind for a in n.actions] == ["done"]


def test_forged_or_stale_inbox_lines_are_ignored():
    rec = RecordingChannel("rec")

    class Inbox:
        real = False
        lines: list = []

        def link(self, ref, kind, value=None):
            return f"https://x/{ref}/{kind}"

        def poll(self, cursor=None):
            from notices.model import Event

            return [
                Event(str(i), "test-inbox", k, ref, T0.isoformat())
                for i, (k, ref) in enumerate(self.lines)
            ], cursor

    inbox = Inbox()
    nf = Notifier(
        {"default": ["rec"]},
        ledger={},
        channels={"rec": rec},
        inbox=inbox,
        clock=Clock(),
    )
    nf.send(Notice.reminder("a", "x"))
    token = rec.outbox[0]["buttons"][0][1].split("/")[3]
    inbox.lines = [
        ("done", "a"),
        ("done", "made-up-token"),
        ("cancel", token),
        ("done", token),
    ]
    events = nf.poll()
    assert [(e.type, e.subject) for e in events] == [
        ("done", "a")
    ]  # only the real token, offered action
    assert len(nf.errors) == 3
    nf.retract("a")
    inbox.lines = [("snooze", token)]
    assert nf.poll() == []  # no live copy any more


def test_poll_without_commit_returns_again_until_acked():
    rec = RecordingChannel("rec")
    nf = make(rec=rec)
    nf.send(Notice.reminder("a", "x"))
    rec.act("a", "done")
    first = nf.poll(commit=False)
    rec._pending = list(first)  # the channel reports the same completion again
    assert [e.key for e in nf.poll(commit=False)] == [e.key for e in first]
    nf.ack(first)
    rec._pending = list(first)
    assert nf.poll() == []


def test_a_held_send_never_overwrites_a_live_real_copy(monkeypatch):
    class Real(RecordingChannel):
        real = True

    ch, ledger = Real("real"), {}
    monkeypatch.setenv("NOTICES_ALLOW_UNDER_TEST", "1")
    nf = Notifier(
        {"default": ["real"]}, ledger=ledger, channels={"real": ch}, clock=Clock()
    )
    nf.send(Notice("a", "x"))
    monkeypatch.delenv("NOTICES_ALLOW_UNDER_TEST")
    (held,) = nf.send(Notice("a", "changed"))
    assert held.status == "held" and nf.ledger.receipts("a")["real"].status == "sent"
    assert (
        nf.retract("a")[0].status == "held"
        and nf.ledger.receipts("a")["real"].status == "sent"
    )


def test_a_failed_deferred_send_is_retried_then_given_up():
    clock = Clock()

    class Flaky(SendOnly):
        fails = 1

        def send(self, notice, *, at=None, links=None):
            if self.fails:
                self.fails -= 1
                raise RuntimeError("blip")
            return super().send(notice, at=at, links=links)

    ch = Flaky("f")
    nf = make(clock, f=ch)
    nf.send(Notice("a", "x", at=T0 + timedelta(minutes=5), reveal=True))
    clock.t = T0 + timedelta(minutes=6)
    nf.tick()
    r = nf.ledger.receipts("a")["f"]
    assert r.status == "deferred" and r.attempts == 1 and "blip" in r.error
    (sent,) = nf.tick()
    assert sent.status == "sent" and len(ch.sent) == 1


def test_a_removed_channel_never_stops_tick_or_poll(monkeypatch):
    monkeypatch.setenv(
        "NOTICES_ALLOW_UNDER_TEST", "1"
    )  # orphaning is skipped under a test run
    clock = Clock()
    rec = RecordingChannel("rec")
    nf = make(clock, rec=rec, so=SendOnly("so"))
    nf.send(
        Notice("a", "x", at=T0 + timedelta(minutes=5), reveal=True), channels=["so"]
    )
    nf.send(Notice.reminder("b", "y"), channels=["rec"])
    nf2 = Notifier(
        {"default": ["rec"]}, ledger=nf.ledger, channels={"rec": rec}, clock=clock
    )
    clock.t = T0 + timedelta(hours=1)
    (orphan,) = nf2.tick()
    assert orphan.status == "orphaned"
    rec.act("b", "done")
    assert [e.subject for e in nf2.poll()] == ["b"]


def test_a_change_invisible_on_a_public_relay_does_not_push_again():
    so = SendOnly("so")
    nf = make(so=so)
    nf.send(Notice("a", "secret one", description="v1"))
    (r,) = nf.send(Notice("a", "secret one", description="v2"))
    assert len(so.sent) == 1 and r.status == "sent"


def test_fingerprint_ignores_time_zone_spelling_and_meta():
    from zoneinfo import ZoneInfo

    utc = Notice("a", "x", at=T0)
    paris = Notice(
        "a", "x", at=T0.astimezone(ZoneInfo("Europe/Paris")), meta={"trace": 1}
    )
    assert utc.fingerprint() == paris.fingerprint()


def test_routes_are_judged_when_the_notice_arrives():
    rec, so = RecordingChannel("rec"), SendOnly("so")
    settings = {
        "default": ["so"],
        "routes": [{"match": {}, "channels": ["rec"], "during": "weekend"}],
        "intervals": {"weekend": {"weekdays": ["sat", "sun"], "tz": "UTC"}},
    }
    nf = Notifier(
        settings, ledger={}, channels={"rec": rec, "so": so}, clock=Clock()
    )  # T0 is a Saturday
    monday = datetime(2026, 12, 7, 9, 0, tzinfo=timezone.utc)
    assert nf.route(Notice("a", "x")) == ["rec"]
    assert nf.route(Notice("b", "x", at=monday)) == ["so"]


def test_empty_default_route_means_unmatched_goes_nowhere():
    assert load({"default": []})["default"] == []
    assert load({})["default"] == ["ntfy"]


# --- regressions from the second review ------------------------------------------------


def test_a_host_test_run_never_touches_the_default_ledger(monkeypatch):
    monkeypatch.delenv("NOTICES_HOME")
    nf = Notifier({"default": ["rec"]}, channels={"rec": RecordingChannel("rec")})
    assert isinstance(nf.ledger.store, dict)  # in memory, not the person's data folder


def test_retract_under_test_holds_a_real_deferred_copy(monkeypatch):
    class Real(SendOnly):
        real = True

    monkeypatch.setenv("NOTICES_ALLOW_UNDER_TEST", "1")
    nf = make(Clock(), so=Real("so"))
    nf.send(Notice("a", "x", at=T0 + timedelta(minutes=5), reveal=True))
    monkeypatch.delenv("NOTICES_ALLOW_UNDER_TEST")
    assert nf.retract("a")[0].status == "held"
    assert nf.ledger.receipts("a")["so"].status == "deferred"
    nf2 = Notifier(
        {"default": []}, ledger=nf.ledger, clock=Clock()
    )  # 'so' unknown here
    nf2.tick()
    assert (
        nf.ledger.receipts("a")["so"].status == "deferred"
    )  # not orphaned under a test run


class _Breaks(RecordingChannel):
    fail_update = fail_retract = False

    def update(self, receipt, notice, *, at=None, links=None):
        if self.fail_update:
            raise RuntimeError("update down")
        return super().update(receipt, notice, at=at, links=links)

    def retract(self, receipt, *, reason="done"):
        if self.fail_retract:
            raise RuntimeError("retract down")
        return super().retract(receipt, reason=reason)


def test_a_failed_update_keeps_the_live_copy_reachable():
    ch = _Breaks("b")
    nf = make(b=ch)
    (first,) = nf.send(Notice("a", "x"))
    ch.fail_update = True
    (kept,) = nf.send(Notice("a", "changed"))
    assert (
        kept.status == "sent"
        and kept.handle == first.handle
        and "update down" in kept.error
    )
    ch.fail_update = False
    (updated,) = nf.send(
        Notice("a", "changed")
    )  # retried, since the fingerprint is still the old one
    assert updated.error is None and updated.handle == first.handle


def test_a_failed_retract_is_retried_until_it_works():
    ch = _Breaks("b")
    nf = make(b=ch)
    nf.send(Notice("a", "x"))
    ch.fail_retract = True
    (r,) = nf.retract("a")
    assert r.status == "withdrawing" and r.live
    ch.fail_retract = False
    (r,) = nf.tick()
    assert r.status == "retracted"


def test_a_resend_keeps_the_channels_it_was_routed_to():
    rec, so = RecordingChannel("rec"), SendOnly("so")
    clock = Clock()
    settings = {
        "default": ["so"],
        "routes": [{"match": {}, "channels": ["rec"], "during": "saturday"}],
        "intervals": {"saturday": {"weekdays": ["sat"], "tz": "UTC"}},
    }
    nf = Notifier(settings, ledger={}, channels={"rec": rec, "so": so}, clock=clock)
    nf.send(Notice("a", "x"))
    clock.t = datetime(2026, 12, 7, 9, 0, tzinfo=timezone.utc)  # a Monday
    nf.send(Notice("a", "x"))
    assert so.sent == []


def test_acking_some_events_keeps_the_others_coming():
    class Inbox:
        real = False

        def __init__(self):
            self.lines = []

        def link(self, ref, kind, value=None):
            return f"https://x/{ref}/{kind}"

        def poll(self, cursor=None):
            from notices.model import Event

            start = int(cursor or 0)
            out = [
                Event(str(i), "t", k, ref, T0.isoformat())
                for i, (k, ref) in enumerate(self.lines)
                if i >= start
            ]
            return out, str(len(self.lines))

    rec, inbox = RecordingChannel("rec"), Inbox()
    nf = Notifier(
        {"default": ["rec"]},
        ledger={},
        channels={"rec": rec},
        inbox=inbox,
        clock=Clock(),
    )
    for nid in "ab":
        nf.send(Notice.reminder(nid, nid))
    tokens = [m["buttons"][0][1].split("/")[3] for m in rec.outbox]
    inbox.lines = [("done", t) for t in tokens]
    first = nf.poll(commit=False)
    nf.ack(first[:1])
    assert [e.subject for e in nf.poll()] == ["b"]


def test_redacted_actions_lose_custom_labels():
    n = Notice(
        "a", "x", actions=(Action("done", label="Done: called lawyer"),)
    ).redacted()
    assert n.actions[0].label == "Done"


def test_an_unreadable_time_never_breaks_tick_or_poll():
    rec = RecordingChannel("rec")
    nf = make(rec=rec)
    nf.send(Notice("a", "x"))
    rec_ = nf.ledger.store["a"]
    rec_["receipts"]["rec"]["at"] = "not a time"
    nf.ledger.store["a"] = rec_
    nf.tick()
    nf.poll()


def test_a_tokenless_record_gets_one_token_kept():
    ledger = Ledger({"a": {"notice": Notice("a", "x").to_dict(), "receipts": {}}})
    assert ledger.token("a") == ledger.token("a")


def test_the_ledger_lock_is_reentrant(tmp_path):
    from notices.ledger import JsonFiles

    store = JsonFiles(tmp_path)
    with store.lock(), store.lock():
        store["k"] = {"v": 1}
    assert store["k"] == {"v": 1}


def test_an_action_value_is_one_word():
    with pytest.raises(ValueError):
        Action("snooze", value="1 hour")


def test_openloops_adapter_withdraws_a_pre_switch_push_once(monkeypatch):
    from types import SimpleNamespace

    from notices.channels.ntfy import NtfyChannel
    from notices.openloops import OpenloopsDelivery

    monkeypatch.setenv("NOTICES_ALLOW_UNDER_TEST", "1")  # the transport below is fake
    http = FakeHttp()
    phone = NtfyChannel("phone", topic="t", opener=http)
    nf = Notifier(
        {"default": ["phone"], "channels": {"phone": {"plugin": "ntfy"}}},
        ledger={},
        channels={"phone": phone},
    )
    d = OpenloopsDelivery(nf)
    loop = SimpleNamespace(
        id="loop-9", armed={"sequence_id": "loop-9"}, state="completed"
    )
    d.cancel(loop)
    d.cancel(loop)
    deletes = [r for r in http.requests if r["method"] == "DELETE"]
    assert len(deletes) == 1 and deletes[0]["url"].endswith("/t/loop-9")


def test_redacted_title_is_neutral_without_replies_and_can_be_chosen():
    plain = Notice("a", "Disk db1 recovered", description="all clear")
    assert plain.redacted().title == "Update"  # not "needs your attention": it may be good news
    assert Notice.reminder("a", "x").redacted().title == "A reminder is due"
    chosen = Notice("a", "Disk db1 recovered", redacted_title="Resolved")
    r = chosen.redacted()
    assert r.title == "Resolved" and r.description == "" and r.redacted_title == "Resolved"
    assert r.redacted().title == "Resolved"  # redacting again changes nothing
    reminder = Notice.reminder("a", "secret", redacted_title="Due")
    assert reminder.redacted().title == "Due"  # the caller's title wins over the default


def test_redacted_title_round_trips_and_changes_only_the_public_copy():
    a = Notice("a", "t")
    assert Notice.from_dict(Notice("a", "t", redacted_title="R").to_dict()).redacted_title == "R"
    assert Notice.from_dict(a.to_dict()).redacted_title is None
    b = Notice("a", "t", redacted_title="R")
    assert a.redacted().fingerprint() != b.redacted().fingerprint()  # a changed public copy is an update
    assert Notice("a", "t", redacted_title="S").redacted().fingerprint() != b.redacted().fingerprint()
    assert a.fingerprint() == b.fingerprint()  # a private channel's copy did not change
    for same in ("", "Update"):  # both show "Update": nothing to send again
        assert Notice("a", "t", redacted_title=same).redacted().fingerprint() == a.redacted().fingerprint()


def _hash_as(d, *, extra=None):
    import hashlib
    import json

    from notices.model import FINGERPRINT_FIELDS, FINGERPRINT_VERSION

    shown = {k: d[k] for k in FINGERPRINT_FIELDS}
    shown.update(extra or {})
    blob = json.dumps([FINGERPRINT_VERSION, shown], sort_keys=True, default=str)
    return hashlib.sha256(blob.encode()).hexdigest()[:16]


def test_fingerprints_stored_by_earlier_releases_are_recognised():
    copy = Notice("loop-1", "CI recovered on db1").redacted()
    before_10 = _hash_as({**copy.to_dict(), "title": "Something needs your attention"})
    assert before_10 in copy.legacy_fingerprints(redacted=True)  # <= 0.0.5: public copy
    assert copy.fingerprint() not in copy.legacy_fingerprints(redacted=True)
    assert Notice("x", "Update").legacy_fingerprints(redacted=False) == frozenset()  # a real title
    named = Notice("loop-2", "Deploy done", description="v3 live", redacted_title="Ops")
    for c, red in ((named, False), (named.redacted(), True)):  # 0.0.6-0.0.13 added the key
        assert _hash_as(c.to_dict(), extra={"redacted_title": "Ops"}) in c.legacy_fingerprints(redacted=red)


def test_a_real_title_update_is_not_mistaken_for_the_old_redacted_one():
    a, b = Notice("x", "Something needs your attention"), Notice("x", "Update")
    assert a.fingerprint() != b.fingerprint()
    assert a.fingerprint() not in b.legacy_fingerprints(redacted=False)

def test_send_takes_a_redacted_title():
    from notices import tools

    plan = tools.send("Disk full", id="x", redacted_title="Ops", dry_run=True)["plan"]
    assert plan  # the CLI and dispatch surface accept it


def test_tiers_route_demote_without_an_action_and_drop():
    from notices.rules import RuleError, tier_of

    settings = {
        "default": ["so"],
        "tiers": [{"match": {"kind": "idle"}, "tier": 0}],
        "routes": [
            {"match": {"tier": 1}, "channels": ["rec"]},
            {"match": {"tier": 0}, "channels": []},
        ],
    }
    nf = Notifier(
        settings,
        ledger={},
        channels={n: RecordingChannel(n) for n in ("rec", "so")},
    )
    assert nf.route(Notice.reminder("a", "x", urgency="high")) == ["rec"]
    assert nf.route(Notice("b", "x", urgency="high", url="https://x.test")) == ["rec"]
    assert nf.route(Notice("c", "x", urgency="high")) == ["so"]
    assert nf.send(Notice("d", "x", kind="idle")) == []
    from notices.tools import route, using

    with using(nf):
        assert route(urgency="high", reminder=True) == {"channels": ["rec"], "tier": 1}
    with pytest.raises(RuleError):
        tier_of(Notice("e", "x"), [{"match": {}, "tier": 4}])
    with pytest.raises(RuleError):
        tier_of(Notice("f", "x"), [{"match": {"tier": 1}, "tier": 2}])
    for bad in ({"match": {"kidn": "x"}, "tier": 1}, {"tier": False}):
        with pytest.raises(RuleError):  # even behind a rule that matches first
            tier_of(Notice("g", "x"), [{"match": {}, "tier": 2}, bad])
    with pytest.raises(RuleError):
        Notifier(
            {"routes": [{"match": {"tier": 4}, "channels": []}]}, ledger={}
        ).route(Notice("h", "x"))
    quiet = Notifier(
        {"tiers": [{"match": {"kind": "reminder"}, "tier": 3}]}, ledger={}
    )
    with using(quiet):
        assert route(urgency="high", reminder=True)["tier"] == 3


def test_a_time_with_a_z_suffix_reads_on_every_python():
    from notices.model import aware
    from notices.tools import parse_time

    assert aware("2026-01-02T03:04:05Z") == parse_time("2026-01-02T03:04:05+00:00")


@pytest.fixture
def _faked_transport(monkeypatch):
    monkeypatch.setenv("NOTICES_ALLOW_UNDER_TEST", "1")  # the transport is FakeHttp


def _two_relays():
    from notices import Notifier
    from notices.channels.ntfy import NtfyChannel
    from notices.testing import FakeHttp

    fake, store = FakeHttp(), {}
    chs = {
        "priv": NtfyChannel("priv", topic="p", exposure="private", opener=fake),
        "pub": NtfyChannel("pub", topic="q", opener=fake),
    }
    return Notifier({"default": ["priv", "pub"]}, ledger=store, channels=chs), fake, store


def _as_stored_by(store, notice_id, fingerprint_of):
    """Rewrite the stored fingerprints as an earlier release computed them."""
    rec = store[notice_id]
    for ch, r in rec["receipts"].items():
        r["fingerprint"] = fingerprint_of(ch, rec)
        r["raw"].pop("current_fingerprint")  # no release up to 0.0.14 wrote it


def _legacy_fp(ch, rec, *, notice, pre10=False):
    copy = notice.redacted() if ch == "pub" else notice
    d = copy.to_dict()
    if pre10 and ch == "pub":
        d["title"] = "Something needs your attention"
    extra = None if pre10 or notice.redacted_title is None else {"redacted_title": notice.redacted_title}
    return _hash_as(d, extra=extra)


@pytest.mark.parametrize("pre10", [True, False])
def test_upgrading_re_sends_nothing(pre10, _faked_transport):
    nf, fake, store = _two_relays()
    n = Notice("loop-1", "CI recovered on db1", description="all clear")
    nf.send(n)
    _as_stored_by(store, "loop-1", lambda ch, rec: _legacy_fp(ch, rec, notice=n, pre10=pre10))
    sent = len(fake.requests)
    assert [s["op"] for s in nf.plan(n)] == ["keep", "keep"]
    nf.send(n)
    assert len(fake.requests) == sent
    stored = {ch: r["fingerprint"] for ch, r in store["loop-1"]["receipts"].items()}
    assert stored == {"priv": n.fingerprint(), "pub": n.redacted().fingerprint()}  # migrated on keep


@pytest.mark.parametrize("then", [None, "Ops2", "Update"])
def test_changing_a_redacted_title_stored_by_0_0_13_leaves_private_copies_alone(then, _faked_transport):
    nf, fake, store = _two_relays()
    n = Notice("loop-2", "Deploy done", description="v3 live", redacted_title="Ops")
    nf.send(n)
    _as_stored_by(store, "loop-2", lambda ch, rec: _legacy_fp(ch, rec, notice=n))
    ops = {s["channel"]: s["op"] for s in nf.plan(replace(n, redacted_title=then))}
    assert ops["priv"] == "keep"  # a private copy never showed the redacted title
    assert ops["pub"] == "update"  # the public one did: it changes


def test_removing_a_redacted_title_that_was_the_old_default_is_an_update(_faked_transport):
    nf, fake, store = _two_relays()
    n = Notice("x", "t", redacted_title="Something needs your attention")
    nf.send(n)
    ops = {s["channel"]: s["op"] for s in nf.plan(replace(n, redacted_title=None))}
    assert ops == {"priv": "keep", "pub": "update"}  # the relay must now show "Update"


def test_after_a_redacted_title_change_the_next_send_sends_nothing(_faked_transport):
    nf, fake, store = _two_relays()
    n = Notice("loop-2", "Deploy done", description="v3 live", redacted_title="Ops")
    nf.send(n)
    _as_stored_by(store, "loop-2", lambda ch, rec: _legacy_fp(ch, rec, notice=n))
    changed = replace(n, redacted_title="Ops2")
    nf.send(changed)  # the public copy updates; the private one is kept and migrated
    sent = len(fake.requests)
    nf.send(changed)
    assert len(fake.requests) == sent


def test_a_failed_public_update_is_retried_when_the_title_was_the_old_default(_faked_transport):
    """#23, case 1: the stored notice has moved on, the relay has not."""
    nf, fake, store = _two_relays()
    n = Notice("x", "t", redacted_title="Something needs your attention")
    nf.send(n)
    changed = replace(n, redacted_title=None)

    def fail(*args, **kwargs):
        raise OSError("relay down")

    nf.channel("pub").update = fail
    nf.send(changed)
    assert {s["channel"]: s["op"] for s in nf.plan(changed)}["pub"] == "update"


def test_a_copy_a_send_does_not_touch_is_restated_before_the_notice_moves_on(_faked_transport):
    """#23, case 2: judged later by a newer notice, it would be sent again unchanged."""
    nf, fake, store = _two_relays()
    n = Notice("loop-3", "Deploy done", redacted_title="Ops")
    nf.send(n)
    _as_stored_by(store, "loop-3", lambda ch, rec: _legacy_fp(ch, rec, notice=n))
    changed = replace(n, redacted_title="Ops2")

    def fail(*args, **kwargs):
        raise OSError("relay down")

    nf.channel("pub").update = fail
    nf.send(changed)  # the private copy is kept; the stored notice now says Ops2
    stored = store["loop-3"]["receipts"]["priv"]
    assert (stored["fingerprint"], stored["raw"]["current_fingerprint"]) == (n.fingerprint(), True)
    assert {s["channel"]: s["op"] for s in nf.plan(changed)}["priv"] == "keep"


def test_a_slow_channel_before_another_never_leaves_it_a_past_time():
    """The plan reads the clock once; the copy after a slow channel is sent now, not
    scheduled for a time already past (which ntfy refuses)."""
    clock = Clock()
    rec = RecordingChannel("rec")

    class Slow(RecordingChannel):
        def send(self, notice, *, at=None, links=None):
            clock.t += timedelta(seconds=90)  # a 60 s osascript timeout, say
            return super().send(notice, at=at, links=links)

    nf = Notifier({"default": ["slow", "rec"]}, ledger={},
                  channels={"slow": Slow("slow"), "rec": rec}, clock=clock)  # fmt: skip
    nf.send(Notice("a", "review", at=clock.t + timedelta(minutes=1)))
    assert rec.outbox[-1]["at"] is None  # sent now, not with a delay already past


def test_redacted_text_and_url_make_the_public_copy_actionable():
    """A hidden reminder's public copy can carry a hint and a link to a page behind sign-in."""
    n = Notice.reminder(
        "loop-1", "Call Dr Smith", description="about the scan", url="https://private/x",
        redacted_title="Reminder: next", redacted_text="Tap to open it on your board (c5f66d)",
        redacted_url="https://board.example/#needs?loop=loop-1",
    )
    r = n.redacted()
    assert (r.title, r.description, r.url) == (
        "Reminder: next", "Tap to open it on your board (c5f66d)",
        "https://board.example/#needs?loop=loop-1",
    )
    assert "Smith" not in repr(r.to_dict()["title"]) + r.description + r.url
    assert Notice.from_dict(n.to_dict()) == n  # round-trips
    plain = Notice.reminder("loop-1", "Call Dr Smith", description="about the scan", url="https://private/x")
    assert plain.fingerprint() == n.fingerprint()  # a private channel's copy did not change
    assert plain.redacted().fingerprint() != r.fingerprint()  # the public copy did: an update
    assert plain.redacted().url is None and plain.redacted().description == ""


def test_send_takes_a_redacted_text_and_url():
    from notices import tools

    plan = tools.send("Disk full", id="x", redacted_text="hint", redacted_url="https://b/#x", dry_run=True)["plan"]
    assert plan


def test_a_redacted_url_must_be_https():
    import pytest

    with pytest.raises(ValueError, match="https"):
        Notice("a", "t", redacted_url="http://board.example/x")
    with pytest.raises(ValueError, match="https"):
        Notice("a", "t", redacted_url="javascript:alert(1)")
