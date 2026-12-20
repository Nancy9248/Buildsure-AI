"""
BuildSure AI - Compliance Agent (Milestone 3)

Validates the site against a library of construction safety rules, tracks
required inspections, flags policy violations and prepares compliance reports.

How a run works (the "regulatory validation workflow"):
  1. Load the rule library (RULES, PPE_RULES, BEHAVIOUR_RULE) and the inspection register.
  2. Check every rule in every zone against the newest readings, scans and records.
  3. Label each check Compliant, At risk or Non-compliant.
  4. Save only NEW results (running twice never creates duplicates).
  5. Write every violation, and a summary of the rest, to the audit log.
  6. Score the project 0-100 and build recommendations for the site manager.

The rules are simplified for this project. They follow the themes of Indian
construction safety practice (BOCW rules, NBC and pollution-control guidance)
but are not legal advice and are not clause-by-clause copies of any law.
"""

import re
from collections import defaultdict
from datetime import datetime, timedelta

import audit
from database import get_connection, init_db

ACTOR = "Compliance Agent"
TIME_FMT = "%Y-%m-%d %H:%M:%S"
WINDOW_HOURS = 24          # readings considered "current"
PPE_WINDOW_HOURS = 48
BEHAVIOUR_WINDOW_DAYS = 7
SOON_DAYS = 2              # an inspection due within this many days is "At risk"

DISCLAIMER = ("Simplified rules for this project, following the themes of Indian construction "
              "safety practice. Not legal advice.")

STATUS_POINTS = {"Compliant": 1.0, "At risk": 0.5, "Non-compliant": 0.0}
SEVERITY_BY_WEIGHT = {3: "Critical", 2: "High", 1: "Medium"}
SEVERITY_RANK = {"Critical": 0, "High": 1, "Medium": 2, "None": 3}

# id, title, category, framework theme, metric, rule (op, limit), unit, weight (3 = life-critical)
RULES = [
    dict(id="FALL-01", title="Guardrail coverage at least 90%", category="Fall protection",
         framework="BOCW rules: edge protection", metric="guardrail_coverage_pct",
         op=">=", limit=90, unit="%", weight=3),
    dict(id="FALL-02", title="Scaffold inspected within 7 days", category="Fall protection",
         framework="BOCW rules: scaffolds", metric="scaffold_inspection_age_days",
         op="<=", limit=7, unit="days", weight=2),
    dict(id="FALL-03", title="No unprotected open edge", category="Fall protection",
         framework="BOCW rules: edge protection", metric="open_edge_unprotected_m",
         op="<=", limit=0, unit="m", weight=3),
    dict(id="EQP-01", title="Crane load within 85% of safe limit", category="Equipment",
         framework="BOCW rules: lifting appliances", metric="crane_load_pct",
         op="<=", limit=85, unit="%", weight=3),
    dict(id="EQP-02", title="Equipment service not overdue", category="Equipment",
         framework="BOCW rules: plant and machinery", metric="equipment_service_overdue_days",
         op="<=", limit=0, unit="days", weight=2),
    dict(id="EQP-03", title="Workers 3 m or more from machinery", category="Equipment",
         framework="BOCW rules: plant and machinery", metric="machinery_worker_distance_m",
         op=">=", limit=3, unit="m", weight=2),
    dict(id="ELEC-01", title="No exposed live wiring", category="Electrical",
         framework="BOCW rules: electrical safety", metric="exposed_wiring_points",
         op="<=", limit=0, unit="points", weight=3),
    dict(id="ELEC-02", title="Power panel at or below 70 C", category="Electrical",
         framework="BOCW rules: electrical safety", metric="power_panel_temp_c",
         op="<=", limit=70, unit="C", weight=2),
    dict(id="ELEC-03", title="At most 2 ground-fault trips in 24 h", category="Electrical",
         framework="BOCW rules: electrical safety", metric="ground_fault_trips_24h",
         op="<=", limit=2, unit="trips", weight=1),
    dict(id="ENV-01", title="Wind at or below 40 km/h for crane and roof work", category="Environmental",
         framework="Lifting and work-at-height practice", metric="wind_speed_kmh",
         op="<=", limit=40, unit="km/h", weight=2),
    dict(id="ENV-02", title="Heat index at or below 38 C", category="Environmental",
         framework="NBC and worker welfare guidance", metric="heat_index_c",
         op="<=", limit=38, unit="C", weight=1),
    dict(id="ENV-03", title="Dust (PM10) at or below 150 ug/m3", category="Environmental",
         framework="Pollution-control dust guidance", metric="dust_pm10",
         op="<=", limit=150, unit="ug/m3", weight=1),
    dict(id="ENV-04", title="Rainfall at or below 10 mm/hr for open work", category="Environmental",
         framework="Excavation and open-work practice", metric="rainfall_mm_hr",
         op="<=", limit=10, unit="mm/hr", weight=1),
]
PPE_RULES = [
    dict(id="PPE-01", title="Hard hat worn by at least 95% of workers", category="Worker safety",
         framework="BOCW rules: personal protective equipment", limit=95, weight=3, items=("helmet",)),
    dict(id="PPE-02", title="All four PPE items worn at least 90% of the time", category="Worker safety",
         framework="BOCW rules: personal protective equipment", limit=90, weight=2,
         items=("helmet", "vest", "gloves", "boots")),
]
BEHAVIOUR_RULE = dict(id="BEH-01", title="No life-threatening unsafe behaviour", category="Worker safety",
                      framework="BOCW rules: work at height", weight=3)
