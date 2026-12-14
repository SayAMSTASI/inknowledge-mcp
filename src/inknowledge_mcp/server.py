from __future__ import annotations

from typing import Annotated, Any

from mcp.server import MCPServer
from mcp.types import ToolAnnotations
from pydantic import Field

from .client import InKnowledgeClient, InKnowledgeError
from .config import Settings, configuration_status
from .templates import TemplateStore


INSTRUCTIONS = (
    "Use this server to read and, when explicitly enabled, update the configured InKnowledge knowledge base. "
    "Resolve site, folder, document, structure, content, and comment IDs with list/get tools before writes. "
    "Never invent IDs. Read access follows the configured OAuth service user or personal portal account. Portal writes require INKNOWLEDGE_ALLOW_WRITE=true; "
    "deletes additionally require INKNOWLEDGE_ALLOW_DELETE=true. Upload only files inside INKNOWLEDGE_UPLOAD_ROOTS. "
    "Read templates and manifests only from INKNOWLEDGE_TEMPLATE_ROOTS; preview a manifest before importing it."
)

mcp = MCPServer("InKnowledge", version="0.8.2", instructions=INSTRUCTIONS)

READ_ONLY = ToolAnnotations(read_only_hint=True, open_world_hint=False)
DOWNLOAD = ToolAnnotations(
    read_only_hint=False,
    destructive_hint=False,
    idempotent_hint=True,
    open_world_hint=False,
)
CREATE_WRITE = ToolAnnotations(
    read_only_hint=False,
    destructive_hint=False,
    idempotent_hint=False,
    open_world_hint=False,
)
UPDATE_WRITE = ToolAnnotations(
    read_only_hint=False,
    destructive_hint=True,
    idempotent_hint=True,
    open_world_hint=False,
)
DELETE_WRITE = ToolAnnotations(
    read_only_hint=False,
    destructive_hint=True,
    idempotent_hint=True,
    open_world_hint=False,
)

_client: InKnowledgeClient | None = None
_template_store: TemplateStore | None = None


def get_client() -> InKnowledgeClient:
    global _client
    if _client is None:
        _client = InKnowledgeClient(Settings.from_env())
    return _client


def get_template_store() -> TemplateStore:
    global _template_store
    if _template_store is None:
        settings = get_client().settings
        _template_store = TemplateStore(
            settings.template_roots,
            max_template_bytes=settings.max_template_bytes,
            max_batch_items=settings.max_batch_items,
        )
    return _template_store


def _lang(client: InKnowledgeClient, language_id: str | None) -> str:
    return language_id or client.settings.language_id


def _site(client: InKnowledgeClient, site_id: int | None, nested_id: int | None = None) -> int | None:
    if nested_id is not None:
        return site_id
    return site_id or client.settings.site_id


def _page_params(
    page: int,
    page_size: int,
    search: str | None,
    filter_expression: str | None,
    sort: str | None,
) -> dict[str, Any]:
    return {
        "page": page,
        "pageSize": page_size,
        "search": search,
        "filter": filter_expression,
        "sort": sort,
    }


def _document_metadata(
    metadata: dict[str, Any] | None,
    title: str | None,
    description: str | None,
    keywords: list[str] | None,
    taxonomy_category_ids: list[int] | None,
) -> dict[str, Any]:
    result = dict(metadata or {})
    for key, value in (
        ("title", title),
        ("description", description),
        ("keywords", keywords),
        ("taxonomyCategoryIds", taxonomy_category_ids),
    ):
        if value is not None:
            result[key] = value
    return result


def _verify_structured_content_payload(
    expected: dict[str, Any], actual: dict[str, Any] | list[Any]
) -> dict[str, Any]:
    if not isinstance(actual, dict):
        return {"ok": False, "checkedFields": [], "mismatches": ["readBack is not an object"]}
    checked: list[str] = []
    mismatches: list[str] = []
    for field in ("contentStructureId", "title", "description"):
        if field in expected:
            checked.append(field)
            if actual.get(field) != expected[field]:
                mismatches.append(field)
    for field in ("taxonomyCategoryIds", "keywords"):
        if field in expected:
            checked.append(field)
            expected_values = expected[field]
            actual_values = actual.get(field)
            if not isinstance(actual_values, list) or set(actual_values) != set(expected_values):
                mismatches.append(field)
    return {"ok": not mismatches, "checkedFields": checked, "mismatches": mismatches}


def _classification_type(value: str) -> str:
    normalized = value.strip().lower().replace("-", "_")
    if normalized not in {"document", "structured_content"}:
        raise ValueError("content type must be document or structured_content")
    return normalized


def _material_summary(value: dict[str, Any] | list[Any]) -> dict[str, Any] | list[Any]:
    if not isinstance(value, dict):
        return value
    keys = (
        "id",
        "title",
        "contentStructureId",
        "taxonomyCategoryIds",
        "keywords",
        "dateCreated",
        "dateModified",
        "friendlyUrlPath",
        "contentUrl",
    )
    return {key: value[key] for key in keys if key in value}


@mcp.tool(title="Проверить настройку авторизации InKnowledge", annotations=READ_ONLY)
async def inknowledge_configuration_status() -> dict[str, object]:
    """Показать готовность OAuth без чтения или раскрытия значений секретов."""
    return configuration_status()


