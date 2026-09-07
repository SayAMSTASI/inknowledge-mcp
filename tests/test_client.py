from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import httpx
import pytest

from inknowledge_mcp.client import InKnowledgeClient, InKnowledgeError
from inknowledge_mcp.config import Settings


def settings(tmp_path: Path) -> Settings:
    return Settings(
        base_url="https://kb.example.test",
        client_id="client-id",
        client_secret="client-secret",
        group_ids=(101,),
        download_dir=tmp_path,
        max_download_bytes=1024,
    )


def basic_settings(tmp_path: Path) -> Settings:
    return Settings(
        base_url="https://kb.example.test",
        auth_mode="basic",
        username="person@example.test",
        password="personal-password",
        group_ids=(101,),
        download_dir=tmp_path,
        max_download_bytes=1024,
    )


def portal_session_settings(tmp_path: Path) -> Settings:
    return replace(basic_settings(tmp_path), auth_mode="portal_session")


@pytest.mark.asyncio
async def test_token_is_cached_and_array_params_are_repeated(tmp_path: Path) -> None:
    token_calls = 0
    search_calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal token_calls, search_calls
        if request.url.path == "/o/oauth2/token":
            token_calls += 1
            assert b"client_secret=client-secret" in request.content
            return httpx.Response(200, json={"access_token": "token", "expires_in": 600})
        if request.url.path == "/o/content/list":
            search_calls += 1
            assert request.headers["Authorization"] == "Bearer token"
            assert request.url.params.get_list("groupIds") == ["101", "102"]
            return httpx.Response(200, json={"size": 0, "contentItems": []})
        return httpx.Response(404)

    async with InKnowledgeClient(settings(tmp_path), transport=httpx.MockTransport(handler)) as client:
        await client.search(groupIds=[101, 102], q="test")
        await client.search(groupIds=[101, 102], q="test")

    assert token_calls == 1
    assert search_calls == 2


@pytest.mark.asyncio
async def test_401_refreshes_token_once(tmp_path: Path) -> None:
    issued = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal issued
        if request.url.path == "/o/oauth2/token":
            issued += 1
            return httpx.Response(200, json={"access_token": f"token-{issued}", "expires_in": 600})
        if request.headers["Authorization"] == "Bearer token-1":
            return httpx.Response(401)
        return httpx.Response(200, json={"size": 0, "contentItems": []})

    async with InKnowledgeClient(settings(tmp_path), transport=httpx.MockTransport(handler)) as client:
        result = await client.search(q="test")

    assert result == {"size": 0, "contentItems": []}
    assert issued == 2


@pytest.mark.asyncio
async def test_oauth_connection_accepts_headless_when_custom_search_is_forbidden(
    tmp_path: Path,
) -> None:
    cfg = replace(settings(tmp_path), site_id=1159472)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/o/oauth2/token":
            return httpx.Response(200, json={"access_token": "token", "expires_in": 600})
        assert request.headers["Authorization"] == "Bearer token"
        if request.url.path == "/o/headless-delivery/v1.0/sites/1159472/structured-contents":
            return httpx.Response(200, json={"totalCount": 4, "items": [{"id": 9}]})
        if request.url.path == "/o/content/list":
            return httpx.Response(403)
        return httpx.Response(404)

    async with InKnowledgeClient(cfg, transport=httpx.MockTransport(handler)) as client:
        result = await client.check_connection()

    assert result["ok"] is True
    assert result["customSearchAvailable"] is False
    assert result["sample"] == {"totalCount": 4, "items": [{"id": 9}]}


@pytest.mark.asyncio
async def test_basic_auth_uses_user_credentials_without_oauth_token(tmp_path: Path) -> None:
    paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        assert request.headers["Authorization"].startswith("Basic ")
        assert request.headers["Authorization"] == "Basic cGVyc29uQGV4YW1wbGUudGVzdDpwZXJzb25hbC1wYXNzd29yZA=="
        return httpx.Response(200, json={"size": 0, "contentItems": []})

    async with InKnowledgeClient(
        basic_settings(tmp_path), transport=httpx.MockTransport(handler)
    ) as client:
        result = await client.check_connection()

    assert result["ok"] is True
    assert result["authMode"] == "basic"
    assert paths == ["/o/content/list"]


