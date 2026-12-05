"""The one-command test: the CLI end to end on the recording channel, settings from a file."""

from __future__ import annotations

import json

import pytest

from notices.__main__ import main


def run(capsys, *argv):
    with pytest.raises(SystemExit) as exit_:
        main(list(argv))
    out = capsys.readouterr()
    return exit_.value.code, out.out, out.err


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("NOTICES_HOME", str(tmp_path))
    (tmp_path / "config.toml").write_text(
        'default = ["rec"]\n[channels.rec]\nplugin = "recording"\n'
        '[[routes]]\nmatch = { kind = "errand" }\nchannels = ["rec"]\n'
    )
    return tmp_path


def test_send_status_retract_round_trip(home, capsys):
    code, out, _ = run(
        capsys, "send", "Buy milk", "--id", "milk", "--reminder", "--kind", "errand"
    )
    assert code in (0, None)
    (receipt,) = json.loads(out)["receipts"]
    assert receipt["status"] == "sent" and receipt["channel"] == "rec"
    code, out, _ = run(capsys, "status", "milk")
    assert json.loads(out)["notice"]["title"] == "Buy milk"
    code, out, _ = run(capsys, "retract", "milk")
    assert json.loads(out)["receipts"][0]["status"] == "retracted"
    assert list((home / "projections").glob("milk-*.json"))


def test_dry_run_and_route_send_nothing(home, capsys):
    _, out, _ = run(capsys, "send", "x", "--id", "d1", "--at", "2h", "--dry-run")
    assert json.loads(out)["plan"][0]["op"] == "schedule"
    assert not list((home / "projections").glob("d1-*.json"))
    _, out, _ = run(capsys, "route", "--kind", "errand")
    assert json.loads(out) == {"channels": ["rec"]}


def test_expected_errors_are_one_line_and_exit_1(home, capsys):
    code, out, err = run(capsys, "send", "x", "--channel", "nope")
    assert (
        code == 1
        and err.startswith("notices: no channel 'nope'")
        and "Traceback" not in err
    )
    code, _, err = run(capsys, "send", "x", "--at", "next blue moon")
    assert code == 1 and "cannot read the time" in err
