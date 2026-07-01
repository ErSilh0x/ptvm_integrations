> 🌐 **Русский** · [English](README_en.md)

# Расширение для поддержания актуальности активов для MaxPatrol VM

Расширение поддерживает инвентарь активов PT VM в
актуальном состоянии (синхронизация с **Active Directory**, удаление
устаревших хостов и дубликатов) и повышает качество процесса Vulnerability
Management: контролирует качество сканирования, выявляя активы с проблемной
аутентификацией и рассылает отчёты по электронной почте.

Все модули запускаются единым оркестратором **`run_all.py`** — как локально,
так и в Docker‑контейнере.

![Схема работы](img/ptvm_network_diagram.gif)

## Возможности

- **`run_all.py`** — главный оркестратор. Запускает нужные модули по очереди в
  отдельных процессах, изолирует ошибки (сбой одного модуля не прерывает
  остальные), пишет сводку и (опционально) отправляет итоговое письмо.
- **`clean_assets.py`** — получает список компьютеров из заданной OU в Active
  Directory и удаляет из PT VM соответствующие активы (очистка
  выведенных из эксплуатации хостов).
- **`clean_duplicates.py`** — выгружает инвентарь активов в CSV (в каталог
  `out_csv/`), находит дублирующиеся имена хостов и удаляет все копии, кроме
  самой свежей по времени обновления. Промежуточный CSV удаляется после работы.
- **`export_failed_auth.py`** — по всем последним задачам сканирования собирает активы, на
  которых **не прошла аутентификация**, формирует `.xlsx`‑отчёт (в каталог
  `reports/`) и отправляет его на почту.
- **`notifier.py`** — отправка уведомлений и отчётов по SMTP (используется
  другими модулями).