@pytest.mark.asyncio
async def test_portal_session_logs_in_once_and_reuses_cookie(tmp_path: Path) -> None:
    login_posts = 0
    search_calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal login_posts, search_calls
        if request.url.path == "/c/portal/login":
            assert "Mozilla/5.0" in request.headers["User-Agent"]
            html = (
                '<form method="post" action="/home?p_auth=token&amp;com_liferay_login=1">'
                '<input type="hidden" name="formDate" value="123">'
                "</form>"
            )
            return httpx.Response(200, text=html, headers={"set-cookie": "JSESSIONID=abc; Path=/"})
        if request.url.path == "/home":
            login_posts += 1
            assert b"person%40example.test" in request.content
            assert b"personal-password" in request.content
            assert request.headers["Origin"] == "https://kb.example.test"
            return httpx.Response(200, text="<html>Signed in</html>")
        if request.url.path == "/o/content/list":
            search_calls += 1
            assert "JSESSIONID=abc" in request.headers["Cookie"]
            assert "Authorization" not in request.headers
            return httpx.Response(200, json={"size": 0, "contentItems": []})
        return httpx.Response(404)

    async with InKnowledgeClient(
        portal_session_settings(tmp_path), transport=httpx.MockTransport(handler)
    ) as client:
        first = await client.search(q="one")
        second = await client.search(q="two")

    assert first == second == {"size": 0, "contentItems": []}
    assert login_posts == 1
    assert search_calls == 2


@pytest.mark.asyncio
async def test_portal_session_never_sends_credentials_to_another_origin(tmp_path: Path) -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        return httpx.Response(
            200,
            text='<form action="https://evil.example/collect?com_liferay_login=1"></form>',
        )

    async with InKnowledgeClient(
        portal_session_settings(tmp_path), transport=httpx.MockTransport(handler)
    ) as client:
        with pytest.raises(InKnowledgeError, match="outside InKnowledge"):
            await client.search(q="test")

    assert calls == ["https://kb.example.test/c/portal/login"]


