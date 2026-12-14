# InKnowledge MCP

[![CI](https://github.com/SayAMSTASI/inknowledge-mcp/actions/workflows/ci.yml/badge.svg)](https://github.com/SayAMSTASI/inknowledge-mcp/actions/workflows/ci.yml)

Локальный MCP-сервер для чтения и безопасного изменения базы знаний InKnowledge. Поиск использует API InKnowledge, а документы, папки и структурированный контент — штатный Liferay Headless Delivery API, опубликованный самим порталом. Сервер работает как STDIO MCP в Codex/ChatGPT Desktop и других совместимых хостах.

## Быстрая установка через Docker

Понадобятся Git, запущенный Docker Desktop и один из способов входа: OAuth 2 `client_id`/`client_secret` либо личная учетная запись InKnowledge для локального сессионного входа.

```powershell
git clone https://github.com/SayAMSTASI/inknowledge-mcp.git
Set-Location .\inknowledge-mcp
.\install.ps1 -EnableWrite
```

Установщик один раз скрыто запросит OAuth-секрет, проверит доступ, скачает [готовый multi-arch образ](https://github.com/users/SayAMSTASI/packages/container/package/inknowledge-mcp), выполнит smoke-тест и добавит MCP в Codex. Секрет попадет только в локальный `.env`, который игнорируется Git. Удаление остаётся выключенным; для его явного включения нужны оба ключа: `-EnableWrite -EnableDelete`.

Для работы от имени своей учетной записи используйте `.\install.ps1 -UseUserAccount -EnableWrite`. Логин вводится в консоли, пароль — в скрытом приглашении. OAuth-приложение в этом режиме не требуется.

Если нужно собрать образ из исходников, используйте `.\install.ps1 -EnableWrite -BuildLocal`. На macOS/Linux задайте `INKNOWLEDGE_MCP_BUILD_LOCAL=true` перед запуском `install.sh`.

На macOS/Linux:

```bash
git clone https://github.com/SayAMSTASI/inknowledge-mcp.git
cd inknowledge-mcp
chmod +x install.sh run-docker.sh
./install.sh
```

Для сессионного входа на macOS/Linux запустите `INKNOWLEDGE_MCP_AUTH_MODE=portal_session ./install.sh`.

В Docker-режиме положите файлы для загрузки в `uploads` и передавайте инструменту путь `/data/uploads/<имя-файла>`. Скачанные MCP файлы появляются в `downloads`, а JSON-шаблоны берутся из `templates`.

Ручные Docker-команды для диагностики:

```powershell
.\configure-docker.ps1 -Check
docker compose pull
.\run-docker.ps1
```

GitHub Actions прогоняет тесты и Docker smoke-check для каждого pull request. Ветка `main` и теги `v*` также публикуют multi-arch образ в GitHub Container Registry.

## Возможности

- OAuth 2.0 `client_credentials` с кэшированием токена или автоматический сессионный вход от имени личной учетной записи;
- поиск материалов (`/o/content/list`);
- получение полного содержимого (`/o/content/data`);
- поиск сразу с содержимым (`/o/content/data/list`);
- готовые ответы для чат-роботов по вопросу или интенту (`/o/voice-robot/...`);
- скачивание документов только в настроенный локальный каталог;
- просмотр, загрузка, замена и удаление файлов;
- просмотр, создание, изменение и удаление папок документов;
- просмотр структур, создание и изменение статей/структурированного контента, включая размещение в папке;
- просмотр, создание, изменение и удаление папок статей;
- комментарии к файлам и статьям, включая ответы на комментарии;
- локальные JSON-шаблоны с обязательными переменными, значениями по умолчанию и безопасной подстановкой без выполнения кода;
- создание и изменение статей по шаблону с категориями, ключевыми словами и автоматическим readback;
- пакетная загрузка по JSON-манифесту: полная предварительная проверка, лимит элементов и остановка при ошибке;
- копирование категорий и ключевых слов с существующего материала-образца;
- получение HTML существующей статьи через серверный шаблон InKnowledge/Liferay;
- отдельные защитные флаги для записи и удаления;
- allowlist локальных каталогов и лимит размера загружаемых файлов;
- отсутствие секретов в коде, конфигурации проекта и логах.

По умолчанию все операции записи заблокированы. Для них нужны права сервисного пользователя, OAuth-области Headless Delivery и явная локальная настройка.

## Как работает вход без браузера

MCP не использует cookies и не открывает форму входа. Он получает технический OAuth-токен по `client_id` и `client_secret`, кэширует его и автоматически запрашивает новый после истечения срока. Пользователь входит в портал только один раз для создания OAuth-приложения; после настройки ежедневный вход в браузере не нужен.

Для персональной локальной установки можно использовать свою учетную запись:

```powershell
.\setup.ps1
.\configure.ps1 -UseUserAccount -EnableWrite
```

Скрипт скрыто запросит пароль, сохранит режим `portal_session`, сам выполнит обычный вход Liferay и проверит запрос чтения. Браузер после этого не нужен. Это удобный режим для одного компьютера, однако пользовательские переменные Windows не являются хранилищем секретов: процессы этого пользователя могут прочитать пароль. Для общей, серверной или длительной установки используйте отдельного сервисного пользователя и OAuth 2. Прямой Basic Auth оставлен для совместимых порталов, но на `kb.modusbi.ru` заблокирован политикой доступа.

Разовая настройка без Docker на Windows:

```powershell
.\setup.ps1
.\configure.ps1 -EnableWrite
```

Скрипт запрашивает секрет без отображения, сохраняет настройки в пользовательских переменных Windows, проверяет OAuth и тестовый запрос чтения. Удаление при этом остаётся выключенным. После успешной настройки требуется один перезапуск Codex/ChatGPT Desktop.

Проверить состояние без вывода значений секретов:

```powershell
.\configure.ps1 -Check
```

## 1. Один раз подготовить OAuth в InKnowledge

Администратор InKnowledge должен создать OAuth 2.0 приложение с клиентским профилем «Сервер без локального интерфейса» и выбрать отдельного сервисного пользователя. Для чтения нужны области API содержимого. Для записи добавьте области Headless Delivery для документов, папок, структурированного контента и комментариев. Права MCP в любом случае ограничены правами сервисного пользователя.

Если токен выдаётся, но Headless Delivery отвечает `403 Forbidden`, проверьте три настройки:

1. В поле **Client Credentials User** выбран сервисный пользователь, а не Guest.
2. На вкладке **Scopes** включены `Liferay.Headless.Delivery.everything.read` и `Liferay.Headless.Delivery.everything.write` (либо эквивалентный `everything`).
3. У выбранного пользователя есть права просмотра, добавления и изменения документов и веб-контента на сайте Project Office (`siteId/groupId=1159472`).

Нестандартный `/o/content/*` требует отдельной области, опубликованной приложением `Content.Rest`, либо OAuth Service Access Policy. Без неё стандартные инструменты Headless Delivery продолжают работать, но расширенный поиск InKnowledge недоступен.

## 2. Альтернатива: установка без Docker

Из PowerShell в этой папке:

```powershell
.\setup.ps1
```

Скрипт создаст отдельное виртуальное окружение, установит зависимости и запустит тесты.

## 3. Задать секреты

Предпочтительный способ на Windows — запустить `configure.ps1`, как показано выше. Команды ниже нужны только для ручной настройки или автоматического развёртывания.

Рекомендуемый вариант — пользовательские переменные среды Windows:

```powershell
[Environment]::SetEnvironmentVariable('INKNOWLEDGE_BASE_URL', 'https://kb.modusbi.ru', 'User')
[Environment]::SetEnvironmentVariable('INKNOWLEDGE_CLIENT_ID', '<ID клиента>', 'User')
[Environment]::SetEnvironmentVariable('INKNOWLEDGE_CLIENT_SECRET', '<секрет клиента>', 'User')
[Environment]::SetEnvironmentVariable('INKNOWLEDGE_LANGUAGE_ID', 'ru_RU', 'User')
[Environment]::SetEnvironmentVariable('INKNOWLEDGE_SITE_ID', '20124', 'User')
```

Эквивалент для своей учетной записи (предпочтительно вводить через `configure.ps1`, чтобы пароль не оказался в истории команд):

```powershell
[Environment]::SetEnvironmentVariable('INKNOWLEDGE_AUTH_MODE', 'portal_session', 'User')
[Environment]::SetEnvironmentVariable('INKNOWLEDGE_USERNAME', '<логин или email>', 'User')
[Environment]::SetEnvironmentVariable('INKNOWLEDGE_PASSWORD', '<пароль>', 'User')
```

После этого перезапустите Codex/ChatGPT Desktop, чтобы приложение увидело новые переменные. Не помещайте секрет в Git, сообщения, логи или `config.toml`.

Если нужно ограничить поиск одним или несколькими пространствами, добавьте их числовые ID через запятую:

```powershell
[Environment]::SetEnvironmentVariable('INKNOWLEDGE_GROUP_IDS', '12345,67890', 'User')
```

Без этой переменной API ищет по всем пространствам, доступным сервисному пользователю.

`INKNOWLEDGE_SITE_ID=20124` — проверенный ID сайта «Компания» для `kb.modusbi.ru/group/guest`. Его можно переопределять параметром `site_id` в каждом вызове.

Для загрузки и изменения материалов включите запись и ограничьте каталоги, из которых MCP может брать файлы:

```powershell
[Environment]::SetEnvironmentVariable('INKNOWLEDGE_ALLOW_WRITE', 'true', 'User')
[Environment]::SetEnvironmentVariable('INKNOWLEDGE_UPLOAD_ROOTS', 'C:\Users\admin\Documents;C:\Users\admin\Downloads', 'User')
[Environment]::SetEnvironmentVariable('INKNOWLEDGE_MAX_UPLOAD_BYTES', '52428800', 'User')
[Environment]::SetEnvironmentVariable('INKNOWLEDGE_TEMPLATE_ROOTS', 'C:\Users\admin\Desktop\ПО\Тест ботов\tolkbot\inknowledge-mcp\templates', 'User')
[Environment]::SetEnvironmentVariable('INKNOWLEDGE_MAX_BATCH_ITEMS', '100', 'User')
```

Удаление включается отдельно и не требуется для загрузки или редактирования:

```powershell
[Environment]::SetEnvironmentVariable('INKNOWLEDGE_ALLOW_DELETE', 'true', 'User')
```

После изменения пользовательских переменных полностью перезапустите Codex. Не включайте `INKNOWLEDGE_ALLOW_DELETE`, если автоматическое удаление не требуется.

## 4. Подключить к Codex

При Docker-установке `install.ps1` сам вызывает `codex mcp add` и регистрирует `run-docker.ps1` как STDIO-сервер. Если запись с именем `inknowledge` уже есть, он её не затирает. Замена включается явно параметром `-ForceCodexRegistration`.

Для ручной Docker-регистрации:

```powershell
codex mcp add inknowledge -- powershell.exe -NoProfile -ExecutionPolicy Bypass -File "C:\ABSOLUTE_PATH\inknowledge-mcp\run-docker.ps1"
```

Для локальной Python-установки готовая конфигурация уже записана в `..\.codex\config.toml`. Секреты передаются по именам через `env_vars`, а не хранятся в TOML. После настройки переменных среды перезапустите Codex.

Если папку MCP нужно перенести в другой проект, скопируйте блок из `codex.config.example.toml` в пользовательский `~/.codex/config.toml` или проектный `.codex/config.toml` и замените `C:\ABSOLUTE_PATH` на реальный абсолютный путь.

В MCP-хосте с ручной настройкой выберите STDIO и команду:

```text
C:\ABSOLUTE_PATH\inknowledge-mcp\.venv\Scripts\python.exe -m inknowledge_mcp.server
```

Рабочая папка (`cwd`) должна указывать на каталог `inknowledge-mcp`. После сохранения перезапустите приложение и проверьте `/mcp`.

## 5. Проверить

После подключения попросите агента:

```text
Проверь подключение к InKnowledge, затем найди материалы по запросу «экспорт в Excel».
```

Или локально повторите тесты:

```powershell
.\.venv\Scripts\python.exe -m pytest
```

Живой smoke-тест выполняет инструмент `inknowledge_check_connection`: он получает OAuth-токен, обязательно проверяет Headless Delivery и отдельно сообщает, доступен ли расширенный поиск `/o/content/list`; база знаний не изменяется.

## Инструменты

- `inknowledge_configuration_status` — показывает, настроен ли OAuth, включена ли запись и какие имена переменных отсутствуют; значения секретов не возвращаются;
- `inknowledge_check_connection` — проверка OAuth и минимальный запрос;
- `inknowledge_search` — компактный поиск со сниппетами;
- `inknowledge_get_content` — полная карточка по `content_id` и `content_type_id`;
- `inknowledge_search_with_content` — поиск с содержимым, полезен для короткой выборки;
- `inknowledge_quick_answer` — готовый ответ на вопрос в свободной форме;
- `inknowledge_quick_answer_by_intent` — готовый ответ по точному интенту;
- `inknowledge_download_document` — файл в `INKNOWLEDGE_DOWNLOAD_DIR`, с размером и SHA-256.

Файлы и папки:

- `inknowledge_list_documents`, `inknowledge_get_document` — найти и проверить Headless ID файла;
- `inknowledge_upload_document` — загрузить локальный файл в сайт или папку;
- `inknowledge_update_document` — изменить метаданные и/или заменить содержимое файла;
- `inknowledge_delete_document` — удалить файл;
- `inknowledge_list_document_folders` — найти папку;
- `inknowledge_create_document_folder`, `inknowledge_update_document_folder`, `inknowledge_delete_document_folder` — CRUD папок.

Статьи и другой структурированный контент:

- `inknowledge_list_content_structures` — получить структуры и имена полей;
- `inknowledge_get_content_structure` — получить точную схему полей выбранной структуры;
- `inknowledge_list_structured_contents_by_structure` — найти материалы-образцы той же структуры;
- `inknowledge_list_structured_contents`, `inknowledge_get_structured_content` — найти и прочитать текущий материал;
- `inknowledge_create_structured_content` — создать материал по структуре в корне сайта или папке;
- `inknowledge_update_structured_content` — частично изменить материал;
- `inknowledge_delete_structured_content` — удалить материал.

Папки статей:

- `inknowledge_list_structured_content_folders`, `inknowledge_get_structured_content_folder` — найти и проверить папку;
- `inknowledge_create_structured_content_folder`, `inknowledge_update_structured_content_folder` — создать или изменить папку;
- `inknowledge_delete_structured_content_folder` — удалить папку.

Комментарии:

- `inknowledge_list_comments`, `inknowledge_get_comment` — прочитать комментарии файла, статьи или ветку ответов;
- `inknowledge_create_comment` — добавить комментарий или ответ;
- `inknowledge_update_comment`, `inknowledge_delete_comment` — изменить или удалить комментарий.

Шаблоны, категории и пакетная загрузка:

- `inknowledge_list_templates`, `inknowledge_get_template` — найти и прочитать разрешенный JSON-шаблон;
- `inknowledge_render_template` — подставить переменные и проверить итоговый payload без записи;
- `inknowledge_create_structured_content_from_template` — создать материал и автоматически перечитать его;
- `inknowledge_update_structured_content_from_template` — проверить совпадение структуры, обновить и перечитать материал;
- `inknowledge_preview_import_manifest` — полностью проверить пакет и показать все payload до записи;
- `inknowledge_import_manifest` — выполнить предварительно проверенную пакетную публикацию;
- `inknowledge_copy_classification` — скопировать `taxonomyCategoryIds` и/или `keywords` с файла либо статьи-образца;
- `inknowledge_render_structured_content` — получить HTML статьи по известному ID серверного шаблона.

Формат локального шаблона и манифеста показан в `examples/templates`. Шаблоны читаются только из `INKNOWLEDGE_TEMPLATE_ROOTS`, размер одного JSON ограничен `INKNOWLEDGE_MAX_TEMPLATE_BYTES`, а число строк пакета — `INKNOWLEDGE_MAX_BATCH_ITEMS`. Подстановка поддерживает `{{ variable }}` и вложенные имена вроде `{{ author.name }}`; произвольный код не выполняется.

Маршруты Admin Taxonomy в этой установке портала не опубликованы. Поэтому ID категорий берутся из карточки существующего материала, результата поиска или административного интерфейса. Практический вариант — выбрать правильный материал-образец и вызвать `inknowledge_copy_classification`.

## Типовой автоматический сценарий

```text
Найди в пространстве 20124 файл «Регламент.docx», прочитай его карточку,
замени содержимое файлом C:\Users\admin\Documents\Регламент.docx,
не меняя заголовок и категории. После записи снова прочитай карточку и проверь дату изменения.
```

Перед изменением агент должен получить актуальный объект через list/get. Создание и обновление требуют `INKNOWLEDGE_ALLOW_WRITE=true`; удаление — дополнительно `INKNOWLEDGE_ALLOW_DELETE=true`. Codex-конфигурация помечает внешние записи как write-операции, а удаления — как требующие подтверждения.

Пакетный сценарий:

```text
Проверь import-manifest.json без записи. Покажи названия, папки и категории.
Если весь манифест валиден, выполни пакетную загрузку с readback-проверкой
и остановись после первой ошибки.
```

## Границы текущей проверки

Автотесты используют имитацию HTTP-ответов и проверяют MCP-контракт, OAuth, сессионный вход, multipart-загрузку, маршруты Headless Delivery, allowlist, раздельные write/delete-гейты, шаблоны, категории, пакетное планирование, серверный HTML-рендер и безопасную локальную запись. Контракты документов, папок, статей, комментариев и `rendered-content/{templateId}` дополнительно сверены со Swagger портала `https://kb.modusbi.ru/o/headless-delivery/v1.0/openapi.json`. Для живой проверки записи нужны OAuth client ID/secret с соответствующими правами либо личная учетная запись и безопасный тестовый раздел. Маршруты Admin Site и Admin Taxonomy в текущей установке портала не опубликованы (на проверке вернули HTTP 404/500), поэтому инструменты на них не зарегистрированы. Вызов `newCall` из приложенной Postman-коллекции относится к другому сервису call-router и здесь намеренно не используется.


## Черновики статей (Journal API)

- `inknowledge_get_journal_article(structured_content_id)` читает последнюю версию, XML, статус и номер версии. `structured_content_id` — публичный Headless ID (`resourcePrimKey`), а не Journal ID версии. Для статьи, недоступной через Headless, передайте также `journal_version_id` из результата создания: принадлежность версии статье проверяется. Последняя редакция выбирается через `get-latest-article(status=-1)`, включая черновики.
- `inknowledge_create_structured_content_draft(site_id, content_structure_id, title, content_xml, folder_id=0, description="")` создает статью сразу с `serviceContext.workflowAction=2`, без промежуточной публикации.
- `inknowledge_save_structured_content_draft(structured_content_id, content_xml=None, current_version=False)` сохраняет существующую статью черновиком. Предназначен для ранее созданных статей, включая сохранение редакции опубликованной статьи. Для статьи, недоступной через Headless, также передайте `journal_version_id`. Границы живой проверки опубликованных статей приведены ниже. Без `content_xml` используется точный XML последней версии, включая вложенные/повторяемые поля и локализации; остальные реквизиты сохраняет Journal API.
- `current_version=True` меняет статус последней версии на `2` (Draft) через `update-status`, не создавая редакцию. Этот режим не принимает новый XML и влияет на публикацию этой версии. Более ранние опубликованные версии могут оставаться доступны: это не гарантия полного снятия всей истории статьи с публикации.

Обычное сохранение с `current_version=False` использует `update-article` с `workflowAction=2`; ранее опубликованная версия может остаться доступна читателям. Результат всегда повторно читается по ID записанной версии; успех возвращается только при подтвержденном `status=2`. При ошибке проверки запись уже могла произойти: перед повтором перечитайте статью.

`content_xml` — нативный XML Journal по выбранной DDM-структуре, а не HTML целиком. Для существующей статьи сначала читайте XML через `inknowledge_get_journal_article` и изменяйте нужные `dynamic-content`, сохраняя остальные поля. Новые черновики используют локаль настройки MCP. Для изменения заголовка, категорий и других метаданных эти специализированные инструменты пока не предназначены; не вызывайте обычный Headless update для черновика, если требуется гарантированно избежать публикации.

Требуются `INKNOWLEDGE_ALLOW_WRITE=true`, права пользователя на статьи и доступ к `/api/jsonws/invoke`: Journal `get-article`, `get-latest-article`, `add-article`, `update-article`, `update-status` и DDM `get-structure` (только чтение). Headless Delivery установленной версии портала не предоставляет workflowAction/status. Наличие Headless-прав само по себе недостаточно. На проверенном портале администратор предоставил OAuth scope `kb.journal.draft`; клиент не ограничивает scope явно и получает доступ после выпуска нового токена. Для других установок состав прав согласуйте с администратором. MCP не обходит запрет и не переключается на публикацию при ошибке.

Живая проверка 14.12.2026: OAuth-доступ к Journal/DDM подтвержден; новая тестовая статья создана сразу с `status=2`; существующая статья сохранена с измененным текстом и `status=2`; последняя редакция повторно прочитана и подтверждена как Draft. Режим `current_version=True` проверен на последней редакции-черновике. Локальные проверки включают HTTP-контракты и запуск MCP через stdio.

Ограничение проверки: запрос публикации тестовой статьи оставлял ее со статусом `9` вместо `0`; сценарий именно с подтвержденно опубликованной статьей пока не подтвержден. Для одной из предыдущих тестовых версий вызов `update-status(status=2)` вернул HTTP 500 `java.lang.NullPointerException`; сохранение новой редакции через `workflowAction=2` при этом работает. Ошибка передана администраторам портала. Не считайте `current_version=True` гарантированным способом снятия всех версий с публикации.
