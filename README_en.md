> 🌐 **English** · [Русский](README.md)

# Asset-Accuracy Extension for MaxPatrol Vulnerability Management Solution

An extension that keeps the PT VM asset inventory up to date (synchronization
with **Active Directory**, removal of stale hosts and duplicates) and improves
the quality of the Vulnerability Management process: it controls scan quality by
identifying assets with authentication problems and e‑mails reports.

All modules are launched by a single orchestrator, **`run_all.py`** — both
locally and inside a Docker container.

![Workflow diagram](img/ptvm_network_diagram_en.gif)

## Features

- **`run_all.py`** — the main orchestrator. Runs the selected modules one by one
  in separate processes, isolates failures (a crash in one module does not
  interrupt the others), writes a summary and (optionally) sends a final e‑mail.
- **`clean_assets.py`** — fetches the list of computers from a given OU in Active
  Directory and removes the corresponding assets from PT VM (cleanup hosts).
- **`clean_duplicates.py`** — exports the asset inventory to CSV (into the
  `out_csv/` directory), finds duplicate host names and removes every copy except
  the most recently updated one. The intermediate CSV is deleted afterwards.
- **`export_failed_auth.py`** — across all latest scan tasks, collects the assets
  that **failed authentication**, builds an `.xlsx` report (into the `reports/`
  directory) and e‑mails it.
- **`notifier.py`** — sends notifications and reports over SMTP (used by the other
  modules).
