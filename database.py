"""
BuildSure AI - Database layer
Schema follows the PDF (Section 9). SITE_RISKS has a few extra columns
(zone, description, probability, impact, status) needed for the heat map
and zone tracking in Milestone 1.

Milestone 2 (Safety Agent) adds:
  workers          - who works on each project
  ppe_scans        - raw PPE check results (one row per worker per scan)
  unsafe_behaviors - raw unsafe-behaviour observations
and extends ppe_violations and alerts with extra columns.

Milestone 3 (Compliance and Insurance Agents) adds:
  inspections           - required inspections and when each was last done
  insurance_assessments - the Insurance Agent's project risk score history
and extends compliance_checks, safety_incidents, insurance_cases and reports
with extra columns.

Milestone 4 (Reporting, Risk Intelligence, Notifications and Orchestration) adds:
  risk_snapshots     - the Risk Intelligence Engine's project risk score history
  incident_predictions - early-warning incident likelihood per zone
  notifications      - the alert outbox (email, SMS, Slack, Teams) and its delivery status
  workflows          - risk mitigation workflows with owners, deadlines and escalation
  orchestration_runs - one row per run of the agent pipeline
and adds a file_path column to reports.

Set the BUILDSURE_DB environment variable to keep the database somewhere else
(the Docker setup does this so data survives container restarts).

SQLite is used for local development; the same tables port to PostgreSQL.
"""

import os
import sqlite3
from pathlib import Path

DB_PATH = Path(os.environ.get("BUILDSURE_DB") or Path(__file__).parent / "buildsure.db")


def get_connection():
    """Open a connection to the database (rows behave like dictionaries)."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


SCHEMA = """
CREATE TABLE IF NOT EXISTS projects (
    project_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    project_name TEXT NOT NULL,
    location     TEXT,
    start_date   TEXT,
    status       TEXT DEFAULT 'Active'
);

CREATE TABLE IF NOT EXISTS site_risks (
    risk_id     INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id  INTEGER NOT NULL,
    risk_type   TEXT NOT NULL,
    severity    TEXT NOT NULL,
    detected_at TEXT NOT NULL,
    zone        TEXT,
    description TEXT,
    probability INTEGER,
    impact      INTEGER,
    status      TEXT DEFAULT 'Open',
    FOREIGN KEY (project_id) REFERENCES projects(project_id)
);

CREATE TABLE IF NOT EXISTS site_observations (
    observation_id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id     INTEGER NOT NULL,
    zone           TEXT NOT NULL,
    category       TEXT NOT NULL,
    metric         TEXT NOT NULL,
    value          REAL NOT NULL,
    unit           TEXT,
    recorded_at    TEXT NOT NULL,
    FOREIGN KEY (project_id) REFERENCES projects(project_id)
);

CREATE TABLE IF NOT EXISTS safety_incidents (
    incident_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id    INTEGER NOT NULL,
    incident_type TEXT,
    severity      TEXT,
    incident_date TEXT,
    FOREIGN KEY (project_id) REFERENCES projects(project_id)
);

CREATE TABLE IF NOT EXISTS ppe_violations (
    violation_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id     INTEGER NOT NULL,
    worker_id      TEXT,
    violation_type TEXT,
    timestamp      TEXT,
    FOREIGN KEY (project_id) REFERENCES projects(project_id)
);

CREATE TABLE IF NOT EXISTS compliance_checks (
    compliance_id     INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id        INTEGER NOT NULL,
    regulation_name   TEXT,
    compliance_status TEXT,
    checked_at        TEXT,
    FOREIGN KEY (project_id) REFERENCES projects(project_id)
);

CREATE TABLE IF NOT EXISTS insurance_cases (
    case_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL,
    claim_type TEXT,
    risk_score REAL,
    status     TEXT,
    FOREIGN KEY (project_id) REFERENCES projects(project_id)
);

CREATE TABLE IF NOT EXISTS reports (
    report_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id   INTEGER NOT NULL,
    report_type  TEXT,
    generated_at TEXT,
    FOREIGN KEY (project_id) REFERENCES projects(project_id)
);

