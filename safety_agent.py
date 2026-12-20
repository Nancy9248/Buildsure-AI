"""
BuildSure AI - Safety Agent (Milestone 2)

Reads the raw PPE scans and unsafe-behaviour observations, then:
  1. records every missing PPE item as a violation (ppe_violations table)
  2. raises safety alerts using four rules (alerts table)
  3. scores every worker and every zone (0-100, higher = riskier)
  4. writes recommendations a safety officer can act on

Everything the agent records is also written to the audit log.
Run this file directly to see a text report.
"""

import math
from collections import Counter, defaultdict
from datetime import datetime, timedelta

import audit
from database import get_connection, init_db

TIME_FMT = "%Y-%m-%d %H:%M:%S"
PPE_ITEMS = ("helmet", "vest", "gloves", "boots")
PPE_LABEL = {"helmet": "hard hat", "vest": "high-visibility vest",
             "gloves": "gloves", "boots": "safety boots"}
PPE_WEIGHT = {"helmet": 5, "vest": 3, "boots": 3, "gloves": 2}   # how serious each missing item is

OPEN_WINDOW_HOURS = 24      # "recent" = last 24 hours (measured from the newest record)
ALERT_WINDOW_HOURS = 48     # window used by the repeat-violator and zone rules
REPEAT_VIOLATIONS = 3       # this many missing items in the window = repeat violator
ZONE_COMPLIANCE_TARGET = 85 # zone PPE compliance (%) below this raises an alert
BEHAVIOR_ALERT_SEVERITY = 4 # unsafe behaviours at or above this severity raise an alert
WORKER_K = 40               # how fast a worker's score climbs toward 100
ZONE_K = 60                 # how fast a zone's score climbs toward 100
HIGH_RISK_SCORE = 60        # zone score at or above this = accident-prone zone

SOURCE_BATCH = "simulated"  # records from this source are audited as one batch entry


def to_100(total, k):
    """Smooth 0-100 score: climbs fast at first, never passes 100."""
    return round(100 * (1 - math.exp(-total / k)))


def risk_label(score):
    if score < 30:
        return "Low"
    if score < 55:
        return "Moderate"
    if score < 75:
        return "High"
    return "Critical"


def _parse(ts):
    return datetime.strptime(ts, TIME_FMT)


