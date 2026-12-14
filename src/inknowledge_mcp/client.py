from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import mimetypes
import os
import re
import time
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Iterable, Mapping
from urllib.parse import quote, urljoin, urlparse

import httpx

from .config import AUTH_BASIC, AUTH_OAUTH2, AUTH_PORTAL_SESSION, Settings


logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)


class InKnowledgeError(RuntimeError):
    """Safe, credential-free error returned by the InKnowledge client."""


class _LoginFormParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.action: str | None = None
        self.fields: dict[str, str] = {}
        self._active = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        if tag == "form" and self.action is None and "com_liferay_login" in (values.get("action") or ""):
            self.action = values["action"]
            self._active = True
        elif tag == "input" and self._active and values.get("name"):
            self.fields[str(values["name"])] = values.get("value") or ""

    def handle_endtag(self, tag: str) -> None:
        if tag == "form" and self._active:
            self._active = False


def _params(values: Mapping[str, Any]) -> list[tuple[str, str]]:
    result: list[tuple[str, str]] = []
    for key, value in values.items():
        if value is None or value == "" or value == [] or value == ():
            continue
        items: Iterable[Any]
        if isinstance(value, (list, tuple)):
            items = value
        else:
            items = (value,)
        for item in items:
            if isinstance(item, bool):
                encoded = "true" if item else "false"
            else:
                encoded = str(item)
            result.append((key, encoded))
    return result


def _safe_filename(value: str) -> str:
    name = Path(value).name.strip()
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name)
    name = name.rstrip(". ")
    return name[:180] or "document.bin"


def _writable_content_field(field: Mapping[str, Any]) -> dict[str, Any]:
    result: dict[str, Any] = {"name": field["name"]}
    if "contentFieldValue" in field:
        value = field.get("contentFieldValue")
        result["contentFieldValue"] = dict(value) if isinstance(value, Mapping) else value
    nested = field.get("nestedContentFields")
    if isinstance(nested, list) and nested:
        result["nestedContentFields"] = [_writable_content_field(item) for item in nested]
    return result


def _merge_content_fields(
    current: list[Mapping[str, Any]], changes: list[Mapping[str, Any]]
) -> list[dict[str, Any]]:
    result = [_writable_content_field(field) for field in current]
    positions: dict[str, list[int]] = {}
    for index, field in enumerate(result):
        positions.setdefault(str(field.get("name", "")), []).append(index)

    used: dict[str, int] = {}
    for change in changes:
        writable = _writable_content_field(change)
        name = str(writable.get("name", ""))
        occurrence = used.get(name, 0)
        matching = positions.get(name, [])
        if occurrence < len(matching):
            index = matching[occurrence]
            existing = result[index]
            merged = dict(existing)
            if "nestedContentFields" in writable:
                merged["nestedContentFields"] = _merge_content_fields(
                    existing.get("nestedContentFields", []),
                    writable["nestedContentFields"],
                )
                writable = {key: value for key, value in writable.items() if key != "nestedContentFields"}
            merged.update(writable)
            result[index] = merged
            used[name] = occurrence + 1
        else:
            result.append(writable)
            positions.setdefault(name, []).append(len(result) - 1)
            used[name] = occurrence + 1
    return result


def _structured_content_put_payload(
    current: Mapping[str, Any], changes: Mapping[str, Any]
) -> dict[str, Any]:
    writable_keys = (
        "contentStructureId",
        "datePublished",
        "description",
        "description_i18n",
        "friendlyUrlPath",
        "friendlyUrlPath_i18n",
        "keywords",
        "title",
        "title_i18n",
    )
    result = {key: current[key] for key in writable_keys if key in current}
    current_fields = current.get("contentFields")
    if isinstance(current_fields, list):
        result["contentFields"] = [_writable_content_field(field) for field in current_fields]

    categories = current.get("taxonomyCategories")
    if isinstance(categories, list) and categories:
        category_ids = [
            category.get("id", category.get("taxonomyCategoryId"))
            for category in categories
            if isinstance(category, Mapping)
        ]
        result["taxonomyCategoryIds"] = [category_id for category_id in category_ids if category_id]

    for key, value in changes.items():
        if key == "contentFields" and isinstance(value, list):
            result["contentFields"] = _merge_content_fields(current_fields or [], value)
        else:
            result[key] = value
    if not result.get("title"):
        raise InKnowledgeError("A full structured content update requires its existing title")
    return result


