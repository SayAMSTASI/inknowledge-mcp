from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse


class ConfigurationError(ValueError):
    """Raised when required InKnowledge settings are invalid or missing."""


AUTH_OAUTH2 = "oauth2_client_credentials"
AUTH_BASIC = "basic"
AUTH_PORTAL_SESSION = "portal_session"
SUPPORTED_AUTH_MODES = {AUTH_OAUTH2, AUTH_BASIC, AUTH_PORTAL_SESSION}


def _auth_mode() -> str:
    value = os.getenv("INKNOWLEDGE_AUTH_MODE", AUTH_OAUTH2).strip().lower()
    if value not in SUPPORTED_AUTH_MODES:
        raise ConfigurationError(
            "INKNOWLEDGE_AUTH_MODE must be oauth2_client_credentials, portal_session, or basic"
        )
    return value


def _required_env_vars(auth_mode: str) -> tuple[str, ...]:
    credentials = (
        ("INKNOWLEDGE_CLIENT_ID", "INKNOWLEDGE_CLIENT_SECRET")
        if auth_mode == AUTH_OAUTH2
        else ("INKNOWLEDGE_USERNAME", "INKNOWLEDGE_PASSWORD")
    )
    return ("INKNOWLEDGE_BASE_URL", *credentials)


def configuration_status() -> dict[str, object]:
    """Return credential-free setup diagnostics for MCP hosts and operators."""
    try:
        auth_mode = _auth_mode()
        auth_mode_error = None
    except ConfigurationError as exc:
        auth_mode = os.getenv("INKNOWLEDGE_AUTH_MODE", "").strip().lower()
        auth_mode_error = str(exc)
    required = _required_env_vars(auth_mode) if auth_mode in SUPPORTED_AUTH_MODES else ("INKNOWLEDGE_AUTH_MODE",)
    missing = [name for name in required if not os.getenv(name, "").strip()]
    write_enabled = os.getenv("INKNOWLEDGE_ALLOW_WRITE", "false").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }
    delete_enabled = os.getenv("INKNOWLEDGE_ALLOW_DELETE", "false").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }
    return {
        "configured": not missing and auth_mode_error is None,
        "authMode": auth_mode,
        "browserLoginRequired": False,
        "missing": missing,
        "configurationError": auth_mode_error,
        "writeEnabled": write_enabled,
        "deleteEnabled": write_enabled and delete_enabled,
        "setupCommand": (
            ".\\configure.ps1 -UseUserAccount -EnableWrite"
            if auth_mode in {AUTH_BASIC, AUTH_PORTAL_SESSION}
            else ".\\configure.ps1 -EnableWrite"
        ),
        "restartRequiredAfterSetup": True,
    }


def _parse_bool(value: str, *, name: str) -> bool:
    normalized = value.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise ConfigurationError(f"{name} must be true or false")


def _parse_group_ids(value: str) -> tuple[int, ...]:
    if not value.strip():
        return ()
    try:
        result = tuple(int(item.strip()) for item in value.split(",") if item.strip())
    except ValueError as exc:
        raise ConfigurationError("INKNOWLEDGE_GROUP_IDS must contain comma-separated integers") from exc
    if any(item <= 0 for item in result):
        raise ConfigurationError("INKNOWLEDGE_GROUP_IDS values must be positive")
    return result


def _parse_paths(value: str) -> tuple[Path, ...]:
    if not value.strip():
        return ()
    paths: list[Path] = []
    for item in value.split(os.pathsep):
        if item.strip():
            paths.append(Path(item.strip()).expanduser().resolve())
    return tuple(paths)


def _parse_optional_positive_int(value: str, *, name: str) -> int | None:
    if not value.strip():
        return None
    try:
        result = int(value)
    except ValueError as exc:
        raise ConfigurationError(f"{name} must be a positive integer") from exc
    if result <= 0:
        raise ConfigurationError(f"{name} must be a positive integer")
    return result


