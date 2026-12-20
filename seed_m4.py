"""
BuildSure AI - Simulated risk-score history (Milestone 4)

The Risk Intelligence Engine shows a trend line. A brand-new database has no
history yet, so this script adds two weeks of simulated daily risk scores with
a different trend for each project (one worsening, one stable, one improving).
They are labelled "simulated history" everywhere they appear. From the first
engine run onwards, new points are real calculations.

Run it with:  python seed_m4.py
(python seed_data.py runs it automatically.)
The audit log is never wiped; every run adds an entry to it.
"""

import hashlib
import json
import random
from datetime import datetime, timedelta

import audit
from database import get_connection, init_db

DAYS = 14
# start score, end score, daily noise
TRENDS = {
    1: (47, 61, 2),     # worsening
    2: (55, 55, 2),     # stable
    3: (74, 62, 2),     # improving
}
DEFAULT_TREND = (55, 55, 2)


def band(score):
    return "Low" if score < 30 else "Moderate" if score < 55 else "High" if score < 75 else "Critical"


def seed_m4():
    init_db()
    rng = random.Random(23)
    conn = get_connection()
    projects = [dict(r) for r in conn.execute("SELECT project_id, project_name FROM projects ORDER BY project_id")]
    now = datetime.now().replace(hour=18, minute=0, second=0, microsecond=0)
    summary = []
    for p in projects:
        pid = p["project_id"]
        conn.execute("DELETE FROM risk_snapshots WHERE project_id = ? AND source = 'simulated history'", (pid,))
        start, end, noise = TRENDS.get(pid, DEFAULT_TREND)
        points = []
        for i in range(DAYS):
            frac = i / (DAYS - 1)
            score = round(start + (end - start) * frac + rng.uniform(-noise, noise))
            score = max(5, min(95, score))
            when = (now - timedelta(days=DAYS - i)).strftime("%Y-%m-%d %H:%M:%S")
            points.append((when, score))
            conn.execute(
                "INSERT INTO risk_snapshots (project_id, created_at, risk_score, risk_band, health_score, "
                "components, zone_scores, source) VALUES (?, ?, ?, ?, ?, '{}', '{}', 'simulated history')",
                (pid, when, score, band(score), 100 - score))
        conn.commit()
        fp = hashlib.sha256(json.dumps(points).encode()).hexdigest()[:12]
        audit.log("Risk score history generated",
                  f"{DAYS} simulated daily risk scores ({points[0][1]} -> {points[-1][1]}), fingerprint {fp}",
                  pid, actor="Seed script")
        trend = "worsening" if end - start >= 3 else "improving" if end - start <= -3 else "stable"
        summary.append((pid, trend, points[0][1], points[-1][1]))
    conn.close()
    print("\nSimulated risk-score history created.\n")
    for pid, trend, a, b in summary:
        print(f"  Project {pid}: {DAYS} days, {a} -> {b} ({trend})")
    print("\nAudit log entries written (one per project).")


if __name__ == "__main__":
    seed_m4()
