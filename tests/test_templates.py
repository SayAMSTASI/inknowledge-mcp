from __future__ import annotations

import json
from pathlib import Path

import pytest

from inknowledge_mcp.templates import TemplateError, TemplateStore


def write_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


def store(root: Path, *, max_batch_items: int = 100) -> TemplateStore:
    return TemplateStore(
        (root,), max_template_bytes=1024 * 1024, max_batch_items=max_batch_items
    )


def article_template() -> dict:
    return {
        "schemaVersion": 1,
        "kind": "structured-content-template",
        "name": "Article",
        "requiredVariables": ["title", "body", "author.name"],
        "defaults": {"prefix": "Инструкция"},
        "payload": {
            "contentStructureId": 55,
            "title": "{{ prefix }}: {{ title }}",
            "contentFields": [
                {"name": "body", "contentFieldValue": {"data": "{{ body }}"}},
                {"name": "author", "contentFieldValue": {"data": "{{ author.name }}"}},
                {"name": "rows", "contentFieldValue": {"data": "{{ rows }}"}},
            ],
            "taxonomyCategoryIds": [1],
            "keywords": ["base"],
        },
    }


def test_render_template_preserves_types_and_applies_categories(tmp_path: Path) -> None:
    write_json(tmp_path / "article.json", article_template())

    result = store(tmp_path).render(
        "article.json",
        {
            "title": "Экспорт",
            "body": "Текст",
            "author": {"name": "Анна"},
            "rows": [1, 2],
        },
        taxonomy_category_ids=[9, 9, 10],
        keywords=[" Excel ", "Excel", ""],
    )

    payload = result["payload"]
    assert payload["title"] == "Инструкция: Экспорт"
    assert payload["contentFields"][2]["contentFieldValue"]["data"] == [1, 2]
    assert payload["taxonomyCategoryIds"] == [9, 10]
    assert payload["keywords"] == ["Excel"]


def test_template_rejects_missing_variable_and_path_escape(tmp_path: Path) -> None:
    write_json(tmp_path / "article.json", article_template())
    outside = tmp_path.parent / "outside.json"
    write_json(outside, article_template())

    with pytest.raises(TemplateError, match="Missing template variable"):
        store(tmp_path).render("article.json", {"title": "X", "body": "Y"})
    with pytest.raises(TemplateError, match="not found inside"):
        store(tmp_path).get_template(str(outside))


def test_manifest_is_fully_planned_with_categories_before_writes(tmp_path: Path) -> None:
    write_json(tmp_path / "article.json", article_template())
    write_json(
        tmp_path / "batch.json",
        {
            "schemaVersion": 1,
            "kind": "structured-content-manifest",
            "items": [
                {
                    "template": "article.json",
                    "variables": {
                        "title": "One",
                        "body": "Body",
                        "author": {"name": "A"},
                        "rows": [],
                    },
                    "taxonomyCategoryIds": [100, 200],
                },
                {
                    "template": "article.json",
                    "folderId": 88,
                    "variables": {
                        "title": "Two",
                        "body": "Body",
                        "author": {"name": "B"},
                        "rows": [],
                    },
                    "payloadOverrides": {"viewableBy": "Members"},
                },
            ],
        },
    )

    plan = store(tmp_path).plan_manifest("batch.json", default_site_id=20124)

    assert plan["count"] == 2
    assert plan["items"][0]["siteId"] == 20124
    assert plan["items"][0]["payload"]["taxonomyCategoryIds"] == [100, 200]
    assert plan["items"][1]["siteId"] is None
    assert plan["items"][1]["folderId"] == 88
    assert plan["items"][1]["payload"]["viewableBy"] == "Members"


def test_manifest_limit_and_category_validation(tmp_path: Path) -> None:
    template = article_template()
    template["payload"]["taxonomyCategoryIds"] = [0]
    write_json(tmp_path / "article.json", template)

    with pytest.raises(TemplateError, match="positive integers"):
        store(tmp_path).render(
            "article.json",
            {"title": "X", "body": "Y", "author": {"name": "A"}, "rows": []},
        )

    write_json(
        tmp_path / "batch.json",
        {
            "schemaVersion": 1,
            "kind": "structured-content-manifest",
            "items": [{"template": "article.json"}, {"template": "article.json"}],
        },
    )
    with pytest.raises(TemplateError, match="MAX_BATCH_ITEMS"):
        store(tmp_path, max_batch_items=1).plan_manifest("batch.json", default_site_id=1)
