from __future__ import annotations

import json
import re
from copy import deepcopy
from pathlib import Path
from typing import Any, Mapping


class TemplateError(ValueError):
    """Raised when a local template or import manifest is invalid."""


_PLACEHOLDER = re.compile(r"{{\s*([A-Za-z_][A-Za-z0-9_.-]*)\s*}}")
_EXACT_PLACEHOLDER = re.compile(r"^{{\s*([A-Za-z_][A-Za-z0-9_.-]*)\s*}}$")


def _lookup(values: Mapping[str, Any], name: str) -> Any:
    current: Any = values
    for part in name.split("."):
        if not isinstance(current, Mapping) or part not in current:
            raise TemplateError(f"Missing template variable: {name}")
        current = current[part]
    return current


def _string_value(value: Any) -> str:
    if isinstance(value, str):
        return value
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return str(value)


def _render_node(node: Any, values: Mapping[str, Any]) -> Any:
    if isinstance(node, dict):
        return {key: _render_node(value, values) for key, value in node.items()}
    if isinstance(node, list):
        return [_render_node(value, values) for value in node]
    if not isinstance(node, str):
        return node
    exact = _EXACT_PLACEHOLDER.fullmatch(node)
    if exact:
        return deepcopy(_lookup(values, exact.group(1)))
    return _PLACEHOLDER.sub(lambda match: _string_value(_lookup(values, match.group(1))), node)


def _positive_ids(values: Any, *, field: str) -> list[int]:
    if not isinstance(values, list):
        raise TemplateError(f"{field} must be an array of positive integers")
    result: list[int] = []
    for value in values:
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise TemplateError(f"{field} must be an array of positive integers")
        if value not in result:
            result.append(value)
    return result


def _keywords(values: Any) -> list[str]:
    if not isinstance(values, list) or any(not isinstance(value, str) for value in values):
        raise TemplateError("keywords must be an array of strings")
    result: list[str] = []
    for value in values:
        normalized = value.strip()
        if normalized and normalized not in result:
            result.append(normalized)
    return result


def validate_structured_content_payload(payload: Mapping[str, Any]) -> dict[str, Any]:
    result = deepcopy(dict(payload))
    structure_id = result.get("contentStructureId")
    if isinstance(structure_id, bool) or not isinstance(structure_id, int) or structure_id <= 0:
        raise TemplateError("Rendered payload must contain a positive contentStructureId")
    title = result.get("title")
    localized_title = result.get("title_i18n")
    if not (isinstance(title, str) and title.strip()) and not (
        isinstance(localized_title, Mapping)
        and any(isinstance(value, str) and value.strip() for value in localized_title.values())
    ):
        raise TemplateError("Rendered payload must contain title or title_i18n")
    content_fields = result.get("contentFields")
    if not isinstance(content_fields, list):
        raise TemplateError("Rendered payload must contain a contentFields array")
    if "taxonomyCategoryIds" in result:
        result["taxonomyCategoryIds"] = _positive_ids(
            result["taxonomyCategoryIds"], field="taxonomyCategoryIds"
        )
    if "keywords" in result:
        result["keywords"] = _keywords(result["keywords"])
    return result


