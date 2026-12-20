"""
BuildSure AI - Simulated safety data (Milestone 2)

Creates 12 workers per project and a week of PPE scans (two per worker per
day) plus unsafe-behaviour observations. Each project has one accident-prone
"hotspot" zone and two repeat offenders, so the Safety Agent has real
patterns to find.

Run it with:  python seed_safety.py
(python seed_data.py runs it automatically.)
The audit log is never wiped; every run adds an entry to it.
"""

import hashlib
import random
from datetime import datetime, timedelta

import audit
from database import get_connection, init_db

# one accident-prone zone per project, in project order
SAFETY_HOTSPOTS = ["Rooftop", "Material Yard", "Foundation"]

# role, zones the role works in
ROLES = [
    ("Mason", ["Tower A", "Tower B"]),
    ("Electrician", ["Electrical Room", "Basement"]),
    ("Crane Operator", ["Crane Zone"]),
    ("Welder", ["Rooftop", "Tower B"]),
    ("Carpenter", ["Tower A", "Foundation"]),
    ("Rigger", ["Crane Zone", "Material Yard"]),
    ("Helper", ["Material Yard", "Foundation"]),
    ("Scaffolder", ["Tower A", "Rooftop"]),
    ("Plumber", ["Basement", "Foundation"]),
    ("Steel Fixer", ["Foundation", "Tower B"]),
    ("Painter", ["Tower A", "Rooftop"]),
    ("Supervisor", ["Material Yard", "Tower A"]),
]
ALL_ZONES = ["Tower A", "Tower B", "Rooftop", "Crane Zone",
             "Foundation", "Basement", "Electrical Room", "Material Yard"]

# chance that each item is missing on a normal scan
PPE_MISS_CHANCE = {"helmet": 0.04, "vest": 0.06, "gloves": 0.10, "boots": 0.05}

# behaviour, severity 1 (minor) to 5 (life-threatening)
BEHAVIORS = [
    ("Working at height without harness", 5),
    ("Entering exclusion zone near machinery", 4),
    ("Using phone while operating equipment", 4),
    ("Bypassing a safety barrier", 4),
    ("Smoking in a restricted area", 4),
    ("Improper manual lifting", 3),
    ("Running on site", 2),
]

SHIFT_HOURS = (8, 14)       # two PPE scans per worker per day
DAYS = 7
BEHAVIORS_PER_PROJECT = 24


def seed_safety():
    init_db()
    rng = random.Random(7)      # fixed seed: same data every run
    conn = get_connection()

    # wipe only the safety tables, children first
    for table in ("alerts", "ppe_violations", "ppe_scans", "unsafe_behaviors", "workers"):
        conn.execute(f"DELETE FROM {table}")
    conn.execute("DELETE FROM sqlite_sequence WHERE name IN "
                 "('alerts', 'ppe_violations', 'ppe_scans', 'unsafe_behaviors')")

    projects = [r["project_id"] for r in
                conn.execute("SELECT project_id FROM projects ORDER BY project_id")]
    if not projects:
        conn.close()
        print("No projects found. Run  python seed_data.py  first.")
        return

    now = datetime.now().replace(minute=0, second=0, microsecond=0)
    summary = []

    for index, pid in enumerate(projects):
        hotspot = SAFETY_HOTSPOTS[index % len(SAFETY_HOTSPOTS)]

        # workers (two of them are repeat offenders)
        workers = []
        for n, (role, zones) in enumerate(ROLES, start=1):
            workers.append((f"P{pid}-W{n:02d}", pid, role, zones[0], zones))
        conn.executemany(
            "INSERT INTO workers (worker_id, project_id, role, assigned_zone) VALUES (?, ?, ?, ?)",
            [(w[0], w[1], w[2], w[3]) for w in workers])
        repeat = {w[0] for w in rng.sample(workers, 2)}

        # PPE scans: two per worker per day
        scans = []
        for day in range(DAYS - 1, -1, -1):
            for hour in SHIFT_HOURS:
                when = (now - timedelta(days=day)).replace(hour=hour)
                if when > now:
                    continue
                for worker_id, _, role, _, zones in workers:
                    zone = rng.choice(zones)
                    flags = []
                    for item in ("helmet", "vest", "gloves", "boots"):
                        miss = PPE_MISS_CHANCE[item]
                        if zone == hotspot:
                            miss *= 2.5
                        if worker_id in repeat:
                            miss *= 3
                        flags.append(0 if rng.random() < min(miss, 0.6) else 1)
                    scans.append((pid, worker_id, zone, when.strftime("%Y-%m-%d %H:%M:%S"),
                                  *flags, "simulated", None))
        conn.executemany(
            "INSERT INTO ppe_scans (project_id, worker_id, zone, scanned_at, "
            "helmet, vest, gloves, boots, source, evidence) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            scans)

        # unsafe behaviours: 3 in the last 24 hours, the rest across the week
        behaviors = []
        worker_pool = [w[0] for w in workers] + list(repeat) * 2   # offenders appear more often
        for k in range(BEHAVIORS_PER_PROJECT):
            hours_ago = rng.uniform(1, 23) if k < 3 else rng.uniform(1, DAYS * 24 - 1)
            when = now - timedelta(hours=hours_ago)
            zone = hotspot if rng.random() < 0.45 else rng.choice(ALL_ZONES)
            behavior, severity = rng.choice(BEHAVIORS)
            behaviors.append((pid, rng.choice(worker_pool), zone, behavior, severity,
                              when.strftime("%Y-%m-%d %H:%M:%S"), "simulated", None))
        conn.executemany(
            "INSERT INTO unsafe_behaviors (project_id, worker_id, zone, behavior, severity, "
            "detected_at, source, evidence) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            behaviors)

        digest = hashlib.sha256(repr((scans, behaviors)).encode()).hexdigest()[:16]
        missing = sum(4 - sum(s[4:8]) for s in scans)
        summary.append((pid, len(workers), len(scans), missing, len(behaviors),
                        hotspot, sorted(repeat), digest))

    conn.commit()
    conn.close()

    # audit trail: one entry per project, with a fingerprint of the generated records
    print("Simulated safety data created.\n")
    for pid, n_workers, n_scans, missing, n_beh, hotspot, repeat, digest in summary:
        audit.log(
            "Safety data generated",
            f"{n_workers} workers, {n_scans} PPE scans ({missing} missing items), "
            f"{n_beh} unsafe behaviours. Record fingerprint sha256:{digest}",
            pid, actor="Seed script")
        print(f"  Project {pid}: {n_workers} workers, {n_scans} PPE scans, "
              f"{missing} missing items, {n_beh} unsafe behaviours")
        print(f"     planted pattern (to check the agent against later): accident-prone zone = {hotspot}, repeat offenders = {', '.join(repeat)}")
    print("\nAudit log entries written (one per project).")


if __name__ == "__main__":
    seed_safety()
