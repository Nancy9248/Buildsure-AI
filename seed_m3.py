"""
BuildSure AI - Simulated compliance and insurance data (Milestone 3)

Creates, for every project:
  * an inspection register (required inspections and when each was last done,
    with a couple deliberately overdue so the Compliance Agent has something to find)
  * a month of safety incidents, weighted towards the project's trouble zone
  * an insurance claim for every incident that caused injury or damage

Run it with:  python seed_m3.py
(python seed_data.py runs it automatically.)
The audit log is never wiped; every run adds an entry to it.
"""

import hashlib
import random
from datetime import datetime, timedelta

import audit
from database import get_connection, init_db

# required inspections: type, zone, how often (days)
INSPECTION_PLAN = [
    ("Scaffold inspection", "Tower A", 7),
    ("Scaffold inspection", "Tower B", 7),
    ("Crane inspection", "Crane Zone", 7),
    ("Electrical safety audit", "Electrical Room", 30),
    ("Fall protection audit", "Rooftop", 14),
    ("Excavation safety check", "Foundation", 7),
    ("Air quality and dust survey", "Basement", 14),
    ("Fire safety check", "Material Yard", 30),
]
INSPECTORS = ["R. Kulkarni", "S. Nair", "A. Deshmukh", "M. Iyer"]

# incident type, severity 1-5, injured, cost range (Rs), claim type (None = no claim), description
INCIDENT_TYPES = [
    ("Near miss", 1, 0, (5_000, 20_000), None,
     "Tool slipped from height and landed in an exclusion area. Nobody hurt."),
    ("Minor injury", 2, 1, (15_000, 60_000), "Workers' compensation",
     "Worker treated with first aid for a hand cut."),
    ("Equipment damage", 3, 0, (80_000, 400_000), "Equipment and property damage",
     "Material hoist damaged during lifting."),
    ("Third-party property damage", 3, 0, (100_000, 500_000), "Third-party liability",
     "Falling debris damaged a vehicle outside the site boundary."),
    ("Struck-by object", 4, 1, (300_000, 900_000), "Workers' compensation",
     "Worker struck by a falling plank; hospital treatment needed."),
    ("Electrical shock", 4, 1, (500_000, 1_500_000), "Workers' compensation",
     "Worker received a shock from exposed wiring."),
    ("Fall from height", 5, 1, (1_000_000, 3_000_000), "Workers' compensation",
     "Worker fell from an unprotected edge."),
]
WEIGHTS = [4, 4, 3, 2, 2, 1, 1]          # lower severity is more common
INCIDENTS_PER_PROJECT = 6
FALLBACK_HOTSPOTS = ["Tower B", "Crane Zone", "Basement"]


