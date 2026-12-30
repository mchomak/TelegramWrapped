# Docker и PostgreSQL

Compose запускает `postgres`, одноразовый `migrate`, `backend` и `worker`. Python 3.12.11, PostgreSQL 17.6 и psycopg 3.2.13 закреплены отдельно от ASR. Контекст сборки ограничен исходниками приложения, UI и двумя документами метрик. Приложение работает от непривилегированного пользователя; роль `tw_app` не создаёт схему, миграции выполняет `tw_migrator`. БД и worker подключены только к внутренней сети, порт PostgreSQL не опубликован. Backend дополнительно подключён к ingress-сети для публикации loopback; при старте он удаляет маршруты по умолчанию и запускает Python от UID/GID 10001 без capabilities и с no-new-privileges. Внешний DNS не пересылается; Docker DNS разрешает имена сервисов. Панель доступна только через `127.0.0.1`; внутренний интерфейс контейнера слушает `0.0.0.0`. Проверка postgres использует `pg_isready`, миграция ждёт её, а backend и worker ждут успешную миграцию. `/healthz` проверяется самим backend; работоспособность всего пользовательского сценария требует отдельной проверки.

Тома Compose `postgres_data`, `app_data`, `output_data` сохраняют БД, состояние приложения и отчёты отдельно. Каталог источников монтируется в `/imports` только для чтения; выбирайте именно разрешённый корень. Данные остаются локальными, однако Docker Desktop, резервные копии и доступ администратора ОС находятся за пределами защиты приложения.

## Подготовка и запуск в PowerShell

Из корня проекта скопируйте `.env.example` в `.env`, задайте три **разных** случайных длинных пароля только из букв и цифр и существующий абсолютный `TW_IMPORT_DIR`. Это ограничение делает пароли безопасными для подстановки в URI. Не публикуйте `.env`; `docker compose config` без `--quiet` и инспекция контейнеров показывают параметры, включая пароли. Роли и пароли создаются только при первой инициализации пустого тома PostgreSQL; изменение `.env` не меняет пароли в существующей БД. Для смены паролей требуется отдельная управляемая процедура в PostgreSQL и согласование конфигурации всех сервисов.

```powershell
Copy-Item .env.example .env
# Отредактируйте .env локально перед продолжением.
docker compose config --quiet
docker compose build
docker compose up -d
```

Откройте `http://127.0.0.1:8765` (либо порт `TW_HOST_PORT`, если 8765 занят). При первом запуске владелец вручную проверяет выбранный узкий каталог источников и состояние пустой панели. Реальный batch запускает только владелец после приёмки методик. Пилот: 7 проверенных полей, 0 расхождений, 100 образцов; актуальные статусы приведены в docs/stabilization/METRICS_QA_MATRIX.md, подробный отчёт хранится локально.

Команды без удаления данных:

```powershell
docker compose ps
docker compose restart backend worker
docker compose stop
docker compose up -d
docker compose down
```

Не используйте `down -v`: тома содержат данные. Миграцию можно повторить командой `docker compose run --rm migrate`; она должна быть идемпотентна. Замена базы SQLite, реальные архивы и старые результаты автоматически не удаляются и не импортируются.

Если Docker сообщает об исчерпании пулов сетей, проверьте пересечения с сетями Docker и маршрутами хоста и используйте собственный временный Compose override с не пересекающейся RFC1918-подсетью. Не удаляйте чужие сети. При синтетическом тесте использовался отдельный проект `twsynthetic1230` с временным override, пустым каталогом источников и отдельным томом. Этот проект и том не являются рабочими данными; том намеренно не удалён.

## Логическая резервная копия и проверочное восстановление

Выберите защищённый локальный каталог для копии вне Git. Команды ниже используют файл внутри контейнера PostgreSQL, затем копируют его на хост; оба файла содержат приватную БД. Укажите свой путь вместо `<private-backup-directory>`, не передавайте его в отчёты. Не используйте PowerShell pipe для бинарного дампа.

```powershell
$pg = docker compose ps -q postgres
docker compose exec -T postgres pg_dump -U tw_admin -d telegram_wrapped -Fc -f /tmp/telegram-wrapped-backup.dump
docker cp "${pg}:/tmp/telegram-wrapped-backup.dump" "<private-backup-directory>/telegram-wrapped-backup.dump"
```

Проверяйте восстановление только в отдельную новую БД, никогда поверх рабочей. Имя ниже должно быть свободно; команда создания завершится ошибкой, если оно занято. Дамп должен оставаться в `/tmp` контейнера либо быть скопирован туда обратно через `docker cp`.

