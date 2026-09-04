from __future__ import annotations

import pytest

from inknowledge_mcp.config import ConfigurationError, Settings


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


def test_http_is_rejected_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INKNOWLEDGE_BASE_URL", "http://kb.example.test")
    monkeypatch.setenv("INKNOWLEDGE_CLIENT_ID", "id")
    monkeypatch.setenv("INKNOWLEDGE_CLIENT_SECRET", "secret")

    with pytest.raises(ConfigurationError, match="HTTPS"):
        Settings.from_env()
