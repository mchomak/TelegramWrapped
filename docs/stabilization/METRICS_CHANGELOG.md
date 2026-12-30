# Журнал изменений метрик

## Reaction snapshot attribution (media-reactions-1.2)

For an emoji and target with a known snapshot count, recent attribution rows no longer mark that same snapshot as missing. A synthetic snapshot count of 3 with one recent event now reports total 3 instead of null; recent events are not added to the count. A different emoji without a snapshot remains unknown. This may allow j5 to use e2's known total and e15 comparison features to mark reaction distributions complete; comparison behaviour has not been independently revalidated in this slice. Existing saved runs are not recalculated.

## Отсутствующий вход и покрытие

Синтетический `run_analysis([])` до исправления выдавал 65 unavailable, 45 partial и 32 deferred. При отсутствии сообщений и объявленного покрытия конструкторы media/reactions и lexical выдавали частичные нули без подтверждения отсутствия событий. Они теперь возвращают unavailable с null, пустыми доказательствами и предупреждением; подтверждённое пустое покрытие сохраняет измеримый ноль. Версии `media-reactions-1.0` и `lexical-1.0` повышены до `1.1`. Регрессия `test_absent_input_without_declared_coverage_is_not_confirmed_zero`, контроль покрытия `test_declared_empty_coverage_preserves_confirmed_zero` в tests/test_metrics_qa.py. Значения для непустого входа и субъективные параметры не изменялись. Это не воспроизводит прежние 101 partial/9 unavailable для неизвестной прежней выборки; причины для неё не проверены.


## Additional synthetic QA

Independent raw JSON checks cover selected b1, b2, b3 and b5 fields, including ties and missing timestamps. Other fields, evidence and coverage remain unchecked. Existing RESP tests cover 10/50/60 seconds and per-turn deduplication, not complete d3-d5 verification. The new time checks are not integrated into the protected CLI or real pilot; the previous pilot covered 7 fields across 5 IDs. No real data was processed in this tranche.

## d3 responding-actor breakdown

`habits-1.1` for d3 adds median, observation count and per-kind breakdown by responding actor; existing aggregate fields and coverage status remain unchanged. The 59/60-second synthetic test checks two distinct actor medians, the overall median, the strict d4 threshold and d5 maximum. This is a focused regression, not a real-data validation or complete methodology audit.

## Focused synthetic count reconciliation

Hand-calculated synthetic checks cover selected a3, a4, b3, c1, c10, c11 and e2 fields in `tests/test_metrics_qa_counts.py`. The e2 `media-reactions-1.2` result distinguishes snapshot counts from confirmed recent events and retains an unknown total when a snapshot count is missing. These cases do not validate the entire metrics or establish real-data accuracy. The prior pilot remains 7 fields across 5 IDs, 0 mismatches and 100 samples; manual owner review remains pending.