class TemplateStore:
    def __init__(
        self,
        roots: tuple[Path, ...],
        *,
        max_template_bytes: int,
        max_batch_items: int,
    ) -> None:
        self.roots = tuple(root.expanduser().resolve() for root in roots)
        self.max_template_bytes = max_template_bytes
        self.max_batch_items = max_batch_items

    def _resolve(self, name: str) -> Path:
        if not self.roots:
            raise TemplateError("Template access is disabled until INKNOWLEDGE_TEMPLATE_ROOTS is configured")
        requested = Path(name).expanduser()
        candidates = [requested.resolve()] if requested.is_absolute() else [
            (root / requested).resolve() for root in self.roots
        ]
        for candidate in candidates:
            if candidate.suffix.lower() != ".json":
                continue
            if not any(candidate.is_relative_to(root) for root in self.roots):
                continue
            if candidate.is_file():
                if candidate.stat().st_size > self.max_template_bytes:
                    raise TemplateError(
                        f"Template exceeds INKNOWLEDGE_MAX_TEMPLATE_BYTES ({self.max_template_bytes})"
                    )
                return candidate
        raise TemplateError("Template was not found inside INKNOWLEDGE_TEMPLATE_ROOTS")

    def _load_json(self, name: str) -> tuple[Path, dict[str, Any]]:
        path = self._resolve(name)
        try:
            value = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise TemplateError(f"Template is not valid UTF-8 JSON: {path.name}") from exc
        if not isinstance(value, dict):
            raise TemplateError("Template root must be a JSON object")
        return path, value

    def list_templates(self) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        seen: set[Path] = set()
        for root in self.roots:
            if not root.is_dir():
                continue
            for path in sorted(root.rglob("*.json")):
                resolved = path.resolve()
                if resolved in seen or not resolved.is_relative_to(root):
                    continue
                seen.add(resolved)
                relative_name = str(resolved.relative_to(root))
                try:
                    _, value = self._load_json(str(resolved))
                    items.append(
                        {
                            "name": relative_name,
                            "kind": value.get("kind"),
                            "templateName": value.get("name"),
                            "description": value.get("description"),
                            "schemaVersion": value.get("schemaVersion"),
                            "valid": True,
                        }
                    )
                except TemplateError as exc:
                    items.append({"name": relative_name, "valid": False, "error": str(exc)})
        return items

    def get_template(self, name: str) -> dict[str, Any]:
        path, value = self._load_json(name)
        return {"source": str(path), "template": value}

    def render(
        self,
        name: str,
        variables: Mapping[str, Any] | None = None,
        *,
        payload_overrides: Mapping[str, Any] | None = None,
        taxonomy_category_ids: list[int] | None = None,
        keywords: list[str] | None = None,
        title: str | None = None,
        description: str | None = None,
    ) -> dict[str, Any]:
        path, template = self._load_json(name)
        if template.get("schemaVersion") != 1 or template.get("kind") != "structured-content-template":
            raise TemplateError("Expected schemaVersion=1 and kind=structured-content-template")
        payload = template.get("payload")
        if not isinstance(payload, Mapping):
            raise TemplateError("Template payload must be a JSON object")
        defaults = template.get("defaults", {})
        if not isinstance(defaults, Mapping):
            raise TemplateError("Template defaults must be a JSON object")
        values = {**dict(defaults), **dict(variables or {})}
        required = template.get("requiredVariables", [])
        if not isinstance(required, list) or any(not isinstance(value, str) for value in required):
            raise TemplateError("requiredVariables must be an array of strings")
        for variable in required:
            _lookup(values, variable)
        rendered = _render_node(payload, values)
        if payload_overrides is not None:
            rendered.update(deepcopy(dict(payload_overrides)))
        if taxonomy_category_ids is not None:
            rendered["taxonomyCategoryIds"] = _positive_ids(
                taxonomy_category_ids, field="taxonomyCategoryIds"
            )
        if keywords is not None:
            rendered["keywords"] = _keywords(keywords)
        if title is not None:
            rendered["title"] = title
        if description is not None:
            rendered["description"] = description
        return {
            "source": str(path),
            "templateName": template.get("name") or path.stem,
            "payload": validate_structured_content_payload(rendered),
        }

    def plan_manifest(self, name: str, *, default_site_id: int | None = None) -> dict[str, Any]:
        path, manifest = self._load_json(name)
        if manifest.get("schemaVersion") != 1 or manifest.get("kind") != "structured-content-manifest":
            raise TemplateError("Expected schemaVersion=1 and kind=structured-content-manifest")
        items = manifest.get("items")
        if not isinstance(items, list) or not items:
            raise TemplateError("Manifest items must be a non-empty array")
        if len(items) > self.max_batch_items:
            raise TemplateError(
                f"Manifest exceeds INKNOWLEDGE_MAX_BATCH_ITEMS ({self.max_batch_items})"
            )
        planned: list[dict[str, Any]] = []
        for index, item in enumerate(items, start=1):
            if not isinstance(item, Mapping):
                raise TemplateError(f"Manifest item {index} must be an object")
            template_name = item.get("template")
            if not isinstance(template_name, str) or not template_name.strip():
                raise TemplateError(f"Manifest item {index} has no template")
            folder_id = item.get("folderId")
            site_id = item.get("siteId") if folder_id is None else None
            if site_id is None and folder_id is None:
                site_id = default_site_id
            for field_name, value in (("siteId", site_id), ("folderId", folder_id)):
                if value is not None and (
                    isinstance(value, bool) or not isinstance(value, int) or value <= 0
                ):
                    raise TemplateError(f"Manifest item {index} {field_name} must be a positive integer")
            if (site_id is None) == (folder_id is None):
                raise TemplateError(f"Manifest item {index} must specify exactly one of siteId or folderId")
            variables = item.get("variables", {})
            overrides = item.get("payloadOverrides", {})
            if not isinstance(variables, Mapping) or not isinstance(overrides, Mapping):
                raise TemplateError(f"Manifest item {index} variables and payloadOverrides must be objects")
            rendered = self.render(
                template_name,
                variables,
                payload_overrides=overrides,
                taxonomy_category_ids=item.get("taxonomyCategoryIds"),
                keywords=item.get("keywords"),
                title=item.get("title"),
                description=item.get("description"),
            )
            planned.append(
                {
                    "index": index,
                    "template": template_name,
                    "siteId": site_id,
                    "folderId": folder_id,
                    "payload": rendered["payload"],
                }
            )
        return {"source": str(path), "count": len(planned), "items": planned}
