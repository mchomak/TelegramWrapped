# План выборочного переноса после аудита

Этот план предназначен для отдельного задания 02B. Ни один пункт ниже не выполнен в рамках аудита. Источник должен быть зафиксирован на SHA, указанных в `REPOSITORY_AUDIT.md`; не брать код из непроверенной текущей ветки и не копировать приложение целиком.

## Что сохранить как исходные ориентиры

**Из TeleLens** (`vendor/TeleLens`, SHA `489d33767a514cc92b806256066991a50d3c20d1`):

- `src/telelens/parsing.py:30-112,240+`: namespace `chat_key`, single/full-account shape, streaming JSON iterator, timezone-aware `timestamp`. Это предпочтительная основа для исследования большого Telegram JSON и raw parser. При переносе убрать implicit `Path.resolve`/path assumptions из внешнего API и сделать явными input records, account namespace, источник и errors. Добавить конфликт `date_unixtime`/`date`, точное half-open period filtering и coverage diagnostics.
- `src/telelens/language.py:28-37`: сборка `text` string/array и entities как небольшой pure helper. Расширить caption parsing, written/spoken корпуса и Unicode cases; не исправлять содержимое генеративно.
- `src/telelens/storage.py:70-109`: key для standard/custom/paid reaction и сохранение snapshot count с identified recent actors плюс unknown remainder. Сохранять различие snapshot count и датированных attribution. Не выдавать остаток snapshot за dated events.
- `src/telelens/storage.py:14-51,119-195`: SQLite PK chat/message и транзакционная нормализация — только как reference. Создать собственную схему с provenance/raw-vs-enriched map, account namespace, method/status/evidence и `local_asr`; не копировать целиком report database schema.

**Из TelAnalysis** (`vendor/TelAnalysis`, SHA `89d5f9ac7933fc803da2bcf4bc269476ccf2c26a`):

- `analysis/loader.py:33-98`: формы single/account и type dispatch — reference для fixture coverage. `combined_chat:104-116` не использовать как нормализатор: простая конкатенация чатов не решает одинаковые message IDs, duplicate sources или provenance.
- `analysis/overview.py:36-118`: простые counts, per-day, hour/weekday и actor breakdown — кандидаты для сравнения с ручными synthetic expected. Переопределить timestamp source, timezone и period; `filter_by_date:138-153` включает оба календарных края и сохраняет undated rows, поэтому не переносить как есть.
- `analysis/media.py:25-143`, `emoji_stats.py:23-80`, `forwards.py:43+`, `phrases.py:54-145`, `words.py:93-182`: полезные эвристики для media/type, emoji sequences, forward counters, n-grams/lexical diversity и distinguishing words. Перед использованием проверить string/array/caption, Russian slang/morphology, Unicode sequences, forward authorship и false positives; разрешать результатам только `partial` там, где это определено в каталоге.
- `analysis/sessions.py:30-91`, `timing.py:50-160`, `latency.py:33-145`, `reciprocity.py:38+`, `monologues.py:37+`: использовать для сравнения идей и синтетических противопримеров, но не переносить текущие определения как валидный RESP/сессионный контракт. `latency.compute` только explicit reply + 24h cap; sessions default 30m; они не моделируют реакцию, implicit turn, pair dedup, owner/group switches, date coverage или edge-incomplete windows по `METRICS_DEFINITIONS.md:22-30`.

## Не переносить

- Ни FastAPI API, React/Vite dashboard, templates, reporting workflow или весь dependency tree из любого проекта. Текущая панель отложена до отдельного задания после ядра.
- TelAnalysis `analysis/backup.py` и API backup management: delete/slim/restore/empty-trash изменяют оригинальный export.
- TeleLens report/CLI publication, output workbook и snapshot compare как архитектурные части ядра.
- Любые сетевые загрузчики NLTK resources (`TelAnalysis/analysis/nltk_analyse.py`, `phrases.py`) или опциональную sentiment model; модели/LLM/embedding не устанавливать и runtime оставить офлайн.
- Не использовать sentiment, inside-joke, author personality, group health, badges или change-point heuristics как факты/каталожные метрики без отдельного подтверждения methodology; не расширять каталог этими upstream функциями.

## Контракт, который должен предшествовать коду

02B должен согласовать и тестами зафиксировать typed normalized message и typed result record. Минимальные входные поля:

| Поле | Требование |
|---|---|
| source/account/chat/message | Источник и account namespace; composite stable key `account_id + chat_id + message_id`; при missing IDs — явная mapping. Сохранять ссылки на оба source при duplicate/conflict. |
| timestamp | Unix seconds приоритетно, ISO fallback, parsed UTC instant плюс analysis timezone/rendered local date. Сохранять source precision, malformed/missing state и разницу источников для conflict. |
| actor | `from_id` как identity, имя только как display snapshot; `owner_id` задаётся владельцем. |
| text | Исходное `written_text`; `spoken_text` только из `local_asr.status == completed` и ровно из `local_asr.text`; сохранять остальные ASR status/engine/model/media SHA/job ID. Combined — два корпуса, одно физическое сообщение. |
| forward | Forward source/ID и origin classification `own / other / unknown`; отправка остаётся одной физической message/media event; чужой/unknown forwarded text вне авторской лексики. |
| media/reactions/reply | Физический send, type, duration/size/hash где реально есть; sticker ID/hash отдельно от sticker emoji; reaction snapshot и recent attribution отдельно; reply target chat/message key. Missing value остаётся unknown, не ноль. |

Результат каждой метрики должен соответствовать registry из `METRICS_DEFINITIONS.md:38`: `metric_id`, scope (chat/actor/range/mode), value + units, numerator/denominator где применимо, method version/config, evidence IDs или reproducible aggregate query, coverage, warnings, `computed / partial / unavailable / not_applicable / deferred / error`. Нулевой знаменатель даёт `null`; неизвестность не маскируется нулём.

## Порядок работ 02B

1. **Зафиксировать contract и лицензионную ведомость.** Указать выбранные файлы/символы и SHA, оставить исходные copyright/license notices. Окончательно проверить licenses выбранных компонентов и их нужных зависимостей; проверить assets/weights отдельно. Решить версионированные minimal dependencies до импорта любого upstream helper.
2. **Добавить синтетические contract fixtures и тесты импорта.** Single chat, full account, private/group/channel, raw/enriched duplicate, cross-chat same message ID, collision/conflicting values, missing IDs, unsupported structure. Fixtures only in `tests/fixtures` and fully fictional.
3. **Сделать source discovery/normalizer.** Пройти по явному manifest, выбрать один источник без дубликата сообщения, сохранить ссылки/конфликт; проверить source paths, не трогая exports и не читая настоящие архивы через agent.
4. **Добавить timestamp/timezone period adapter.** Тесты на секунды, UTC/offset/naive ISO, `date_unixtime` priority + disagreement, Moscow [2025-12-01 00:00, 2027-01-01 00:00), inclusive lower/exclusive upper, missing time, ties и наблюдаемое coverage.
5. **Добавить text/media/reaction normalization.** string и entity array, captions, written/spoken/combined, local_asr `completed/no_speech/missing/error`, Unicode/grapheme emoji, stickers, custom emoji, media without file, duration/size/hash absence, message counted once. Проверить forwards: own included in author lexicon, other/unknown excluded, all physical sends counted.
6. **Имплементировать response metrics с нуля по RESP.** Synthetic fixtures из `METRICS_DEFINITIONS.md:25-30` в точности плюс self/group, unknown reply target, ties, zero/negative delays, seconds, cross-session, late, outside range/coverage, reaction while source turn continues, first event dedup and undated reaction. Source implementation shortcuts не использовать без эквивалентного proof.
7. **Подобрать отдельные pure helpers для L1/L2.** На каждый ID сравнить candidates TeleLens/TelAnalysis против утверждённой формулы. Забрать только прошедшие golden tests; остальные метрики реализовать новыми функциями. Не объединять два приложения и не подменять unknown нулём.
8. **Сформировать полный registry с 142 IDs.** Все 67 L1 + 43 L2 получают решение/имплементационный статус, 20 L3 + 12 L4 остаются `deferred`; сверить ровно все IDs с `METRICS_CATALOG.md`. Эвристики L2 получают `partial` и coverage, если точность не доказуема.
9. **Проверить повторяемость и границы.** Запустить только synthetic tests, проверить инварианты counts/ratios/ties и targeted performance on large synthetic input; записать команды, exit codes и observed/expected. В аудите уже прошли 37 выбранных TelAnalysis tests и `overview.compute_kpis` microbenchmark на 200k synthetic messages за 0.539042s; это не весь TelAnalysis suite и не end-to-end показатель. Полные исходные условия и output см. `TEST_RESULTS.md`. Не запускать длительные расчёты или анализ реальных данных через агента.

## Приёмка будущего 02B

- Переносы отделены от новой реализации; для каждого upstream символа есть file/line, license, зависимость, тест и решение `reuse/adapt/implement_new/deferred/blocked`.
- Ни одна из формул d3/d4/d5/e14 не отличается от RESP; личные и групповые implicit правила включаются только в предусмотренных случаях.
- Нет внешних runtime network calls/downloads, ASR изменений, LLM/embedding или frontend. Все сервисы, если позже появятся, слушают только `127.0.0.1`.
- Реальные Telegram exports, transcripts, generated reports и media остаются вне Git. Проверен Git ignore/allowlist перед тем, как добавлять source/test files.
- Реальные данные рассчитывает только владелец локально отдельной командой; следующая отдельная задача после 02B — PROMPT_03 analytics core.
