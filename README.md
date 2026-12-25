# IID → CID Telegram Bot

A Telegram bot where users submit a Microsoft **Installation ID (IID)**, as text or as a photo or screenshot. The bot sends it to an **authorized activation provider** and returns the **Confirmation ID (CID)**.

> **Current state: demonstration mode.** The client has not yet supplied an authorized activation API. All bot functionality is complete and tested against a **mock provider**. Its results are clearly labelled as simulated and are **not** usable confirmation codes. The real integration is isolated in one module and is pending.

The bot does **not** contact any unauthorized activation service, does not automate Microsoft web pages, does not solve CAPTCHAs, and does not bypass licensing controls.

---

## 1. Status overview

| Area | Status |
|---|---|
| Telegram commands `/start` `/help` `/status` `/cancel`, inline menu | ✅ Done · ✅ tested |
| IID text input: normalization (spaces, hyphens, dots, line breaks, labels, full-width digits), validation of 63 and 54 digits | ✅ Done · ✅ tested |
| Clear Brazilian Portuguese error, progress and completion messages | ✅ Done · ✅ tested |
| Concurrent users (`concurrent_updates`, async service, semaphore) | ✅ Done · ✅ tested (25 parallel requests) |
| Image upload → OCR → user confirmation → processing | ✅ Done · ✅ tested with a mocked OCR engine |
| OCR with real Tesseract | ✅ Implemented · ⚠️ only runs where Tesseract is installed (the Docker image installs it; `docker build --target test .` runs that test) |
| Blurry, small, invalid or oversized image handling | ✅ Done · ✅ tested |
| Provider interface, mock provider, "unavailable" provider, standardized result/error models, timeouts | ✅ Done · ✅ tested |
| Demo/production separation (demo never calls a real API; production never uses the mock) | ✅ Done · ✅ tested |
| Authorized API HTTP template (auth header, timeouts, HTTP error mapping) | ✅ Template done · ✅ tested with a mocked HTTP transport · ⏳ **contract pending client documentation** |
| SQLite: users, masked request history, statuses, timestamps, errors, admin audit log, settings, statistics | ✅ Done · ✅ tested |
| Admin: users, stats (incl. demo success/failure), bot status, maintenance mode, block/unblock | ✅ Done · ✅ tested |
| Per-user rate limiting, duplicate prevention, global exception handler, graceful shutdown | ✅ Done · ✅ tested |
| Log redaction (bot token, API keys, IID/CID-like numbers) | ✅ Done · ✅ tested |
| Dockerfile / Docker Compose (persistent volume, auto restart) | ✅ Written · ⚠️ not built on the dev machine (Docker is not installed there) |
| Live connection with the client's real bot token | ⏳ Pending: needs the token (see §10) |
| Real CID lookup | ⏳ Pending: needs the authorized API (see §10) |

---

## 2. How it works for the user

1. `/start` shows the menu: **Enviar IID · Enviar imagem · Meu status · Ajuda** (plus **Painel administrativo** for admins).
2. The user pastes the IID in any reasonable format, for example `1234567 1234567 …`, `1234567-1234567-…`, or `IID: …`.
3. The bot validates it, shows "⏳ Consultando…", then sends the result as a **new message**, which triggers a notification.
4. For a photo, the bot reads the number, shows it formatted, and asks **"Os números estão corretos?"**. Nothing is sent to the provider until the user confirms. If several numbers are found, the user picks one.

---

## 3. Architecture

```
main.py                    entry point (long polling)
app/
  bot.py                   Application wiring, handler registration, startup/shutdown hooks
  handlers.py              user commands, text/image input, inline menu, OCR confirmation, error handler
  admin.py                 admin-only commands and panel (restricted to ADMIN_IDS)
  service.py               RequestService: rate limit, dedup, provider timeout, error mapping, persistence
  providers/
    base.py                ActivationProvider interface + ProviderResult / ProviderError models
    mock.py                demo provider: simulated, unusable results
    unavailable.py         used in production when no authorized API is configured
    authorized_api.py      TEMPLATE for the client's authorized API (pending documentation)
    factory.py             chooses the provider and enforces demo/production separation
  ocr.py                   image loading, blur detection, preprocessing, Tesseract engine, IID extraction
  iid.py                   normalization, validation, masking, HMAC hashing, candidate extraction
  db.py                    SQLite (thread-safe, async wrappers)
  rate_limit.py            per-user sliding window limiter
  logging_setup.py         logging with redaction
  messages.py              all user-facing text (pt-BR)
  keyboards.py             inline keyboards
  config.py                settings from environment variables
  context.py               shared runtime objects
scripts/check_telegram.py  checks that the token connects (getMe)
tests/                     157 tests (pytest)
```