def seed_m3():
    init_db()
    rng = random.Random(11)
    conn = get_connection()

    for table in ("insurance_assessments", "inspections", "insurance_cases", "safety_incidents"):
        conn.execute(f"DELETE FROM {table}")
    conn.execute("DELETE FROM sqlite_sequence WHERE name IN "
                 "('insurance_assessments', 'inspections', 'insurance_cases', 'safety_incidents')")

    projects = [r["project_id"] for r in
                conn.execute("SELECT project_id FROM projects ORDER BY project_id")]
    if not projects:
        conn.close()
        print("No projects found. Run  python seed_data.py  first.")
        return

    try:
        from seed_data import PROJECTS
        hotspots = [p[3] for p in PROJECTS]
    except Exception:
        hotspots = FALLBACK_HOTSPOTS

    now = datetime.now().replace(minute=0, second=0, microsecond=0)
    summary = []

    for index, pid in enumerate(projects):
        hotspot = hotspots[index % len(hotspots)]
        zones = [z for _, z, _ in INSPECTION_PLAN]
        workers = [r["worker_id"] for r in
                   conn.execute("SELECT worker_id FROM workers WHERE project_id = ?", (pid,))]

        # inspection register: two overdue, one due soon, the rest on track
        order = list(range(len(INSPECTION_PLAN)))
        rng.shuffle(order)
        overdue, soon = set(order[:2]), {order[2]}
        inspections = []
        for i, (kind, zone, interval) in enumerate(INSPECTION_PLAN):
            if i in overdue:
                age = interval + rng.randint(2, 8)
            elif i in soon:
                age = interval - 1
            else:
                age = max(1, int(interval * rng.uniform(0.2, 0.8)))
            last = now - timedelta(days=age, hours=rng.randint(0, 6))
            inspections.append((pid, kind, zone, interval, last.strftime("%Y-%m-%d %H:%M:%S"),
                                rng.choice(INSPECTORS)))
        conn.executemany(
            "INSERT INTO inspections (project_id, inspection_type, zone, interval_days, "
            "last_inspected, inspector) VALUES (?, ?, ?, ?, ?, ?)", inspections)

        # incidents: the first one is always serious and happens in the trouble zone
        incidents = []
        for k in range(INCIDENTS_PER_PROJECT):
            kind = rng.choice([t for t in INCIDENT_TYPES if t[1] >= 4]) if k == 0 \
                else rng.choices(INCIDENT_TYPES, weights=WEIGHTS)[0]
            name, severity, injured, (lo, hi), claim, text = kind
            zone = hotspot if (k == 0 or rng.random() < 0.5) else rng.choice(zones)
            days_ago = rng.uniform(1, 6) if k == 0 else rng.uniform(1, 27)
            when = now - timedelta(days=days_ago)
            cost = round(rng.uniform(lo, hi), -3)
            worker = rng.choice(workers) if (injured and workers) else None
            incidents.append((pid, name, severity, when.strftime("%Y-%m-%d %H:%M:%S"), zone, text,
                              worker, injured, cost, "Open" if days_ago < 14 else "Closed",
                              "simulated", claim))

        claims = 0
        for inc in incidents:
            cur = conn.execute(
                "INSERT INTO safety_incidents (project_id, incident_type, severity, incident_date, "
                "zone, description, worker_id, injured, estimated_cost, status, source) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (inc[0], inc[1], str(inc[2]), *inc[3:11]))
            claim_type = inc[11]
            if claim_type:
                age_days = (now - datetime.strptime(inc[3], "%Y-%m-%d %H:%M:%S")).days
                status = "Open" if age_days < 7 else rng.choice(["Under review", "Under review", "Settled"])
                opened = datetime.strptime(inc[3], "%Y-%m-%d %H:%M:%S") + timedelta(days=1)
                conn.execute(
                    "INSERT INTO insurance_cases (project_id, claim_type, risk_score, status, "
                    "incident_id, estimated_cost, documentation_status, opened_at) "
                    "VALUES (?, ?, NULL, ?, ?, ?, 'Incomplete', ?)",
                    (pid, claim_type, status, cur.lastrowid, inc[8], opened.strftime("%Y-%m-%d %H:%M:%S")))
                claims += 1

        digest = hashlib.sha256(repr((inspections, incidents)).encode()).hexdigest()[:16]
        summary.append((pid, len(inspections), len(incidents), claims,
                        sorted(inspections[i][1] + " / " + inspections[i][2] for i in overdue),
                        hotspot, digest))

    conn.commit()
    conn.close()

    print("Simulated compliance and insurance data created.\n")
    for pid, n_insp, n_inc, n_claims, overdue, hotspot, digest in summary:
        audit.log(
            "Compliance and insurance data generated",
            f"{n_insp} required inspections, {n_inc} incidents, {n_claims} insurance claims. "
            f"Record fingerprint sha256:{digest}",
            pid, actor="Seed script")
        print(f"  Project {pid}: {n_insp} inspections, {n_inc} incidents, {n_claims} claims")
        print(f"     planted pattern: incident trouble zone = {hotspot}; overdue inspections = {', '.join(overdue)}")
    print("\nAudit log entries written (one per project).")


if __name__ == "__main__":
    seed_m3()
