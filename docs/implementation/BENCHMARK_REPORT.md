# Синтетический benchmark аналитики

## Методика и актуальный снимок

Используются только синтетические нормализованные `Message`, seed `20261226`, два стабильных автора и фиксированное распределение типов: текст, voice/audio, video, фото, стикеры, документы и animation. Части voice/video имеют синтетический ASR со статусом `completed`, остальные — `skipped`; длительности и размеры также синтетические.

Synthetic messages are spaced every 19 seconds from `2025-12-01 00:00 Europe/Moscow`. All selected sizes fall inside `[2025-12-01, 2027-01-01)`, and the context retained every message. The values below are from the latest lexical/RESP/e6/g13 run on 2026-12-26.

## Финальные результаты

Generation, AnalysisContext preparation, and compute_all were measured separately. compute_all covers all 142 metric IDs. Phase times and total are rounded independently. Peak is Python allocations tracked by tracemalloc, not RSS or working set; native allocations may not be included.

| Messages | Generation, s | Context, s | `compute_all`, s | Total, s | Peak traced, bytes | Retained / input | Last timestamp |
|---:|---:|---:|---:|---:|---:|---|
| 10 000 | 0.468 | 1.416 | 17.222 | 19.105 | 27 396 596 | 10 000 / 10 000 | 2025-12-03 04:46:21 +03:00 |
| 100 000 | 9.318 | 19.296 | 177.643 | 206.258 | 269 790 028 | 100 000 / 100 000 | 2025-12-22 23:46:21 +03:00 |
| 200 000 | 14.015 | 39.112 | 352.864 | 405.992 | 538 649 014 | 200 000 / 200 000 | 2026-01-13 23:33:01 +03:00 |

В каждом запуске: `outside_period_messages=0`, `excluded_service_messages=0`, `duplicate_copies=0`, `dated_fraction=1.0`, все входные сообщения сохранены. Полнота всего периода намеренно не объявлена: для synthetic чата нет подтверждённого полного покрытия (`period_coverage_complete=false`). Результаты: 142 метрики, `partial=101`, `unavailable=9`, `deferred=32`; для уровней 1–2 — 101 partial и 9 unavailable, уровни 3–4 отложены.

## Исторический групповой замер

Следующие групповые времена получены отдельным `--groups-only --sizes 10000` прогоном до последнего lexical исправления. Они оставлены для истории и не описывают производительность последней версии:

| Группа | Историческое время, с | Исторический peak traced, байт |
|---|---:|---:|
| `compute_quantitative` | 2.453773 | 2 178 433 |
| `compute_habits` | 4.086646 | 16 207 439 |
| `compute_media_reactions` | 0.547849 | 1 157 224 |
| `compute_lexical` | 6.401604 | 14 078 147 |

Групповой замер именно последней версии не выполнялся; текущий самый медленный отдельный модуль не подтверждён. Предыдущую таблицу нельзя использовать для сравнения с последним полным замером.

## Среда и команда PowerShell

Windows, Python 3.11.9, `.venv\Scripts\python.exe`. Последний полный запуск выполнен одной командой из корня проекта:

```powershell
$env:PYTHONPATH='src'; .\.venv\Scripts\python.exe scripts/benchmark_analytics.py --sizes 10000 100000 200000
```

Каждый размер последовательно обрабатывается скриптом; таблица включает отдельное время `compute_all` и полное время. Для отдельного синтетического расчёта всех зарегистрированных метрик:

```powershell
$env:PYTHONPATH = 'src'
.\.venv\Scripts\python.exe -c "from scripts.benchmark_analytics import make_messages; from telegram_wrapped.analytics.context import AnalysisContext; from telegram_wrapped.analytics.models import AnalysisConfig; from telegram_wrapped.analytics.registry import compute_all; c=AnalysisContext.from_messages(make_messages(10000), AnalysisConfig()); r=compute_all(c); print(len(c.messages), len(r), sorted({x.status.value for x in r.values()}))"
```

## SHA-256 снимка файлов

Хеши сняты после последнего lexical тестового исправления и повторного benchmark 2026-12-26. Они фиксируют файлы для сверки; git revision не использовался.

| Путь | SHA-256 |
|---|---|
| `scripts/benchmark_analytics.py` | `C89F750CF6ACE64C499C23A3317FE2DE19793E1CD88AEE9F1C11237667C1A967` |
| `src/telegram_wrapped/analytics/context.py` | `EA03B60232B7CE0F38DF6AC68635AA70A018910356617C305D2F05E17A4678E9` |
| `src/telegram_wrapped/analytics/registry.py` | `C3E144D08F48053BDDE9617C586A0994487CB7AC6AECD377997D9BD2111B3132` |
| `src/telegram_wrapped/analytics/quantitative.py` | `F0BC04E86CCC7B499E12500B9251FDAC92331F8825D052CCEFC4349FD8AA875A` |
| `src/telegram_wrapped/analytics/habits.py` | `982B93BF4CF60C0E7892239836AD1DEF672DFEF83DF2A58519C4E1ABF6468CD8` |
| `src/telegram_wrapped/analytics/media_reactions.py` | `8A3ADC0670FF669E1355B8CDA01213CD2D7B6E8C95A0B179793B7A7707D76906` |
| `src/telegram_wrapped/analytics/lexical.py` | `B3A5E2E812A95F674A2E4DF48BCF998A7A35B49883C5CEBB4E4237CCFBB38A6A` |
| `src/telegram_wrapped/analytics/responses.py` | `06E54632487366B1B1BCBB509274C98D7E0B5FDC73050C48AD78A3A1FFA8092E` |
| `tests/test_analytics_quantitative.py` | `41277906974247CAC32A98656D34E38129D98B22D28943E9FA622E8F309C5C9D` |
| `tests/test_analytics_lexical.py` | `899373BF656A327C4D72D3272C1666E54FA5503C28C2DDC43CD92EA840237E62` |
| `tests/test_analytics_responses.py` | `66ACF1C490A4E9AFC4D3BECEE0594332C8FBCDB6CEA73139053A3D7212B5E947` |
| `tests/test_analytics_habits.py` | `1C8AB8E2BE7FED2A050B4DCA2EC144A493E3B6B830AB065B93DF44FD0F7C79E2` |
| `tests/test_analytics_media.py` | `1F87558934AED142867D99E8789D75209DDFBBBC8276C5A41B8E699B34A6358D` |

## Ограничения

- Использовалась только синтетика; реальные переписки, медиа и транскрипции не открывались.
- Размер 200k охватывает около 44 дней, а не весь период анализа.
- `tracemalloc` показывает traced Python allocations, не системный RSS.
- 500k не запускался.
- Групповые времена относятся к предыдущему lexical snapshot и явно не выдаются за текущие.
