from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import httpx
import pytest
from mcp import Client

import inknowledge_mcp.server as server_module
from inknowledge_mcp.client import InKnowledgeClient
from inknowledge_mcp.templates import TemplateStore
from test_client import settings


def write_json(path: Path, value: dict) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


def template() -> dict:
    return {
        "schemaVersion": 1,
        "kind": "structured-content-template",
        "name": "Workflow",
        "requiredVariables": ["title", "body"],
        "payload": {
            "contentStructureId": 55,
            "title": "{{ title }}",
            "contentFields": [
                {"name": "body", "contentFieldValue": {"data": "{{ body }}"}}
            ],
        },
    }


@pytest.mark.asyncio
async def test_template_create_runs_through_mcp_and_verifies_readback(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    write_json(tmp_path / "article.json", template())
    expected = {
        "id": 77,
        "contentStructureId": 55,
        "title": "Published",
        "contentFields": [{"name": "body", "contentFieldValue": {"data": "Text"}}],
        "taxonomyCategoryIds": [10, 20],
        "keywords": ["guide"],
    }
    calls: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/o/oauth2/token":
            return httpx.Response(200, json={"access_token": "token", "expires_in": 600})
        calls.append((request.method, request.url.path))
        if request.method == "POST":
            assert json.loads(request.content) == {key: value for key, value in expected.items() if key != "id"}
            return httpx.Response(200, json=expected)
        return httpx.Response(200, json=expected)

    cfg = replace(
        settings(tmp_path),
        allow_write=True,
        site_id=20124,
        template_roots=(tmp_path,),
    )
    store = TemplateStore((tmp_path,), max_template_bytes=1024 * 1024, max_batch_items=10)
    async with InKnowledgeClient(cfg, transport=httpx.MockTransport(handler)) as api_client:
        monkeypatch.setattr(server_module, "_client", api_client)
        monkeypatch.setattr(server_module, "_template_store", store)
        async with Client(server_module.mcp) as mcp_client:
            result = await mcp_client.call_tool(
                "inknowledge_create_structured_content_from_template",
                {
                    "template": "article.json",
                    "variables": {"title": "Published", "body": "Text"},
                    "taxonomy_category_ids": [10, 20],
                    "keywords": ["guide"],
                },
            )

    assert result.is_error is False
    assert '"ok":true' in result.content[0].text.replace(" ", "")
    assert calls == [
        ("POST", "/o/headless-delivery/v1.0/sites/20124/structured-contents"),
        ("GET", "/o/headless-delivery/v1.0/structured-contents/77"),
    ]


@pytest.mark.asyncio
async def test_invalid_manifest_makes_no_portal_requests(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    write_json(tmp_path / "article.json", template())
    write_json(
        tmp_path / "batch.json",
        {
            "schemaVersion": 1,
            "kind": "structured-content-manifest",
            "items": [
                {
                    "template": "article.json",
                    "variables": {"title": "Valid", "body": "Text"},
                },
                {
                    "template": "article.json",
                    "variables": {"title": "Missing body"},
                },
            ],
        },
    )
    portal_calls = 0

    def handler(_: httpx.Request) -> httpx.Response:
        nonlocal portal_calls
        portal_calls += 1
        return httpx.Response(500)

    cfg = replace(
        settings(tmp_path),
        allow_write=True,
        site_id=20124,
        template_roots=(tmp_path,),
    )
    store = TemplateStore((tmp_path,), max_template_bytes=1024 * 1024, max_batch_items=10)
    async with InKnowledgeClient(cfg, transport=httpx.MockTransport(handler)) as api_client:
        monkeypatch.setattr(server_module, "_client", api_client)
        monkeypatch.setattr(server_module, "_template_store", store)
        async with Client(server_module.mcp) as mcp_client:
            result = await mcp_client.call_tool(
                "inknowledge_import_manifest", {"manifest": "batch.json"}
            )

    assert result.is_error is True
    assert portal_calls == 0


@pytest.mark.asyncio
async def test_copy_classification_crosses_content_types_and_verifies(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls: list[tuple[str, str]] = []
    target_reads = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal target_reads
        if request.url.path == "/o/oauth2/token":
            return httpx.Response(200, json={"access_token": "token", "expires_in": 600})
        calls.append((request.method, request.url.path))
        if request.url.path.endswith("/documents/1"):
            return httpx.Response(200, json={"id": 1, "taxonomyCategoryIds": [8, 9], "keywords": ["A"]})
        if request.method == "PATCH":
            assert json.loads(request.content) == {"taxonomyCategoryIds": [8, 9], "keywords": ["A"]}
            return httpx.Response(200, json={"id": 2})
        target_reads += 1
        values = {"id": 2, "taxonomyCategoryIds": [], "keywords": []}
        if target_reads > 1:
            values.update({"taxonomyCategoryIds": [9, 8], "keywords": ["A"]})
        return httpx.Response(200, json=values)

    cfg = replace(settings(tmp_path), allow_write=True)
    async with InKnowledgeClient(cfg, transport=httpx.MockTransport(handler)) as api_client:
        monkeypatch.setattr(server_module, "_client", api_client)
        monkeypatch.setattr(server_module, "_template_store", None)
        async with Client(server_module.mcp) as mcp_client:
            result = await mcp_client.call_tool(
                "inknowledge_copy_classification",
                {
                    "source_type": "document",
                    "source_id": 1,
                    "target_type": "structured_content",
                    "target_id": 2,
                },
            )

    assert result.is_error is False
    assert '"ok":true' in result.content[0].text.replace(" ", "")
    assert calls == [
        ("GET", "/o/headless-delivery/v1.0/documents/1"),
        ("GET", "/o/headless-delivery/v1.0/structured-contents/2"),
        ("PATCH", "/o/headless-delivery/v1.0/structured-contents/2"),
        ("GET", "/o/headless-delivery/v1.0/structured-contents/2"),
    ]
