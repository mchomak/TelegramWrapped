# Отчёт о тестировании

Последний полный синтетический прогон в `.venv`: **267 passed, 1 skipped за 37,00 с**.

```powershell
$env:PYTHONPATH = 'src'
.\.venv\Scripts\python.exe -m pytest tests -q
```

В `.venv` установлены dev-зависимости `pytest==8.4.2` и `jsonschema==4.25.1`; `jsonschema` остаётся test-only зависимостью из `requirements-dev.txt`, runtime приложения остаётся offline. Synthetic проверки используют `Draft202012Validator` для synthetic example, фактических UI/CLI JSON exports и negative cases для недопустимого status и отсутствующего обязательного поля. Проверка этих примеров не доказывает семантическую корректность схемы для всех возможных выходов.

Пропуск относится к созданию symlink, которое Windows-среда может запрещать. Тесты охватывают single-chat/full-account импорт, пары raw/enriched и конфликтные источники, mixed ASR на уровне сообщений, строгие raw/enriched field equality и ASR media-reference validation, discovery кандидатов с generation token, Core/runner/CLI и кэши, словари, coverage, приватное хранение, экспорт, evidence, срезы, черновики и HTTP-защиту. SQLite тесты проверяют миграцию v1→v2, rollback при ошибке миграции, отклонение непустой неизвестной базы и запись деклараций покрытия. UI тест проверяет сохранение деклараций для обеих сторон пары при повторном импорте и cache hit. Эти проверки не охватывают все комбинации SQLite constraints, foreign keys и индексов, fault injection или потерю питания. Авторские срезы проверяются синтетически для `a1/a2/a3/a4/c1/c2/c3/c5/c6/c10/c16`; `a2` и `c1/c2/c3/c5/c6/c10/c16` поддерживаются только без месяца. Неизвестный sentinel и неоднозначная identity возвращают `unavailable`, не ноль. Worker возвращает типизированные категории `unsupported_source`, `source_conflict`, `invalid_json`, `database_error` либо общий `processing_error`, не раскрывая сырой exception. Очистка cache из UI не включена из-за отсутствия доказанной защиты junction.

Отдельный browser E2E использует временный архив, headless Chromium и тестовые замены системных file/folder picker:

```powershell
$env:PYTHONPATH = 'src'
python tests/synthetic_browser_e2e.py
```

Проверены источник, поиск и явный выбор пары, отключение конфликтного кандидата, 142 метрики в 10 категориях, evidence, экспорт, история, срез, черновик и автономный HTML через `file://`. Диалоги были тестовыми; медиа не проверялись. Проверка pair fields не читает media bytes и не доказывает доступность файлов. E2E отдельно от pytest и требует Python Playwright и Chromium. Evidence показывает недавних reaction actors, даты и точность из `raw_json` в сохранённой timezone запуска, отдельно от snapshot count. Неизвестные и некорректные значения не превращаются в достоверные; HTML-текст выводится безопасно. Восстановление timezone по `raw_json` сканирует source; у старых runs без config timestamp evidence недоступен.

Whitespace-only текст при `local_asr.status=completed` не считается валидным spoken text; исходное поле ASR сохраняется.

Полная корректность всех формул и ветвей 110 активных L1/L2 не доказана. Реальные архивы владельца не использовались. Полная приёмка PROMPT_03 не завершена; ограничения указаны в `KNOWN_LIMITATIONS.md`.



Независимый browser E2E проверил source/pair, 142 метрики, evidence, export, history, slice, draft и standalone HTML. Системные диалоги были заменены тестовыми; воспроизведение медиа не проверялось.

Обновление 2026-12-28: полный `.venv` pytest — **269 passed, 1 skipped за 38,13 с**; пропущен `tests/test_discovery.py:98` из-за недоступного создания symlink. Авторские `f2` и `g1` доступны только без месяца. `f2` возвращает ranked text со статусом `partial`; `g1` при отсутствии словаря или автора возвращает `unavailable`, не ноль.