class SafetyAgent:
    name = "Safety Agent"

    def __init__(self):
        init_db()

    # ------------------------------------------------------------------ run
    def run(self, project_id=None):
        """Derive violations and alerts for one project (or all). Returns counts."""
        conn = get_connection()
        if project_id is None:
            ids = [r["project_id"] for r in conn.execute("SELECT project_id FROM projects")]
        else:
            ids = [project_id]
        conn.close()
        return {pid: self._run_project(pid) for pid in ids}

    def _run_project(self, pid):
        conn = get_connection()
        scans = conn.execute(
            "SELECT * FROM ppe_scans WHERE project_id = ? ORDER BY scanned_at", (pid,)).fetchall()
        behaviors = conn.execute(
            "SELECT * FROM unsafe_behaviors WHERE project_id = ? ORDER BY detected_at", (pid,)).fetchall()

        # ---- 1. violations: one row per missing item, added only if not recorded yet
        known = {(r["scan_id"], r["ppe_item"]) for r in conn.execute(
            "SELECT scan_id, ppe_item FROM ppe_violations WHERE project_id = ?", (pid,))}
        new_violations = []
        for s in scans:
            for item in PPE_ITEMS:
                if s[item] == 0 and (s["scan_id"], item) not in known:
                    new_violations.append((
                        pid, s["worker_id"], f"Missing {PPE_LABEL[item]}", s["scanned_at"],
                        s["zone"], item, s["scan_id"], s["source"]))
        conn.executemany(
            "INSERT INTO ppe_violations (project_id, worker_id, violation_type, timestamp, "
            "zone, ppe_item, scan_id, source) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", new_violations)

        # ---- 2. alerts
        latest = self._latest_time(scans, behaviors)
        alerts = self._build_alerts(pid, scans, behaviors, latest) if latest else []
        existing = {(r["rule"], r["worker_id"] or "", r["zone"] or "", r["created_at"])
                    for r in conn.execute(
                        "SELECT rule, worker_id, zone, created_at FROM alerts WHERE project_id = ?", (pid,))}
        new_alerts = [a for a in alerts
                      if (a["rule"], a["worker_id"] or "", a["zone"] or "", a["created_at"]) not in existing]
        conn.executemany(
            "INSERT INTO alerts (project_id, alert_type, severity, created_at, zone, worker_id, "
            "message, rule, status) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'Open')",
            [(pid, a["type"], a["severity"], a["created_at"], a["zone"], a["worker_id"],
              a["message"], a["rule"]) for a in new_alerts])
        conn.commit()
        conn.close()

        # ---- 3. audit trail
        simulated = [v for v in new_violations if v[7] == SOURCE_BATCH]
        live = [v for v in new_violations if v[7] != SOURCE_BATCH]
        if simulated:
            audit.log("PPE violations recorded",
                      f"{len(simulated)} missing-PPE violations derived from simulated scans",
                      pid, actor=self.name)
        for v in live:
            audit.log("PPE violation recorded",
                      f"{v[2]} | worker {v[1] or 'unidentified'} | zone {v[4]} | source {v[7]}",
                      pid, actor=self.name)
        for a in new_alerts:
            audit.log("Safety alert raised",
                      f"[{a['severity']}] {a['type']}: {a['message']}", pid, actor=self.name)
        audit.log("Safety Agent run",
                  f"{len(new_violations)} new violations, {len(new_alerts)} new alerts",
                  pid, actor=self.name)
        return {"new_violations": len(new_violations), "new_alerts": len(new_alerts)}

    @staticmethod
    def _latest_time(scans, behaviors):
        times = [s["scanned_at"] for s in scans] + [b["detected_at"] for b in behaviors]
        return _parse(max(times)) if times else None

    def _build_alerts(self, pid, scans, behaviors, latest):
        day_ago = (latest - timedelta(hours=OPEN_WINDOW_HOURS)).strftime(TIME_FMT)
        two_days_ago = (latest - timedelta(hours=ALERT_WINDOW_HOURS)).strftime(TIME_FMT)
        alerts = []

        # rule 1: missing hard hat in the last 24 hours
        for s in scans:
            if s["scanned_at"] > day_ago and s["helmet"] == 0:
                who = s["worker_id"] or "an unidentified worker"
                alerts.append(dict(
                    rule="PPE-HELMET", type="Missing hard hat", severity="High",
                    created_at=s["scanned_at"], zone=s["zone"], worker_id=s["worker_id"],
                    message=f"No hard hat on {who} in {s['zone']}. Head protection is mandatory on site."))

        # rule 2: repeat violators (3+ missing items within 48 hours)
        per_worker = defaultdict(list)
        for s in scans:
            if s["scanned_at"] > two_days_ago and s["worker_id"]:
                missing = [i for i in PPE_ITEMS if s[i] == 0]
                if missing:
                    per_worker[s["worker_id"]].append((s["scanned_at"], s["zone"], missing))
        for worker, rows in per_worker.items():
            total = sum(len(r[2]) for r in rows)
            if total >= REPEAT_VIOLATIONS:
                last = max(rows)
                counts = Counter(i for r in rows for i in r[2])
                top = PPE_LABEL[counts.most_common(1)[0][0]]
                alerts.append(dict(
                    rule="PPE-REPEAT", type="Repeat PPE violator", severity="High",
                    created_at=last[0], zone=last[1], worker_id=worker,
                    message=f"{worker} missed {total} PPE items in 48 hours, most often {top}."))

        # rule 3: zone compliance below target over the last 48 hours
        per_zone = defaultdict(lambda: [0, 0, ""])      # checks, passes, newest scan
        for s in scans:
            if s["scanned_at"] > two_days_ago:
                z = per_zone[s["zone"]]
                z[0] += 4
                z[1] += sum(s[i] for i in PPE_ITEMS)
                z[2] = max(z[2], s["scanned_at"])
        for zone, (checks, passes, newest) in per_zone.items():
            if checks >= 24:                              # at least 6 scans, so one bad scan is not enough
                rate = round(100 * passes / checks)
                if rate < ZONE_COMPLIANCE_TARGET:
                    alerts.append(dict(
                        rule="ZONE-COMPLIANCE", type="Low PPE compliance in zone",
                        severity="High" if rate < 75 else "Medium",
                        created_at=newest, zone=zone, worker_id=None,
                        message=f"PPE compliance in {zone} is {rate}% (target {ZONE_COMPLIANCE_TARGET}%)."))

        # rule 4: severe unsafe behaviour in the last 24 hours
        for b in behaviors:
            if b["detected_at"] > day_ago and b["severity"] >= BEHAVIOR_ALERT_SEVERITY:
                alerts.append(dict(
                    rule="BEHAVIOR-SEVERE", type="Unsafe behaviour",
                    severity="Critical" if b["severity"] >= 5 else "High",
                    created_at=b["detected_at"], zone=b["zone"], worker_id=b["worker_id"],
                    message=f"{b['behavior']} by {b['worker_id'] or 'unidentified worker'} in {b['zone']}."))
        return alerts

    # -------------------------------------------------------------- summary
    def get_summary(self, project_id):
        """Everything the safety dashboard needs."""
        conn = get_connection()
        scans = conn.execute("SELECT * FROM ppe_scans WHERE project_id = ?", (project_id,)).fetchall()
        behaviors = conn.execute("SELECT * FROM unsafe_behaviors WHERE project_id = ?", (project_id,)).fetchall()
        workers = {r["worker_id"]: r for r in conn.execute(
            "SELECT * FROM workers WHERE project_id = ?", (project_id,))}
        alerts = conn.execute(
            "SELECT * FROM alerts WHERE project_id = ? ORDER BY created_at DESC, alert_id DESC",
            (project_id,)).fetchall()
        conn.close()

        latest = self._latest_time(scans, behaviors)
        empty = dict(has_data=False)
        if not latest:
            return empty
        day_ago = (latest - timedelta(hours=OPEN_WINDOW_HOURS)).strftime(TIME_FMT)

        checks = len(scans) * 4
        passes = sum(sum(s[i] for i in PPE_ITEMS) for s in scans)
        recent = [s for s in scans if s["scanned_at"] > day_ago]
        recent_rate = (round(100 * sum(sum(s[i] for i in PPE_ITEMS) for s in recent) / (len(recent) * 4))
                       if recent else None)

        missing_by_item = Counter()
        for s in scans:
            for i in PPE_ITEMS:
                if s[i] == 0:
                    missing_by_item[i] += 1

        # per-zone and per-worker points
        zone_pts, zone_checks, zone_pass = defaultdict(float), defaultdict(int), defaultdict(int)
        worker_pts = defaultdict(float)
        worker_missing = defaultdict(Counter)
        worker_viol = Counter()
        worker_beh = Counter()
        for s in scans:
            zone_checks[s["zone"]] += 4
            zone_pass[s["zone"]] += sum(s[i] for i in PPE_ITEMS)
            for i in PPE_ITEMS:
                if s[i] == 0:
                    zone_pts[s["zone"]] += PPE_WEIGHT[i]
                    if s["worker_id"]:
                        worker_pts[s["worker_id"]] += PPE_WEIGHT[i]
                        worker_missing[s["worker_id"]][i] += 1
                        worker_viol[s["worker_id"]] += 1
        beh_by_type, beh_zone = Counter(), Counter()
        for b in behaviors:
            beh_by_type[b["behavior"]] += 1
            beh_zone[b["zone"]] += 1
            zone_pts[b["zone"]] += 2 * b["severity"]
            if b["worker_id"]:
                worker_pts[b["worker_id"]] += 2 * b["severity"]
                worker_beh[b["worker_id"]] += 1

        zones = []
        for zone in sorted(set(zone_checks) | set(beh_zone)):
            c = zone_checks.get(zone, 0)
            zones.append(dict(
                zone=zone, checks=c // 4,
                compliance=round(100 * zone_pass[zone] / c) if c else None,
                behaviors=beh_zone.get(zone, 0),
                score=to_100(zone_pts.get(zone, 0), ZONE_K)))
        zones.sort(key=lambda z: -z["score"])

        ranked = []
        for wid, pts in worker_pts.items():
            w = workers.get(wid)
            top = worker_missing[wid].most_common(1)
            ranked.append(dict(
                worker_id=wid, role=w["role"] if w else "-", violations=worker_viol[wid],
                behaviors=worker_beh[wid], score=to_100(pts, WORKER_K),
                most_missed=PPE_LABEL[top[0][0]] if top else "-"))
        ranked.sort(key=lambda w: -w["score"])

        # daily compliance trend
        daily = defaultdict(lambda: [0, 0])
        for s in scans:
            d = daily[s["scanned_at"][:10]]
            d[0] += 4
            d[1] += sum(s[i] for i in PPE_ITEMS)
        trend = [(d, round(100 * p / c)) for d, (c, p) in sorted(daily.items())]

        open_alerts = [a for a in alerts if a["status"] == "Open"]
        sev_counts = Counter(a["severity"] for a in open_alerts)
        accident_zones = [z["zone"] for z in zones if z["score"] >= HIGH_RISK_SCORE]

        return dict(
            has_data=True,
            compliance=round(100 * passes / checks) if checks else None,
            compliance_24h=recent_rate,
            scans=len(scans), violations=sum(missing_by_item.values()),
            workers=len(workers),
            missing_by_item={PPE_LABEL[i]: missing_by_item.get(i, 0) for i in PPE_ITEMS},
            zones=zones, accident_zones=accident_zones,
            workers_ranked=ranked, repeat_violators=[w for w in ranked if w["violations"] >= 6],
            behaviors_by_type=dict(beh_by_type.most_common()),
            alerts=[dict(a) for a in alerts], open_alerts=len(open_alerts),
            alert_severity=dict(sev_counts), trend=trend,
            recommendations=self._recommendations(zones, accident_zones, ranked, missing_by_item,
                                                  beh_by_type, len(scans)),
        )

    @staticmethod
    def _recommendations(zones, accident_zones, ranked, missing_by_item, beh_by_type, n_scans):
        recs = []
        for z in zones:
            if z["zone"] in accident_zones:
                rate = f"{z['compliance']}% PPE compliance, " if z["compliance"] is not None else ""
                recs.append(("High", f"Assign a safety marshal to {z['zone']}: {rate}"
                                     f"{z['behaviors']} unsafe behaviours this week."))
        for w in ranked[:2]:
            if w["violations"] >= 6:
                recs.append(("High", f"Retrain {w['worker_id']} ({w['role']}) on PPE rules, "
                                     f"{w['violations']} items missed, most often {w['most_missed']}."))
        if missing_by_item and n_scans:
            item, count = missing_by_item.most_common(1)[0]
            recs.append(("Medium", f"Keep spare {PPE_LABEL[item]} at the site entrance: it is the most "
                                   f"often missing item ({count} times this week)."))
        if beh_by_type:
            behavior, count = next(iter(beh_by_type.items()))
            recs.append(("Medium", f"Run a toolbox talk on '{behavior.lower()}': the most common "
                                   f"unsafe behaviour ({count} cases)."))
        if not recs:
            recs.append(("Low", "No safety issues found. Keep up the current PPE checks."))
        return recs