@mcp.tool(title="Проверить подключение к InKnowledge", annotations=READ_ONLY)
async def inknowledge_check_connection() -> dict[str, Any]:
    """Проверить OAuth и выполнить минимальный поиск без раскрытия учетных данных."""
    return await get_client().check_connection()


@mcp.tool(title="Найти материалы в InKnowledge", annotations=READ_ONLY)
async def inknowledge_search(
    query: Annotated[str | None, Field(description="Поисковая фраза.")] = None,
    group_ids: Annotated[list[int] | None, Field(description="ID пространств; по умолчанию берутся из настройки сервера.")] = None,
    intents: Annotated[list[str] | None, Field(description="Названия категорий/интентов.")] = None,
    tags: Annotated[list[str] | None, Field(description="Теги.")] = None,
    category_ids: Annotated[list[int] | None, Field(description="ID категорий.")] = None,
    content_type_ids: Annotated[list[int] | None, Field(description="ID верхнеуровневых типов контента.")] = None,
    structure_type_ids: Annotated[list[int] | None, Field(description="ID структур контента.")] = None,
    field_queries: Annotated[list[str] | None, Field(description="Фильтры вида имя_поля=значение с поддержкой операторов API.")] = None,
    offset: Annotated[int, Field(ge=0, description="С какого результата начать.")] = 0,
    size: Annotated[int, Field(ge=1, le=100, description="Количество результатов.")] = 10,
    language_id: Annotated[str | None, Field(description="Локаль, например ru_RU.")] = None,
    highlight: bool = False,
    fuzziness: bool = False,
) -> dict[str, Any] | list[Any]:
    """Найти релевантные материалы и вернуть заголовки, сниппеты, категории и ссылки."""
    client = get_client()
    return await client.search(
        groupIds=client.effective_groups(group_ids),
        q=query,
        qByField=field_queries,
        contentTypeIds=content_type_ids,
        contentStructureTypeIds=structure_type_ids,
        intents=intents,
        categoryIds=category_ids,
        tags=tags,
        **{"from": offset},
        size=size,
        snippetsFragmentsCount=1,
        snippetsFragmentsSize=300,
        languageId=_lang(client, language_id),
        highlight=highlight,
        fuzziness=fuzziness,
    )


@mcp.tool(title="Получить материал InKnowledge", annotations=READ_ONLY)
async def inknowledge_get_content(
    content_id: Annotated[int, Field(gt=0, description="ID материала (entryClassPK).")],
    content_type_id: Annotated[int, Field(gt=0, description="ID верхнеуровневого типа материала.")],
    language_id: Annotated[str | None, Field(description="Локаль, например ru_RU.")] = None,
    strip_html: Annotated[bool, Field(description="Удалить HTML-разметку из текстовых полей.")] = True,
) -> dict[str, Any] | list[Any]:
    """Получить полное содержимое одного материала по ID и типу из результата поиска."""
    client = get_client()
    return await client.get_content(
        id=content_id,
        contentTypeId=content_type_id,
        languageId=_lang(client, language_id),
        stripHtml=strip_html,
    )


@mcp.tool(title="Найти материалы вместе с содержимым", annotations=READ_ONLY)
async def inknowledge_search_with_content(
    query: Annotated[str | None, Field(description="Поисковая фраза.")] = None,
    group_ids: Annotated[list[int] | None, Field(description="ID пространств; по умолчанию берутся из настройки сервера.")] = None,
    required_fields: Annotated[list[str] | None, Field(description="Имена структурных атрибутов, которые должны войти в ответ.")] = None,
    intents: Annotated[list[str] | None, Field(description="Названия категорий/интентов.")] = None,
    tags: Annotated[list[str] | None, Field(description="Теги.")] = None,
    content_type_ids: Annotated[list[int] | None, Field(description="ID верхнеуровневых типов контента.")] = None,
    structure_type_ids: Annotated[list[int] | None, Field(description="ID структур контента.")] = None,
    limit: Annotated[int, Field(ge=1, le=50, description="Число наиболее релевантных материалов.")] = 10,
    language_id: Annotated[str | None, Field(description="Локаль, например ru_RU.")] = None,
    strip_html: bool = True,
    fuzziness: bool = False,
) -> dict[str, Any] | list[Any]:
    """Найти материалы и сразу вернуть их содержимое; используйте небольшой limit."""
    client = get_client()
    return await client.search_with_content(
        groupIds=client.effective_groups(group_ids),
        q=query,
        contentTypesIds=content_type_ids,
        contentStructureTypeIds=structure_type_ids,
        requiredFields=required_fields,
        intents=intents,
        tags=tags,
        limit=limit,
        languageId=_lang(client, language_id),
        stripHtml=strip_html,
        fuzziness=fuzziness,
    )


@mcp.tool(title="Получить быстрый ответ", annotations=READ_ONLY)
async def inknowledge_quick_answer(
    query: Annotated[str, Field(min_length=1, description="Вопрос пользователя в свободной форме.")],
    group_ids: Annotated[list[int] | None, Field(description="ID пространств; по умолчанию берутся из настройки сервера.")] = None,
    language_id: Annotated[str | None, Field(description="Локаль, например ru_RU.")] = None,
) -> dict[str, Any] | list[Any]:
    """Найти готовый ответ типа Quick answer с учетом опечаток и морфологии."""
    client = get_client()
    return await client.quick_answer(
        groupIds=client.effective_groups(group_ids),
        q=query,
        languageId=_lang(client, language_id),
    )


