"""Every test gets its own data folder, so nothing touches a real ledger or settings file."""

import pytest


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path, monkeypatch):
    monkeypatch.setenv("NOTICES_HOME", str(tmp_path / "notices-home"))
    monkeypatch.delenv("NOTICES_ALLOW_UNDER_TEST", raising=False)
    monkeypatch.delenv("NOTICES_REQUIRE_SETTINGS", raising=False)
    monkeypatch.delenv("NTFY_URL", raising=False)
