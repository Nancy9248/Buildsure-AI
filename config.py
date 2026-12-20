"""
BuildSure AI - Settings (Milestone 4)

Reads optional settings (Slack/Teams webhooks, email login) from the
environment first and then from the .env file, the same way the Gemini key is
read. Nothing here is required: with no settings the platform still works and
alerts are stored in the in-app outbox as "Simulated".

Settings used:
    SLACK_WEBHOOK_URL    a free Slack "incoming webhook" address
    TEAMS_WEBHOOK_URL    a Microsoft Teams webhook address
    SMTP_HOST            default smtp.gmail.com
    SMTP_PORT            default 587
    SMTP_USER            the sending email address
    SMTP_PASSWORD        for Gmail use an "app password", not your normal password
    ALERT_EMAIL_TO       who should receive alert emails (comma separated)
"""

import os
from pathlib import Path

ENV_FILE_NAMES = (".env", ".env.txt")      # .env.txt covers a Windows Notepad save mistake


def _folders():
    here = Path(__file__).resolve().parent
    seen, out = set(), []
    for folder in (here, Path.cwd(), here.parent):
        if folder not in seen:
            seen.add(folder)
            out.append(folder)
    return out


def _read_env_file(path):
    values = {}
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        values[name.replace("export ", "").strip()] = value.strip().strip('"').strip("'")
    return values


def get(name, default=None):
    """Value of a setting, or default if it is not set anywhere."""
    if name in os.environ:                      # an environment value (even empty) wins over the .env file
        return os.environ[name] or default
    for folder in _folders():
        for file_name in ENV_FILE_NAMES:
            path = folder / file_name
            try:
                if path.is_file():
                    value = _read_env_file(path).get(name)
                    if value:
                        return value
            except OSError:
                pass
    return default


def report_dir():
    """Folder where generated report PDFs are saved (created if needed)."""
    folder = Path(get("BUILDSURE_REPORT_DIR") or Path(__file__).resolve().parent / "generated_reports")
    folder.mkdir(parents=True, exist_ok=True)
    return folder