@mcp.tool(title="Получить быстрый ответ по интенту", annotations=READ_ONLY)
async def inknowledge_quick_answer_by_intent(
    intent: Annotated[str, Field(min_length=1, description="Точное название категории/интента.")],
    group_ids: Annotated[list[int] | None, Field(description="ID пространств; по умолчанию берутся из настройки сервера.")] = None,
    language_id: Annotated[str | None, Field(description="Локаль, например ru_RU.")] = None,
) -> dict[str, Any] | list[Any]:
    """Получить готовый Quick answer по точному интенту."""
    client = get_client()
    return await client.quick_answer_by_intent(
        intent,
        groupIds=client.effective_groups(group_ids),
        languageId=_lang(client, language_id),
    )


@mcp.tool(title="Скачать документ InKnowledge", annotations=DOWNLOAD)
async def inknowledge_download_document(
    content_id: Annotated[int, Field(gt=0, description="ID документа (entryClassPK).")],
    content_type_id: Annotated[int, Field(gt=0, description="ID верхнеуровневого типа документа.")],
    filename: Annotated[str | None, Field(description="Необязательное безопасное имя локального файла.")] = None,
) -> dict[str, Any]:
    """Скачать документ в INKNOWLEDGE_DOWNLOAD_DIR и вернуть путь, размер и SHA-256."""
    return await get_client().download_document(
        content_id=content_id,
        content_type_id=content_type_id,
        filename=filename,
    )


@mcp.tool(title="Список файлов InKnowledge", annotations=READ_ONLY)
async def inknowledge_list_documents(
    site_id: Annotated[int | None, Field(gt=0, description="ID сайта/пространства; укажите его либо folder_id.")] = None,
    folder_id: Annotated[int | None, Field(gt=0, description="ID папки документов; укажите его либо site_id.")] = None,
    page: Annotated[int, Field(ge=1)] = 1,
    page_size: Annotated[int, Field(ge=1, le=100)] = 20,
    search: str | None = None,
    filter_expression: str | None = None,
    sort: str | None = None,
) -> dict[str, Any] | list[Any]:
    """Получить файлы сайта или папки через Headless Delivery API."""
    client = get_client()
    return await client.list_documents(
        site_id=_site(client, site_id, folder_id),
        folder_id=folder_id,
        **_page_params(page, page_size, search, filter_expression, sort),
    )


@mcp.tool(title="Получить карточку файла InKnowledge", annotations=READ_ONLY)
async def inknowledge_get_document(
    document_id: Annotated[int, Field(gt=0, description="Headless ID документа.")],
) -> dict[str, Any] | list[Any]:
    """Получить метаданные документа, необходимые перед заменой или удалением."""
    return await get_client().get_document(document_id)


@mcp.tool(title="Загрузить файл в InKnowledge", annotations=CREATE_WRITE)
async def inknowledge_upload_document(
    local_path: Annotated[str, Field(min_length=1, description="Абсолютный путь внутри INKNOWLEDGE_UPLOAD_ROOTS.")],
    site_id: Annotated[int | None, Field(gt=0, description="ID сайта; укажите его либо folder_id.")] = None,
    folder_id: Annotated[int | None, Field(gt=0, description="ID папки; укажите его либо site_id.")] = None,
    title: str | None = None,
    description: str | None = None,
    keywords: list[str] | None = None,
    taxonomy_category_ids: list[int] | None = None,
    metadata: Annotated[dict[str, Any] | None, Field(description="Дополнительные поля Document из OpenAPI.")] = None,
) -> dict[str, Any] | list[Any]:
    """Создать документ из локального файла; запись должна быть явно включена в настройках."""
    client = get_client()
    return await client.upload_document(
        local_path=local_path,
        site_id=_site(client, site_id, folder_id),
        folder_id=folder_id,
        metadata=_document_metadata(metadata, title, description, keywords, taxonomy_category_ids),
    )


@mcp.tool(title="Изменить файл InKnowledge", annotations=UPDATE_WRITE)
async def inknowledge_update_document(
    document_id: Annotated[int, Field(gt=0, description="Headless ID документа.")],
    local_path: Annotated[str | None, Field(description="Новая версия файла внутри INKNOWLEDGE_UPLOAD_ROOTS.")] = None,
    title: str | None = None,
    description: str | None = None,
    keywords: list[str] | None = None,
    taxonomy_category_ids: list[int] | None = None,
    metadata: Annotated[dict[str, Any] | None, Field(description="Дополнительные изменяемые поля Document.")] = None,
) -> dict[str, Any] | list[Any]:
    """Частично обновить метаданные и/или заменить бинарное содержимое документа."""
    payload = _document_metadata(metadata, title, description, keywords, taxonomy_category_ids)
    return await get_client().update_document(document_id=document_id, local_path=local_path, metadata=payload or None)


@mcp.tool(title="Удалить файл InKnowledge", annotations=DELETE_WRITE)
async def inknowledge_delete_document(
    document_id: Annotated[int, Field(gt=0, description="Headless ID документа, предварительно проверенный get-инструментом.")],
) -> dict[str, Any] | list[Any]:
    """Удалить документ; требуется отдельный флаг INKNOWLEDGE_ALLOW_DELETE=true."""
    return await get_client().delete_document(document_id)