CREATE TABLE IF NOT EXISTS alerts (
    alert_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL,
    alert_type TEXT,
    severity   TEXT,
    created_at TEXT,
    FOREIGN KEY (project_id) REFERENCES projects(project_id)
);

-- Milestone 2: Safety Agent tables ------------------------------------------

CREATE TABLE IF NOT EXISTS workers (
    worker_id     TEXT PRIMARY KEY,
    project_id    INTEGER NOT NULL,
    role          TEXT,
    assigned_zone TEXT,
    FOREIGN KEY (project_id) REFERENCES projects(project_id)
);

CREATE TABLE IF NOT EXISTS ppe_scans (
    scan_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL,
    worker_id  TEXT,
    zone       TEXT,
    scanned_at TEXT NOT NULL,
    helmet     INTEGER NOT NULL,
    vest       INTEGER NOT NULL,
    gloves     INTEGER NOT NULL,
    boots      INTEGER NOT NULL,
    source     TEXT DEFAULT 'simulated',
    evidence   TEXT,
    FOREIGN KEY (project_id) REFERENCES projects(project_id)
);

CREATE TABLE IF NOT EXISTS unsafe_behaviors (
    behavior_id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id  INTEGER NOT NULL,
    worker_id   TEXT,
    zone        TEXT,
    behavior    TEXT NOT NULL,
    severity    INTEGER NOT NULL,
    detected_at TEXT NOT NULL,
    source      TEXT DEFAULT 'simulated',
    evidence    TEXT,
    FOREIGN KEY (project_id) REFERENCES projects(project_id)
);

-- Milestone 3: Compliance and Insurance Agent tables ---------------------------

CREATE TABLE IF NOT EXISTS inspections (
    inspection_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id      INTEGER NOT NULL,
    inspection_type TEXT NOT NULL,
    zone            TEXT,
    interval_days   INTEGER NOT NULL,
    last_inspected  TEXT NOT NULL,
    inspector       TEXT,
    FOREIGN KEY (project_id) REFERENCES projects(project_id)
);

CREATE TABLE IF NOT EXISTS insurance_assessments (
    assessment_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id          INTEGER NOT NULL,
    assessed_at         TEXT NOT NULL,
    risk_score          INTEGER,
    risk_band           TEXT,
    exposure_inr        REAL,
    premium_loading_pct INTEGER,
    components          TEXT,
    FOREIGN KEY (project_id) REFERENCES projects(project_id)
);

-- Milestone 4: Reporting, Risk Intelligence, Notifications and Orchestration ---

CREATE TABLE IF NOT EXISTS risk_snapshots (
    snapshot_id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id  INTEGER NOT NULL,
    created_at  TEXT NOT NULL,
    risk_score  INTEGER,
    risk_band   TEXT,
    health_score INTEGER,
    components  TEXT,
    zone_scores TEXT,
    source      TEXT DEFAULT 'engine',
    FOREIGN KEY (project_id) REFERENCES projects(project_id)
);

CREATE TABLE IF NOT EXISTS incident_predictions (
    prediction_id  INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id     INTEGER NOT NULL,
    made_at        TEXT NOT NULL,
    zone           TEXT,
    likelihood     INTEGER,
    band           TEXT,
    predicted_type TEXT,
    drivers        TEXT,
    FOREIGN KEY (project_id) REFERENCES projects(project_id)
);

CREATE TABLE IF NOT EXISTS workflows (
    workflow_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id       INTEGER NOT NULL,
    created_at       TEXT NOT NULL,
    title            TEXT NOT NULL,
    zone             TEXT,
    priority         TEXT NOT NULL,
    owner_role       TEXT,
    status           TEXT DEFAULT 'Open',
    due_at           TEXT,
    escalation_level INTEGER DEFAULT 0,
    steps            TEXT,
    recommendation   TEXT,
    source_agents    TEXT,
    closed_at        TEXT,
    dedupe_key       TEXT,
    FOREIGN KEY (project_id) REFERENCES projects(project_id)
);

