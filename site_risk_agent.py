"""
BuildSure AI - Site Risk Agent (Milestone 1)

Reads raw site readings, detects unsafe conditions using safety rules,
scores each hazard (probability x impact, 1-25), and produces zone-level
and project-level risk scores.

The agent adds two columns to the site_risks table if missing:
  metric          - which reading triggered the hazard
  recommendation  - the suggested corrective action
"""

import math
from collections import Counter, defaultdict
from datetime import datetime, timedelta

from database import get_connection, init_db

TIME_FMT = "%Y-%m-%d %H:%M:%S"
OPEN_WINDOW_HOURS = 24      # hazards seen in the last 24h are "Open"
ZONE_K = 60                 # how fast a zone's score climbs toward 100
PROJECT_K = 250             # how fast a project's score climbs toward 100
HIGH_RISK_ZONE_SCORE = 60   # zone score at or above this = high-risk zone

# ---------------------------------------------------------------------------
# Safety rules: one per metric.
#   op/limit   -> the safe limit (reading beyond it is a hazard)
#   critical   -> reading beyond this is critically bad (+1 impact)
#   impact     -> how serious the hazard is in general (1-5)
# ---------------------------------------------------------------------------
RULES = {
    "scaffold_inspection_age_days": dict(
        title="Scaffold inspection overdue", op=">", limit=7, critical=12, impact=4,
        action="Stop work on the scaffold until a certified inspector re-checks and tags it."),
    "guardrail_coverage_pct": dict(
        title="Incomplete guardrail coverage", op="<", limit=90, critical=75, impact=4,
        action="Install missing guardrails immediately and restrict access to uncovered edges."),
    "open_edge_unprotected_m": dict(
        title="Unprotected open edge", op=">", limit=0, critical=5, impact=5,
        action="Cordon off the edge and fit temporary barriers or safety nets before work resumes."),
    "crane_load_pct": dict(
        title="Crane overload", op=">", limit=85, critical=100, impact=5,
        action="Reduce the lifted load, clear the area below, and have the crane operator re-check limits."),
    "equipment_service_overdue_days": dict(
        title="Equipment service overdue", op=">", limit=0, critical=14, impact=3,
        action="Take the equipment out of service and schedule maintenance."),
    "machinery_worker_distance_m": dict(
        title="Workers too close to machinery", op="<", limit=3, critical=1.5, impact=4,
        action="Enforce exclusion zones and assign a spotter around moving machinery."),
    "exposed_wiring_points": dict(
        title="Exposed electrical wiring", op=">", limit=0, critical=3, impact=4,
        action="De-energise the circuit and have an electrician insulate or enclose the wiring."),
    "power_panel_temp_c": dict(
        title="Power panel overheating", op=">", limit=70, critical=85, impact=5,
        action="Reduce the electrical load and inspect the panel for loose connections."),
    "ground_fault_trips_24h": dict(
        title="Repeated ground-fault trips", op=">=", limit=3, critical=6, impact=3,
        action="Inspect cables and tools on the circuit for insulation damage."),
    "wind_speed_kmh": dict(
        title="High wind speed", op=">", limit=40, critical=55, impact=4,
        action="Pause crane lifts and work at height until wind speed drops."),
    "heat_index_c": dict(
        title="Extreme heat", op=">", limit=38, critical=43, impact=3,
        action="Add rest breaks, shade and drinking water; reschedule heavy work to cooler hours."),
    "dust_pm10": dict(
        title="High dust levels", op=">", limit=150, critical=250, impact=2,
        action="Start water spraying and make sure respiratory masks are worn."),
    "rainfall_mm_hr": dict(
        title="Heavy rainfall", op=">", limit=10, critical=20, impact=3,
        action="Secure loose materials, check drainage and pause excavation or electrical work."),
}


# ---------------------------------------------------------------------------
# Helper functions
# ---------------------------------------------------------------------------
def violates(value, rule):
    op, limit = rule["op"], rule["limit"]
    if op == ">":
        return value > limit
    if op == ">=":
        return value >= limit
    return value < limit