@mcp.tool(title="Список папок документов InKnowledge", annotations=READ_ONLY)
async def inknowledge_list_document_folders(
    site_id: Annotated[int | None, Field(gt=0, description="ID сайта; укажите его либо parent_folder_id.")] = None,
    parent_folder_id: Annotated[int | None, Field(gt=0, description="ID родительской папки; укажите его либо site_id.")] = None,
    page: Annotated[int, Field(ge=1)] = 1,
    page_size: Annotated[int, Field(ge=1, le=100)] = 20,
    search: str | None = None,
    filter_expression: str | None = None,
    sort: str | None = None,
) -> dict[str, Any] | list[Any]:
    """Получить корневые или дочерние папки документов."""
    client = get_client()
    return await client.list_document_folders(
        site_id=_site(client, site_id, parent_folder_id),
        parent_folder_id=parent_folder_id,
        **_page_params(page, page_size, search, filter_expression, sort),
    )


@mcp.tool(title="Создать папку документов InKnowledge", annotations=CREATE_WRITE)
async def inknowledge_create_document_folder(
    name: Annotated[str, Field(min_length=1)],
    site_id: Annotated[int | None, Field(gt=0, description="ID сайта; укажите его либо parent_folder_id.")] = None,
    parent_folder_id: Annotated[int | None, Field(gt=0, description="ID родительской папки; укажите его либо site_id.")] = None,
    description: str | None = None,
    viewable_by: Annotated[str | None, Field(description="Например Anyone или Members.")] = None,
) -> dict[str, Any] | list[Any]:
    """Создать корневую или вложенную папку документов."""
    payload = {"name": name, **({"description": description} if description is not None else {})}
    if viewable_by is not None:
        payload["viewableBy"] = viewable_by
    client = get_client()
    return await client.create_document_folder(
        payload=payload, site_id=_site(client, site_id, parent_folder_id), parent_folder_id=parent_folder_id
    )


@mcp.tool(title="Изменить папку документов InKnowledge", annotations=UPDATE_WRITE)
async def inknowledge_update_document_folder(
    document_folder_id: Annotated[int, Field(gt=0)],
    name: str | None = None,
    description: str | None = None,
    viewable_by: str | None = None,
) -> dict[str, Any] | list[Any]:
    """Частично изменить имя, описание или видимость папки."""
    payload = {key: value for key, value in (("name", name), ("description", description), ("viewableBy", viewable_by)) if value is not None}
    if not payload:
        raise ValueError("Provide name, description, or viewable_by")
    return await get_client().update_document_folder(document_folder_id, payload)


@mcp.tool(title="Удалить папку документов InKnowledge", annotations=DELETE_WRITE)
async def inknowledge_delete_document_folder(
    document_folder_id: Annotated[int, Field(gt=0)],
) -> dict[str, Any] | list[Any]:
    """Удалить папку документов; требуется INKNOWLEDGE_ALLOW_DELETE=true."""
    return await get_client().delete_document_folder(document_folder_id)


@mcp.tool(title="Список структур контента InKnowledge", annotations=READ_ONLY)
async def inknowledge_list_content_structures(
    site_id: Annotated[int | None, Field(gt=0, description="По умолчанию INKNOWLEDGE_SITE_ID.")] = None,
    page: Annotated[int, Field(ge=1)] = 1,
    page_size: Annotated[int, Field(ge=1, le=100)] = 20,
    search: str | None = None,
) -> dict[str, Any] | list[Any]:
    """Получить структуры и имена полей перед созданием или изменением статьи."""
    client = get_client()
    effective_site_id = _site(client, site_id)
    if effective_site_id is None:
        raise ValueError("Provide site_id or configure INKNOWLEDGE_SITE_ID")
    return await client.list_content_structures(effective_site_id, page=page, pageSize=page_size, search=search)


@mcp.tool(title="Получить структуру контента InKnowledge", annotations=READ_ONLY)
async def inknowledge_get_content_structure(
    content_structure_id: Annotated[int, Field(gt=0)],
) -> dict[str, Any] | list[Any]:
    """Получить точные имена и типы полей структуры перед настройкой шаблона."""
    return await get_client().get_content_structure(content_structure_id)


@mcp.tool(title="Материалы выбранной структуры InKnowledge", annotations=READ_ONLY)
async def inknowledge_list_structured_contents_by_structure(
    content_structure_id: Annotated[int, Field(gt=0)],
    page: Annotated[int, Field(ge=1)] = 1,
    page_size: Annotated[int, Field(ge=1, le=100)] = 20,
    search: str | None = None,
    filter_expression: str | None = None,
    sort: str | None = None,
) -> dict[str, Any] | list[Any]:
    """Найти материалы-образцы, использующие конкретную структуру."""
    return await get_client().list_structured_contents_by_structure(
        content_structure_id,
        **_page_params(page, page_size, search, filter_expression, sort),
    )


@mcp.tool(title="Список структурированных материалов InKnowledge", annotations=READ_ONLY)
async def inknowledge_list_structured_contents(
    site_id: Annotated[int | None, Field(gt=0, description="ID сайта; укажите его либо folder_id.")] = None,
    folder_id: Annotated[int | None, Field(gt=0, description="ID папки контента; укажите его либо site_id.")] = None,
    page: Annotated[int, Field(ge=1)] = 1,
    page_size: Annotated[int, Field(ge=1, le=100)] = 20,
    search: str | None = None,
    filter_expression: str | None = None,
    sort: str | None = None,
) -> dict[str, Any] | list[Any]:
    """Найти статьи и другой структурированный контент через Headless Delivery."""
    client = get_client()
    return await client.list_structured_contents(
        site_id=_site(client, site_id, folder_id),
        folder_id=folder_id,
        **_page_params(page, page_size, search, filter_expression, sort),
    )