class InKnowledgeClient:
    def __init__(self, settings: Settings, *, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.settings = settings
        self._http = httpx.AsyncClient(
            base_url=settings.base_url,
            timeout=settings.timeout_seconds,
            verify=settings.verify_ssl,
            follow_redirects=False,
            transport=transport,
            headers={"Accept": "application/json", "User-Agent": "inknowledge-mcp/0.8.2"},
            auth=(
                httpx.BasicAuth(settings.username, settings.password)
                if settings.auth_mode == AUTH_BASIC
                else None
            ),
        )
        self._token: str | None = None
        self._token_expires_at = 0.0
        self._token_lock = asyncio.Lock()
        self._portal_session_authenticated = False
        self._portal_csrf_token: str | None = None
        self._portal_session_lock = asyncio.Lock()

    async def __aenter__(self) -> "InKnowledgeClient":
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.close()

    async def close(self) -> None:
        await self._http.aclose()

    async def _access_token(self, *, force_refresh: bool = False) -> str:
        now = time.monotonic()
        if not force_refresh and self._token and now < self._token_expires_at:
            return self._token
        async with self._token_lock:
            now = time.monotonic()
            if not force_refresh and self._token and now < self._token_expires_at:
                return self._token
            try:
                response = await self._http.post(
                    "/o/oauth2/token",
                    data={
                        "client_id": self.settings.client_id,
                        "client_secret": self.settings.client_secret,
                        "grant_type": "client_credentials",
                    },
                    headers={"Accept": "application/json"},
                )
            except httpx.HTTPError as exc:
                raise InKnowledgeError(f"OAuth request failed: {exc.__class__.__name__}") from exc
            if response.status_code != 200:
                raise InKnowledgeError(f"OAuth request failed with HTTP {response.status_code}")
            try:
                payload = response.json()
                token = str(payload["access_token"])
                expires_in = max(1, int(payload.get("expires_in", 600)))
            except (KeyError, TypeError, ValueError) as exc:
                raise InKnowledgeError("OAuth response does not contain a valid access token") from exc
            self._token = token
            self._token_expires_at = time.monotonic() + max(1, expires_in - min(30, expires_in // 10))
            return token

    async def _login_portal_session(self, *, force_refresh: bool = False) -> None:
        if self._portal_session_authenticated and not force_refresh:
            return
        async with self._portal_session_lock:
            if self._portal_session_authenticated and not force_refresh:
                return
            browser_headers = {
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 Chrome/140.0 Safari/537.36"
                ),
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "ru-RU,ru;q=0.9,en;q=0.7",
            }
            try:
                page = await self._http.get(
                    "/c/portal/login", headers=browser_headers, follow_redirects=True
                )
                parser = _LoginFormParser()
                parser.feed(page.text)
                if not parser.action:
                    raise InKnowledgeError("InKnowledge login form was not found")
                prefix = "_com_liferay_login_web_portlet_LoginPortlet_"
                parser.fields[prefix + "login"] = self.settings.username
                parser.fields[prefix + "password"] = self.settings.password
                parser.fields[prefix + "rememberMe"] = "true"
                login_url = urljoin(str(page.url), parser.action)
                parsed_login_url = urlparse(login_url)
                parsed_base_url = urlparse(self.settings.base_url)
                if (parsed_login_url.scheme, parsed_login_url.netloc) != (
                    parsed_base_url.scheme,
                    parsed_base_url.netloc,
                ):
                    raise InKnowledgeError("Refusing to send credentials outside InKnowledge")
                response = await self._http.post(
                    login_url,
                    data=parser.fields,
                    headers={
                        **browser_headers,
                        "Origin": self.settings.base_url,
                        "Referer": str(page.url),
                    },
                    follow_redirects=True,
                )
            except httpx.HTTPError as exc:
                raise InKnowledgeError(
                    f"Portal session login failed: {exc.__class__.__name__}"
                ) from exc
            if response.is_error or (prefix + "password") in response.text:
                raise InKnowledgeError(
                    f"Portal session login failed with HTTP {response.status_code}"
                )
            self._portal_session_authenticated = True
            self._portal_csrf_token = self._extract_portal_csrf_token(response.text)

    @staticmethod
    def _extract_portal_csrf_token(html: str) -> str | None:
        match = re.search(r"(?:Liferay\.)?authToken\s*[:=]\s*['\"]([A-Za-z0-9]+)['\"]", html)
        return match.group(1) if match else None

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, Any] | None = None,
        json_body: Mapping[str, Any] | None = None,
        files: Mapping[str, Any] | None = None,
        extra_headers: Mapping[str, str] | None = None,
    ) -> httpx.Response:
        if self.settings.auth_mode == AUTH_PORTAL_SESSION:
            for attempt in range(2):
                await self._login_portal_session(force_refresh=attempt == 1)
                try:
                    response = await self._http.request(
                        method,
                        path,
                        params=_params(params or {}),
                        json=json_body,
                        files=files,
                        headers={"Referer": self.settings.base_url + "/", **dict(extra_headers or {})},
                    )
                except httpx.HTTPError as exc:
                    raise InKnowledgeError(
                        f"InKnowledge request {method} {path} failed: {exc.__class__.__name__}"
                    ) from exc
                if response.status_code == 401 and attempt == 0:
                    self._portal_session_authenticated = False
                    continue
                if response.is_error:
                    raise InKnowledgeError(
                        f"InKnowledge request {method} {path} failed with HTTP {response.status_code}"
                    )
                return response
            raise InKnowledgeError(
                f"InKnowledge request {method} {path} failed after session refresh"
            )

        if self.settings.auth_mode == AUTH_BASIC:
            try:
                response = await self._http.request(
                    method,
                    path,
                    params=_params(params or {}),
                    json=json_body,
                    files=files,
                    headers=dict(extra_headers or {}),
                )
            except httpx.HTTPError as exc:
                raise InKnowledgeError(
                    f"InKnowledge request {method} {path} failed: {exc.__class__.__name__}"
                ) from exc
            if response.is_error:
                raise InKnowledgeError(
                    f"InKnowledge request {method} {path} failed with HTTP {response.status_code}"
                )
            return response

        for attempt in range(2):
            token = await self._access_token(force_refresh=attempt == 1)
            try:
                response = await self._http.request(
                    method,
                    path,
                    params=_params(params or {}),
                    json=json_body,
                    files=files,
                    headers={"Authorization": f"Bearer {token}", **dict(extra_headers or {})},
                )
            except httpx.HTTPError as exc:
                raise InKnowledgeError(f"InKnowledge request {method} {path} failed: {exc.__class__.__name__}") from exc
            if response.status_code == 401 and attempt == 0:
                self._token = None
                continue
            if response.is_error:
                raise InKnowledgeError(f"InKnowledge request {method} {path} failed with HTTP {response.status_code}")
            return response
        raise InKnowledgeError(f"InKnowledge request {method} {path} failed after token refresh")

    async def _json(self, path: str, *, params: Mapping[str, Any]) -> dict[str, Any] | list[Any]:
        response = await self._request("GET", path, params=params)
        return self._response_json(response, path)

    @staticmethod
    def _response_json(response: httpx.Response, path: str) -> dict[str, Any] | list[Any]:
        if response.status_code == 204 or not response.content:
            return {"ok": True, "status": response.status_code}
        try:
            return response.json()
        except ValueError as exc:
            raise InKnowledgeError(f"InKnowledge endpoint {path} returned invalid JSON") from exc

    def _ensure_write_allowed(self) -> None:
        if not self.settings.allow_write:
            raise InKnowledgeError("Write operations are disabled; set INKNOWLEDGE_ALLOW_WRITE=true")

    def ensure_write_allowed(self) -> None:
        self._ensure_write_allowed()

    def _ensure_delete_allowed(self) -> None:
        self._ensure_write_allowed()
        if not self.settings.allow_delete:
            raise InKnowledgeError("Delete operations are disabled; set INKNOWLEDGE_ALLOW_DELETE=true")

    def _resolve_upload_file(self, value: str) -> Path:
        if not self.settings.upload_roots:
            raise InKnowledgeError("Uploads are disabled until INKNOWLEDGE_UPLOAD_ROOTS is configured")
        path = Path(value).expanduser().resolve()
        if not path.is_file():
            raise InKnowledgeError("Upload source is not a regular file")
        if not any(path.is_relative_to(root) for root in self.settings.upload_roots):
            raise InKnowledgeError("Refusing to upload a file outside INKNOWLEDGE_UPLOAD_ROOTS")
        size = path.stat().st_size
        if size > self.settings.max_upload_bytes:
            raise InKnowledgeError(
                f"Upload exceeds INKNOWLEDGE_MAX_UPLOAD_BYTES ({self.settings.max_upload_bytes})"
            )
        return path

    async def _headless_json(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, Any] | None = None,
        json_body: Mapping[str, Any] | None = None,
        files: Mapping[str, Any] | None = None,
    ) -> dict[str, Any] | list[Any]:
        response = await self._request(method, f"/o/headless-delivery/v1.0{path}", params=params, json_body=json_body, files=files)
        return self._response_json(response, path)

    def effective_groups(self, group_ids: list[int] | None) -> list[int] | None:
        if group_ids:
            return group_ids
        if self.settings.group_ids:
            return list(self.settings.group_ids)
        return None

    async def search(self, **params: Any) -> dict[str, Any] | list[Any]:
        return await self._json("/o/content/list", params=params)

    async def get_content(self, **params: Any) -> dict[str, Any] | list[Any]:
        return await self._json("/o/content/data", params=params)

    async def search_with_content(self, **params: Any) -> dict[str, Any] | list[Any]:
        return await self._json("/o/content/data/list", params=params)

    async def quick_answer(self, **params: Any) -> dict[str, Any] | list[Any]:
        return await self._json("/o/voice-robot/answer/search/", params=params)

    async def quick_answer_by_intent(self, intent: str, **params: Any) -> dict[str, Any] | list[Any]:
        encoded_intent = quote(intent, safe="")
        return await self._json(f"/o/voice-robot/answer/intent/{encoded_intent}", params=params)

    async def check_connection(self) -> dict[str, Any]:
        if self.settings.auth_mode == AUTH_OAUTH2:
            await self._access_token()
        headless_sample: dict[str, Any] | list[Any] | None = None
        if self.settings.auth_mode == AUTH_OAUTH2 and self.settings.site_id is not None:
            headless_sample = await self.list_structured_contents(
                site_id=self.settings.site_id, page=1, pageSize=1
            )
        custom_search_available = True
        try:
            payload = await self.search(
                groupIds=list(self.settings.group_ids) or None,
                q=None,
                **{"from": 0},
                size=1,
                languageId=self.settings.language_id,
            )
        except InKnowledgeError as exc:
            if headless_sample is None or "HTTP 403" not in str(exc):
                raise
            custom_search_available = False
            payload = headless_sample
        return {
            "ok": True,
            "baseUrl": self.settings.base_url,
            "authMode": self.settings.auth_mode,
            "languageId": self.settings.language_id,
            "configuredGroupIds": list(self.settings.group_ids),
            "customSearchAvailable": custom_search_available,
            "headlessSample": headless_sample,
            "sample": payload,
        }

    async def download_document(
        self,
        *,
        content_id: int,
        content_type_id: int,
        filename: str | None = None,
    ) -> dict[str, Any]:
        response = await self._request(
            "GET",
            "/o/content/download",
            params={"id": content_id, "contentTypeId": content_type_id},
        )
        content = response.content
        if len(content) > self.settings.max_download_bytes:
            raise InKnowledgeError(
                f"Downloaded document exceeds INKNOWLEDGE_MAX_DOWNLOAD_BYTES ({self.settings.max_download_bytes})"
            )
        selected_name = _safe_filename(filename or f"inknowledge_{content_id}_{content_type_id}.bin")
        target_dir = self.settings.download_dir.resolve()
        target_dir.mkdir(parents=True, exist_ok=True)
        target = (target_dir / selected_name).resolve()
        if target.parent != target_dir:
            raise InKnowledgeError("Refusing to write outside INKNOWLEDGE_DOWNLOAD_DIR")
        temporary = target.with_name(target.name + ".tmp")
        temporary.write_bytes(content)
        os.replace(temporary, target)
        return {
            "path": str(target),
            "bytes": len(content),
            "sha256": hashlib.sha256(content).hexdigest(),
            "contentType": response.headers.get("content-type", "application/octet-stream"),
        }

    async def list_documents(
        self,
        *,
        site_id: int | None = None,
        folder_id: int | None = None,
        **params: Any,
    ) -> dict[str, Any] | list[Any]:
        if (site_id is None) == (folder_id is None):
            raise InKnowledgeError("Specify exactly one of site_id or folder_id")
        path = f"/sites/{site_id}/documents" if site_id is not None else f"/document-folders/{folder_id}/documents"
        return await self._headless_json("GET", path, params=params)

    async def get_document(self, document_id: int) -> dict[str, Any] | list[Any]:
        return await self._headless_json("GET", f"/documents/{document_id}")

    async def upload_document(
        self,
        *,
        local_path: str,
        metadata: Mapping[str, Any],
        site_id: int | None = None,
        folder_id: int | None = None,
    ) -> dict[str, Any] | list[Any]:
        self._ensure_write_allowed()
        if (site_id is None) == (folder_id is None):
            raise InKnowledgeError("Specify exactly one of site_id or folder_id")
        source = self._resolve_upload_file(local_path)
        media_type = mimetypes.guess_type(source.name)[0] or "application/octet-stream"
        path = f"/sites/{site_id}/documents" if site_id is not None else f"/document-folders/{folder_id}/documents"
        with source.open("rb") as stream:
            files = {
                "file": (source.name, stream, media_type),
                "document": (None, json.dumps(dict(metadata), ensure_ascii=False), "application/json"),
            }
            return await self._headless_json("POST", path, files=files)

    async def update_document(
        self,
        *,
        document_id: int,
        local_path: str | None,
        metadata: Mapping[str, Any] | None,
    ) -> dict[str, Any] | list[Any]:
        self._ensure_write_allowed()
        if local_path is None and not metadata:
            raise InKnowledgeError("Provide local_path, metadata, or both")
        parts: dict[str, Any] = {}
        if metadata:
            parts["document"] = (None, json.dumps(dict(metadata), ensure_ascii=False), "application/json")
        if local_path is None:
            return await self._headless_json("PATCH", f"/documents/{document_id}", files=parts)
        source = self._resolve_upload_file(local_path)
        media_type = mimetypes.guess_type(source.name)[0] or "application/octet-stream"
        with source.open("rb") as stream:
            parts["file"] = (source.name, stream, media_type)
            return await self._headless_json("PATCH", f"/documents/{document_id}", files=parts)

    async def delete_document(self, document_id: int) -> dict[str, Any] | list[Any]:
        self._ensure_delete_allowed()
        return await self._headless_json("DELETE", f"/documents/{document_id}")

    async def list_document_folders(
        self,
        *,
        site_id: int | None = None,
        parent_folder_id: int | None = None,
        **params: Any,
    ) -> dict[str, Any] | list[Any]:
        if (site_id is None) == (parent_folder_id is None):
            raise InKnowledgeError("Specify exactly one of site_id or parent_folder_id")
        path = (
            f"/sites/{site_id}/document-folders"
            if site_id is not None
            else f"/document-folders/{parent_folder_id}/document-folders"
        )
        return await self._headless_json("GET", path, params=params)

    async def create_document_folder(
        self,
        *,
        payload: Mapping[str, Any],
        site_id: int | None = None,
        parent_folder_id: int | None = None,
    ) -> dict[str, Any] | list[Any]:
        self._ensure_write_allowed()
        if (site_id is None) == (parent_folder_id is None):
            raise InKnowledgeError("Specify exactly one of site_id or parent_folder_id")
        path = (
            f"/sites/{site_id}/document-folders"
            if site_id is not None
            else f"/document-folders/{parent_folder_id}/document-folders"
        )
        return await self._headless_json("POST", path, json_body=payload)

    async def update_document_folder(
        self, document_folder_id: int, payload: Mapping[str, Any]
    ) -> dict[str, Any] | list[Any]:
        self._ensure_write_allowed()
        return await self._headless_json("PATCH", f"/document-folders/{document_folder_id}", json_body=payload)

    async def delete_document_folder(self, document_folder_id: int) -> dict[str, Any] | list[Any]:
        self._ensure_delete_allowed()
        return await self._headless_json("DELETE", f"/document-folders/{document_folder_id}")

    async def list_content_structures(self, site_id: int, **params: Any) -> dict[str, Any] | list[Any]:
        return await self._headless_json("GET", f"/sites/{site_id}/content-structures", params=params)

    async def get_content_structure(self, content_structure_id: int) -> dict[str, Any] | list[Any]:
        return await self._headless_json("GET", f"/content-structures/{content_structure_id}")

    async def list_structured_contents_by_structure(
        self, content_structure_id: int, **params: Any
    ) -> dict[str, Any] | list[Any]:
        return await self._headless_json(
            "GET", f"/content-structures/{content_structure_id}/structured-contents", params=params
        )

    async def list_structured_contents(
        self,
        *,
        site_id: int | None = None,
        folder_id: int | None = None,
        **params: Any,
    ) -> dict[str, Any] | list[Any]:
        if (site_id is None) == (folder_id is None):
            raise InKnowledgeError("Specify exactly one of site_id or folder_id")
        path = (
            f"/sites/{site_id}/structured-contents"
            if site_id is not None
            else f"/structured-content-folders/{folder_id}/structured-contents"
        )
        return await self._headless_json("GET", path, params=params)

    async def get_structured_content(self, structured_content_id: int) -> dict[str, Any] | list[Any]:
        return await self._headless_json("GET", f"/structured-contents/{structured_content_id}")

    async def _journal(self, operation: str, parameters: Mapping[str, Any]) -> dict[str, Any]:
        # JSONWS invoke keeps article XML and serviceContext out of query strings.
        params = None
        if self.settings.auth_mode == AUTH_PORTAL_SESSION:
            await self._login_portal_session()
            if not self._portal_csrf_token:
                page = await self._request("GET", "/")
                self._portal_csrf_token = self._extract_portal_csrf_token(page.text)
            if not self._portal_csrf_token:
                raise InKnowledgeError("Portal CSRF token is unavailable for Journal API")
            params = {"p_auth": self._portal_csrf_token}
        response = await self._request(
            "POST", "/api/jsonws/invoke",
            json_body={operation: dict(parameters)}, params=params,
        )
        result = self._response_json(response, "/api/jsonws/invoke")
        if isinstance(result, list) and len(result) == 1:
            result = result[0]
        if not isinstance(result, dict) or "exception" in result or "error" in result:
            raise InKnowledgeError("Journal API failed; check portal permissions and API availability")
        return result

    async def get_journal_article(
        self, structured_content_id: int, *, journal_version_id: int | None = None,
    ) -> dict[str, Any]:
        # Headless exposes resourcePrimKey as id and the Journal articleId as key.
        # Never interpret the public ID as a Journal version primary key.
        operation = "/journal.journalarticle/get-article"
        if journal_version_id is None:
            article = await self.get_structured_content(structured_content_id)
            if not isinstance(article, dict) or str(article.get("id")) != str(structured_content_id):
                raise InKnowledgeError("Headless article identity could not be verified")
            group_id, key = article.get("siteId"), article.get("key")
        else:
            # Draft-only resources may not exist in Headless Delivery.
            article = await self._journal(operation, {"id": journal_version_id})
            if (str(article.get("id")) != str(journal_version_id)
                    or str(article.get("resourcePrimKey")) != str(structured_content_id)):
                raise InKnowledgeError("Journal version does not belong to the requested article")
            group_id, key = article.get("groupId"), article.get("articleId")
        if not group_id or not key:
            raise InKnowledgeError("Headless article did not provide its site and Journal key")
        # get-article(groupId, articleId) can prefer an older public version.
        # STATUS_ANY=-1 is needed to include the most recent draft revision.
        journal = await self._journal("/journal.journalarticle/get-latest-article", {
            "groupId": group_id, "articleId": key, "status": -1,
        })
        if (str(journal.get("resourcePrimKey")) != str(structured_content_id)
                or str(journal.get("groupId")) != str(group_id)
                or str(journal.get("articleId")) != str(key)):
            raise InKnowledgeError("Headless and Journal article identities do not match")
        return journal

    @staticmethod
    def _validate_journal_xml(content_xml: str) -> None:
        if "<!DOCTYPE" in content_xml.upper() or "<!ENTITY" in content_xml.upper():
            raise InKnowledgeError("Journal XML must not contain DTDs or entities")
        try:
            root = ET.fromstring(content_xml)
        except ET.ParseError as exc:
            raise InKnowledgeError("Invalid Journal XML") from exc
        if root.tag != "root":
            raise InKnowledgeError("Journal XML must have a root element named root")

    async def _verify_journal_draft(self, result: Mapping[str, Any]) -> dict[str, Any]:
        article = await self._journal("/journal.journalarticle/get-article", {"id": result["id"]})
        if str(article.get("status")) != "2":
            raise InKnowledgeError(
                f"Journal write completed for article version ID {result['id']}, but draft status was not confirmed"
            )
        return article

    async def create_structured_content_draft(
        self, *, site_id: int, content_structure_id: int, title: str,
        content_xml: str, folder_id: int = 0, description: str = "",
    ) -> dict[str, Any]:
        self._ensure_write_allowed()
        self._validate_journal_xml(content_xml)
        structure = await self._journal("/ddm.ddmstructure/get-structure", {"structureId": content_structure_id})
        result = await self._journal("/journal.journalarticle/add-article", {
            "groupId": site_id, "folderId": folder_id,
            "titleMap": {self.settings.language_id: title},
            "descriptionMap": {self.settings.language_id: description},
            "content": content_xml, "ddmStructureKey": structure["structureKey"],
            "ddmTemplateKey": "",
            "serviceContext": {"workflowAction": 2},
        })
        return await self._verify_journal_draft(result)

    async def save_structured_content_draft(
        self, structured_content_id: int, *, content_xml: str | None = None,
        current_version: bool = False, journal_version_id: int | None = None,
    ) -> dict[str, Any]:
        self._ensure_write_allowed()
        if current_version and content_xml is not None:
            raise InKnowledgeError("current_version only changes status; omit content_xml")
        if content_xml is not None:
            self._validate_journal_xml(content_xml)
        article = await self.get_journal_article(structured_content_id, journal_version_id=journal_version_id)
        parameters = {"groupId": article["groupId"], "articleId": article["articleId"], "version": article["version"]}
        if current_version:
            parameters.update(status=2, articleURL="", serviceContext={})
            operation = "/journal.journalarticle/update-status"
        else:
            parameters.update(
                folderId=article["folderId"],
                content=content_xml if content_xml is not None else article["content"],
                serviceContext={"workflowAction": 2},
            )
            operation = "/journal.journalarticle/update-article"
        result = await self._journal(operation, parameters)
        return await self._verify_journal_draft(result)

    async def create_structured_content(
        self,
        *,
        payload: Mapping[str, Any],
        site_id: int | None = None,
        folder_id: int | None = None,
    ) -> dict[str, Any] | list[Any]:
        self._ensure_write_allowed()
        if (site_id is None) == (folder_id is None):
            raise InKnowledgeError("Specify exactly one of site_id or folder_id")
        path = (
            f"/sites/{site_id}/structured-contents"
            if site_id is not None
            else f"/structured-content-folders/{folder_id}/structured-contents"
        )
        return await self._headless_json("POST", path, json_body=payload)

    async def update_structured_content(
        self, structured_content_id: int, payload: Mapping[str, Any]
    ) -> dict[str, Any] | list[Any]:
        self._ensure_write_allowed()
        if "contentFields" in payload:
            current = await self.get_structured_content(structured_content_id)
            if isinstance(current, Mapping):
                fields = current.get("contentFields")
                has_repeatable_field = isinstance(fields, list) and any(
                    bool(field.get("repeatable"))
                    for field in fields
                    if isinstance(field, Mapping)
                )
                if has_repeatable_field:
                    replacement = _structured_content_put_payload(current, payload)
                    return await self._headless_json(
                        "PUT",
                        f"/structured-contents/{structured_content_id}",
                        json_body=replacement,
                    )
        return await self._headless_json("PATCH", f"/structured-contents/{structured_content_id}", json_body=payload)

    async def delete_structured_content(self, structured_content_id: int) -> dict[str, Any] | list[Any]:
        self._ensure_delete_allowed()
        return await self._headless_json("DELETE", f"/structured-contents/{structured_content_id}")

    async def render_structured_content(
        self, structured_content_id: int, template_id: int
    ) -> dict[str, Any]:
        path = (
            f"/o/headless-delivery/v1.0/structured-contents/{structured_content_id}"
            f"/rendered-content/{template_id}"
        )
        response = await self._request(
            "GET", path, extra_headers={"Accept": "text/html"}
        )
        return {
            "structuredContentId": structured_content_id,
            "templateId": template_id,
            "contentType": response.headers.get("content-type", "text/html"),
            "html": response.text,
        }

    async def list_structured_content_folders(
        self,
        *,
        site_id: int | None = None,
        parent_folder_id: int | None = None,
        **params: Any,
    ) -> dict[str, Any] | list[Any]:
        if (site_id is None) == (parent_folder_id is None):
            raise InKnowledgeError("Specify exactly one of site_id or parent_folder_id")
        path = (
            f"/sites/{site_id}/structured-content-folders"
            if site_id is not None
            else f"/structured-content-folders/{parent_folder_id}/structured-content-folders"
        )
        return await self._headless_json("GET", path, params=params)

    async def get_structured_content_folder(self, folder_id: int) -> dict[str, Any] | list[Any]:
        return await self._headless_json("GET", f"/structured-content-folders/{folder_id}")

    async def create_structured_content_folder(
        self,
        *,
        payload: Mapping[str, Any],
        site_id: int | None = None,
        parent_folder_id: int | None = None,
    ) -> dict[str, Any] | list[Any]:
        self._ensure_write_allowed()
        if (site_id is None) == (parent_folder_id is None):
            raise InKnowledgeError("Specify exactly one of site_id or parent_folder_id")
        path = (
            f"/sites/{site_id}/structured-content-folders"
            if site_id is not None
            else f"/structured-content-folders/{parent_folder_id}/structured-content-folders"
        )
        return await self._headless_json("POST", path, json_body=payload)

    async def update_structured_content_folder(
        self, folder_id: int, payload: Mapping[str, Any]
    ) -> dict[str, Any] | list[Any]:
        self._ensure_write_allowed()
        return await self._headless_json(
            "PATCH", f"/structured-content-folders/{folder_id}", json_body=payload
        )

    async def delete_structured_content_folder(self, folder_id: int) -> dict[str, Any] | list[Any]:
        self._ensure_delete_allowed()
        return await self._headless_json("DELETE", f"/structured-content-folders/{folder_id}")

    @staticmethod
    def _comment_collection_path(target_type: str, target_id: int) -> str:
        normalized = target_type.strip().lower().replace("-", "_")
        prefixes = {
            "document": "documents",
            "structured_content": "structured-contents",
            "comment": "comments",
        }
        try:
            prefix = prefixes[normalized]
        except KeyError as exc:
            raise InKnowledgeError(
                "target_type must be document, structured_content, or comment"
            ) from exc
        return f"/{prefix}/{target_id}/comments"

    async def list_comments(
        self, *, target_type: str, target_id: int, **params: Any
    ) -> dict[str, Any] | list[Any]:
        return await self._headless_json(
            "GET", self._comment_collection_path(target_type, target_id), params=params
        )

    async def get_comment(self, comment_id: int) -> dict[str, Any] | list[Any]:
        return await self._headless_json("GET", f"/comments/{comment_id}")

    async def create_comment(
        self, *, target_type: str, target_id: int, text: str
    ) -> dict[str, Any] | list[Any]:
        self._ensure_write_allowed()
        return await self._headless_json(
            "POST",
            self._comment_collection_path(target_type, target_id),
            json_body={"text": text},
        )

    async def update_comment(self, comment_id: int, text: str) -> dict[str, Any] | list[Any]:
        self._ensure_write_allowed()
        return await self._headless_json("PUT", f"/comments/{comment_id}", json_body={"text": text})

    async def delete_comment(self, comment_id: int) -> dict[str, Any] | list[Any]:
        self._ensure_delete_allowed()
        return await self._headless_json("DELETE", f"/comments/{comment_id}")
