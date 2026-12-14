"""Edge cases from the reviews of the first callers (#29): settings folder, exposure,
secret files, the ntfy server variable, and the test guard ``no_network``."""

import asyncio
import os
import socket
import subprocess

import pytest

from notices import Notifier
from notices.channels.ntfy import NtfyChannel, ntfy_server
from notices.config import ConfigError, load
from notices.inbox import NtfyInbox
from notices.ledger import data_dir
from notices.model import Capabilities, Notice
from notices.secrets import MissingSecret, resolve
from notices.testing import FakeHttp, ForbiddenInTest, no_network


# --- the settings folder --------------------------------------------------------------


def test_an_empty_home_is_refused_not_turned_into_a_root_folder(monkeypatch):
    monkeypatch.delenv("NOTICES_HOME")
    monkeypatch.setenv("HOME", "")
    with pytest.raises(ValueError, match="HOME is ''"):
        data_dir()


def test_an_unset_home_falls_through_to_the_passwd_entry(monkeypatch):
    monkeypatch.delenv("NOTICES_HOME")
    monkeypatch.delenv("HOME", raising=False)
    assert data_dir().name == "notices"  # no error: expanduser knows the account


def test_a_home_of_the_filesystem_root_is_refused(monkeypatch):
    monkeypatch.delenv("NOTICES_HOME")
    monkeypatch.setenv("HOME", "/")
    with pytest.raises(ValueError, match="HOME is '/'"):
        data_dir()


def test_a_home_of_an_unknown_user_says_what_it_was(monkeypatch):
    monkeypatch.setenv("NOTICES_HOME", "~no-such-user-notices-29/x")
    with pytest.raises(ValueError, match="NOTICES_HOME"):
        data_dir()


def test_the_default_folder_is_under_home(monkeypatch, tmp_path):
    monkeypatch.delenv("NOTICES_HOME")
    monkeypatch.setenv("HOME", str(tmp_path))
    assert data_dir() == tmp_path / ".local" / "share" / "notices"


def test_a_missing_settings_file_is_an_error_when_the_deployment_says_so(monkeypatch):
    assert load()["default"] == ["ntfy"]  # the default: no file means defaults
    monkeypatch.setenv("NOTICES_REQUIRE_SETTINGS", "1")
    with pytest.raises(ConfigError, match="NOTICES_REQUIRE_SETTINGS"):
        load()
    with pytest.raises(ConfigError):
        Notifier()


def test_a_present_settings_file_satisfies_the_requirement(monkeypatch, tmp_path):
    folder = tmp_path / "notices-home"
    folder.mkdir()
    (folder / "config.toml").write_text('default = ["ntfy"]\n')
    monkeypatch.setenv("NOTICES_REQUIRE_SETTINGS", "1")
    assert load()["default"] == ["ntfy"]


def test_the_requirement_covers_an_explicit_path_but_not_a_mapping(
    monkeypatch, tmp_path
):
    monkeypatch.setenv("NOTICES_REQUIRE_SETTINGS", "1")
    assert load({"default": []})["default"] == []
    with pytest.raises(ConfigError):
        load(tmp_path / "nope.toml")


# --- exposure fails closed ------------------------------------------------------------


@pytest.mark.parametrize("value", ["Public", "PUBLIC", "publc", "", " public"])
def test_an_exposure_that_is_not_exactly_a_known_value_is_refused(value):
    with pytest.raises(ValueError, match="exposure must be one of"):
        Capabilities(exposure=value)
    with pytest.raises(ValueError, match="exposure must be one of"):
        NtfyChannel("t", topic="x", exposure=value)


def test_a_misspelt_exposure_in_settings_sends_nothing():
    settings = {
        "channels": {"p": {"plugin": "ntfy", "topic": "x", "exposure": "Public"}}
    }
    notifier = Notifier(settings)
    with no_network(), pytest.raises(ValueError, match="exposure must be one of"):
        notifier.send(Notice(id="a", title="secret title"), channels=["p"])


# --- a topic file that cannot be read -------------------------------------------------


def test_a_missing_topic_file_names_the_path_as_written_not_expanded(
    monkeypatch, tmp_path
):
    monkeypatch.setenv("HOME", str(tmp_path))
    with pytest.raises(MissingSecret) as error:
        resolve("file:~/nope/topic", what="ntfy topic")
    assert "~/nope/topic" in str(error.value) and str(tmp_path) not in str(error.value)


def test_an_unreadable_topic_file_is_a_missing_secret_without_its_absolute_path(
    tmp_path,
):
    secret = tmp_path / "topic"
    secret.write_text("abc\n")
    secret.chmod(0)
    try:
        if os.access(secret, os.R_OK):
            pytest.skip("permissions are not enforced for this user")
        with pytest.raises(MissingSecret) as error:
            resolve(f"file:{secret}", what="ntfy topic")
        assert "nothing found" in str(error.value)
    finally:
        secret.chmod(0o644)


def test_a_topic_file_that_is_a_folder_or_empty_is_a_missing_secret(tmp_path):
    (tmp_path / "empty").write_text("\n")
    for name in ("empty", "."):
        with pytest.raises(MissingSecret):
            resolve(f"file:{tmp_path / name}")


def test_a_topic_that_is_a_fifo_is_not_read(tmp_path):
    fifo = tmp_path / "pipe"
    os.mkfifo(fifo)  # opening it for reading would block
    with pytest.raises(MissingSecret):
        resolve(f"file:{fifo}")