INSPECTION_WEIGHT = 2

BANDS = [(90, "Compliant"), (75, "Needs attention"), (55, "Non-compliant"), (0, "Critical")]


def band_label(score):
    for floor, name in BANDS:
        if score >= floor:
            return name
    return "Critical"


def _parse(ts):
    return datetime.strptime(ts, TIME_FMT)


def _ok(value, op, limit):
    return value <= limit if op == "<=" else value >= limit


def _limit_text(rule):
    sign = "at most" if rule["op"] == "<=" else "at least"
    return f"{sign} {rule['limit']} {rule['unit']}"


def _slug(text):
    return re.sub(r"[^A-Z0-9]+", "-", text.upper()).strip("-")[:24]


class ComplianceAgent:
    # ------------------------------------------------------------------ running
    def run(self, project_id=None):
        """Check one project (or all) and save new results. Returns {project_id: result}."""
        init_db()
        conn = get_connection()
        if project_id is None:
            ids = [r["project_id"] for r in conn.execute("SELECT project_id FROM projects ORDER BY project_id")]
        else:
            ids = [project_id]
        conn.close()
        return {pid: self._run_project(pid) for pid in ids}

    def ensure(self, project_id):
        """First visit: run the agent once if it has never run for this project."""
        conn = get_connection()
        n = conn.execute("SELECT COUNT(*) FROM compliance_checks WHERE project_id = ?",
                         (project_id,)).fetchone()[0]
        conn.close()
        if n == 0:
            self.run(project_id)

    def _collect_checks(self, conn, pid):
        checks = []

        def add(rule, zone, status, observed, limit_text, finding, checked_at, source, weight=None):
            weight = weight or rule["weight"]
            checks.append(dict(
                rule_id=rule["id"], title=rule["title"], category=rule["category"], zone=zone,
                status=status, observed=observed, limit_text=limit_text, finding=finding,
                checked_at=checked_at, source=source,
                severity=SEVERITY_BY_WEIGHT[weight] if status == "Non-compliant"
                else ("Medium" if status == "At risk" else "None"),
                weight=weight))

        # 1. site readings
        latest = conn.execute("SELECT MAX(recorded_at) AS t FROM site_observations WHERE project_id = ?",
                              (pid,)).fetchone()["t"]
        if latest:
            start = (_parse(latest) - timedelta(hours=WINDOW_HOURS)).strftime(TIME_FMT)
            by = defaultdict(list)
            for r in conn.execute(
                    "SELECT zone, metric, value, unit, recorded_at FROM site_observations "
                    "WHERE project_id = ? AND recorded_at > ? ORDER BY recorded_at", (pid, start)):
                by[r["metric"]].append(r)
            for rule in RULES:
                per_zone = defaultdict(list)
                for r in by.get(rule["metric"], []):
                    per_zone[r["zone"]].append(r)
                for zone, rs in sorted(per_zone.items()):
                    last = rs[-1]
                    bad = [r for r in rs if not _ok(r["value"], rule["op"], rule["limit"])]
                    lim = _limit_text(rule)
                    obs = f"{last['value']} {rule['unit']}"
                    if not _ok(last["value"], rule["op"], rule["limit"]):
                        status = "Non-compliant"
                        finding = (f"Latest reading in {zone} is {obs}; the rule needs {lim}.")
                    elif bad:
                        status = "At risk"
                        finding = (f"{len(bad)} of {len(rs)} readings in the last 24 hours broke the rule "
                                   f"in {zone}; the latest ({obs}) is within it.")
                    else:
                        status, finding = "Compliant", f"Within the limit in {zone} ({obs})."
                    add(rule, zone, status, obs, lim, finding, last["recorded_at"], "site readings")

        # 2. PPE
        newest = conn.execute("SELECT MAX(scanned_at) AS t FROM ppe_scans WHERE project_id = ?",
                              (pid,)).fetchone()["t"]
        if newest:
            start = (_parse(newest) - timedelta(hours=PPE_WINDOW_HOURS)).strftime(TIME_FMT)
            zones = defaultdict(list)
            for r in conn.execute(
                    "SELECT zone, scanned_at, helmet, vest, gloves, boots FROM ppe_scans "
                    "WHERE project_id = ? AND scanned_at > ?", (pid, start)):
                zones[r["zone"]].append(r)
            for rule in PPE_RULES:
                for zone, rs in sorted(zones.items(), key=lambda kv: str(kv[0])):
                    if len(rs) < 4 or not zone:
                        continue
                    worn = sum(sum(r[i] for i in rule["items"]) for r in rs)
                    rate = round(100 * worn / (len(rs) * len(rule["items"])), 1)
                    lim = f"at least {rule['limit']}%"
                    if rate >= rule["limit"]:
                        status, finding = "Compliant", f"PPE rate {rate}% in {zone}."
                    elif rate >= rule["limit"] - 10:
                        status, finding = "At risk", f"PPE rate {rate}% in {zone}, just under the {rule['limit']}% target."
                    else:
                        status, finding = "Non-compliant", f"PPE rate {rate}% in {zone}; the rule needs {lim}."
                    add(rule, zone, status, f"{rate}%", lim, finding,
                        max(r["scanned_at"] for r in rs), "PPE scans")

        # 3. unsafe behaviour
        newest = conn.execute("SELECT MAX(detected_at) AS t FROM unsafe_behaviors WHERE project_id = ?",
                              (pid,)).fetchone()["t"]
        if newest:
            start = (_parse(newest) - timedelta(days=BEHAVIOUR_WINDOW_DAYS)).strftime(TIME_FMT)
            counts = defaultdict(int)
            seen = set()
            for r in conn.execute(
                    "SELECT zone, severity FROM unsafe_behaviors WHERE project_id = ? AND detected_at > ?",
                    (pid, start)):
                seen.add(r["zone"])
                if r["severity"] >= 5:
                    counts[r["zone"]] += 1
            for zone in sorted(z for z in seen if z):
                n = counts[zone]
                if n == 0:
                    status, finding = "Compliant", f"No life-threatening behaviour in {zone} this week."
                elif n == 1:
                    status, finding = "At risk", f"1 life-threatening behaviour in {zone} this week."
                else:
                    status, finding = "Non-compliant", f"{n} life-threatening behaviours in {zone} this week."
                add(BEHAVIOUR_RULE, zone, status, f"{n} this week", "none allowed", finding, newest,
                    "behaviour records")

        # 4. inspections
        for ins in self.inspections(conn, pid):
            rule = dict(id="INSP-" + _slug(ins["type"]), title=f"{ins['type']} up to date",
                        category="Inspections")
            status = {"Overdue": "Non-compliant", "Due soon": "At risk"}.get(ins["status"], "Compliant")
            if status == "Non-compliant":
                finding = (f"{ins['type']} in {ins['zone']} was due {ins['due'][:10]} "
                           f"({-ins['days_left']} days overdue).")
            elif status == "At risk":
                finding = f"{ins['type']} in {ins['zone']} is due {ins['due'][:10]}."
            else:
                finding = f"{ins['type']} in {ins['zone']} is on track (next due {ins['due'][:10]})."
            add(rule, ins["zone"], status, f"last done {ins['last'][:10]}", f"every {ins['interval']} days",
                finding, ins["last"], "inspection register", weight=INSPECTION_WEIGHT)
        return checks

    def _run_project(self, pid):
        conn = get_connection()
        checks = self._collect_checks(conn, pid)
        known = {(r["rule_id"], r["zone"] or "", r["checked_at"], r["compliance_status"])
                 for r in conn.execute(
                     "SELECT rule_id, zone, checked_at, compliance_status FROM compliance_checks "
                     "WHERE project_id = ?", (pid,))}
        new = [c for c in checks if (c["rule_id"], c["zone"] or "", c["checked_at"], c["status"]) not in known]
        conn.executemany(
            "INSERT INTO compliance_checks (project_id, regulation_name, compliance_status, checked_at, "
            "rule_id, category, zone, finding, severity, observed, limit_text, source) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [(pid, c["title"], c["status"], c["checked_at"], c["rule_id"], c["category"], c["zone"],
              c["finding"], c["severity"], c["observed"], c["limit_text"], c["source"]) for c in new])
        conn.commit()
        conn.close()

        violations = [c for c in new if c["status"] == "Non-compliant"]
        for c in violations:                         # every violation gets its own audit entry
            audit.log("Compliance violation detected",
                      f"[{c['severity']}] {c['rule_id']} {c['title']} | {c['zone']} | {c['finding']}",
                      pid, actor=ACTOR)
        others = [c for c in new if c["status"] != "Non-compliant"]
        if others:                                   # the rest as one batch entry
            at_risk = sum(1 for c in others if c["status"] == "At risk")
            audit.log("Compliance checks recorded",
                      f"{len(others)} checks recorded ({len(others) - at_risk} compliant, {at_risk} at risk)",
                      pid, actor=ACTOR)
        summary = self.get_summary(pid)
        audit.log("Compliance Agent run",
                  f"{len(new)} new checks, {len(violations)} new violations. "
                  f"Compliance score {summary['score']}/100 ({summary['band']})",
                  pid, actor=ACTOR)
        return dict(new_checks=len(new), new_violations=len(violations), score=summary["score"])

    # -------------------------------------------------------------- inspections
    def inspections(self, conn, pid, now=None):
        now = now or datetime.now()
        rows = []
        for r in conn.execute(
                "SELECT inspection_id, inspection_type, zone, interval_days, last_inspected, inspector "
                "FROM inspections WHERE project_id = ? ORDER BY inspection_id", (pid,)):
            last = _parse(r["last_inspected"])
            due = last + timedelta(days=r["interval_days"])
            days_left = (due - now).days if due >= now else -((now - due).days)
            if due < now:
                status = "Overdue"
            elif (due - now).days <= SOON_DAYS:
                status = "Due soon"
            else:
                status = "On track"
            rows.append(dict(id=r["inspection_id"], type=r["inspection_type"], zone=r["zone"],
                             interval=r["interval_days"], last=r["last_inspected"],
                             due=due.strftime(TIME_FMT), days_left=days_left, status=status,
                             inspector=r["inspector"]))
        order = {"Overdue": 0, "Due soon": 1, "On track": 2}
        return sorted(rows, key=lambda x: (order[x["status"]], x["due"]))

    def mark_inspected(self, project_id, inspection_id, inspector="Site manager"):
        """Record that an inspection was just done, audit it, and re-check the project."""
        conn = get_connection()
        row = conn.execute("SELECT inspection_type, zone FROM inspections WHERE inspection_id = ? "
                           "AND project_id = ?", (inspection_id, project_id)).fetchone()
        if not row:
            conn.close()
            return False
        now = datetime.now().strftime(TIME_FMT)
        conn.execute("UPDATE inspections SET last_inspected = ?, inspector = ? WHERE inspection_id = ?",
                     (now, inspector, inspection_id))
        conn.commit()
        conn.close()
        audit.log("Inspection recorded", f"{row['inspection_type']} in {row['zone']} completed by {inspector}",
                  project_id, actor=ACTOR)
        self.run(project_id)
        return True

    # ------------------------------------------------------------------ summary
    def get_summary(self, project_id):
        conn = get_connection()
        latest = {}
        for r in conn.execute(
                "SELECT * FROM compliance_checks WHERE project_id = ? AND rule_id NOT LIKE 'INSP-%' "
                "ORDER BY checked_at, compliance_id", (project_id,)):
            latest[(r["rule_id"], r["zone"] or "")] = r
        inspections = self.inspections(conn, project_id)
        conn.close()

        weights = {r["id"]: r["weight"] for r in RULES + PPE_RULES + [BEHAVIOUR_RULE]}
        checks = []
        for r in latest.values():
            checks.append(dict(rule_id=r["rule_id"], title=r["regulation_name"], category=r["category"],
                               zone=r["zone"], status=r["compliance_status"], observed=r["observed"],
                               limit_text=r["limit_text"], finding=r["finding"],
                               severity=r["severity"], checked_at=r["checked_at"],
                               weight=weights.get(r["rule_id"], 1)))
        for i in inspections:
            status = {"Overdue": "Non-compliant", "Due soon": "At risk"}.get(i["status"], "Compliant")
            finding = (f"{i['type']} in {i['zone']}: " +
                       {"Overdue": f"{-i['days_left']} days overdue (was due {i['due'][:10]}).",
                        "Due soon": f"due {i['due'][:10]}.",
                        "On track": f"on track, next due {i['due'][:10]}."}[i["status"]])
            checks.append(dict(rule_id="INSP-" + _slug(i["type"]), title=f"{i['type']} up to date",
                               category="Inspections", zone=i["zone"], status=status,
                               observed=f"last done {i['last'][:10]}", limit_text=f"every {i['interval']} days",
                               finding=finding, severity=SEVERITY_BY_WEIGHT[INSPECTION_WEIGHT]
                               if status == "Non-compliant" else ("Medium" if status == "At risk" else "None"),
                               checked_at=i["last"], weight=INSPECTION_WEIGHT))

        if not checks:
            return dict(has_data=False, score=0, band="No data", counts={}, by_category={}, violations=[],
                        at_risk=[], zone_violations={}, inspections=[], overdue=0, recommendations=[],
                        checks=[], total=0)

        total_w = sum(c["weight"] for c in checks)
        score = round(100 * sum(c["weight"] * STATUS_POINTS[c["status"]] for c in checks) / total_w)
        counts = {s: sum(1 for c in checks if c["status"] == s) for s in STATUS_POINTS}
        by_category = defaultdict(lambda: {s: 0 for s in STATUS_POINTS})
        zone_violations = defaultdict(int)
        for c in checks:
            by_category[c["category"]][c["status"]] += 1
            if c["status"] == "Non-compliant" and c["zone"]:
                zone_violations[c["zone"]] += 1
        key = lambda c: (SEVERITY_RANK.get(c["severity"], 3), c["zone"] or "", c["rule_id"])
        violations = sorted((c for c in checks if c["status"] == "Non-compliant"), key=key)
        at_risk = sorted((c for c in checks if c["status"] == "At risk"), key=key)
        overdue = sum(1 for i in inspections if i["status"] == "Overdue")
        return dict(has_data=True, score=score, band=band_label(score), counts=counts,
                    by_category=dict(by_category), violations=violations, at_risk=at_risk,
                    zone_violations=dict(zone_violations), inspections=inspections, overdue=overdue,
                    recommendations=self._recommendations(violations, at_risk, inspections, zone_violations),
                    checks=checks, total=len(checks))

    def _recommendations(self, violations, at_risk, inspections, zone_violations):
        recs = []
        for c in [v for v in violations if v["severity"] == "Critical"][:3]:
            recs.append(("High", f"Stop or restrict work in {c['zone']} until '{c['title']}' is fixed. "
                                 f"{c['finding']}"))
        for i in [i for i in inspections if i["status"] == "Overdue"][:3]:
            recs.append(("High", f"Carry out the overdue {i['type'].lower()} in {i['zone']} now "
                                 f"(was due {i['due'][:10]})."))
        for zone, n in sorted(zone_violations.items(), key=lambda kv: -kv[1])[:2]:
            if n >= 3:
                recs.append(("Medium", f"Hold a compliance review for {zone}: {n} rules are failing there."))
        for i in [i for i in inspections if i["status"] == "Due soon"][:2]:
            recs.append(("Medium", f"Book the {i['type'].lower()} in {i['zone']} before {i['due'][:10]}."))
        if at_risk:
            recs.append(("Medium", f"Watch {len(at_risk)} at-risk checks: they broke a rule earlier today "
                                   "but are within limits now."))
        if not recs:
            recs.append(("Low", "No action needed. Keep the inspection schedule up to date."))
        return recs


def print_report(agent):
    for pid, res in agent.run().items():
        s = agent.get_summary(pid)
        print(f"\nProject {pid}: compliance score {s['score']}/100 ({s['band']})")
        print(f"  checks: {s['counts']}  | overdue inspections: {s['overdue']}")
        print(f"  new this run: {res['new_checks']} checks, {res['new_violations']} violations")
        for c in s["violations"][:4]:
            print(f"    [{c['severity']}] {c['rule_id']} {c['zone']}: {c['finding']}")


if __name__ == "__main__":
    print_report(ComplianceAgent())