@mcp.tool(title="Получить структурированный материал InKnowledge", annotations=READ_ONLY)
async def inknowledge_get_structured_content(
    structured_content_id: Annotated[int, Field(gt=0)],
) -> dict[str, Any] | list[Any]:
    """Получить текущую структуру и значения полей материала перед обновлением."""
    return await get_client().get_structured_content(structured_content_id)


@mcp.tool(title="Создать структурированный материал InKnowledge", annotations=CREATE_WRITE)
async def inknowledge_create_structured_content(
    payload: Annotated[dict[str, Any], Field(description="Объект StructuredContent из OpenAPI: title, contentStructureId, contentFields и т.д.")],
    site_id: Annotated[int | None, Field(gt=0, description="ID сайта; укажите его либо folder_id.")] = None,
    folder_id: Annotated[int | None, Field(gt=0, description="ID папки статей; укажите его либо site_id.")] = None,
) -> dict[str, Any] | list[Any]:
    """Создать статью по выбранной структуре в корне сайта или папке."""
    client = get_client()
    return await client.create_structured_content(
        payload=payload,
        site_id=_site(client, site_id, folder_id),
        folder_id=folder_id,
    )


@mcp.tool(title="Изменить структурированный материал InKnowledge", annotations=UPDATE_WRITE)
async def inknowledge_update_structured_content(
    structured_content_id: Annotated[int, Field(gt=0)],
    payload: Annotated[dict[str, Any], Field(description="Только изменяемые поля StructuredContent.")],
) -> dict[str, Any] | list[Any]:
    """Частично обновить статью или другой структурированный материал."""
    return await get_client().update_structured_content(structured_content_id, payload)


@mcp.tool(title="Прочитать XML и статус статьи InKnowledge", annotations=READ_ONLY)
async def inknowledge_get_journal_article(
    structured_content_id: Annotated[int, Field(gt=0)],
    journal_version_id: Annotated[int | None, Field(gt=0)] = None,
) -> dict[str, Any]:
    """Прочитать последнюю версию статьи: XML, статус, номер версии. Требуется доступ Journal API."""
    return await get_client().get_journal_article(structured_content_id, journal_version_id=journal_version_id)


@mcp.tool(title="Создать статью черновиком InKnowledge", annotations=CREATE_WRITE)
async def inknowledge_create_structured_content_draft(
    site_id: Annotated[int, Field(gt=0)],
    content_structure_id: Annotated[int, Field(gt=0)],
    title: Annotated[str, Field(min_length=1)],
    content_xml: Annotated[str, Field(description="Journal XML по выбранной структуре, корневой элемент root; HTML внутри dynamic-content.")],
    folder_id: Annotated[int, Field(ge=0)] = 0,
    description: str = "",
) -> dict[str, Any]:
    """Создать сразу черновик без промежуточной публикации. Проверить статус повторным чтением."""
    return await get_client().create_structured_content_draft(
        site_id=site_id, content_structure_id=content_structure_id, title=title,
        content_xml=content_xml, folder_id=folder_id, description=description,
    )


@mcp.tool(title="Сохранить существующую статью черновиком InKnowledge", annotations=ToolAnnotations(
    read_only_hint=False, destructive_hint=True, idempotent_hint=False, open_world_hint=False,
))
async def inknowledge_save_structured_content_draft(
    structured_content_id: Annotated[int, Field(gt=0)],
    content_xml: Annotated[str | None, Field(description="Новый Journal XML; без него сохранить существующее содержимое.")] = None,
    current_version: Annotated[bool, Field(description="true: перевести текущую последнюю версию в черновик (влияет на публикацию), без правки XML. false: сохранить редакцию черновиком; прежняя опубликованная версия может остаться доступна.")] = False,
    journal_version_id: Annotated[int | None, Field(gt=0, description="Journal ID версии для статьи, недоступной в Headless; принадлежность статье проверяется.")] = None,
) -> dict[str, Any]:
    """Работает и для ранее созданных/опубликованных статей. Старый ID разрешается в последнюю версию. Возвращает readback со status=2. Требуется Journal API."""
    return await get_client().save_structured_content_draft(
        structured_content_id, content_xml=content_xml, current_version=current_version, journal_version_id=journal_version_id,
    )


@mcp.tool(title="Удалить структурированный материал InKnowledge", annotations=DELETE_WRITE)
async def inknowledge_delete_structured_content(
    structured_content_id: Annotated[int, Field(gt=0)],
) -> dict[str, Any] | list[Any]:
    """Удалить статью или другой материал; требуется INKNOWLEDGE_ALLOW_DELETE=true."""
    return await get_client().delete_structured_content(structured_content_id)