```powershell
'CREATE DATABASE tw_restore_check OWNER tw_migrator;' | docker compose exec -T postgres psql -U tw_admin -d postgres -v ON_ERROR_STOP=1
docker compose exec -T postgres pg_restore -U tw_admin -d tw_restore_check --no-owner --no-acl --exit-on-error /tmp/telegram-wrapped-backup.dump
```

Сверьте в отдельной БД счётчики и идентификаторы run с исходными, не выводя их в общие логи. Эти команды проверяют содержимое, а не восстановление ролей и прав; для ввода восстановленной БД в работу требуется отдельно восстановить владельцев и права и проверить приложение. Контейнерный `/tmp` не является постоянным хранилищем резервных копий.

Документация: [Compose startup order](https://docs.docker.com/compose/how-tos/startup-order/), [Psycopg installation](https://www.psycopg.org/psycopg3/docs/basic/install.html), [PostgreSQL pg_dump](https://www.postgresql.org/docs/17/app-pgdump.html), [pg_restore](https://www.postgresql.org/docs/17/app-pgrestore.html).

Пример отдельного override-файла для исчерпанных пулов (значения подсетей замените на две свободные, предварительно проверив сети Docker и маршруты хоста):

```yaml
networks:
  private:
    ipam:
      config:
        - subnet: 10.240.0.0/28
  ingress:
    ipam:
      config:
        - subnet: 10.240.0.16/28
```

Сохраните файл вне контекста сборки и используйте его во всех командах этого проекта: `docker compose -f compose.yaml -f <override.yaml> up -d`. Не применяйте пример без проверки пересечений.
## Локальный переход на PostgreSQL

После проверки PostgreSQL и по отдельному разрешению владельца удалён только прежний аналитический `data_local/core.sqlite3`; его точные служебные файлы отсутствовали. Выгрузки, ASR, черновики и другие результаты не удалялись. Для действующего локального проекта используется порт 8766 и приватные игнорируемые Git файлы конфигурации:

```powershell
docker compose --env-file private_transfer/data_local/docker-runtime/local04.env -p telegramwrapped-local04 -f compose.yaml -f private_transfer/data_local/docker-runtime/local04-networks.yaml ps
```

Панель: `http://127.0.0.1:8766`. Не публикуйте эти конфигурационные файлы: они содержат локальные параметры и пароли.

Для кнопки «Выбрать папку с выгрузкой» запустите из интерактивного сеанса Windows `.\scripts\start-windows-picker.ps1` после запуска контейнера. Помощник открывает системный диалог в подключённом каталоге импорта и передаёт панели только относительный путь к подтверждённой папке. После перезагрузки Windows помощник нужно запустить снова.
Для обновления образа действующего проекта без удаления томов:

```powershell
docker compose --env-file private_transfer/data_local/docker-runtime/local04.env -p telegramwrapped-local04 -f compose.yaml -f private_transfer/data_local/docker-runtime/local04-networks.yaml build
docker compose --env-file private_transfer/data_local/docker-runtime/local04.env -p telegramwrapped-local04 -f compose.yaml -f private_transfer/data_local/docker-runtime/local04-networks.yaml up -d --wait
```

После перезагрузки Windows доступность панели зависит от запуска Docker Desktop и его настроек автозапуска; автоматический запуск после перезагрузки не проверен. Когда Docker Desktop готов, из корня проекта используйте существующие локальные конфигурации:

```powershell
$compose = @('--env-file', 'private_transfer/data_local/docker-runtime/local04.env', '-p', 'telegramwrapped-local04', '-f', 'compose.yaml', '-f', 'private_transfer/data_local/docker-runtime/local04-networks.yaml')
docker compose @compose build
docker compose @compose up -d --wait
docker compose @compose ps
docker compose @compose run --rm migrate
docker compose @compose stop
```

Команда `stop` сохраняет контейнеры и тома; для повторного запуска используйте `up -d --wait`.
### Доступ к прежним черновикам

Для восстановления доступа к существующим локальным черновикам владелец может явно добавить только каталог `data_local/drafts` в backend через локальный игнорируемый override. Текущая конфигурация `local04` уже содержит это подключение, с `TW_DRAFTS_DIR=/drafts` и доступом на чтение и запись; worker и мигратор его не получают. При переносе на другой компьютер сначала восстановите каталог из своей проверенной резервной копии, затем явно задайте для backend bind этого каталога в `/drafts` и переменную `TW_DRAFTS_DIR`. Не подключайте весь `data_local`: там могут находиться другие частные данные.
