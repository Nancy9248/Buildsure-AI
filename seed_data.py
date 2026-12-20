"""
BuildSure AI - Simulated site data generator
Creates 3 construction projects and a week of sensor/inspection readings
(one reading round every 4 hours). Some readings are deliberately unsafe,
with extra "hotspot" trouble in one zone per project, so the Site Risk
Agent has real hazards to find.

Run it with:  python seed_data.py
It wipes and regenerates the site data (same results each time), and, if
seed_safety.py / seed_m3.py are present, the Milestone 2 and 3 data too.
The audit log is never wiped.
"""

import random
from datetime import datetime, timedelta
from database import CHILD_TABLES, get_connection, init_db

random.seed(42)

PROJECTS = [
    ("Skyline Residency Tower", "Mumbai", "2026-03-01", "Tower B"),
    ("Metro Link Bridge Extension", "Bengaluru", "2026-05-15", "Crane Zone"),
    ("Orion Business Park", "Hyderabad", "2026-07-10", "Basement"),
]

BASE_BAD_CHANCE = 0.07      # normal chance a reading is unsafe
HOTSPOT_BAD_CHANCE = 0.30   # chance in the project's trouble zone

# metric: category, unit, zones where it is measured, normal value, unsafe value
METRICS = {
    "scaffold_inspection_age_days": dict(
        category="Fall Hazards", unit="days", zones=["Tower A", "Tower B"],
        normal=lambda: random.randint(0, 6), bad=lambda: random.randint(8, 15)),
    "guardrail_coverage_pct": dict(
        category="Fall Hazards", unit="%", zones=["Tower A", "Tower B", "Rooftop"],
        normal=lambda: random.uniform(93, 100), bad=lambda: random.uniform(60, 89)),
    "open_edge_unprotected_m": dict(
        category="Fall Hazards", unit="m", zones=["Rooftop", "Tower B"],
        normal=lambda: 0, bad=lambda: random.uniform(1, 8)),
    "crane_load_pct": dict(
        category="Equipment Risks", unit="%", zones=["Crane Zone"],
        normal=lambda: random.uniform(40, 80), bad=lambda: random.uniform(86, 105)),
    "equipment_service_overdue_days": dict(
        category="Equipment Risks", unit="days", zones=["Material Yard", "Crane Zone"],
        normal=lambda: 0, bad=lambda: random.randint(3, 30)),
    "machinery_worker_distance_m": dict(
        category="Equipment Risks", unit="m", zones=["Material Yard", "Foundation"],
        normal=lambda: random.uniform(5, 20), bad=lambda: random.uniform(0.5, 2.8)),
    "exposed_wiring_points": dict(
        category="Electrical Hazards", unit="points", zones=["Electrical Room", "Basement"],
        normal=lambda: 0, bad=lambda: random.randint(1, 5)),
    "power_panel_temp_c": dict(
        category="Electrical Hazards", unit="°C", zones=["Electrical Room"],
        normal=lambda: random.uniform(35, 60), bad=lambda: random.uniform(72, 95)),
    "ground_fault_trips_24h": dict(
        category="Electrical Hazards", unit="trips", zones=["Basement", "Electrical Room"],
        normal=lambda: random.randint(0, 1), bad=lambda: random.randint(3, 7)),
    "wind_speed_kmh": dict(
        category="Environmental Risks", unit="km/h", zones=["Rooftop", "Crane Zone"],
        normal=lambda: random.uniform(5, 30), bad=lambda: random.uniform(41, 65)),
    "heat_index_c": dict(
        category="Environmental Risks", unit="°C", zones=["Foundation", "Material Yard"],
        normal=lambda: random.uniform(26, 35), bad=lambda: random.uniform(39, 46)),
    "dust_pm10": dict(
        category="Environmental Risks", unit="µg/m³", zones=["Foundation", "Basement"],
        normal=lambda: random.uniform(40, 120), bad=lambda: random.uniform(155, 300)),
    "rainfall_mm_hr": dict(
        category="Environmental Risks", unit="mm/hr", zones=["Foundation", "Basement"],
        normal=lambda: random.uniform(0, 5), bad=lambda: random.uniform(11, 30)),
}


def seed():
    init_db()
    conn = get_connection()

    # wipe old simulated data (children first, so foreign keys stay happy)
    for table in CHILD_TABLES + ["projects"]:
        conn.execute(f"DELETE FROM {table}")
    conn.execute(
        "DELETE FROM sqlite_sequence WHERE name IN (%s)"
        % ",".join("?" * (len(CHILD_TABLES) + 1)),
        CHILD_TABLES + ["projects"],
    )

    # projects
    hotspots = {}
    for name, city, start, hotspot in PROJECTS:
        cur = conn.execute(
            "INSERT INTO projects (project_name, location, start_date, status) "
            "VALUES (?, ?, ?, 'Active')",
            (name, city, start),
        )
        hotspots[cur.lastrowid] = hotspot

    # readings: last 7 days, every 4 hours
    now = datetime.now().replace(minute=0, second=0, microsecond=0)
    timestamps = [now - timedelta(hours=4 * i) for i in range(42)]
    timestamps.reverse()

    rows = []
    for project_id, hotspot in hotspots.items():
        for ts in timestamps:
            for metric, spec in METRICS.items():
                for zone in spec["zones"]:
                    chance = HOTSPOT_BAD_CHANCE if zone == hotspot else BASE_BAD_CHANCE
                    is_bad = random.random() < chance
                    value = spec["bad"]() if is_bad else spec["normal"]()
                    rows.append((
                        project_id, zone, spec["category"], metric,
                        round(float(value), 1), spec["unit"],
                        ts.strftime("%Y-%m-%d %H:%M:%S"),
                    ))

    conn.executemany(
        "INSERT INTO site_observations "
        "(project_id, zone, category, metric, value, unit, recorded_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        rows,
    )
    conn.commit()

    print("Simulated data created.\n")
    for p in conn.execute("SELECT project_id, project_name, location FROM projects"):
        count = conn.execute(
            "SELECT COUNT(*) FROM site_observations WHERE project_id = ?",
            (p["project_id"],),
        ).fetchone()[0]
        print(f"  [{p['project_id']}] {p['project_name']} ({p['location']}): {count} readings")
    total = conn.execute("SELECT COUNT(*) FROM site_observations").fetchone()[0]
    print(f"\nTotal readings: {total}")

    print("\nSample readings:")
    for r in conn.execute("SELECT * FROM site_observations LIMIT 5"):
        print(f"  {r['zone']:<16} {r['metric']:<30} {r['value']} {r['unit']}  @ {r['recorded_at']}")
    conn.close()


if __name__ == "__main__":
    seed()
    try:
        import seed_safety          # Milestone 2 safety data, if the file exists
    except ImportError:
        pass
    else:
        seed_safety.seed_safety()
    try:
        import seed_m3              # Milestone 3 inspections, incidents and claims, if the file exists
    except ImportError:
        pass
    else:
        seed_m3.seed_m3()
    try:
        import seed_m4              # Milestone 4 risk-score history, if the file exists
    except ImportError:
        pass
    else:
        seed_m4.seed_m4()