@mcp.tool(title="Список папок статей InKnowledge", annotations=READ_ONLY)
async def inknowledge_list_structured_content_folders(
    site_id: Annotated[int | None, Field(gt=0, description="ID сайта; укажите его либо parent_folder_id.")] = None,
    parent_folder_id: Annotated[int | None, Field(gt=0, description="ID родительской папки; укажите его либо site_id.")] = None,
    page: Annotated[int, Field(ge=1)] = 1,
    page_size: Annotated[int, Field(ge=1, le=100)] = 20,
    search: str | None = None,
    filter_expression: str | None = None,
    sort: str | None = None,
) -> dict[str, Any] | list[Any]:
    """Получить корневые или дочерние папки структурированного контента."""
    client = get_client()
    return await client.list_structured_content_folders(
        site_id=_site(client, site_id, parent_folder_id),
        parent_folder_id=parent_folder_id,
        **_page_params(page, page_size, search, filter_expression, sort),
    )


@mcp.tool(title="Получить папку статей InKnowledge", annotations=READ_ONLY)
async def inknowledge_get_structured_content_folder(
    folder_id: Annotated[int, Field(gt=0)],
) -> dict[str, Any] | list[Any]:
    """Получить карточку папки статей перед изменением или удалением."""
    return await get_client().get_structured_content_folder(folder_id)


@mcp.tool(title="Создать папку статей InKnowledge", annotations=CREATE_WRITE)
async def inknowledge_create_structured_content_folder(
    name: Annotated[str, Field(min_length=1)],
    site_id: Annotated[int | None, Field(gt=0, description="ID сайта; укажите его либо parent_folder_id.")] = None,
    parent_folder_id: Annotated[int | None, Field(gt=0, description="ID родительской папки; укажите его либо site_id.")] = None,
    description: str | None = None,
    viewable_by: Annotated[str | None, Field(description="Например Anyone или Members.")] = None,
) -> dict[str, Any] | list[Any]:
    """Создать корневую или вложенную папку статей."""
    payload = {"name": name, **({"description": description} if description is not None else {})}
    if viewable_by is not None:
        payload["viewableBy"] = viewable_by
    client = get_client()
    return await client.create_structured_content_folder(
        payload=payload,
        site_id=_site(client, site_id, parent_folder_id),
        parent_folder_id=parent_folder_id,
    )


@mcp.tool(title="Изменить папку статей InKnowledge", annotations=UPDATE_WRITE)
async def inknowledge_update_structured_content_folder(
    folder_id: Annotated[int, Field(gt=0)],
    name: str | None = None,
    description: str | None = None,
    viewable_by: str | None = None,
) -> dict[str, Any] | list[Any]:
    """Частично изменить папку структурированного контента."""
    payload = {
        key: value
        for key, value in (("name", name), ("description", description), ("viewableBy", viewable_by))
        if value is not None
    }
    if not payload:
        raise ValueError("Provide name, description, or viewable_by")
    return await get_client().update_structured_content_folder(folder_id, payload)


@mcp.tool(title="Удалить папку статей InKnowledge", annotations=DELETE_WRITE)
async def inknowledge_delete_structured_content_folder(
    folder_id: Annotated[int, Field(gt=0)],
) -> dict[str, Any] | list[Any]:
    """Удалить папку статей; требуется INKNOWLEDGE_ALLOW_DELETE=true."""
    return await get_client().delete_structured_content_folder(folder_id)


@mcp.tool(title="Список комментариев InKnowledge", annotations=READ_ONLY)
async def inknowledge_list_comments(
    target_type: Annotated[str, Field(description="document, structured_content или comment для ответов.")],
    target_id: Annotated[int, Field(gt=0)],
    page: Annotated[int, Field(ge=1)] = 1,
    page_size: Annotated[int, Field(ge=1, le=100)] = 20,
    sort: str | None = None,
) -> dict[str, Any] | list[Any]:
    """Получить комментарии документа, статьи или ответы на комментарий."""
    return await get_client().list_comments(
        target_type=target_type,
        target_id=target_id,
        page=page,
        pageSize=page_size,
        sort=sort,
    )


@mcp.tool(title="Получить комментарий InKnowledge", annotations=READ_ONLY)
async def inknowledge_get_comment(
    comment_id: Annotated[int, Field(gt=0)],
) -> dict[str, Any] | list[Any]:
    """Получить один комментарий перед изменением или удалением."""
    return await get_client().get_comment(comment_id)


@mcp.tool(title="Добавить комментарий InKnowledge", annotations=CREATE_WRITE)
async def inknowledge_create_comment(
    target_type: Annotated[str, Field(description="document, structured_content или comment для ответа.")],
    target_id: Annotated[int, Field(gt=0)],
    text: Annotated[str, Field(min_length=1)],
) -> dict[str, Any] | list[Any]:
    """Добавить комментарий к файлу/статье либо ответ на существующий комментарий."""
    return await get_client().create_comment(
        target_type=target_type, target_id=target_id, text=text
    )


@mcp.tool(title="Изменить комментарий InKnowledge", annotations=UPDATE_WRITE)
async def inknowledge_update_comment(
    comment_id: Annotated[int, Field(gt=0)],
    text: Annotated[str, Field(min_length=1)],
) -> dict[str, Any] | list[Any]:
    """Заменить текст существующего комментария."""
    return await get_client().update_comment(comment_id, text)


@mcp.tool(title="Удалить комментарий InKnowledge", annotations=DELETE_WRITE)
async def inknowledge_delete_comment(
    comment_id: Annotated[int, Field(gt=0)],
) -> dict[str, Any] | list[Any]:
    """Удалить комментарий; требуется INKNOWLEDGE_ALLOW_DELETE=true."""
    return await get_client().delete_comment(comment_id)


