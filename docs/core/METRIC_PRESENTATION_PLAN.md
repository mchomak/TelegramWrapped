# План представления метрик L1/L2

Инвентарь до разработки интерфейса: 110 ID (67 L1 и 43 L2). Основан на каталоге, определениях, коде analytics/core и синтетических тестах; инвентарь не подтверждает корректность каждой формулы. Для всех 110 зарегистрирован путь вычисления, но доступность зависит от входных данных, покрытия и настроек. 32 ID L3/L4 отложены и должны оставаться видимыми с соответствующим статусом.

## Как читать инвентарь

Строки описывают базовый результат чата. Приведены реальные ключи Python-полей `value` и непустого `details`. `scalar` — вычисляемое скалярное значение, `...` — динамический ключ или повтор, другие имена без кавычек — вычисленные переменные; их вложенную структуру можно уточнить по ссылке на код. Для каждого результата сохранять и показывать `units`, `scope`, `method_version`, `numerator`, `denominator`, `coverage`, `warnings` и `evidence`. Даты и MessageKey сериализует вызывающий код. Показывать именованные поля и безопасный структурированный резервный вид.

Статусы: `computed`, `partial`, `unavailable`, `not_applicable`, `deferred`, `error`; показывать фактический статус и предупреждения. Null, отсутствующий знаменатель, недоступность и ошибка не равны нулю. Пустой список кандидатов означает лишь, что в доступных данных совпадений не найдено. `coverage` — доля датированных сообщений, не подтверждение полноты архива или ASR; отдельные показатели покрытия выводить рядом с метрикой. Период полуоткрытый, часовой пояс указан в scope. Сохранять все ничьи. Evidence — MessageKey (пространство аккаунта, ID чата и сообщения) или EvidenceRef с ID реакции/detail; разрешать только локально при доступности. Не придумывать доказательства, текст или ссылки. Воспроизведение медиа требует проверенного локального пути. Личный текст, ссылки и ID показывать локально и включать в экспорт только с проверкой приватности.

Семейства: a — объём, b — время и календарь, c — голос и ASR, d — сессии и ответы, e — реакции, эмодзи и стикеры, f/g — лексические кандидаты, h — медиа и ссылки, i — отдельные наблюдения. В b не считать нулями дни вне подтверждённого покрытия. В c отправитель не обязательно говорящий, отсутствие ASR не означает ноль речи. В d показывать пороги, неопределённость границ, выбранные типы ответов и исключения. В e не складывать snapshot и recent. Поверхностные формы, словари и регулярные выражения f/g не доказывают смысл, эмоции, юмор или личностные качества; сохранять partial и предупреждения. i10 содержит только найденные по словарю упоминания мест без координат: карту, геокодирование и посещения не выводить. f10/i9/i10 требуют проверенных словарей имён и мест; g1–g5 — словарь мата; f8 — объявленное покрытие. Без них результат unavailable. i23 — первое наблюдаемое сообщение в выбранном окне, не обязательно начало переписки.

`core/slices.py` поддерживает a1 по автору и месяцу; a2, a3, c1, c2, c3 и c5 — по автору при условиях кода. Авторские срезы a2, c1, c2 и c5 могут стать скаляром, c3 — двумя счётчиками. Неподдержанные срезы имеют статус not_applicable, отсутствующие наблюдаемые проекции — unavailable. Покрытие автора может относиться ко всему чату, как указано в предупреждении. Месячные ряды показывать только при наличии данных, медианы и проценты не складывать. Details и evidence могут содержать личный текст и локальные ссылки; не раскрывать их автоматически в переносимом результате.

## Инвентарь по ID

UI — предложенный основной вид доступных данных; рядом показываются статус, ограничения и evidence. Ссылка на код уточняет вложенные структуры, единицы и условия статуса.

