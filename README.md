# Earnings Release Monitor

Local-first Django + React system for monitoring company press-release listing pages during earnings windows, extracting key earnings numbers, comparing them to consensus inputs, and sending Telegram alerts.

## Stack

- Backend: Django, Django REST Framework, SQLite
- Frontend: React + Vite
- Worker: `python manage.py run_monitors`
- Extraction: deterministic parser first, optional DeepSeek verification through an OpenAI-compatible API with thinking mode disabled for speed
- Delivery: Telegram Bot API

## Setup

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
```

Fill `.env` with:

```text
DEEPSEEK_API_KEY=...
TELEGRAM_BOT_TOKEN=...
TELEGRAM_CHAT_ID=...
```

Create the database:

```powershell
cd backend
python manage.py migrate
```

Run the backend API:

```powershell
python manage.py runserver 127.0.0.1:8000
```

Run the monitor worker in a second terminal:

```powershell
cd backend
python manage.py run_monitors
```

Run the frontend in a third terminal:

```powershell
cd frontend
npm install
npm run dev
```

Open `http://127.0.0.1:5173`.

## Workflow

1. Add a company and its press-release listing URL.
2. Schedule a watch with your local start/end time, consensus revenue, consensus non-GAAP diluted EPS, and optional custom metric keywords.
3. Keep the backend API and monitor worker running during the watch window.
4. When a new earnings release appears, the worker fetches it, extracts the numbers, compares beat/miss, and sends Telegram alerts.

## Notes

- SQLite is configured for the local v1. Keep only one `run_monitors` process running.
- The first poll inside a watch window snapshots existing links so older releases are not treated as new.
- If deterministic extraction finds revenue and EPS quickly, the initial Telegram alert is sent before slower AI verification.
- Playwright is included as a fallback for JavaScript-heavy IR pages. If dynamic pages fail locally, run `playwright install chromium` after installing Python dependencies.