@mcp.tool(title="Список локальных шаблонов InKnowledge", annotations=READ_ONLY)
async def inknowledge_list_templates() -> dict[str, Any]:
    """Показать JSON-шаблоны и манифесты из разрешенных каталогов."""
    store = get_template_store()
    return {"roots": [str(root) for root in store.roots], "items": store.list_templates()}


@mcp.tool(title="Получить локальный шаблон InKnowledge", annotations=READ_ONLY)
async def inknowledge_get_template(
    template: Annotated[str, Field(min_length=1, description="Имя JSON-файла внутри INKNOWLEDGE_TEMPLATE_ROOTS.")],
) -> dict[str, Any]:
    """Прочитать шаблон или манифест без публикации в портал."""
    return get_template_store().get_template(template)


@mcp.tool(title="Подготовить материал по шаблону", annotations=READ_ONLY)
async def inknowledge_render_template(
    template: Annotated[str, Field(min_length=1)],
    variables: Annotated[dict[str, Any] | None, Field(description="Значения переменных {{ name }}.")] = None,
    taxonomy_category_ids: Annotated[list[int] | None, Field(description="Категории, заменяющие taxonomyCategoryIds шаблона.")] = None,
    keywords: Annotated[list[str] | None, Field(description="Ключевые слова, заменяющие keywords шаблона.")] = None,
    title: str | None = None,
    description: str | None = None,
    payload_overrides: Annotated[dict[str, Any] | None, Field(description="Дополнительные поля StructuredContent поверх шаблона.")] = None,
) -> dict[str, Any]:
    """Строго подставить переменные и проверить итоговый StructuredContent без записи."""
    return get_template_store().render(
        template,
        variables,
        payload_overrides=payload_overrides,
        taxonomy_category_ids=taxonomy_category_ids,
        keywords=keywords,
        title=title,
        description=description,
    )


@mcp.tool(title="Создать материал по шаблону", annotations=CREATE_WRITE)
async def inknowledge_create_structured_content_from_template(
    template: Annotated[str, Field(min_length=1)],
    variables: Annotated[dict[str, Any] | None, Field(description="Значения переменных шаблона.")] = None,
    site_id: Annotated[int | None, Field(gt=0, description="ID сайта; укажите его либо folder_id.")] = None,
    folder_id: Annotated[int | None, Field(gt=0, description="ID папки статей; укажите его либо site_id.")] = None,
    taxonomy_category_ids: list[int] | None = None,
    keywords: list[str] | None = None,
    title: str | None = None,
    description: str | None = None,
    payload_overrides: dict[str, Any] | None = None,
) -> dict[str, Any] | list[Any]:
    """Создать и затем перечитать материал, сформированный из локального шаблона."""
    client = get_client()
    rendered = get_template_store().render(
        template,
        variables,
        payload_overrides=payload_overrides,
        taxonomy_category_ids=taxonomy_category_ids,
        keywords=keywords,
        title=title,
        description=description,
    )
    created = await client.create_structured_content(
        payload=rendered["payload"],
        site_id=_site(client, site_id, folder_id),
        folder_id=folder_id,
    )
    result: dict[str, Any] = {
        "template": rendered["templateName"],
        "created": _material_summary(created),
    }
    if isinstance(created, dict) and isinstance(created.get("id"), int):
        read_back = await client.get_structured_content(created["id"])
        result["readBack"] = _material_summary(read_back)
        result["verification"] = _verify_structured_content_payload(rendered["payload"], read_back)
    return result


@mcp.tool(title="Изменить материал по шаблону", annotations=UPDATE_WRITE)
async def inknowledge_update_structured_content_from_template(
    structured_content_id: Annotated[int, Field(gt=0)],
    template: Annotated[str, Field(min_length=1)],
    variables: Annotated[dict[str, Any] | None, Field(description="Значения переменных шаблона.")] = None,
    taxonomy_category_ids: list[int] | None = None,
    keywords: list[str] | None = None,
    title: str | None = None,
    description: str | None = None,
    payload_overrides: dict[str, Any] | None = None,
) -> dict[str, Any] | list[Any]:
    """Обновить материал полным проверенным payload шаблона и перечитать результат."""
    client = get_client()
    rendered = get_template_store().render(
        template,
        variables,
        payload_overrides=payload_overrides,
        taxonomy_category_ids=taxonomy_category_ids,
        keywords=keywords,
        title=title,
        description=description,
    )
    before = await client.get_structured_content(structured_content_id)
    if isinstance(before, dict):
        current_structure_id = before.get("contentStructureId")
        new_structure_id = rendered["payload"].get("contentStructureId")
        if current_structure_id is not None and current_structure_id != new_structure_id:
            raise ValueError(
                f"Template contentStructureId {new_structure_id} does not match current {current_structure_id}"
            )
    updated = await client.update_structured_content(structured_content_id, rendered["payload"])
    read_back = await client.get_structured_content(structured_content_id)
    return {
        "template": rendered["templateName"],
        "before": _material_summary(before),
        "updated": _material_summary(updated),
        "readBack": _material_summary(read_back),
        "verification": _verify_structured_content_payload(rendered["payload"], read_back),
    }