def is_critical(value, rule):
    if rule["op"] in (">", ">="):
        return value >= rule["critical"]
    return value <= rule["critical"]


def limit_text(rule):
    if rule["op"] == ">":
        return f"safe limit {rule['limit']}"
    if rule["op"] == ">=":
        return f"safe: below {rule['limit']}"
    return f"safe minimum {rule['limit']}"


def probability_from_rate(rate):
    """The more often a check fails, the more likely it is to fail again."""
    if rate >= 0.30:
        return 5
    if rate >= 0.20:
        return 4
    if rate >= 0.12:
        return 3
    if rate >= 0.06:
        return 2
    return 1


def severity_label(score):
    """Bands from the heat map legend in the project PDF."""
    if score <= 4:
        return "Low"
    if score <= 6:
        return "Low-Medium"
    if score <= 9:
        return "Medium"
    if score <= 12:
        return "Medium-High"
    if score <= 16:
        return "High"
    if score <= 20:
        return "Critical"
    return "Extreme"


def to_100(total, k):
    """Smooth 0-100 score: climbs fast at first, never passes 100."""
    return round(100 * (1 - math.exp(-total / k)))


def risk_level(score):
    if score < 30:
        return "Low"
    if score < 55:
        return "Moderate"
    if score < 75:
        return "High"
    return "Critical"


# ---------------------------------------------------------------------------
# The agent
# ---------------------------------------------------------------------------
class SiteRiskAgent:
    name = "Site Risk Agent"

    def __init__(self):
        init_db()
        self._ensure_columns()

    def _ensure_columns(self):
        conn = get_connection()
        existing = {r["name"] for r in conn.execute("PRAGMA table_info(site_risks)")}
        for column in ("metric", "recommendation"):
            if column not in existing:
                conn.execute(f"ALTER TABLE site_risks ADD COLUMN {column} TEXT")
        conn.commit()
        conn.close()

    def analyse_project(self, project_id):
        """Read all readings for a project and return the hazards found."""
        conn = get_connection()
        rows = conn.execute(
            "SELECT zone, category, metric, value, unit, recorded_at "
            "FROM site_observations WHERE project_id = ? ORDER BY recorded_at",
            (project_id,),
        ).fetchall()
        conn.close()
        if not rows:
            return []

        latest = max(datetime.strptime(r["recorded_at"], TIME_FMT) for r in rows)
        open_after = latest - timedelta(hours=OPEN_WINDOW_HOURS)

        groups = defaultdict(list)
        for r in rows:
            if r["metric"] in RULES:
                groups[(r["zone"], r["metric"])].append(r)

        hazards = []
        for (zone, metric), readings in groups.items():
            rule = RULES[metric]
            bad = [r for r in readings if violates(r["value"], rule)]
            if not bad:
                continue
            probability = probability_from_rate(len(bad) / len(readings))
            for r in bad:
                impact = min(5, rule["impact"] + (1 if is_critical(r["value"], rule) else 0))
                score = probability * impact
                seen_at = datetime.strptime(r["recorded_at"], TIME_FMT)
                hazards.append({
                    "project_id": project_id,
                    "risk_type": r["category"],
                    "severity": severity_label(score),
                    "detected_at": r["recorded_at"],
                    "zone": zone,
                    "description": (f"{rule['title']}: reading {r['value']} {r['unit']} "
                                    f"({limit_text(rule)})"),
                    "probability": probability,
                    "impact": impact,
                    "status": "Open" if seen_at > open_after else "Closed",
                    "metric": metric,
                    "recommendation": rule["action"],
                })
        return hazards

    def run(self, project_id=None):
        """Analyse one project (or all) and save the hazards to site_risks."""
        conn = get_connection()
        if project_id is None:
            ids = [r["project_id"] for r in conn.execute("SELECT project_id FROM projects")]
        else:
            ids = [project_id]

        results = {}
        for pid in ids:
            hazards = self.analyse_project(pid)
            # keep hazards that came from uploaded photos; refresh only sensor-based ones
            conn.execute(
                "DELETE FROM site_risks WHERE project_id = ? "
                "AND (metric IS NULL OR metric NOT LIKE 'photo:%')",
                (pid,),
            )
            conn.executemany(
                "INSERT INTO site_risks (project_id, risk_type, severity, detected_at, "
                "zone, description, probability, impact, status, metric, recommendation) "
                "VALUES (:project_id, :risk_type, :severity, :detected_at, :zone, "
                ":description, :probability, :impact, :status, :metric, :recommendation)",
                hazards,
            )
            results[pid] = len(hazards)
        conn.commit()
        conn.close()
        return results

    def get_summary(self, project_id):
        """Everything the dashboard needs, computed from the saved open risks."""
        conn = get_connection()
        open_risks = conn.execute(
            "SELECT * FROM site_risks WHERE project_id = ? AND status = 'Open'",
            (project_id,),
        ).fetchall()
        zones = [r["zone"] for r in conn.execute(
            "SELECT DISTINCT zone FROM site_observations WHERE project_id = ?",
            (project_id,))]
        conn.close()

        zone_totals = defaultdict(float)
        type_counts = Counter()
        hazard_keys = set()
        heatmap = [[0] * 5 for _ in range(5)]   # heatmap[probability-1][impact-1]
        for r in open_risks:
            zone_totals[r["zone"]] += r["probability"] * r["impact"]
            type_counts[r["risk_type"]] += 1
            hazard_keys.add((r["zone"], r["metric"]))
            heatmap[r["probability"] - 1][r["impact"] - 1] += 1

        zone_scores = {z: to_100(zone_totals.get(z, 0), ZONE_K) for z in zones}
        project_score = to_100(sum(zone_totals.values()), PROJECT_K)
        total = sum(type_counts.values()) or 1

        return {
            "project_score": project_score,
            "risk_level": risk_level(project_score),
            "active_risks": len(open_risks),
            "hazards_detected": len(hazard_keys),
            "zone_scores": dict(sorted(zone_scores.items(), key=lambda kv: -kv[1])),
            "high_risk_zones": [z for z, s in zone_scores.items() if s >= HIGH_RISK_ZONE_SCORE],
            "type_share": {t: round(100 * c / total) for t, c in type_counts.most_common()},
            "heatmap": heatmap,
        }