**Request flow:** handler → `guard` (register user, check block and maintenance) → `parse_iid` → `RequestService.submit` (busy/duplicate check → rate limit → DB row `processing` → provider with timeout → DB row final status) → user message.

**Privacy:** the database never stores the full IID or the returned CID. It stores only:
- a keyed HMAC hash, used for deduplication and statistics;
- a masked form, for example `012******234 (63 díg.)`;
- the Telegram ID, username and first name.

---

## 4. Telegram setup (BotFather)

1. In Telegram, open **@BotFather** → `/newbot` → choose a name and a username ending in `bot`.
2. Copy the token (`123456789:AA…`) into `TELEGRAM_BOT_TOKEN` in `.env`. **Never commit or share it.**
3. Optional: `/setdescription`, `/setabouttext` and `/setuserpic`. The bot sets its own command menu on startup.
4. **Admin IDs:** each admin sends a message to **@userinfobot** to get their numeric ID. Put the IDs, separated by commas, in `ADMIN_IDS`, for example `ADMIN_IDS=11111111,22222222`. Each admin must send `/start` to the bot once before their admin command menu appears.

---

## 5. Configuration

Copy `.env.example` to `.env` and fill it in. The key variables:

| Variable | Purpose |
|---|---|
| `TELEGRAM_BOT_TOKEN` | Token from BotFather (required) |
| `ADMIN_IDS` | Comma-separated Telegram IDs with admin rights |
| `APP_ENV` | `demo` (mock results) or `production` (authorized API only) |
| `ACTIVATION_PROVIDER` | `mock`, `authorized_api` or `none` |
| `HASH_SECRET` | 32+ random characters (required). Generate with `python -c "import secrets; print(secrets.token_urlsafe(32))"` |
| `RATE_LIMIT_REQUESTS` / `RATE_LIMIT_WINDOW_SECONDS` | Per-user limit (default 5 per 60 s) |
| `PROVIDER_TIMEOUT_SECONDS` | Provider timeout (default 30) |
| `AUTHORIZED_API_*` | **Placeholders** for the client's authorized API |
| `TESSERACT_CMD` | Path to `tesseract` if it is not on the PATH |

---

## 6. Local development

```bash
python -m venv .venv
# Linux/macOS: source .venv/bin/activate     Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env        # then fill in TELEGRAM_BOT_TOKEN, ADMIN_IDS, HASH_SECRET
python scripts/check_telegram.py   # should print: OK: conectado como @your_bot
python main.py
```

**Windows, one click:** double-click `start_bot.bat`. On first run it creates `.venv` and installs the dependencies. If `.env` is missing, it creates it from `.env.example` and opens it in Notepad. Then it starts the bot, and restarts it automatically after an unexpected crash. Press Ctrl+C or close the window to stop.

For image recognition outside Docker, install Tesseract:
- Debian/Ubuntu: `sudo apt install tesseract-ocr`
- Windows: the UB Mannheim installer. Then set `TESSERACT_CMD`.

Without Tesseract, the bot still runs and answers image uploads by asking the user to type the code.

---

## 7. VPS deployment (Docker, Ubuntu/Debian)

```bash
# 1. Install Docker
curl -fsSL https://get.docker.com | sh

# 2. Copy the project to the server (git clone or scp), then:
cd iid-cid-bot
cp .env.example .env && nano .env     # token, ADMIN_IDS, HASH_SECRET, APP_ENV

# 3. Optional: build and run the full test suite in the image (includes real Tesseract OCR)
docker build --target test -t iid-cid-bot:test .

# 4. Start
docker compose up -d --build
docker compose logs -f bot            # expect "Conectado ao Telegram como @..."
```

- **Persistence:** the SQLite database lives in the named volume `bot-data` (`/app/data`). It survives rebuilds and restarts.
- **Auto restart:** `restart: unless-stopped` covers crashes and VPS reboots, as long as the Docker service is enabled. It is enabled by default.
- **Graceful shutdown:** `docker compose stop` sends SIGTERM. The bot stops polling, waits up to 20 s for in-flight requests (the compose grace period is 30 s), and then closes the database.
- **Update:** `git pull && docker compose up -d --build`.
- **Backup:** `docker compose exec bot python -c "import sqlite3; s=sqlite3.connect('/app/data/bot.sqlite3'); s.backup(sqlite3.connect('/app/data/backup.sqlite3'))"`, then `docker cp iid-cid-bot:/app/data/backup.sqlite3 .`
- The bot uses **long polling**, so no open port, domain or TLS certificate is needed.