- **`ptvm.py`** — неофициальная [библиотека SDK REST API для PT VM](https://gitlab.com/bsploit/ptvm_sdk/): получение токена, PDQL‑запросы,
  экспорт в CSV, удаление активов, управление задачами сканирования и тегами.
- **`config.py`** — загрузка настроек из `.env`.
- **`log_file.py`** — запись логов в каталог `logs/`.

### Пример `.xlsx`‑отчёта

![xls](img/xls_aut.png)


## Требования

- Python **3.12+** (Docker‑образ собирается на `python:3.14-alpine`).
- Сетевой доступ к API PT VM (порты `3334` и `443`).
- Доступ к контроллеру домена по **LDAPS** (порт `636`) — для `clean_assets.py`.
- Доступ к SMTP‑серверу (порт `25`/`587`/`465`) — для рассылки отчётов.
- Учётная запись PT VM с правами на чтение/удаление активов, чтение задач сканирования.
- Зависимости из `requirements.txt` (`requests`, `ldap3`, `pandas`,
  `openpyxl`, `python-dotenv` и др.).

## Структура каталогов

```
ptvm_integrations/
├── run_all.py            # оркестратор
├── clean_assets.py       # удаление устаревших активов (по AD)
├── clean_duplicates.py   # удаление дубликатов
├── export_failed_auth.py # отчёт по неуспешной аутентификации → почта
├── notifier.py           # отправка писем (SMTP)
├── ptvm.py               # клиент REST API PT VM
├── config.py             # чтение .env
├── log_file.py           # логирование
├── .env_copy             # шаблон конфигурации (скопировать в .env)
├── Dockerfile
├── requirements.txt
├── logs/                 # логи
├── out_csv/              # промежуточные CSV‑выгрузки
├── reports/              # .xlsx‑отчёты
```

## Настройка (`.env`)

Скопируйте шаблон `.env_copy` в `.env` и заполните значения:

```bash
cp .env_copy .env
```

```ini
# Подключение к API PT VM
MP_HOST=mp.example.local        # хост PT VM (FQDN или IP)
MP_LOGIN=api_user               # учётная запись API
MP_PWD=secret                   # пароль (символ ' экранируйте как \')
CLIENTSECRETKEY=client_secret   # client secret
ASSETS_GROUP=00000000-0000-0000-0000-000000000002   # ID корневой группы активов

# Подключение к Active Directory (clean_assets.py)
AD_SERVER=dc.example.local      # контроллер домена (LDAPS)
AD_USER=EXAMPLE\\svc_ptvm       # доменная учётная запись
AD_PASSWORD=secret              # пароль учётной записи
TEMPOU_DN=OU=TempOU,DC=example,DC=com   # OU с хостами на удаление

# Почтовые уведомления
SMTP_HOST=smtp.example.com      # адрес почтового сервера
SMTP_PORT=587                   # 587=STARTTLS, 465=SSL, 25=plain
SMTP_LOGIN=svc_ptvm@example.com
SMTP_PASSWORD=secret
SMTP_USE_TLS=true               # STARTTLS (порт 587)
SMTP_USE_SSL=false              # implicit TLS (порт 465)
MAIL_FROM=svc_ptvm@example.com
MAIL_TO=soc@example.com,vm@example.com   # получатели через запятую
```

Полный список параметров с комментариями — в `.env_copy`.

## Сборка Docker‑образа

```bash
docker build -t ptvm_integrations .
```

Образ запускается от непривилегированного пользователя `app` (UID **1000**) и
по умолчанию выполняет `run_all.py`. `ENTRYPOINT` — `python3`, поэтому первым
аргументом можно передать любой скрипт или флаги оркестратора.

## Использование

Разово перед первым запуском на хосте может потребоваться выдать пользователю контейнера (UID 1000) права на запись в каталоги результатов:

```bash
chown -R 1000:1000 logs out_csv reports
```

### Список модулей

```bash
docker run --rm ptvm_integrations run_all.py --list
```
![list](img/run_list.png)


### Запуск всех модулей / отдельных модулей

```bash
# Все включённые модули по очереди
docker run --rm --group-add "$(stat -c %g .env)" --network host \
  -v "$(pwd)":/app -w /app ptvm_integrations run_all.py

# Только удаление дубликатов
docker run --rm --group-add "$(stat -c %g .env)" --network host \
  -v "$(pwd)":/app -w /app ptvm_integrations run_all.py --only clean_duplicates

# Все, кроме удаления устаревших активов
docker run --rm --group-add "$(stat -c %g .env)" --network host \
  -v "$(pwd)":/app -w /app ptvm_integrations run_all.py --skip clean_assets
```

### Флаги `run_all.py`

| Флаг | Назначение |
|------|-----------|
| `--list` | Показать зарегистрированные модули и выйти |
| `--only NAME [...]` | Запустить только указанные модули |
| `--skip NAME [...]` | Пропустить указанные модули |
| `--dry-run` | Показать, что будет запущено, но ничего не выполнять |
| `--stop-on-error` | Остановиться на первом сбойном модуле (по умолчанию — продолжать) |
| `--timeout N` | Таймаут на модуль, секунды (по умолчанию 3600) |
| `--no-email` | Не отправлять итоговое письмо по завершению |

### Каталоги результатов

Логи пишутся в `logs/`, промежуточные CSV — в `out_csv/`, `.xlsx`‑отчёты — в
`reports/`. При запуске в контейнере смонтируйте каталог проекта
(`-v "$(pwd)":/app`) или отдельные тома, иначе результаты пропадут после
выхода контейнера (`--rm`).

> ⚠️ `clean_assets.py` и `clean_duplicates.py` выполняют **необратимое
> удаление** активов из PT VM. Перед запуском в продуктиве протестируйте на
> тестовом стенде и проверьте корректность PDQL‑запросов и списка хостов из AD.

## Запуск по расписанию (cron)

Предполагается, что расширение развёрнуто в `/app/ptvm_integrations`.

Особенности данных команд:

- `flock -n /var/lock/ptvm_integrations.lock` — не даёт запускам пересекаться
  (следующий запуск не стартует, пока не завершится предыдущий).
- `--group-add "$(stat -c \%g /app/ptvm_integrations/.env)"` — добавляет
  контейнеру GID файла `.env`, чтобы непривилегированный пользователь внутри
  контейнера мог его прочитать (при `chmod 600 .env`).
- `--network host` — доступ к PT VM, AD и SMTP из сети хоста.
- `-v /app/ptvm_integrations/:/app -w /app` — код, `.env` и каталоги
  результатов (`logs/`, `out_csv/`, `reports/`) остаются на хосте.

Разово перед первым запуском на хосте может потребоваться выдать пользователю контейнера (UID 1000) права на запись в каталоги результатов:

```bash
chown -R 1000:1000 logs out_csv reports
```

Записи crontab (`/etc/cron.d/ptvm_integrations`):

```cron
# Удаление дублей активов в MaxPatrol VM — ежедневно в 08:00
00 08 * * *  root  flock -n /var/lock/ptvm_integrations.lock /usr/bin/docker run --rm --group-add "$(stat -c \%g /app/ptvm_integrations/.env)" --network host -v /app/ptvm_integrations/:/app -w /app ptvm_integrations run_all.py --only clean_duplicates

# Удаление устаревших активов АРМ по группе AD — ежедневно в 08:41
41 08 * * *  root  flock -n /var/lock/ptvm_integrations.lock /usr/bin/docker run --rm --group-add "$(stat -c \%g /app/ptvm_integrations/.env)" --network host -v /app/ptvm_integrations/:/app -w /app ptvm_integrations run_all.py --only clean_assets

# Выявление проблемных активов с аутентификацией — по понедельникам в 07:00
00 07 * * 1  root  flock -n /var/lock/ptvm_integrations.lock /usr/bin/docker run --rm --group-add "$(stat -c \%g /app/ptvm_integrations/.env)" --network host -v /app/ptvm_integrations/:/app -w /app ptvm_integrations run_all.py --only export_failed_auth
```

Проверить список доступных модулей той же командой:

```bash
/usr/bin/docker run --rm --group-add "$(stat -c \%g /app/ptvm_integrations/.env)" --network host -v /app/ptvm_integrations:/app -w /app ptvm_integrations run_all.py --list
```

## Безопасность `.env`

Файл `.env` содержит учётные данные PT VM, Active Directory и почты —
относитесь к нему как к секрету:

- Ограничьте права доступа на сервере:

  ```bash
  chmod 600 .env
  chown <service_user>:<service_user> .env
  ```

- Используйте сервисные учётные записи с **минимальными правами** (принцип
  наименьших привилегий): только чтение AD, необходимые операции с активами
  PT VM и отправка почты.
- `.env` не попадает в git (`.gitignore`) и в Docker‑образ (`.dockerignore`) —
  передавайте его в контейнер через `-v`/`--env-file`, а не через `COPY`.
