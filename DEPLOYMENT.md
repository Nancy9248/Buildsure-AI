# BuildSure AI - Deployment guide

Everything here is free. Pick the option that suits you.

## Option A - one command on your own computer (no Docker)

Windows: double-click `run.bat` (or run `run.bat` in the terminal).
Mac/Linux: `sh run.sh`

It creates the virtual environment, installs the packages, creates the simulated data on the first start, runs the agent pipeline once and opens the dashboard at http://localhost:8501.

## Option B - Docker

1. Install Docker Desktop (free for students and personal use) and start it.
2. In this folder run:
   ```
   docker compose up --build
   ```
3. Open http://localhost:8501.

What happens: the image is built from `Dockerfile`; on the first start `entrypoint.sh` creates the simulated data and runs the pipeline; the database and saved reports live in a Docker volume called `buildsure-data`, so they survive restarts. A health check (`/_stcore/health`) lets Docker restart the app if it stops responding.

Useful commands:
```
docker compose up -d --build     run in the background
docker compose logs -f           watch the logs
docker compose down              stop (data is kept)
docker compose down -v           stop and delete the data volume
```

## Settings (all optional)

Copy `.env.example` to `.env` and fill in only what you want. Never share the `.env` file, post it or submit it.

| Setting | What it switches on |
|---|---|
| `GEMINI_API_KEY` | Photo hazard analysis and PPE photo check |
| `SLACK_WEBHOOK_URL` | Real Slack alerts (free "incoming webhook") |
| `TEAMS_WEBHOOK_URL` | Real Microsoft Teams alerts |
| `SMTP_USER`, `SMTP_PASSWORD`, `ALERT_EMAIL_TO` | Real email alerts. For Gmail use an App Password |
| `BUILDSURE_DB` | Where the database file lives (Docker sets this to `/data/buildsure.db`) |
| `BUILDSURE_REPORT_DIR` | Where automatic report PDFs are saved |

In the dashboard, **Workflows > Channels** shows which channels are live and has a "Send test alert" button. Without settings, alerts are kept in the in-app outbox with the status "Simulated". SMS is always simulated because SMS gateways are paid.

## Automatic daily reports

`python run_pipeline.py` runs the whole agent pipeline and saves the daily report and executive summary PDFs in `generated_reports`.

Windows Task Scheduler: create a basic task, trigger daily at 07:00, action "Start a program":
- Program: `C:\path\to\buildsure-ai\venv\Scripts\python.exe`
- Arguments: `run_pipeline.py`
- Start in: `C:\path\to\buildsure-ai`

Linux/Mac cron (07:00 every day): `0 7 * * * cd /path/to/buildsure-ai && venv/bin/python run_pipeline.py`

## Checking the installation

```
python test_platform.py
```
runs 11 automated checks on a temporary database (your real data is never touched) and prints PASS or FAIL for each.

## Production notes (honest)

- SQLite is right for one site team on one machine. For many users, move the same tables to PostgreSQL.
- The dashboard has no login. Put it behind your company's sign-in (reverse proxy or VPN) before sharing it outside a trusted network.
- Data is simulated; connect real sensors, PPE cameras and insurer systems by writing into the same tables.
