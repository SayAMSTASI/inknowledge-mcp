from __future__ import annotations

import pytest
from mcp import Client

from inknowledge_mcp.server import mcp


@pytest.mark.asyncio
async def test_mcp_exposes_expected_tools() -> None:
    async with Client(mcp) as client:
        result = await client.list_tools()

    by_name = {tool.name: tool for tool in result.tools}
    assert set(by_name) == {
        "inknowledge_configuration_status",
        "inknowledge_get_journal_article",
        "inknowledge_create_structured_content_draft",
        "inknowledge_save_structured_content_draft",
        "inknowledge_check_connection",
        "inknowledge_search",
        "inknowledge_get_content",
        "inknowledge_search_with_content",
        "inknowledge_quick_answer",
        "inknowledge_quick_answer_by_intent",
        "inknowledge_download_document",
        "inknowledge_list_documents",
        "inknowledge_get_document",
        "inknowledge_upload_document",
        "inknowledge_update_document",
        "inknowledge_delete_document",
        "inknowledge_list_document_folders",
        "inknowledge_create_document_folder",
        "inknowledge_update_document_folder",
        "inknowledge_delete_document_folder",
        "inknowledge_list_content_structures",
        "inknowledge_get_content_structure",
        "inknowledge_list_structured_contents_by_structure",
        "inknowledge_list_structured_contents",
        "inknowledge_get_structured_content",
        "inknowledge_create_structured_content",
        "inknowledge_update_structured_content",
        "inknowledge_delete_structured_content",
        "inknowledge_list_structured_content_folders",
        "inknowledge_get_structured_content_folder",
        "inknowledge_create_structured_content_folder",
        "inknowledge_update_structured_content_folder",
        "inknowledge_delete_structured_content_folder",
        "inknowledge_list_comments",
        "inknowledge_get_comment",
        "inknowledge_create_comment",
        "inknowledge_update_comment",
        "inknowledge_delete_comment",
        "inknowledge_list_templates",
        "inknowledge_get_template",
        "inknowledge_render_template",
        "inknowledge_create_structured_content_from_template",
        "inknowledge_update_structured_content_from_template",
        "inknowledge_preview_import_manifest",
        "inknowledge_import_manifest",
        "inknowledge_render_structured_content",
        "inknowledge_copy_classification",
    }
    assert by_name["inknowledge_configuration_status"].annotations.read_only_hint is True
    assert by_name["inknowledge_search"].annotations.read_only_hint is True
    assert by_name["inknowledge_download_document"].annotations.read_only_hint is False
    assert by_name["inknowledge_upload_document"].annotations.destructive_hint is False
    assert by_name["inknowledge_update_document"].annotations.destructive_hint is True
    assert by_name["inknowledge_delete_document"].annotations.destructive_hint is True
    assert by_name["inknowledge_create_comment"].annotations.destructive_hint is False
    assert by_name["inknowledge_update_comment"].annotations.destructive_hint is True
    assert by_name["inknowledge_delete_comment"].annotations.destructive_hint is True
    assert by_name["inknowledge_render_template"].annotations.read_only_hint is True
    assert by_name["inknowledge_preview_import_manifest"].annotations.read_only_hint is True
    assert by_name["inknowledge_import_manifest"].annotations.destructive_hint is False
    assert by_name["inknowledge_copy_classification"].annotations.destructive_hint is True


@pytest.mark.asyncio
async def test_save_draft_tool_forwards_journal_version_id(monkeypatch):
    from unittest.mock import AsyncMock
    from inknowledge_mcp import server
    fake_client = AsyncMock()
    fake_client.save_structured_content_draft.return_value = {"id": "12", "status": 2}
    monkeypatch.setattr(server, "get_client", lambda: fake_client)
    async with Client(mcp) as client:
        result = await client.call_tool("inknowledge_save_structured_content_draft", {
            "structured_content_id": 10, "journal_version_id": 12,
        })
    assert not result.is_error
    fake_client.save_structured_content_draft.assert_awaited_once_with(
        10, content_xml=None, current_version=False, journal_version_id=12,
    )
