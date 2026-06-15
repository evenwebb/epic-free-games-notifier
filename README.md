# <div align="center">

# Epic Free Games Notifier

**Watch the Epic Games Store for free weekly games and notify yourself with [Apprise](https://github.com/caronc/apprise).**

[![Python 3](https://img.shields.io/badge/python-3.9+-blue.svg)](https://www.python.org/downloads/)
[![License: GPL v3](https://img.shields.io/badge/License-GPLv3-blue.svg)](https://www.gnu.org/licenses/gpl-3.0)

[**Quick start**](#quick-start) · [**Install**](#installation) · [**Configuration**](#configuration) · [**Usage**](#usage) · [**How it works**](#how-it-works)

</div>

---

## Overview

Small **Python CLI** that calls Epic’s public store API (`freeGamesPromotions`), filters **currently free** and **upcoming** promotions, optionally attaches cover art, and sends alerts through any channel Apprise supports. A **SQLite** database remembers what you already notified so you don’t get spammed on every cron run.

> **Disclaimer:** Unofficial project; not affiliated with Epic Games, Inc. Epic trademarks belong to their owner.

---

## Features

| | |
| --- | --- |
| **Store API** | Uses Epic’s JSON endpoint (no HTML scraping) |
| **Notifications** | Discord, Telegram, email, Slack, Pushover, [80+ services](https://github.com/caronc/apprise#supported-notifications) via Apprise |
| **Deduping** | SQLite tracker keyed by game id, status, and offer window |
| **Images** | Optional cover download + attach (service-dependent) |
| **Config** | YAML: URLs, region (`epic.*`), image size limit, logging, API timeouts |
| **Ops** | Retries on transient HTTP errors, logs partial API `errors` when Epic returns them alongside data |

---

## Quick start

```bash
git clone https://github.com/evenwebb/epic-free-games-notifier.git
cd epic-free-games-notifier
python3 -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp config.example.yaml config.yaml
# Edit config.yaml — set real Apprise URLs
python -m epic_games_notifier --test
python -m epic_games_notifier
```

You can also run the legacy wrapper `python epic_notifier.py` or install the package and use the **`epic-notifier`** console script:

```bash
pip install .
epic-notifier --test
```

---

## Installation

**Prerequisites:** Python **3.9+**, outbound HTTPS, and an [Apprise](https://github.com/caronc/apprise)-compatible notification URL.

1. Clone the repository (or download the source).
2. `pip install -r requirements.txt` (or `pip install .` from the repo root).
3. Copy `config.example.yaml` → `config.yaml` and add your notification URLs.

---

## Configuration

Main file: **`config.yaml`** (create from `config.example.yaml`). Keep it out of git; it can contain secrets.

| Section | Purpose |
| --- | --- |
| `apprise.urls` | One or more Apprise URLs ([syntax](https://github.com/caronc/apprise)) |
| `apprise.download_images` | Attach cover images when possible |
| `notifications.*` | Current vs upcoming, summary, error alerts |
| `tracker.*` | SQLite path, history retention (`cleanup_days`, `0` = keep forever) |
| `logging` | Default `level` and optional `file`; **CLI `--log-level` / `--log-file` override** when passed |
| `epic` | Optional `locale`, `country`, `allow_countries` for the store API |
| `advanced.api_timeout` | `[connect_sec, read_sec]` for Epic API requests |
| `advanced.max_image_size` | Cover image download limit in **MB** (default 10) |

Example snippet:

```yaml
epic:
  locale: en-US
  country: US
  allow_countries: US

apprise:
  urls:
    - "discord://webhook_id/webhook_token"
  download_images: true

notifications:
  notify_current: true
  notify_upcoming: false
  send_summary: false
  send_errors: true

tracker:
  db_path: "data/notifications.db"
  cleanup_days: 90

logging:
  level: "INFO"
  file: ""

advanced:
  api_timeout: [5, 30]
  max_image_size: 10
```

### Development tests

```bash
pip install -r requirements-dev.txt   # or: pip install -e ".[dev]"
pytest
```

---

## Usage

| Command | Description |
| --- | --- |
| `python -m epic_games_notifier` | Fetch offers, notify for new games, update DB |
| `epic-notifier` | Same, if installed via `pip install .` |
| `--test` | Send a one-off test notification |
| `--stats` | Print notification / run statistics |
| `-c other.yaml` | Alternate config path |
| `--log-level DEBUG` | Verbose logs (overrides config `logging.level`) |
| `--log-file logs/app.log` | Log file (overrides config `logging.file`) |

```bash
python -m epic_games_notifier --help
```

### Scheduling

**cron (Linux / macOS)** — example hourly:

```cron
0 * * * * cd /path/to/epic-free-games-notifier && /path/to/python -m epic_games_notifier
```

---

## How it works

```mermaid
flowchart LR
  A[Epic store API] --> B[epic_client]
  B --> C[cli]
  C --> D{Already notified?}
  D -->|no| E[notifications]
  D -->|yes| F[Skip]
  E --> G[Apprise]
  C --> H[(tracker SQLite)]
```

1. **Fetch** — GET `freeGamesPromotions` (`epic_games_notifier.epic_client`). If the payload includes GraphQL-style `errors` but still returns `data`, a **warning** is logged and processing continues.
2. **Parse** — Current vs upcoming 100%-off windows; store URLs use your configured **`epic.locale`** in the path.
3. **Dedupe** — `epic_games_notifier.tracker` checks prior sends for the same game id, status, and start time.
4. **Notify** — Build message, optional image (downloads reuse one HTTP session), send via Apprise.
5. **Cleanup** — Trim old rows per `cleanup_days` (no-op when `cleanup_days <= 0`).

---

## Project layout

```
epic-free-games-notifier/
├── epic_games_notifier/      # installable package
│   ├── __init__.py
│   ├── __main__.py           # python -m epic_games_notifier
│   ├── cli.py                # argparse + orchestration
│   ├── config.py             # YAML load / validate / logging setup
│   ├── epic_client.py        # Epic Store API
│   ├── notifications.py    # Apprise + image download
│   └── tracker.py            # SQLite history
├── tests/                    # pytest
├── epic_notifier.py          # thin wrapper (legacy cron paths)
├── config.example.yaml
├── pyproject.toml            # metadata + epic-notifier console script
├── requirements.txt
├── requirements-dev.txt
├── pytest.ini
└── data/                     # runtime (path from config)
```

---

## Dependencies

| Package | Role |
| --- | --- |
| [requests](https://pypi.org/project/requests/) | HTTP client with retries |
| [PyYAML](https://pypi.org/project/PyYAML/) | Config parsing |
| [Apprise](https://pypi.org/project/apprise/) | Multi-service notifications |
| [urllib3](https://pypi.org/project/urllib3/) / [certifi](https://pypi.org/project/certifi/) | TLS / HTTP stack |

Refresh occasionally:

```bash
pip install --upgrade -r requirements.txt
```

---

## Security

- Do **not** commit real `config.yaml` or Apprise URLs with tokens.
- Restrict permissions: `chmod 600 config.yaml`
- Review URLs before sharing configs or logs.

---

## Troubleshooting

<details>
<summary><strong>No notifications</strong></summary>

1. Run `python -m epic_games_notifier --test` (or `epic-notifier --test`).
2. Use `--log-level DEBUG` (or set `logging.level` in YAML).
3. Confirm Apprise URL format and outbound firewall rules.

</details>

<details>
<summary><strong>Duplicates</strong></summary>

- Ensure the same `tracker.db_path` is used every run (stable path on disk between runs).
- Confirm the DB file is not deleted between cron invocations.

</details>

<details>
<summary><strong>No images</strong></summary>

- Some providers don’t support attachments; try another service or disable `download_images` to rule out download issues.

</details>

<details>
<summary><strong>Warnings about Epic API “partial” errors</strong></summary>

Epic sometimes returns `errors` next to valid `data` (e.g. missing nested fields for one offer). The notifier logs a warning and keeps processing. If listings look wrong, run with `DEBUG` and check the log line.

</details>

---

## Contributing

Issues and pull requests are welcome in [**evenwebb/epic-free-games-notifier**](https://github.com/evenwebb/epic-free-games-notifier).

---

## License & trademark

This program is licensed under the **GNU General Public License v3.0** — see the [`LICENSE`](LICENSE) file. **Epic Games** and related marks are trademarks of Epic Games, Inc.; this project is unofficial and not endorsed by Epic.

---

<div align="center">

**Repository:** [github.com/evenwebb/epic-free-games-notifier](https://github.com/evenwebb/epic-free-games-notifier)

If this saved you a missed free game, consider starring the repo.

</div>