def test_a_readable_topic_file_still_resolves(tmp_path):
    (tmp_path / "t").write_text("\n  my-topic  \nsecond\n")
    # the first line is empty: nothing found, as before
    with pytest.raises(MissingSecret):
        resolve(f"file:{tmp_path / 't'}")
    (tmp_path / "t").write_text("my-topic\nsecond\n")
    assert resolve(f"file:{tmp_path / 't'}") == "my-topic"


# --- $NTFY_URL ------------------------------------------------------------------------


def test_the_ntfy_server_comes_from_the_setting_then_the_variable_then_the_default(
    monkeypatch,
):
    monkeypatch.delenv("NTFY_URL", raising=False)
    assert ntfy_server() == "https://ntfy.sh"
    monkeypatch.setenv("NTFY_URL", "https://ntfy.example/")
    assert ntfy_server() == "https://ntfy.example"
    assert ntfy_server("https://other/") == "https://other"


def test_a_channel_and_the_inbox_without_a_server_use_the_variable(monkeypatch):
    monkeypatch.setenv("NTFY_URL", "https://ntfy.example")
    fake = FakeHttp()
    channel = NtfyChannel("t", topic="x", opener=fake)
    channel.send(Notice(id="a", title="t", reveal=True), links=lambda *a: None)
    assert fake.requests[0]["url"].startswith("https://ntfy.example")
    assert NtfyInbox("x").server == "https://ntfy.example"
    assert NtfyChannel("t", topic="x", server="https://own").settings["server"] == (
        "https://own"
    )


@pytest.mark.parametrize("value", ["ntfy.example", "ftp://x", "https://", "  "])
def test_an_ntfy_server_without_a_web_scheme_is_refused(monkeypatch, value):
    monkeypatch.setenv("NTFY_URL", value)
    if value.strip():
        with pytest.raises(ValueError, match="scheme and a host"):
            ntfy_server()
    else:
        assert ntfy_server() == "https://ntfy.sh"  # blank: as if unset


def test_the_variable_does_not_make_a_server_private(monkeypatch):
    monkeypatch.setenv("NTFY_URL", "https://ntfy.example")
    assert NtfyChannel("t", topic="x").capabilities.exposure == "public"


# --- no_network -----------------------------------------------------------------------


def _forbidden_calls():
    return [
        lambda: socket.socket().connect(("203.0.113.1", 80)),
        lambda: socket.socket().connect_ex(("203.0.113.1", 80)),
        lambda: subprocess.run(["true"]),
        lambda: subprocess.check_output(["true"]),
        lambda: os.system("true"),
        lambda: asyncio.run(asyncio.create_subprocess_exec("true")),
    ] + (
        [lambda: os.posix_spawn("/usr/bin/true", ["true"], {})]
        if hasattr(os, "posix_spawn")
        else []
    )


@pytest.mark.parametrize("call", _forbidden_calls())
def test_no_network_forbids_it_with_an_error_no_except_exception_catches(call):
    with no_network():
        try:
            call()
        except Exception:  # what the facade does with a channel's errors
            pytest.fail("the guard was swallowed by `except Exception`")
        except ForbiddenInTest:
            return
    pytest.fail("the guard did not fire")


def test_datagrams_and_lookups_are_guarded_too():
    with no_network():
        with pytest.raises(ForbiddenInTest):
            socket.socket(socket.AF_INET, socket.SOCK_DGRAM).sendto(
                b"x", ("203.0.113.1", 9)
            )
        with pytest.raises(ForbiddenInTest):
            socket.getaddrinfo("ntfy.sh", 443)
        with pytest.raises(ForbiddenInTest):
            os.execv("/usr/bin/true", ["true"])
        with pytest.raises(ForbiddenInTest):
            os.fork()
        assert socket.getaddrinfo("localhost", 80)  # loopback names still resolve


def test_other_loopback_addresses_and_unix_sockets_stay_allowed():
    import tempfile

    folder = tempfile.mkdtemp(
        prefix="nt"
    )  # short: AF_UNIX paths are limited to ~100 bytes
    path = os.path.join(folder, "s")
    server = socket.socket(socket.AF_UNIX)
    server.bind(path)
    server.listen(1)
    with no_network():
        client = socket.socket(socket.AF_UNIX)
        client.connect(path)
        client.close()
        udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        udp.sendto(b"x", ("127.0.0.2", 9))
        udp.close()
    server.close()
    os.unlink(path)
    os.rmdir(folder)


def test_loopback_is_still_allowed_and_the_guard_is_lifted_afterwards():
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    with no_network():
        client = socket.socket()
        assert client.connect_ex(server.getsockname()) == 0
        client.close()
    server.close()
    assert subprocess.run(["true"]).returncode == 0


def test_a_forbidden_connection_through_the_facade_is_not_a_failed_receipt():
    """The reported bug: with a RuntimeError, ``assert not ok`` passed after a connection."""
    from notices.channels.base import Channel

    class Dials(Channel):
        plugin = "dials"
        real = False  # sends even under a test run: that is the case being guarded
        capabilities = Capabilities(features=frozenset(), exposure="local")

        def send(self, notice, **kwargs):
            socket.socket().connect(("203.0.113.1", 80))

    notifier = Notifier({"default": ["d"]}, channels={"d": Dials("d")})
    with no_network(), pytest.raises(ForbiddenInTest):
        notifier.send(Notice(id="a", title="t"))