@pytest.mark.asyncio
async def test_download_stays_inside_configured_directory(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/o/oauth2/token":
            return httpx.Response(200, json={"access_token": "token", "expires_in": 600})
        return httpx.Response(200, content=b"document", headers={"content-type": "application/pdf"})

    async with InKnowledgeClient(settings(tmp_path), transport=httpx.MockTransport(handler)) as client:
        result = await client.download_document(content_id=1, content_type_id=2, filename="../report.pdf")

    path = Path(result["path"])
    assert path == tmp_path / "report.pdf"
    assert path.read_bytes() == b"document"
    assert result["bytes"] == 8


@pytest.mark.asyncio
async def test_download_size_limit_is_enforced(tmp_path: Path) -> None:
    cfg = replace(settings(tmp_path), max_download_bytes=3)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/o/oauth2/token":
            return httpx.Response(200, json={"access_token": "token", "expires_in": 600})
        return httpx.Response(200, content=b"too large")

    async with InKnowledgeClient(cfg, transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(InKnowledgeError, match="exceeds"):
            await client.download_document(content_id=1, content_type_id=2)


@pytest.mark.asyncio
async def test_upload_document_uses_verified_headless_multipart_contract(tmp_path: Path) -> None:
    source = tmp_path / "report.txt"
    source.write_text("hello", encoding="utf-8")
    cfg = replace(settings(tmp_path), allow_write=True, upload_roots=(tmp_path,))

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/o/oauth2/token":
            return httpx.Response(200, json={"access_token": "token", "expires_in": 600})
        assert request.method == "POST"
        assert request.url.path == "/o/headless-delivery/v1.0/sites/20124/documents"
        assert request.headers["content-type"].startswith("multipart/form-data;")
        assert b'name="file"; filename="report.txt"' in request.content
        assert b'name="document"' in request.content
        assert b'"title": "Report"' in request.content
        return httpx.Response(200, json={"id": 77, "title": "Report"})

    async with InKnowledgeClient(cfg, transport=httpx.MockTransport(handler)) as client:
        result = await client.upload_document(
            local_path=str(source), site_id=20124, metadata={"title": "Report"}
        )

    assert result["id"] == 77


@pytest.mark.asyncio
async def test_upload_rejects_file_outside_allowlist(tmp_path: Path) -> None:
    source = tmp_path / "report.txt"
    source.write_text("hello", encoding="utf-8")
    cfg = replace(settings(tmp_path), allow_write=True, upload_roots=(tmp_path / "allowed",))

    async with InKnowledgeClient(cfg, transport=httpx.MockTransport(lambda _: httpx.Response(500))) as client:
        with pytest.raises(InKnowledgeError, match="outside INKNOWLEDGE_UPLOAD_ROOTS"):
            await client.upload_document(local_path=str(source), site_id=20124, metadata={})


@pytest.mark.asyncio
async def test_write_and_delete_have_separate_gates(tmp_path: Path) -> None:
    write_disabled = settings(tmp_path)
    delete_disabled = replace(write_disabled, allow_write=True)

    async with InKnowledgeClient(write_disabled, transport=httpx.MockTransport(lambda _: httpx.Response(500))) as client:
        with pytest.raises(InKnowledgeError, match="ALLOW_WRITE"):
            await client.update_structured_content(10, {"title": "Changed"})

    async with InKnowledgeClient(delete_disabled, transport=httpx.MockTransport(lambda _: httpx.Response(500))) as client:
        with pytest.raises(InKnowledgeError, match="ALLOW_DELETE"):
            await client.delete_document(10)


@pytest.mark.asyncio
async def test_patch_structured_content_and_delete_204(tmp_path: Path) -> None:
    cfg = replace(settings(tmp_path), allow_write=True, allow_delete=True)
    calls: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/o/oauth2/token":
            return httpx.Response(200, json={"access_token": "token", "expires_in": 600})
        calls.append((request.method, request.url.path))
        if request.method == "PATCH":
            assert request.headers["content-type"] == "application/json"
            assert request.content == b'{"title":"Changed"}'
            return httpx.Response(200, json={"id": 10, "title": "Changed"})
        return httpx.Response(204)

    async with InKnowledgeClient(cfg, transport=httpx.MockTransport(handler)) as client:
        updated = await client.update_structured_content(10, {"title": "Changed"})
        deleted = await client.delete_document(20)

    assert updated["title"] == "Changed"
    assert deleted == {"ok": True, "status": 204}
    assert calls == [
        ("PATCH", "/o/headless-delivery/v1.0/structured-contents/10"),
        ("DELETE", "/o/headless-delivery/v1.0/documents/20"),
    ]


@pytest.mark.asyncio
async def test_repeatable_structured_content_fields_use_full_put(tmp_path: Path) -> None:
    cfg = replace(settings(tmp_path), allow_write=True)
    calls: list[tuple[str, str]] = []
    current = {
        "id": 10,
        "contentStructureId": 55,
        "title": "Protocol",
        "description": "",
        "friendlyUrlPath": "protocol",
        "keywords": [],
        "taxonomyCategories": [
            {"taxonomyCategoryId": 7, "taxonomyCategoryName": "Protocols"}
        ],
        "contentFields": [
            {
                "name": "alternative_title",
                "contentFieldValue": {"data": "Protocol"},
                "dataType": "string",
                "label": "Alternative title",
                "nestedContentFields": [],
                "repeatable": True,
            },
            {
                "name": "content",
                "contentFieldValue": {"data": "Old"},
                "dataType": "html",
                "label": "Content",
                "nestedContentFields": [],
                "repeatable": False,
            },
        ],
    }

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/o/oauth2/token":
            return httpx.Response(200, json={"access_token": "token", "expires_in": 600})
        calls.append((request.method, request.url.path))
        if request.method == "GET":
            return httpx.Response(200, json=current)
        assert request.method == "PUT"
        body = json.loads(request.content)
        assert body == {
            "contentStructureId": 55,
            "description": "",
            "friendlyUrlPath": "protocol",
            "keywords": [],
            "title": "Protocol",
            "contentFields": [
                {
                    "name": "alternative_title",
                    "contentFieldValue": {"data": "Protocol"},
                },
                {"name": "content", "contentFieldValue": {"data": "New"}},
            ],
            "taxonomyCategoryIds": [7],
        }
        return httpx.Response(200, json={**current, "contentFields": body["contentFields"]})

    async with InKnowledgeClient(cfg, transport=httpx.MockTransport(handler)) as client:
        updated = await client.update_structured_content(
            10,
            {"contentFields": [{"name": "content", "contentFieldValue": {"data": "New"}}]},
        )

    assert updated["contentFields"][1]["contentFieldValue"]["data"] == "New"
    assert calls == [
        ("GET", "/o/headless-delivery/v1.0/structured-contents/10"),
        ("PUT", "/o/headless-delivery/v1.0/structured-contents/10"),
    ]


@pytest.mark.asyncio
async def test_structured_content_folder_crud_routes(tmp_path: Path) -> None:
    cfg = replace(settings(tmp_path), allow_write=True, allow_delete=True)
    calls: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/o/oauth2/token":
            return httpx.Response(200, json={"access_token": "token", "expires_in": 600})
        calls.append((request.method, request.url.path))
        return httpx.Response(204 if request.method == "DELETE" else 200, json=None if request.method == "DELETE" else {"id": 7})

    async with InKnowledgeClient(cfg, transport=httpx.MockTransport(handler)) as client:
        await client.list_structured_content_folders(site_id=20124)
        await client.create_structured_content_folder(parent_folder_id=5, payload={"name": "Child"})
        await client.update_structured_content_folder(7, {"name": "Renamed"})
        await client.delete_structured_content_folder(7)

    assert calls == [
        ("GET", "/o/headless-delivery/v1.0/sites/20124/structured-content-folders"),
        ("POST", "/o/headless-delivery/v1.0/structured-content-folders/5/structured-content-folders"),
        ("PATCH", "/o/headless-delivery/v1.0/structured-content-folders/7"),
        ("DELETE", "/o/headless-delivery/v1.0/structured-content-folders/7"),
    ]


@pytest.mark.asyncio
async def test_create_structured_content_in_folder(tmp_path: Path) -> None:
    cfg = replace(settings(tmp_path), allow_write=True)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/o/oauth2/token":
            return httpx.Response(200, json={"access_token": "token", "expires_in": 600})
        assert request.method == "POST"
        assert request.url.path == "/o/headless-delivery/v1.0/structured-content-folders/8/structured-contents"
        return httpx.Response(200, json={"id": 9})

    async with InKnowledgeClient(cfg, transport=httpx.MockTransport(handler)) as client:
        result = await client.create_structured_content(folder_id=8, payload={"title": "Article"})

    assert result == {"id": 9}


@pytest.mark.asyncio
async def test_comment_routes_include_replies_and_use_put(tmp_path: Path) -> None:
    cfg = replace(settings(tmp_path), allow_write=True, allow_delete=True)
    calls: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/o/oauth2/token":
            return httpx.Response(200, json={"access_token": "token", "expires_in": 600})
        calls.append((request.method, request.url.path))
        return httpx.Response(204 if request.method == "DELETE" else 200, json=None if request.method == "DELETE" else {"id": 3})

    async with InKnowledgeClient(cfg, transport=httpx.MockTransport(handler)) as client:
        await client.list_comments(target_type="structured_content", target_id=9)
        await client.create_comment(target_type="comment", target_id=3, text="Reply")
        await client.update_comment(3, "Edited")
        await client.delete_comment(3)

    assert calls == [
        ("GET", "/o/headless-delivery/v1.0/structured-contents/9/comments"),
        ("POST", "/o/headless-delivery/v1.0/comments/3/comments"),
        ("PUT", "/o/headless-delivery/v1.0/comments/3"),
        ("DELETE", "/o/headless-delivery/v1.0/comments/3"),
    ]


@pytest.mark.asyncio
async def test_render_structured_content_returns_html(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/o/oauth2/token":
            return httpx.Response(200, json={"access_token": "token", "expires_in": 600})
        assert request.method == "GET"
        assert request.url.path == "/o/headless-delivery/v1.0/structured-contents/9/rendered-content/4"
        assert request.headers["Accept"] == "text/html"
        return httpx.Response(200, text="<article>Ready</article>", headers={"content-type": "text/html"})

    async with InKnowledgeClient(settings(tmp_path), transport=httpx.MockTransport(handler)) as client:
        result = await client.render_structured_content(9, 4)

    assert result["html"] == "<article>Ready</article>"
    assert result["templateId"] == 4


@pytest.mark.asyncio
async def test_content_structure_routes_support_template_discovery(tmp_path: Path) -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/o/oauth2/token":
            return httpx.Response(200, json={"access_token": "token", "expires_in": 600})
        calls.append(request.url.path)
        return httpx.Response(200, json={"items": []})

    async with InKnowledgeClient(settings(tmp_path), transport=httpx.MockTransport(handler)) as client:
        await client.get_content_structure(55)
        await client.list_structured_contents_by_structure(55, page=1, pageSize=5)

    assert calls == [
        "/o/headless-delivery/v1.0/content-structures/55",
        "/o/headless-delivery/v1.0/content-structures/55/structured-contents",
    ]
