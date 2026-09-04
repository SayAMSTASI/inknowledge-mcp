from __future__ import annotations

import pytest

from inknowledge_mcp.config import ConfigurationError, Settings, configuration_status


def test_settings_from_env(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    monkeypatch.setenv("INKNOWLEDGE_BASE_URL", "https://kb.example.test/")
    monkeypatch.setenv("INKNOWLEDGE_CLIENT_ID", "id")
    monkeypatch.setenv("INKNOWLEDGE_CLIENT_SECRET", "secret")
    monkeypatch.setenv("INKNOWLEDGE_GROUP_IDS", "10, 20")
    monkeypatch.setenv("INKNOWLEDGE_SITE_ID", "20124")
    monkeypatch.setenv("INKNOWLEDGE_DOWNLOAD_DIR", str(tmp_path))
    upload_root = tmp_path / "uploads"
    monkeypatch.setenv("INKNOWLEDGE_UPLOAD_ROOTS", str(upload_root))
    template_root = tmp_path / "templates"
    monkeypatch.setenv("INKNOWLEDGE_TEMPLATE_ROOTS", str(template_root))
    monkeypatch.setenv("INKNOWLEDGE_MAX_BATCH_ITEMS", "25")
    monkeypatch.setenv("INKNOWLEDGE_ALLOW_WRITE", "true")

    result = Settings.from_env()

    assert result.base_url == "https://kb.example.test"
    assert result.group_ids == (10, 20)
    assert result.site_id == 20124
    assert result.download_dir == tmp_path
    assert result.upload_roots == (upload_root.resolve(),)
    assert result.template_roots == (template_root.resolve(),)
    assert result.max_batch_items == 25
    assert result.allow_write is True
    assert result.allow_delete is False


def test_basic_auth_settings_require_user_credentials(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    monkeypatch.setenv("INKNOWLEDGE_BASE_URL", "https://kb.example.test")
    monkeypatch.setenv("INKNOWLEDGE_AUTH_MODE", "basic")
    monkeypatch.setenv("INKNOWLEDGE_USERNAME", "person@example.test")
    monkeypatch.setenv("INKNOWLEDGE_PASSWORD", "personal-password")
    monkeypatch.setenv("INKNOWLEDGE_DOWNLOAD_DIR", str(tmp_path))
    monkeypatch.delenv("INKNOWLEDGE_CLIENT_ID", raising=False)
    monkeypatch.delenv("INKNOWLEDGE_CLIENT_SECRET", raising=False)

    result = Settings.from_env()

    assert result.auth_mode == "basic"
    assert result.username == "person@example.test"
    assert result.password == "personal-password"
    assert result.client_id == ""
    assert result.client_secret == ""


def test_basic_configuration_status_never_returns_password(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("INKNOWLEDGE_BASE_URL", "https://kb.example.test")
    monkeypatch.setenv("INKNOWLEDGE_AUTH_MODE", "basic")
    monkeypatch.setenv("INKNOWLEDGE_USERNAME", "person@example.test")
    monkeypatch.setenv("INKNOWLEDGE_PASSWORD", "personal-password")

    result = configuration_status()

    assert result["configured"] is True
    assert result["authMode"] == "basic"
    assert "personal-password" not in repr(result)


def test_portal_session_configuration_uses_user_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("INKNOWLEDGE_BASE_URL", "https://kb.example.test")
    monkeypatch.setenv("INKNOWLEDGE_AUTH_MODE", "portal_session")
    monkeypatch.setenv("INKNOWLEDGE_USERNAME", "person@example.test")
    monkeypatch.setenv("INKNOWLEDGE_PASSWORD", "personal-password")
    monkeypatch.delenv("INKNOWLEDGE_CLIENT_ID", raising=False)
    monkeypatch.delenv("INKNOWLEDGE_CLIENT_SECRET", raising=False)

    result = Settings.from_env()

    assert result.auth_mode == "portal_session"
    assert result.username == "person@example.test"
    assert result.password == "personal-password"


def test_http_is_rejected_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INKNOWLEDGE_BASE_URL", "http://kb.example.test")
    monkeypatch.setenv("INKNOWLEDGE_CLIENT_ID", "id")
    monkeypatch.setenv("INKNOWLEDGE_CLIENT_SECRET", "secret")

    with pytest.raises(ConfigurationError, match="HTTPS"):
        Settings.from_env()


def test_configuration_status_never_returns_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INKNOWLEDGE_BASE_URL", "https://kb.example.test")
    monkeypatch.setenv("INKNOWLEDGE_CLIENT_ID", "client-id")
    monkeypatch.setenv("INKNOWLEDGE_CLIENT_SECRET", "top-secret")
    monkeypatch.setenv("INKNOWLEDGE_ALLOW_WRITE", "true")

    result = configuration_status()

    assert result["configured"] is True
    assert result["browserLoginRequired"] is False
    assert result["writeEnabled"] is True
    assert "top-secret" not in repr(result)


def test_configuration_status_lists_only_missing_variable_names(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in (
        "INKNOWLEDGE_BASE_URL",
        "INKNOWLEDGE_CLIENT_ID",
        "INKNOWLEDGE_CLIENT_SECRET",
    ):
        monkeypatch.delenv(name, raising=False)

    result = configuration_status()

    assert result["configured"] is False
    assert result["missing"] == [
        "INKNOWLEDGE_BASE_URL",
        "INKNOWLEDGE_CLIENT_ID",
        "INKNOWLEDGE_CLIENT_SECRET",
    ]


def test_missing_credentials_points_to_one_time_setup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in (
        "INKNOWLEDGE_BASE_URL",
        "INKNOWLEDGE_CLIENT_ID",
        "INKNOWLEDGE_CLIENT_SECRET",
    ):
        monkeypatch.delenv(name, raising=False)

    with pytest.raises(ConfigurationError, match=r"configure\.ps1 once"):
        Settings.from_env()