# ---------------------------------------------------------------------------
# Run this file directly to see a text report
# ---------------------------------------------------------------------------
def print_report(agent):
    conn = get_connection()
    projects = conn.execute("SELECT project_id, project_name, location FROM projects").fetchall()
    conn.close()
    for p in projects:
        s = agent.get_summary(p["project_id"])
        print("=" * 70)
        print(f"{p['project_name']} ({p['location']})")
        print("=" * 70)
        if not s["has_data"]:
            print("No safety data yet. Run python seed_data.py first.\n")
            continue
        print(f"PPE compliance : {s['compliance']}% overall  |  last 24h: {s['compliance_24h']}%")
        print(f"Scans {s['scans']}  |  violations {s['violations']}  |  open alerts {s['open_alerts']} "
              f"{s['alert_severity']}")
        print("Missing items  : " + "  |  ".join(f"{k} {v}" for k, v in s["missing_by_item"].items()))
        print("\nZones (risk score, higher = more accident-prone):")
        for z in s["zones"][:4]:
            flag = "  <-- ACCIDENT-PRONE" if z["zone"] in s["accident_zones"] else ""
            print(f"  {z['zone']:<16} score {z['score']:>3}  compliance {z['compliance']}%{flag}")
        print("\nRiskiest workers:")
        for w in s["workers_ranked"][:3]:
            print(f"  {w['worker_id']} {w['role']:<14} score {w['score']:>3}  "
                  f"violations {w['violations']}  most missed: {w['most_missed']}")
        print("\nRecommendations:")
        for prio, text in s["recommendations"]:
            print(f"  [{prio}] {text}")
        print()


if __name__ == "__main__":
    agent = SafetyAgent()
    results = agent.run()
    print("Safety Agent finished.")
    for pid, r in results.items():
        print(f"  Project {pid}: {r['new_violations']} new violations, {r['new_alerts']} new alerts")
    print()
    print_report(agent)