- **`ptvm.py`** — an unofficial [REST API SDK library for PT VM](https://gitlab.com/bsploit/ptvm_sdk/):
  token retrieval, PDQL queries, CSV export, asset removal, scan task and tag
  management.
- **`config.py`** — loads settings from `.env`.
- **`log_file.py`** — writes logs to the `logs/` directory.

### Example `.xlsx` report

![xls](img/xls_aut.png)


## Requirements

- Python **3.12+** (the Docker image is built on `python:3.14-alpine`).
- Network access to the PT VM API (ports `3334` and `443`).
- Access to the domain controller over **LDAPS** (port `636`) — for
  `clean_assets.py`.
- Access to an SMTP server (port `25`/`587`/`465`) — for sending reports.
- A PT VM account with permissions to read/delete assets and read scan tasks.
- Dependencies from `requirements.txt` (`requests`, `ldap3`, `pandas`,
  `openpyxl`, `python-dotenv`, etc.).

## Directory layout

```
ptvm_integrations/
├── run_all.py            # orchestrator
├── clean_assets.py       # removal of stale assets (from AD)
├── clean_duplicates.py   # removal of duplicates
├── export_failed_auth.py # failed-authentication report → e‑mail
├── notifier.py           # sending e‑mails (SMTP)
├── ptvm.py               # PT VM REST API client
├── config.py             # reads .env
├── log_file.py           # logging
├── .env_copy             # configuration template (copy to .env)
├── Dockerfile
├── requirements.txt
├── logs/                 # logs
├── out_csv/              # intermediate CSV exports
├── reports/              # .xlsx reports
```

## Configuration (`.env`)

Copy the `.env_copy` template to `.env` and fill in the values:

```bash
cp .env_copy .env
```

```ini
# PT VM API connection
MP_HOST=mp.example.local        # PT VM host (FQDN or IP)
MP_LOGIN=api_user               # API account
MP_PWD=secret                   # password (escape the ' character as \')
CLIENTSECRETKEY=client_secret   # client secret
ASSETS_GROUP=00000000-0000-0000-0000-000000000002   # root asset group ID

# Active Directory connection (clean_assets.py)
AD_SERVER=dc.example.local      # domain controller (LDAPS)
AD_USER=EXAMPLE\\svc_ptvm       # domain account
AD_PASSWORD=secret              # account password
TEMPOU_DN=OU=TempOU,DC=example,DC=com   # OU with hosts to delete

# E‑mail notifications
SMTP_HOST=smtp.example.com      # mail server address
SMTP_PORT=587                   # 587=STARTTLS, 465=SSL, 25=plain
SMTP_LOGIN=svc_ptvm@example.com
SMTP_PASSWORD=secret
SMTP_USE_TLS=true               # STARTTLS (port 587)
SMTP_USE_SSL=false              # implicit TLS (port 465)
MAIL_FROM=svc_ptvm@example.com
MAIL_TO=soc@example.com,vm@example.com   # recipients, comma‑separated
```

The full list of parameters with comments is in `.env_copy`.

## Building the Docker image

```bash
docker build -t ptvm_integrations .
```

The image runs as the unprivileged user `app` (UID **1000**) and executes
`run_all.py` by default. The `ENTRYPOINT` is `python3`, so you can pass any
script or orchestrator flags as the first argument.

## Usage

Once, before the first run on a host, you may need to grant the container user
(UID 1000) write permissions on the result directories:

```bash
chown -R 1000:1000 logs out_csv reports
```

### List modules

```bash
docker run --rm ptvm_integrations run_all.py --list
```
![list](img/run_list.png)


### Running all modules / individual modules

```bash
# All enabled modules, in order
docker run --rm --group-add "$(stat -c %g .env)" --network host \
  -v "$(pwd)":/app -w /app ptvm_integrations run_all.py

# Duplicate removal only
docker run --rm --group-add "$(stat -c %g .env)" --network host \
  -v "$(pwd)":/app -w /app ptvm_integrations run_all.py --only clean_duplicates

# Everything except stale-asset removal
docker run --rm --group-add "$(stat -c %g .env)" --network host \
  -v "$(pwd)":/app -w /app ptvm_integrations run_all.py --skip clean_assets
```

### `run_all.py` flags

| Flag | Purpose |
|------|---------|
| `--list` | Show the registered modules and exit |
| `--only NAME [...]` | Run only the specified modules |
| `--skip NAME [...]` | Skip the specified modules |
| `--dry-run` | Show what would run without executing anything |
| `--stop-on-error` | Stop at the first failing module (default — keep going) |
| `--timeout N` | Per‑module timeout in seconds (default 3600) |
| `--no-email` | Do not send the final e‑mail on completion |

### Result directories

Logs are written to `logs/`, intermediate CSVs to `out_csv/`, and `.xlsx`
reports to `reports/`. When running in a container, mount the project directory
(`-v "$(pwd)":/app`) or individual volumes, otherwise the results are lost after
the container exits (`--rm`).

> ⚠️ `clean_assets.py` and `clean_duplicates.py` perform **irreversible
> deletion** of assets from PT VM. Before running in production, test on a
> staging environment and verify the PDQL queries and the AD host list.

## Scheduled execution (cron)

It is assumed the extension is deployed under `/app/ptvm_integrations`.

Notes on these commands:

- `flock -n /var/lock/ptvm_integrations.lock` — prevents overlapping runs (the
  next run does not start until the previous one finishes).
- `--group-add "$(stat -c \%g /app/ptvm_integrations/.env)"` — adds the `.env`
  file's GID to the container so the unprivileged user inside it can read the
  file (when `chmod 600 .env`).
- `--network host` — access to PT VM, AD and SMTP from the host network.
- `-v /app/ptvm_integrations/:/app -w /app` — code, `.env` and the result
  directories (`logs/`, `out_csv/`, `reports/`) stay on the host.

Once, before the first run on a host, you may need to grant the container user
(UID 1000) write permissions on the result directories:

```bash
chown -R 1000:1000 logs out_csv reports
```

Crontab entries (`/etc/cron.d/ptvm_integrations`):

```cron
# Remove duplicate assets in MaxPatrol VM — daily at 08:00
00 08 * * *  root  flock -n /var/lock/ptvm_integrations.lock /usr/bin/docker run --rm --group-add "$(stat -c \%g /app/ptvm_integrations/.env)" --network host -v /app/ptvm_integrations/:/app -w /app ptvm_integrations run_all.py --only clean_duplicates

# Remove stale assets by AD group — daily at 08:41
41 08 * * *  root  flock -n /var/lock/ptvm_integrations.lock /usr/bin/docker run --rm --group-add "$(stat -c \%g /app/ptvm_integrations/.env)" --network host -v /app/ptvm_integrations/:/app -w /app ptvm_integrations run_all.py --only clean_assets

# Identify assets with authentication problems — Mondays at 07:00
00 07 * * 1  root  flock -n /var/lock/ptvm_integrations.lock /usr/bin/docker run --rm --group-add "$(stat -c \%g /app/ptvm_integrations/.env)" --network host -v /app/ptvm_integrations/:/app -w /app ptvm_integrations run_all.py --only export_failed_auth
```

Check the list of available modules with the same command:

```bash
/usr/bin/docker run --rm --group-add "$(stat -c \%g /app/ptvm_integrations/.env)" --network host -v /app/ptvm_integrations:/app -w /app ptvm_integrations run_all.py --list
```

## `.env` security

The `.env` file contains credentials for PT VM, Active Directory and mail —
treat it as a secret:

- Restrict access permissions on the server:

  ```bash
  chmod 600 .env
  chown <service_user>:<service_user> .env
  ```

- Use service accounts with **minimal permissions** (principle of least
  privilege): read‑only AD access, only the necessary PT VM asset operations, and
  mail sending.
- `.env` is kept out of git (`.gitignore`) and the Docker image (`.dockerignore`)
  — pass it into the container via `-v`/`--env-file`, not via `COPY`.