| ID и название из каталога | value; details при наличии | UI | Источник в analytics |
|---|---|---|---|
| `a1` - Общее количество сообщений | `scalar ; details: {'by_actor': scalar, 'by_type': scalar, 'unknown_author_messages': scalar, 'conflicted_keys_excluded': scalar}` | Число и подробности | `quantitative.py:229` |
| `a2` - Соотношение сообщений | `{'by_actor': {...: scalar / null}, 'counts': scalar, 'unknown': scalar}` | Показатель и таблица подробностей | `quantitative.py:231` |
| `a3` - Общее количество слов | `selected_words ; details: {'by_mode': words_by_mode, 'by_actor': scalar, 'tokenizer': 'unicode alphabetic token; excludes URLs, @handles and numeric-only runs'}` | Число и подробности | `quantitative.py:232` |
| `a4` - Количество написанных символов | `{'including_spaces': written_chars, 'excluding_whitespace': written_chars_no_spaces, 'by_actor': scalar} ; details: {'channel': 'written'}` | Показатель и таблица подробностей | `quantitative.py:233` |
| `a5` - Эквивалент книги | `{'total_pages': scalar, 'written_pages': scalar, 'spoken_pages': scalar} ; details: {'words_per_page': scalar, 'by_mode': words_by_mode}` | Показатель и таблица подробностей | `quantitative.py:234` |
| `a6` - Среднее количество сообщений в день | `{'messages_per_covered_day': scalar / null, 'messages_per_active_day': scalar / null, 'covered_days': day_denominator, 'observed_days': active_days}` | Показатель и таблица подробностей | `quantitative.py:240` |
| `a7` - Количество сообщений каждого типа | `{'by_type': scalar, 'unknown_type_count': scalar}` | Показатель и таблица подробностей | `quantitative.py:241` |
| `a8` - Соотношение устного и письменного общения | `{'written_words': scalar, 'spoken_words': scalar, 'written_fraction': scalar / null, 'spoken_fraction': scalar / null}` | Показатель и таблица подробностей | `quantitative.py:242` |
| `a9` - Самый многословный участник | `{'leaders': leaders, 'words': max_words, 'by_actor': scalar, 'unknown_author_words': scalar}` | Показатель и таблица подробностей | `quantitative.py:246` |
| `a10` - Количество дней на связи | `active_days ; details: {'dates': [scalar ...]}` | Число и подробности | `quantitative.py:247` |
| `b1` - Любимое время общения | `{'leaders': scalar, 'by_hour': {...: scalar}}` | График и таблица | `quantitative.py:262` |
| `b2` - День, когда мы не замолкали | `{'dates': [scalar ...], 'count': max_day_count, 'message_ids': {...: [scalar ...]}}` | Рекорд, время и подтверждения | `quantitative.py:265` |
| `b3` - Самый активный месяц | `{'leaders': scalar, 'by_month': scalar, 'max_count': max_month, 'complete_coverage': full_coverage}` | График и таблица | `quantitative.py:267` |
| `b4` - Самый активный день недели | `{'leaders': [weekday ...] / [], 'counts': {...: scalar}, 'covered_days': scalar, 'average_per_covered_day': weekday_averages}` | График и таблица | `quantitative.py:271` |
| `b5` - Любимый сезон общения | `{'leaders': scalar, 'counts': {...: scalar}, 'covered_days': {...: scalar}}` | График и таблица | `quantitative.py:273` |
| `b6` - Ночные разговоры | `{'night_count': night_total, 'dated_count': scalar, 'fraction': scalar / null, 'by_actor': night_by_actor}` | Показатель и таблица подробностей | `quantitative.py:276` |
| `b7` - Кто чаще пишет ночью | `{'by_actor': {...: {'night_count': count, 'share_of_night': scalar / null, 'share_of_actor_messages': scalar / null}}}` | Показатель и таблица подробностей | `quantitative.py:277` |
| `b8` - Самое позднее ночное сообщение | `{'local_time': scalar / null, 'dates': scalar, 'authors': scalar, 'message_ids': [scalar ...]}` | Рекорд, время и подтверждения | `quantitative.py:280` |
| `b9` - Утренние разговоры | `{'morning_count': scalar, 'dated_count': scalar, 'fraction': scalar / null, 'by_actor': scalar}` | Показатель и таблица подробностей | `quantitative.py:281` |
| `b10` - Будни против выходных | `{'weekdays': {'count': workday_count, 'covered_days': weekday_covered_days, 'average': scalar / null}, 'weekend': {'count': weekend_count, 'covered_days': weekend_days, 'average': scalar / null}}` | График и таблица | `quantitative.py:286` |
| `b11` - Самая активная неделя | `{'leaders': [scalar ...] / [], 'by_window': {...: count}, 'count': max_week}` | График и таблица | `quantitative.py:290` |
| `b12` - Календарь общения | `{'calendar': calendar, 'zero_days_included': full_coverage}` | Календарь и таблица дат | `quantitative.py:292` |
| `b13` - Динамика общения за год | `{'by_month': scalar, 'by_actor_month': scalar, 'covered_months': scalar, 'incomplete_coverage': scalar}` | График и таблица | `quantitative.py:293` |
| `b14` - Самый насыщенный час | `{'count': peak_count / null, 'message_ids': [scalar ...], 'window_seconds': scalar}` | Рекорд, время и подтверждения | `quantitative.py:295` |
| `c1` - Сколько часов мы наболтали | `{'hours': scalar, 'seconds': total_audio_seconds, 'known_duration_messages': scalar, 'duration_unknown_messages': scalar, 'round_video_seconds': scalar} ; details: {'by_actor_seconds': scalar}` | Показатель и таблица подробностей | `quantitative.py:305` |
| `c2` - Кто больше говорил | `{'by_actor_seconds': scalar, 'leaders': scalar, 'speaker_identity': 'message sender; actual recorded speaker is not known'}` | Показатель и таблица подробностей | `quantitative.py:306` |
| `c3` - Количество голосовых сообщений | `{'voice_message': scalar, 'audio': scalar, 'by_actor': {...: {'voice_message': scalar, 'audio': scalar}}}` | Показатель и таблица подробностей | `quantitative.py:308` |
| `c4` - Самое длинное голосовое | `{'duration_seconds': longest_voice, 'messages': [{'key': scalar, 'actor_id': scalar, 'timestamp': scalar / null, 'media_path': scalar} ...]}` | Рекорд, время и подтверждения | `quantitative.py:311` |
| `c5` - Средняя длительность голосового | `{'mean_seconds': scalar / null, 'known_duration_count': scalar, 'by_actor': {...: {'seconds': scalar, 'known_duration_count': scalar, 'mean_seconds': scalar}}}` | Показатель и таблица подробностей | `quantitative.py:318` |
| `c6` - Количество произнесённых слов | `{'spoken_words': scalar, 'by_actor': scalar, 'by_type': scalar, 'media_files': scalar, 'completed_nonempty_asr_files': scalar, 'asr_coverage_fraction': scalar / null, 'known_duration_seconds': known_asr_duration, 'duration_coverage_files': scalar}` | Показатель и таблица подробностей | `quantitative.py:333` |
| `c7` - Скорость речи | `{'words_per_minute': spoken_speed, 'spoken_words_with_known_duration': scalar, 'duration_seconds': known_asr_duration, 'eligible_files': scalar, 'by_actor_words_per_minute': scalar}` | Показатель и таблица подробностей | `quantitative.py:335` |
| `c8` - Самый разговорчивый день | `{'date': scalar / null, 'dates': scalar, 'duration_seconds': max_talk}` | Рекорд, время и подтверждения | `quantitative.py:343` |
| `c10` - Количество видеокружков | `{'count': scalar, 'by_actor': scalar}` | Показатель и таблица подробностей | `quantitative.py:344` |
| `c11` - Суммарная длительность кружков | `{'duration_seconds': scalar, 'known_duration_count': scalar, 'unknown_duration_count': scalar}` | Показатель и таблица подробностей | `quantitative.py:346` |
| `c16` - Кто предпочитает говорить, а не писать | `{'by_actor': {...: {'voice_message': scalar, 'audio': scalar, 'video_message': scalar, 'message_count': scalar, 'voice_fraction': scalar / null, 'audio_fraction': scalar / null, 'video_message_fraction': scalar / null}}}` | Показатель и таблица подробностей | `quantitative.py:347` |
| `c17` - Серия голосовых подряд | `{max_run, runs: [[MessageKey]], actors, gap_seconds}` | Рекорд, время и подтверждения | `quantitative.py:348` |
| `d1` - Кто чаще начинает разговор | `{'by_actor': scalar, 'eligible_sessions': scalar, 'incomplete_left_sessions': incomplete_left}` | Показатель и таблица подробностей | `habits.py:116` |
| `d2` - Кто чаще заканчивает разговор | `{'by_actor': scalar, 'eligible_sessions': scalar, 'incomplete_right_sessions': incomplete_right}` | Показатель и таблица подробностей | `habits.py:117` |
| `d3` - Медианное время ответа | `{'median_seconds': median, 'observations': scalar, 'by_kind': by_kind}` | Показатель и таблица подробностей | `habits.py:128` |
| `d4` - Молниеносные ответы | `{'fast_count': fast, 'eligible_count': scalar, 'fraction': scalar / null, 'threshold_seconds': scalar}` | Показатель и таблица подробностей | `habits.py:130` |
| `d5` - Самое долгое ожидание ответа | `{'max_seconds': maximum, 'winners': [{'source_turn_id': scalar, 'responding_actor_id': scalar, 'kind': scalar, 'target_key': scalar, 'event_id': scalar, 'elapsed_seconds': scalar} ...], 'late_exclusions': [item ...]}` | Рекорд, время и подтверждения | `habits.py:133` |
| `d6` - Самый длинный монолог | `{'maximum_messages': max_turn, 'leaders': [{'actor_id': scalar, 'count': scalar, 'keys': scalar} ...]}` | Рекорд, время и подтверждения | `habits.py:139` |
| `d7` - Кто чаще отправляет несколько сообщений подряд | `{'by_actor': d7}` | Показатель и таблица подробностей | `habits.py:144` |
| `d8` - Количество отдельных разговоров | `{'session_count': scalar, 'incomplete_boundary_sessions': scalar, 'sessions': [{'session_id': scalar, 'message_keys': scalar, 'incomplete_left': scalar, 'incomplete_right': scalar} ...]}` | Показатель и таблица подробностей | `habits.py:146` |
| `d9` - Самый продолжительный диалог | `{'duration_seconds': longest_duration, 'winners': [{'session_id': scalar, 'start_at': scalar, 'end_at': scalar, 'message_count': scalar, 'message_keys': scalar} ...]}` | Рекорд, время и подтверждения | `habits.py:151` |
| `d10` - Самый насыщенный диалог | `{'message_count': busiest, 'winners': [{'session_id': scalar, 'duration_seconds': scalar, 'actors': scalar, 'message_keys': scalar} ...]}` | Рекорд, время и подтверждения | `habits.py:155` |
| `d11` - Самая длинная серия общения | `{'by_chat': streak_result, 'longest_streak_days': scalar}` | Рекорд, время и подтверждения | `habits.py:159` |
| `d12` - Самый долгий период молчания | `{'max_internal_gap_seconds': maximum_gap, 'longest_gap': scalar / null, 'ties': gap_winners, 'long_pauses_separate': pauses}` | Рекорд, время и подтверждения | `habits.py:181` |
| `d13` - Кто возвращает разговор к жизни | `{'by_actor': scalar, 'long_pauses': pauses}` | Показатель и таблица подробностей | `habits.py:189` |
| `d14` - Количество ответов на конкретные сообщения | `{'reply_count': scalar, 'resolved_count': scalar, 'unresolved_count': scalar, 'by_actor': scalar}` | Показатель и таблица подробностей | `habits.py:193` |
| `d15` - Кто чаще задаёт вопросы | `{'by_actor': scalar, 'heuristic': 'question punctuation or Russian marker ли/неужели/разве', 'spoken_punctuation_is_not_reliable': scalar}` | Показатель и таблица подробностей | `habits.py:209` |
| `d16` - Самое длинное текстовое сообщение | `{'characters': max_chars, 'winners': [{'key': scalar, 'actor_id': scalar, 'timestamp': scalar, 'text': text} ...]}` | Рекорд, время и подтверждения | `habits.py:214` |
| `d17` - Средняя длина сообщения | `{'by_actor': scalar}` | Показатель и таблица подробностей | `habits.py:226` |
| `d18` - Кто чаще редактирует сообщения | `{'by_actor': scalar, 'edited_count': scalar, 'history_completeness': 'unknown_without_export_edit_history'}` | Показатель и таблица подробностей | `habits.py:228` |
| `d19` - Количество одновременных сообщений | `{'pair_count': scalar, 'unique_message_count': scalar, 'pairs': [{'first_key': scalar, 'second_key': scalar, 'difference_seconds': seconds} ...]}` | Рекорд, время и подтверждения | `habits.py:245` |
| `e1` - Любимые реакции | `{'top': [{'key': key, 'count': count, 'custom': scalar} ...], 'snapshot': scalar}` | Показатель и таблица подробностей | `media_reactions.py:206` |
| `e2` - Количество поставленных реакций | `{'snapshot_total': scalar / null, 'snapshot_known_total': scalar, 'confirmed_recent_events': scalar, 'by_actor_recent_events': scalar, 'unattributed_snapshot_count': unattributed, 'missing_snapshot_count_rows': no_snapshot}` | Показатель и таблица подробностей | `media_reactions.py:207` |
| `e3` - Любимая реакция каждого | `{'by_actor': e3, 'counts_by_actor': {...: scalar}}` | Показатель и таблица подробностей | `media_reactions.py:217` |
| `e5` - Кто чаще реагирует | `{'by_actor': scalar, 'unknown_actor_count': unattributed}` | Показатель и таблица подробностей | `media_reactions.py:218` |
| `e6` - Любимые эмодзи в тексте | `{'top': [{'emoji': emoji, 'count': count} ...], 'count': scalar}` | Показатель и таблица подробностей | `media_reactions.py:232` |
| `e7` - Количество отправленных эмодзи | `{'total': scalar, 'by_actor': {...: scalar}, 'unknown_author_count': scalar}` | Показатель и таблица подробностей | `media_reactions.py:233` |
| `e8` - Уникальные эмодзи | `{'unique_count': scalar, 'unique': scalar, 'by_actor': {...: scalar}}` | Показатель и таблица подробностей | `media_reactions.py:234` |
| `e9` - Самое эмоциональное сообщение | `{'max_count': max_emoji_count / null, 'message_keys': [scalar ...], 'meaning': 'emoji count, not emotional state'}` | Рекорд, время и подтверждения | `media_reactions.py:237` |
| `e10` - Любимые стикеры | `{'top': [{'key': key, 'count': count} ...], 'known_identity_sends': scalar, 'unknown_identity_sends': unknown_stickers}` | Показатель и таблица подробностей | `media_reactions.py:250` |
| `e11` - Количество отправленных стикеров | `{'count': scalar, 'by_actor': scalar}` | Показатель и таблица подробностей | `media_reactions.py:251` |
| `e12` - Любимые наборы стикеров | `{'top': [{'pack_id': pack_id, 'name': scalar, 'count': count} ...], 'unknown_pack_sends': no_pack}` | Показатель и таблица подробностей | `media_reactions.py:266` |
| `e13` - Любимые GIF | `{'top': [{'key': key, 'count': count} ...], 'unknown_identity_sends': unknown_gif}` | Показатель и таблица подробностей | `media_reactions.py:278` |
| `e14` - Самый быстрый ответ реакцией | `{'seconds': quickest, 'responses': [{'target': scalar, 'reaction_id': scalar, 'actor_id': scalar} ...]}` | Рекорд, время и подтверждения | `media_reactions.py:299` |
| `f1` - Любимые слова | `[{term, count, surface_forms}]` | Таблица кандидатов и частот | `lexical.py:259` |
| `f2` - Любимые слова каждого участника | `{actor: [{term, count, surface_forms, per_1000_words, examples}]}` | Таблица кандидатов и частот | `lexical.py:277` |
| `f3` - Фирменное слово друга | `[{term, count_by_actor, rate_per_1000_by_actor, rate_ratio, leading_actor}] ; details: {'words_by_actor': scalar, 'minimum_words': scalar}` | Таблица кандидатов и частот | `lexical.py:296` |
| `f5` - Любимые выражения | `{2..5: [{phrase, count}]} ; details: {'by_channel': {...: {...: {...: scalar}}}}` | Таблица кандидатов и частот | `lexical.py:312` |
| `f7` - Количество уникальных слов | `{'written': {'unique_normalized_forms': scalar}, 'spoken': {'unique_normalized_forms': scalar}, 'combined': {'unique_normalized_forms': scalar}, 'unique_lemmas': null}` | Таблица кандидатов и частот | `lexical.py:319` |
| `f8` - Слова, которые вы переняли друг у друга | `null or [{term, earlier_actor, later_actor, earlier_month, later_months, earlier_rate, later_rates, observed_months: [{month,count,words,rate}], interpretation}]` | Таблица кандидатов и частот | `lexical.py:386` |
| `f9` - Самое длинное слово | `null / {'token': scalar, 'letter_count': scalar, 'message_key': scalar}` | Таблица кандидатов и частот | `lexical.py:325` |
| `f10` - Самое часто упоминаемое имя | `null or [{entity, count}]` | Таблица кандидатов и частот | `lexical.py:411` |
| `f11` - Любимые обращения друг к другу | `[{'term': k, 'count': v, 'evidence': scalar} ...]` | Таблица кандидатов и частот | `lexical.py:422` |
| `f12` - Любимые слова-паразиты | `[{'term': term, 'count': count, 'per_1000_words': scalar / null} ...]` | Таблица кандидатов и частот | `lexical.py:430` |
| `f15` - Самые длинные повторения букв | `[{token, max_repeat_run, message_key}]` | Таблица кандидатов и частот | `lexical.py:432` |
| `f16` - Количество английских слов | `{'latin_token_count': scalar, 'confirmed_english_count': scalar, 'confirmed_words': scalar}` | Таблица кандидатов и частот | `lexical.py:437` |
| `f17` - Самая часто повторяемая фраза | `[{'phrase': phrase, 'count': count, 'evidence': scalar} ...] ; details: {'by_channel': {...: {...: scalar}}}` | Таблица кандидатов и частот | `lexical.py:455` |
| `f18` - Изменение любимых слов по месяцам | `[{month, actor_id, term, count, per_1000_words}]` | Таблица кандидатов и частот | `lexical.py:463` |
| `f20` - Облако слов | `{overall: [{term, count, surface_forms}], by_actor: {actor: [rank rows]}, by_channel: {written/spoken: [rank rows]}}` | Таблица кандидатов и частот | `lexical.py:475` |
| `g1` - Количество матерных слов | `null or {total_count, by_channel, by_actor}` | Таблица кандидатов и частот | `lexical.py:500` |
| `g2` - Кто больше матерится | `null or {actor: {count, per_1000_words}}` | Таблица кандидатов и частот | `lexical.py:500` |
| `g3` - Любимое матерное слово | `null or [{term, count}]` | Таблица кандидатов и частот | `lexical.py:500` |
| `g4` - Самый матерный день | `null or {date, count, ties}` | Таблица кандидатов и частот | `lexical.py:500` |
| `g5` - Самое матерное сообщение | `null or {message_key, count, matched_forms} ; details: {original_text_lookup, original_text_included, lookup_guidance}` | Таблица кандидатов и частот | `lexical.py:500` |
| `g6` - Сколько раз вы смеялись в переписке | `{total_groups, by_channel, by_actor}` | Таблица кандидатов и частот | `lexical.py:500` |
| `g7` - Любимый способ смеяться | `[{marker, count}]` | Таблица кандидатов и частот | `lexical.py:500` |
| `g8` - Самое длинное текстовое выражение смеха | `null or {length, text, message_key}` | Таблица кандидатов и частот | `lexical.py:500` |
| `g9` - Кто чаще использует маркеры смеха | `{actor: {count, per_1000_words}}` | Таблица кандидатов и частот | `lexical.py:500` |
| `g10` - День с наибольшим количеством смеха | `{date, count, ties}` | Таблица кандидатов и частот | `lexical.py:500` |
| `g11` - Кто чаще благодарит | `{total_groups, by_actor, by_channel}` | Таблица кандидатов и частот | `lexical.py:500` |
| `g12` - Кто чаще извиняется | `{total_groups, by_actor, by_channel}` | Таблица кандидатов и частот | `lexical.py:500` |
| `g13` - Количество пожеланий доброго утра и спокойной ночи | `{morning_count, night_count, by_actor, by_channel}` | Таблица кандидатов и частот | `lexical.py:500` |
| `g14` - Любимые комплименты | `[{term, count, evidence}]` | Таблица кандидатов и частот | `lexical.py:500` |
| `g15` - Самые выразительные сообщения | `[{message_key, exclamation_count, emoji_cluster_count, caps_token_count, repeated_letter_groups, score}]` | Таблица кандидатов и частот | `lexical.py:490` |
| `h1` - Количество фотографий | `{'count': scalar, 'by_actor': {...: scalar}}` | Показатель и таблица подробностей | `media_reactions.py:312` |
| `h2` - Количество видео | `{'count': scalar, 'by_type': {...: scalar}}` | Показатель и таблица подробностей | `media_reactions.py:314` |
| `h3` - Сколько гигабайт вы отправили | `{'known_bytes': size_sum / null, 'decimal_gigabytes': scalar / null, 'known_size_messages': scalar, 'unknown_size_messages': scalar}` | Показатель и таблица подробностей | `media_reactions.py:318` |
| `h4` - Количество пересланных сообщений | `{'forward_count': scalar, 'by_actor': scalar, 'by_origin_kind': scalar}` | Показатель и таблица подробностей | `media_reactions.py:320` |
| `h5` - Количество ссылок | `{'total_occurrences': scalar, 'by_actor': scalar, 'forwarded_occurrences': scalar, 'occurrences': [{'message_key': scalar, 'host': host, 'url': raw} ...]}` | Показатель и таблица подробностей | `media_reactions.py:322` |
| `h6` - Любимые сайты | `{'top': [{'host': host, 'count': count} ...]}` | Показатель и таблица подробностей | `media_reactions.py:324` |
| `h11` - Количество отправленных документов | `{'count': scalar, 'by_mime_or_extension': scalar}` | Показатель и таблица подробностей | `media_reactions.py:332` |
| `h13` - Самый насыщенный медиафайлами день | `{'date': scalar / null, 'dates': dates, 'count': max_count, 'by_type': {...: scalar}}` | Рекорд, время и подтверждения | `media_reactions.py:342` |
| `h14` - Самый часто пересылаемый файл | `{'top': [{'sha256': digest, 'count': count} ...], 'unknown_forward_files': unknown_forward_files, 'non_forward_files': non_forward_files}` | Показатель и таблица подробностей | `media_reactions.py:359` |
| `i9` - Самые обсуждаемые люди | `null or [{entity, count}]` | Таблица кандидатов и частот | `lexical.py:412` |
| `i10` - Самые обсуждаемые места | `null or [{entity, count}]` | Таблица кандидатов и частот | `lexical.py:413` |
| `i23` - Первое сообщение анализируемого периода | `{timestamp, message_keys: [MessageKey], authors}` | Рекорд, время и подтверждения | `media_reactions.py:302` |

