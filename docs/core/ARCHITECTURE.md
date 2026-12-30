# Архитектура и состояние

Прототип состоит из `core.sources` (preview, нормализация, проверка raw/enriched пары), `core.storage` (транзакционный SQLite import), `core.runner` (вызов общей аналитической библиотеки), `core.cli` с файловым кэшем fingerprinted результатов и `--force`, `report_export` (JSON и offline HTML) и `local_ui` (локальный HTTP UI, background thread, история и evidence). Панель ограничена loopback, проверяет Host/Origin и session token; внешний CDN не используется. Аналитика содержит 142 ID: активные L1/L2 вызываются через существующий registry, L3/L4 имеют deferred status.

SQLite база `data_local/core.sqlite3` хранит импортированные сообщения, реакции, attachment metadata и ASR; полные runs находятся в `data_local/runs`; переносимые экспорты попадают в `output`. Имена приватных файлов не добавляются в git: `.gitignore` разрешает только перечисленные исходники и синтетические тесты. Существующие Telegram JSON и медиа не перемещаются и не изменяются.

Schema v2 состоит из `sources`, `messages`, `reactions`, `attachments`, `asr`, `participants`, `service_events`, `coverage` и `coverage_declarations`; отдельные индексы созданы для `messages(source_id, actor_id)` и `messages(source_id, timestamp)`. Миграция v1 выполняется транзакционно, проверяет имена обязательных таблиц и их колонки, backfill-ит участников/service-записи из `messages.raw_json` и оставляет историческое coverage неизвестным. Проверка не доказывает целостность всех constraints, foreign keys и индексов, а также не включает fault injection/power-loss испытания; см. `KNOWN_LIMITATIONS.md`.

UI использует адаптированные CSS tokens из TelAnalysis по проверенному в аудите commit и MIT notice в исходниках. React компоненты upstream напрямую не включались; local UI написан на встроенном Python HTTP server и HTML/CSS/JS.

Реальные переписки не использовались агентами. Наличие 110 обработчиков не подтверждает корректность каждой формулы и ветви. Полная приёмка из PROMPT_03 не завершена; см. `KNOWN_LIMITATIONS.md`.