CREATE TABLE IF NOT EXISTS notifications (
    notification_id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id      INTEGER,
    created_at      TEXT NOT NULL,
    channel         TEXT NOT NULL,
    recipient       TEXT,
    severity        TEXT,
    subject         TEXT,
    message         TEXT,
    status          TEXT,
    detail          TEXT,
    workflow_id     INTEGER,
    dedupe_key      TEXT
);

CREATE TABLE IF NOT EXISTS orchestration_runs (
    run_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id   INTEGER,
    started_at   TEXT NOT NULL,
    finished_at  TEXT,
    status       TEXT,
    steps        TEXT,
    triggered_by TEXT
);
"""

# Columns added to tables that already existed in Milestone 1.
# (table, column, definition)
EXTRA_COLUMNS = [
    ("ppe_violations", "zone", "TEXT"),
    ("ppe_violations", "ppe_item", "TEXT"),
    ("ppe_violations", "scan_id", "INTEGER"),
    ("ppe_violations", "source", "TEXT"),
    ("alerts", "zone", "TEXT"),
    ("alerts", "worker_id", "TEXT"),
    ("alerts", "message", "TEXT"),
    ("alerts", "rule", "TEXT"),
    ("alerts", "status", "TEXT DEFAULT 'Open'"),
    # Milestone 3
    ("compliance_checks", "rule_id", "TEXT"),
    ("compliance_checks", "category", "TEXT"),
    ("compliance_checks", "zone", "TEXT"),
    ("compliance_checks", "finding", "TEXT"),
    ("compliance_checks", "severity", "TEXT"),
    ("compliance_checks", "observed", "TEXT"),
    ("compliance_checks", "limit_text", "TEXT"),
    ("compliance_checks", "source", "TEXT"),
    ("safety_incidents", "zone", "TEXT"),
    ("safety_incidents", "description", "TEXT"),
    ("safety_incidents", "worker_id", "TEXT"),
    ("safety_incidents", "injured", "INTEGER"),
    ("safety_incidents", "estimated_cost", "REAL"),
    ("safety_incidents", "status", "TEXT DEFAULT 'Open'"),
    ("safety_incidents", "source", "TEXT"),
    ("insurance_cases", "incident_id", "INTEGER"),
    ("insurance_cases", "estimated_cost", "REAL"),
    ("insurance_cases", "claim_risk", "TEXT"),
    ("insurance_cases", "risk_flags", "TEXT"),
    ("insurance_cases", "documentation_status", "TEXT DEFAULT 'Incomplete'"),
    ("insurance_cases", "opened_at", "TEXT"),
    ("reports", "title", "TEXT"),
    ("reports", "summary", "TEXT"),
    ("reports", "format", "TEXT"),
    # Milestone 4
    ("reports", "file_path", "TEXT"),
]

# Child tables first, so rows can be deleted without breaking foreign keys.
# audit_log is deliberately NOT in this list: audit records are never wiped.
CHILD_TABLES = [
    "notifications", "workflows", "incident_predictions", "risk_snapshots", "orchestration_runs",
    "alerts", "ppe_violations", "ppe_scans", "unsafe_behaviors", "workers",
    "insurance_assessments", "inspections",
    "safety_incidents", "compliance_checks", "insurance_cases", "reports",
    "site_observations", "site_risks",
]


def init_db():
    """Create all tables if they don't exist yet, and add any new columns."""
    conn = get_connection()
    conn.executescript(SCHEMA)
    for table, column, definition in EXTRA_COLUMNS:
        existing = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
        if column not in existing:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
    conn.commit()
    conn.close()


def list_tables():
    conn = get_connection()
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' "
        "AND name NOT LIKE 'sqlite_%' ORDER BY name"
    ).fetchall()
    conn.close()
    return [r["name"] for r in rows]


if __name__ == "__main__":
    init_db()
    print("Database ready at:", DB_PATH)
    print("Tables:")
    for name in list_tables():
        print("  -", name)