## Условные статусы и интерпретация

- a2/a9 сохраняют неизвестных авторов; a6 использует оценку при неполном покрытии; a8 частична при отсутствующем ASR. a5 — 250 слов на страницу; a3 использует выбранный корпус, a4 — письменные символы.
- b3–b5 и b10–b13 зависят от покрытия; b12 включает нулевые дни только при полном покрытии. b6/b7 — 00:00–06:00, b9 — 06:00–12:00. b11 — скользящие семь дней, b14 — 3600 секунд.
- c1/c2/c4/c5/c8/c11 зависят от известных длительностей; c6/c7 также от ASR. c1 отдельно показывает секунды кружков; c3 — аудио и голосовые; c16 — доли типов медиа; c17 зависит от дат и разрыва сессии.
- d1/d2 исключают неподтверждённые границы сессий; d3–d5 используют выбранные ответы и могут быть unavailable. d8–d10 сохраняют признаки границ; d11–d13 зависят от покрытия; d14 различает разрешённые и неразрешённые ответы. d15 — кандидаты вопросов; d18 частична из-за неизвестной истории редактирования; d19 отдельно считает пары и уникальные сообщения.
- e1–e5 относятся к snapshot и известным recent-авторам. e6–e9 — частичное приближение Unicode-кластеров; e9 считает эмодзи. e10/e12/e13 могут быть partial при неизвестной идентичности. e14 требует датированную реакцию с автором и секундной точностью.
- f1–f3/f5/f7–f8/f11–f12/f15–f18/f20 — поверхностные или правиловые кандидаты, обычно partial; f7 не возвращает число лемм. f8 не доказывает заимствование. f10/i9/i10 и g1–g5 без соответствующего словаря unavailable. g6–g15 — частичные текстовые и стилевые эвристики. f15 и g15 используют письменный текст; f16 различает латинские токены и подтверждённые словарём английские слова.
- h3 unavailable без медиа-кандидатов на размер и partial при неизвестных размерах. h5/h6 считают упоминания URL; ссылки не открывать. h14 сохраняет неизвестные идентичности. i23 может быть unavailable без датированных сообщений и partial без подтверждённого покрытия.

Результат может содержать личные тексты, URL и пути медиа. Сохранять локальные подтверждения и предупреждения с учётом правил экспорта; share не гарантирует анонимности.