@dataclass(frozen=True, slots=True)
class Settings:
    base_url: str
    client_id: str = ""
    client_secret: str = ""
    auth_mode: str = AUTH_OAUTH2
    username: str = ""
    password: str = ""
    language_id: str = "ru_RU"
    group_ids: tuple[int, ...] = ()
    site_id: int | None = None
    timeout_seconds: float = 30.0
    verify_ssl: bool = True
    download_dir: Path = Path("downloads")
    max_download_bytes: int = 50 * 1024 * 1024
    allow_write: bool = False
    allow_delete: bool = False
    upload_roots: tuple[Path, ...] = ()
    max_upload_bytes: int = 50 * 1024 * 1024
    template_roots: tuple[Path, ...] = (Path("templates"),)
    max_template_bytes: int = 1024 * 1024
    max_batch_items: int = 100

    @classmethod
    def from_env(cls) -> "Settings":
        base_url = os.getenv("INKNOWLEDGE_BASE_URL", "").strip().rstrip("/")
        auth_mode = _auth_mode()
        client_id = os.getenv("INKNOWLEDGE_CLIENT_ID", "").strip()
        client_secret = os.getenv("INKNOWLEDGE_CLIENT_SECRET", "").strip()
        username = os.getenv("INKNOWLEDGE_USERNAME", "").strip()
        password = os.getenv("INKNOWLEDGE_PASSWORD", "")

        values = {
            "INKNOWLEDGE_BASE_URL": base_url,
            "INKNOWLEDGE_CLIENT_ID": client_id,
            "INKNOWLEDGE_CLIENT_SECRET": client_secret,
            "INKNOWLEDGE_USERNAME": username,
            "INKNOWLEDGE_PASSWORD": password,
        }
        missing = [name for name in _required_env_vars(auth_mode) if not values[name]]
        if missing:
            raise ConfigurationError(
                "Missing required environment variables: "
                + ", ".join(missing)
                + ". Run .\\configure.ps1 once; browser login is not used."
            )

        parsed = urlparse(base_url)
        allow_http = _parse_bool(os.getenv("INKNOWLEDGE_ALLOW_HTTP", "false"), name="INKNOWLEDGE_ALLOW_HTTP")
        if parsed.scheme not in ({"https", "http"} if allow_http else {"https"}) or not parsed.netloc:
            raise ConfigurationError("INKNOWLEDGE_BASE_URL must be an absolute HTTPS URL")
        if parsed.query or parsed.fragment:
            raise ConfigurationError("INKNOWLEDGE_BASE_URL must not contain query parameters or a fragment")

        try:
            timeout = float(os.getenv("INKNOWLEDGE_TIMEOUT_SECONDS", "30"))
            max_download_bytes = int(os.getenv("INKNOWLEDGE_MAX_DOWNLOAD_BYTES", str(50 * 1024 * 1024)))
            max_upload_bytes = int(os.getenv("INKNOWLEDGE_MAX_UPLOAD_BYTES", str(50 * 1024 * 1024)))
            max_template_bytes = int(os.getenv("INKNOWLEDGE_MAX_TEMPLATE_BYTES", str(1024 * 1024)))
            max_batch_items = int(os.getenv("INKNOWLEDGE_MAX_BATCH_ITEMS", "100"))
        except ValueError as exc:
            raise ConfigurationError("Timeout and download size settings must be numeric") from exc
        if timeout <= 0:
            raise ConfigurationError("INKNOWLEDGE_TIMEOUT_SECONDS must be positive")
        if max_download_bytes <= 0:
            raise ConfigurationError("INKNOWLEDGE_MAX_DOWNLOAD_BYTES must be positive")
        if max_upload_bytes <= 0:
            raise ConfigurationError("INKNOWLEDGE_MAX_UPLOAD_BYTES must be positive")
        if max_template_bytes <= 0:
            raise ConfigurationError("INKNOWLEDGE_MAX_TEMPLATE_BYTES must be positive")
        if max_batch_items <= 0 or max_batch_items > 1000:
            raise ConfigurationError("INKNOWLEDGE_MAX_BATCH_ITEMS must be between 1 and 1000")

        download_dir = Path(os.getenv("INKNOWLEDGE_DOWNLOAD_DIR", "downloads")).expanduser()
        if not download_dir.is_absolute():
            download_dir = (Path.cwd() / download_dir).resolve()

        return cls(
            base_url=base_url,
            client_id=client_id,
            client_secret=client_secret,
            auth_mode=auth_mode,
            username=username,
            password=password,
            language_id=os.getenv("INKNOWLEDGE_LANGUAGE_ID", "ru_RU").strip() or "ru_RU",
            group_ids=_parse_group_ids(os.getenv("INKNOWLEDGE_GROUP_IDS", "")),
            site_id=_parse_optional_positive_int(os.getenv("INKNOWLEDGE_SITE_ID", ""), name="INKNOWLEDGE_SITE_ID"),
            timeout_seconds=timeout,
            verify_ssl=_parse_bool(os.getenv("INKNOWLEDGE_VERIFY_SSL", "true"), name="INKNOWLEDGE_VERIFY_SSL"),
            download_dir=download_dir,
            max_download_bytes=max_download_bytes,
            allow_write=_parse_bool(os.getenv("INKNOWLEDGE_ALLOW_WRITE", "false"), name="INKNOWLEDGE_ALLOW_WRITE"),
            allow_delete=_parse_bool(os.getenv("INKNOWLEDGE_ALLOW_DELETE", "false"), name="INKNOWLEDGE_ALLOW_DELETE"),
            upload_roots=_parse_paths(os.getenv("INKNOWLEDGE_UPLOAD_ROOTS", "")),
            max_upload_bytes=max_upload_bytes,
            template_roots=_parse_paths(os.getenv("INKNOWLEDGE_TEMPLATE_ROOTS", "templates")),
            max_template_bytes=max_template_bytes,
            max_batch_items=max_batch_items,
        )