---

## 8. Demonstration mode

With `APP_ENV=demo`, every lookup goes to the **mock provider**, whatever `ACTIVATION_PROVIDER` is set to. Every result says "🧪 Resultado simulado (modo demonstração)" and looks like `DEMO-SIMULADO-1A2B3C-XXXXXX-XXXXXX-XXXXXX`. It contains letters, so it cannot be entered into any activation dialog.

The mock scenario depends on the last group of the IID:

| Last group of the IID | Simulated result |
|---|---|
| all `0`, e.g. `…-0000000` | rejection |
| all `9`, e.g. `…-9999999` | technical failure |
| anything else | simulated success |

`MOCK_DELAY_SECONDS` simulates provider latency.

### Staging: testing the real HTTP integration against a local mock API

`APP_ENV=staging` makes the bot use the **real HTTP provider code** (`authorized_api.py`): authentication, timeouts, HTTP error mapping and response parsing. It runs against `scripts/mock_api_server.py`, a local test server that listens on 127.0.0.1 only and marks every answer `"simulated": true`.

1. Set these in `.env`: `APP_ENV=staging`, `ACTIVATION_PROVIDER=authorized_api`, `AUTHORIZED_API_BASE_URL=http://127.0.0.1:8765`, and any text for `AUTHORIZED_API_KEY`. The mock reads the same key from `.env`.
2. Double-click `start_mock_api.bat` and keep that window open.
3. Double-click `start_bot.bat`.

The mock API scenario depends on the last group of the IID:

| Last group | Mock API returns | Bot shows |
|---|---|---|
| any other value | HTTP 200, success | simulated result |
| `0000000` | HTTP 200, rejected | simulated rejection |
| `9999999` | HTTP 500 | technical failure |
| `8888888` | slow response (35 s) | timeout message |
| `7777777` | HTTP 429 | technical failure |
| `6666666` | HTTP 200 with a body that isn't JSON | technical failure |

A wrong key gets HTTP 401. Plain `http://` is accepted **only** for localhost and **only** in staging; production requires HTTPS. To go back to the built-in mock, set `APP_ENV=demo`.

With `APP_ENV=production` and no authorized API configured, users get "🚧 serviço temporariamente indisponível". The mock is refused in production.

---

## 9. Testing

```bash
pip install -r requirements-dev.txt
python -m pytest -q
```

The tests cover:
- command handlers;
- IID validation and invalid input;
- OCR (mocked engine, plus blur, invalid and size checks);
- mock, unavailable and authorized-API-template providers, including HTTP errors and timeouts;
- database operations;
- admin permissions;
- concurrency, rate limiting, duplicates and missing API configuration;
- the error handler, log redaction and configuration.

`tests/test_e2e_ptb.py` drives the **real python-telegram-bot `Application`** with real update JSON through a fake Telegram HTTP layer.

The tests need no network, token or credentials. The real-Tesseract test is skipped when Tesseract is not installed. It runs during `docker build --target test .`.

---

## 10. Pending: authorized API integration

What is needed from the client:

1. **Written confirmation** that the activation service is authorized for this use, and the contractual terms.
2. **API documentation:** base URL, endpoint(s), HTTP method, request and response format, status values, error codes, rate limits, and whether it is synchronous or asynchronous (polling or webhook).
3. **Credentials:** API key, or OAuth client ID and secret, with how to authenticate. Separate sandbox and production credentials if available.
4. **Sandbox or test IIDs**, with their expected responses, for integration testing.
5. **Expected response times**, to tune `PROVIDER_TIMEOUT_SECONDS` and the retry policy.
6. **Business rules:** per-user limits, whether usage is paid or credit-based, whether the bot should store anything beyond the masked history, and the retention period.
7. **The production Telegram bot token** and the **admin Telegram IDs**.

Steps to integrate once these are received:
- edit only `app/providers/authorized_api.py`: `CONFIRMATION_PATH`, `_build_request`, `_parse_response` and the auth headers;
- set `AUTHORIZED_API_BASE_URL`, `AUTHORIZED_API_KEY` and the other credentials in `.env`;
- set `APP_ENV=production` and `ACTIVATION_PROVIDER=authorized_api`;
- update the tests in `tests/test_providers.py::TestAuthorizedApiTemplate` to match the real contract.

Handlers, database and messages do not change.