@mcp.tool(title="Просмотреть пакетную загрузку InKnowledge", annotations=READ_ONLY)
async def inknowledge_preview_import_manifest(
    manifest: Annotated[str, Field(min_length=1, description="JSON-манифест внутри INKNOWLEDGE_TEMPLATE_ROOTS.")],
    default_site_id: Annotated[int | None, Field(gt=0, description="По умолчанию INKNOWLEDGE_SITE_ID.")] = None,
) -> dict[str, Any]:
    """Проверить весь манифест и показать точные payload без записи."""
    client = get_client()
    return get_template_store().plan_manifest(
        manifest, default_site_id=default_site_id or client.settings.site_id
    )


@mcp.tool(title="Выполнить пакетную загрузку InKnowledge", annotations=CREATE_WRITE)
async def inknowledge_import_manifest(
    manifest: Annotated[str, Field(min_length=1, description="Предварительно проверенный JSON-манифест.")],
    default_site_id: Annotated[int | None, Field(gt=0, description="По умолчанию INKNOWLEDGE_SITE_ID.")] = None,
    stop_on_error: Annotated[bool, Field(description="Остановиться после первой ошибки портала.")] = True,
    verify_readback: Annotated[bool, Field(description="Перечитать созданные материалы и сверить основные поля.")] = True,
) -> dict[str, Any]:
    """Сначала валидировать весь манифест, затем последовательно создать материалы."""
    client = get_client()
    plan = get_template_store().plan_manifest(
        manifest, default_site_id=default_site_id or client.settings.site_id
    )
    client.ensure_write_allowed()
    results: list[dict[str, Any]] = []
    for item in plan["items"]:
        created: dict[str, Any] | list[Any] | None = None
        try:
            created = await client.create_structured_content(
                payload=item["payload"],
                site_id=item["siteId"],
                folder_id=item["folderId"],
            )
            entry: dict[str, Any] = {
                "index": item["index"],
                "ok": True,
                "created": _material_summary(created),
            }
            if verify_readback and isinstance(created, dict) and isinstance(created.get("id"), int):
                read_back = await client.get_structured_content(created["id"])
                verification = _verify_structured_content_payload(item["payload"], read_back)
                entry["readBack"] = _material_summary(read_back)
                entry["verification"] = verification
                entry["ok"] = verification["ok"]
            results.append(entry)
            if not entry["ok"] and stop_on_error:
                break
        except InKnowledgeError as exc:
            failure: dict[str, Any] = {"index": item["index"], "ok": False, "error": str(exc)}
            if created is not None:
                failure["created"] = _material_summary(created)
                failure["warning"] = "Creation succeeded, but readback verification failed"
            results.append(failure)
            if stop_on_error:
                break
    failed = sum(1 for item in results if not item["ok"])
    return {
        "source": plan["source"],
        "validated": plan["count"],
        "attempted": len(results),
        "created": len(results) - failed,
        "failed": failed,
        "complete": len(results) == plan["count"] and failed == 0,
        "results": results,
    }


@mcp.tool(title="Отрендерить материал шаблоном портала", annotations=READ_ONLY)
async def inknowledge_render_structured_content(
    structured_content_id: Annotated[int, Field(gt=0)],
    template_id: Annotated[int, Field(gt=0, description="ID шаблона отображения InKnowledge/Liferay.")],
) -> dict[str, Any]:
    """Получить HTML, который формирует серверный шаблон для существующего материала."""
    return await get_client().render_structured_content(structured_content_id, template_id)


@mcp.tool(title="Скопировать категории и теги материала", annotations=UPDATE_WRITE)
async def inknowledge_copy_classification(
    source_type: Annotated[str, Field(description="document или structured_content.")],
    source_id: Annotated[int, Field(gt=0)],
    target_type: Annotated[str, Field(description="document или structured_content.")],
    target_id: Annotated[int, Field(gt=0)],
    copy_categories: bool = True,
    copy_keywords: bool = True,
) -> dict[str, Any]:
    """Скопировать категории и/или ключевые слова с образца на целевой материал с readback-проверкой."""
    source_kind = _classification_type(source_type)
    target_kind = _classification_type(target_type)
    client = get_client()
    source = (
        await client.get_document(source_id)
        if source_kind == "document"
        else await client.get_structured_content(source_id)
    )
    before = (
        await client.get_document(target_id)
        if target_kind == "document"
        else await client.get_structured_content(target_id)
    )
    if not isinstance(source, dict):
        raise ValueError("Source material response is not an object")
    payload: dict[str, Any] = {}
    if copy_categories and "taxonomyCategoryIds" in source:
        payload["taxonomyCategoryIds"] = source["taxonomyCategoryIds"]
    if copy_keywords and "keywords" in source:
        payload["keywords"] = source["keywords"]
    if not payload:
        raise ValueError("Source material does not contain requested classification fields")
    updated = (
        await client.update_document(document_id=target_id, local_path=None, metadata=payload)
        if target_kind == "document"
        else await client.update_structured_content(target_id, payload)
    )
    read_back = (
        await client.get_document(target_id)
        if target_kind == "document"
        else await client.get_structured_content(target_id)
    )
    return {
        "source": _material_summary(source),
        "before": _material_summary(before),
        "updated": _material_summary(updated),
        "readBack": _material_summary(read_back),
        "verification": _verify_structured_content_payload(payload, read_back),
    }


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