# ---------------------------------------------------------------------------
# Run this file directly to see a text report
# ---------------------------------------------------------------------------
def print_report(agent):
    conn = get_connection()
    projects = conn.execute("SELECT project_id, project_name, location FROM projects").fetchall()
    for p in projects:
        s = agent.get_summary(p["project_id"])
        print("=" * 70)
        print(f"{p['project_name']} ({p['location']})")
        print("=" * 70)
        print(f"Site Risk Score : {s['project_score']}/100  ({s['risk_level']})")
        print(f"Active risks    : {s['active_risks']}   |   Hazards detected: "
              f"{s['hazards_detected']}   |   High-risk zones: {len(s['high_risk_zones'])}")
        print("Risk by type    : " + "  |  ".join(f"{t} {v}%" for t, v in s["type_share"].items()))
        print("\nZone scores:")
        for zone, score in s["zone_scores"].items():
            flag = "  <-- HIGH RISK" if zone in s["high_risk_zones"] else ""
            print(f"  {zone:<16} {score:>3}{flag}")

        top = conn.execute(
            "SELECT zone, severity, description, recommendation, probability * impact AS score "
            "FROM site_risks WHERE project_id = ? AND status = 'Open' "
            "ORDER BY score DESC, detected_at DESC LIMIT 3",
            (p["project_id"],),
        ).fetchall()
        print("\nTop hazards right now:")
        for i, h in enumerate(top, 1):
            print(f"  {i}. [{h['severity']} - {h['score']}] {h['zone']}: {h['description']}")
            print(f"     Action: {h['recommendation']}")
        print()
    conn.close()


if __name__ == "__main__":
    agent = SiteRiskAgent()
    results = agent.run()
    print("Site Risk Agent finished.")
    for pid, count in results.items():
        print(f"  Project {pid}: {count} hazard events recorded\n")
    print_report(agent)