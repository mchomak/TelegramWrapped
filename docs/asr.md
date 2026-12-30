# Локальная расшифровка в Windows

Команды выполняются в PowerShell из корня проекта. Экспорты не изменяются; результаты и индекс конфиденциальны. Не передавайте их в облако и не добавляйте в Git. До запуска проверьте свободное место для модели, временных файлов и результатов. Для установки нужны сеть и NVIDIA GPU; обработка использует локальные файлы модели.

## Установка

Проверьте Python 3.11 (`python --version`), драйвер и GPU (`nvidia-smi`), локальные библиотеки CUDA 12 и cuDNN 9. Зафиксированы Faster Whisper 1.2.1 и CTranslate2 4.6.2. CPU fallback не применяется. Скрипты не меняют драйвер и настройки питания.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe .\scripts\install_model.py
```

Активация `.venv` не требуется. Установщик проверяет хеши модели Systran/faster-whisper-large-v3 на ревизии `edaa852ec7e145841d8ffdb056a99866b5f0a478`.

Лицензии: [Faster Whisper, MIT](https://github.com/SYSTRAN/faster-whisper/blob/master/LICENSE), [CTranslate2, MIT](https://github.com/OpenNMT/CTranslate2/blob/master/LICENSE), [карточка ревизии весов, MIT](https://huggingface.co/Systran/faster-whisper-large-v3/tree/edaa852ec7e145841d8ffdb056a99866b5f0a478), [CUDA Toolkit EULA](https://docs.nvidia.com/cuda/eula/index.html), [cuDNN SDK EULA](https://docs.nvidia.com/deeplearning/cudnn/latest/reference/eula.html). У драйверов и компонентов NVIDIA собственные условия. Открытые веса не подтверждают доступность обучающих данных.

## Запуск

```powershell
.\scripts\transcribe.ps1 scan
.\scripts\transcribe.ps1 run --limit 5
.\scripts\transcribe.ps1 run
.\scripts\transcribe.ps1 summary
.\scripts\transcribe.ps1 run --retry-errors
.\scripts\transcribe.ps1 run --force --chat "CHAT_ID" --message "MESSAGE_ID"
```

Сначала выполните `scan` и короткий пробный прогон; полный запуск выполняет владелец. Сканирование вычисляет SHA-256 локальных медиа и может занимать время. Повторный запуск пропускает проверенные результаты с прежними источником и настройками. `--retry-errors` выбирает ошибки, включая исправленный файл той же записи. `--force` повторяет выбранные записи, сохраняя прежний корректный результат при неудаче. Новое содержимое или настройки создают отдельную версию. `--limit` ограничивает число попыток.

`Ctrl+C` останавливает программу; повторите команду для продолжения. Тест с синтетическими записями моделирует прерывание между файлами, но не физическое отключение питания. `--decode-timeout` ограничивает декодирование одной записи (по умолчанию 300 секунд). `--max-audio-seconds` ограничивает длительность декодированного аудио (по умолчанию 7200 секунд); превышение даёт код `decoded_audio_too_long`. Лимит влияет на использование оперативной памяти и временного диска. Режим сна компьютера настраивается владельцем.

По умолчанию поиск начинается в корне проекта с `2025-12-01T00:00:00` включительно в `Europe/Moscow`; верхней границы нет. Заданная верхняя граница исключается. Кавычки сохраняют пробелы в путях:

```powershell
.\scripts\transcribe.ps1 scan --root "D:\Telegram Exports" --since "2025-12-01T00:00:00" --until "2026-01-01T00:00:00" --timezone Europe/Moscow --export-timezone Europe/Moscow
.\scripts\transcribe.ps1 run --root "D:\Telegram Exports" --language ru --limit 5
```

`--language auto` включает определение языка, `--compute-type int8_float16` выбирает менее требовательный режим. Фильтры `--chat` и `--message` выбирают идентификаторы; `--help` показывает параметры. Индекс находится в `data_local`, JSON в `output`, модель в `models/large-v3`. Пути `--state` и `--output` могут быть вне корня сканирования; внутри него допускаются только стандартные каталоги `data_local` и `output`. Для `summary` передайте те же нестандартные пути, если использовали их при запуске.

## Результаты и диагностика

`data_local/progress.sqlite3` хранит индекс, `data_local/run.log` — агрегатный технический прогресс. Имена JSON состоят из хешей. Файлы `.pending-*` после принудительного завершения могут остаться; они не считаются результатом. SQLite хранит статусы `completed`, `no_audio`, `no_speech`, `missing_media`, `error`, `interrupted`; `summary` также показывает `invalid_result` для повреждённого или несоответствующего файла. JSON создаётся только для `completed`, `no_audio` и `no_speech`.

Числа статусов относятся к версиям заданий. `transcribed` считает уникальные ключи записей с проверенным `completed`, объединяя версии содержимого и настроек. Изменившиеся метаданные сообщения или конфликтные варианты экспорта могут получить разные ключи и учитываться отдельно. Старые версии без ключа показываются отдельно как `transcribed_unidentified_versions`.

Прогресс использует длительность декодированного аудио при её наличии и показывает число ошибок, переходы на `int8_float16`, скорость и приблизительную ETA. До двух полезных примеров ETA неизвестна; оценка не гарантирует время окончания. Предупреждения и журнал не содержат текстов сообщений и путей. При ошибке CUDA проверьте `nvidia-smi`, драйвер и библиотеки CUDA/cuDNN.

CLI задаёт автономный режим Hugging Face и блокирует операции Python `socket` через audit hook. Декодирование работает в отдельном процессе с ограничением протоколов; это отдельная защита нативного декодера, а не доказательство отсутствия сетевой активности всего установленного ПО. После установки используйте обработку без сети.

## Формат JSON версии 1

Каждый JSON содержит `schema_version`, `job_id`, `source`, `source_sha256`, `model_name`, `completed_at` (UTC ISO 8601) и `engine_signature`. `source` включает идентификаторы источника, чата, сообщения и отправителя при наличии, дату, тип и относительный путь медиа. Подпись движка содержит ревизию и хеши модели, версии библиотек и настройки обработки. Эти данные, пути и текст могут быть конфиденциальными.

`status`: `completed`, `no_audio` или `no_speech`. `text` — исходный текст модели; `segments` содержит `start`, `end`, `text`, `avg_logprob`, `no_speech_prob`, `compression_ratio`, `words`. Поля слова: `start`, `end`, `word`, `probability`. Сохраняются также `language`, `effective_compute_type`, `quality_flags`, `processing_seconds`, `decoded_duration_seconds`; для обработанного аудио могут присутствовать `language_probability`, `engine`, `model_revision`. Пустые поля `no_audio` не означают обнаруженную речь. Отправитель сообщения не обязательно является говорящим.

## Проверка GPU на публичном примере

На RTX 4060 (8188 MiB, драйвер 610.88) выполнен короткий FP16 smoke test на [публичной русской записи](https://commons.wikimedia.org/wiki/File:Ru-dialog_1.ogg) длительностью 17,766 с: 9 сегментов и 31 слово с временными метками, 10,515 с на файл включая первую загрузку модели. Три записи вместе с проверками `no_audio` и `no_speech` заняли 13,41 с. Суммарная память GPU до теста — 1534 MiB, пик — 5763 MiB. Это измерение примера, не прогноз времени или качества на других архивах.
