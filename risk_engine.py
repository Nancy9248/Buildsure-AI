"""
BuildSure AI - Construction Risk Intelligence Engine (Milestone 4)

The engine sits on top of the four agents. It does not look at raw sensors; it
reads what the Site Risk, Safety, Compliance and Insurance agents have already
concluded and turns it into one picture of the project:

  1. Consolidates findings from all agents, project-wide and zone by zone
  2. Calculates the project risk score (0-100, higher = riskier)
  3. Predicts where an incident is most likely in the next 7 days
  4. Identifies recurring risk patterns
  5. Generates prioritised operational recommendations with an owner and a deadline

How the project risk score is built:
    30%  site hazards          (Site Risk Agent)
    25%  worker safety         (Safety Agent)
    25%  compliance gaps       (Compliance Agent: 100 minus compliance score)
    20%  incidents and claims  (Insurance Agent's incident history)
  + up to 10 points when several agents point at the SAME zone ("convergence")

The incident prediction is a transparent rule-based early-warning index, not a
trained model: it starts from the zone's consolidated score and adds points for
worsening trends, past serious incidents, lapsed inspections and open alerts.
Every number can be traced back to a reason shown in the dashboard.
"""

import json
from collections import Counter, defaultdict
from datetime import datetime, timedelta

import audit
from database import get_connection, init_db
from insurance_agent import InsuranceAgent, to_100
from safety_agent import SafetyAgent, risk_label

ACTOR = "Risk Intelligence Engine"
TIME_FMT = "%Y-%m-%d %H:%M:%S"
WEIGHTS = dict(site=0.30, safety=0.25, compliance=0.25, incidents=0.20)
LABELS = dict(site="Site hazards", safety="Worker safety", compliance="Compliance",
              incidents="Incidents and claims")
AGENT_OF = dict(site="Site Risk Agent", safety="Safety Agent", compliance="Compliance Agent",
                incidents="Insurance Agent")
# A zone is "flagged" by an agent when that agent's zone score reaches these levels.
# (Compliance: a single policy violation is enough. Incidents: one serious incident is enough.)
FLAG_AT = dict(site=50, safety=55, compliance=33, incidents=45)
SLA_HOURS = {"Critical": 12, "High": 24, "Medium": 72, "Low": 168}
PRIORITY_RANK = {"Critical": 0, "High": 1, "Medium": 2, "Low": 3}
LIKELIHOOD_BANDS = [(65, "Very high"), (45, "High"), (25, "Elevated"), (0, "Low")]

SITE_TYPE_TO_INCIDENT = {
    "Fall Hazards": "Fall from height",
    "Equipment Risks": "Equipment accident",
    "Electrical Hazards": "Electrical shock",
    "Environmental Risks": "Weather or dust-related incident",
    "Worker Safety": "Injury from PPE or behaviour failure",
}
CATEGORY_TO_INCIDENT = {
    "Fall protection": "Fall from height",
    "Equipment": "Equipment accident",
    "Electrical": "Electrical shock",
    "Environmental": "Weather or dust-related incident",
    "Worker safety": "Injury from PPE or behaviour failure",
    "Inspections": "Failure of equipment that was not inspected",
}
CATEGORY_OWNER = {
    "Fall protection": "Site Supervisor", "Equipment": "Equipment Manager",
    "Electrical": "Electrical Engineer", "Environmental": "Environmental Officer",
    "Worker safety": "Safety Officer", "Inspections": "Safety Officer",
}


def _parse(ts):
    return datetime.strptime(ts, TIME_FMT)


def likelihood_band(value):
    for floor, name in LIKELIHOOD_BANDS:
        if value >= floor:
            return name
    return "Low"


class RiskEngine:
    # ------------------------------------------------------------------ running
    def run(self, project_id=None):
        """Compute the project picture and store it. Returns {project_id: result}."""
        init_db()
        conn = get_connection()
        ids = [project_id] if project_id else [r[0] for r in conn.execute(
            "SELECT project_id FROM projects ORDER BY project_id")]
        conn.close()
        out = {pid: self._run_project(pid) for pid in ids}
        return out

    def ensure(self, project_id):
        conn = get_connection()
        n = conn.execute("SELECT COUNT(*) FROM risk_snapshots WHERE project_id = ? AND source = 'engine'",
                         (project_id,)).fetchone()[0]
        conn.close()
        if n == 0:
            self.run(project_id)

    def _run_project(self, pid):
        a = self.analyse(pid)
        if not a["has_data"]:
            return dict(new=False, score=0, band="No data")
        conn = get_connection()
        last = conn.execute(
            "SELECT components, zone_scores FROM risk_snapshots WHERE project_id = ? AND source = 'engine' "
            "ORDER BY snapshot_id DESC LIMIT 1", (pid,)).fetchone()
        comp_json = json.dumps(a["components"], sort_keys=True)
        zone_json = json.dumps({z["zone"]: z["score"] for z in a["zones"]}, sort_keys=True)
        if last and last["components"] == comp_json and last["zone_scores"] == zone_json:
            conn.close()
            return dict(new=False, score=a["score"], band=a["band"])

        now = datetime.now().strftime(TIME_FMT)
        prev_bands = {r["zone"]: r["band"] for r in conn.execute(
            "SELECT zone, band FROM incident_predictions WHERE project_id = ? ORDER BY prediction_id", (pid,))}
        conn.execute(
            "INSERT INTO risk_snapshots (project_id, created_at, risk_score, risk_band, health_score, "
            "components, zone_scores, source) VALUES (?, ?, ?, ?, ?, ?, ?, 'engine')",
            (pid, now, a["score"], a["band"], a["health"], comp_json, zone_json))
        for p in a["predictions"]:
            conn.execute(
                "INSERT INTO incident_predictions (project_id, made_at, zone, likelihood, band, "
                "predicted_type, drivers) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (pid, now, p["zone"], p["likelihood"], p["band"], p["predicted_type"],
                 json.dumps(p["drivers"])))
        conn.commit()
        conn.close()

        audit.log("Project risk score calculated",
                  f"Project risk {a['score']}/100 ({a['band']}); base {a['base_score']} + convergence "
                  f"{a['convergence_bonus']}. " + ", ".join(
                      f"{LABELS[k]} {v}" for k, v in a["components"].items()), pid, actor=ACTOR)
        for p in a["predictions"]:
            if p["band"] in ("High", "Very high") and prev_bands.get(p["zone"]) != p["band"]:
                audit.log("Incident predicted",
                          f"{p['zone']}: likelihood index {p['likelihood']} ({p['band']}); possible "
                          f"{p['predicted_type'].lower()}. Why: " + "; ".join(p["drivers"][:3]),
                          pid, actor=ACTOR)
        for pat in a["patterns"]:
            audit.log("Recurring pattern identified", f"{pat['title']}. {pat['detail']}", pid, actor=ACTOR)
        audit.log("Risk Intelligence Engine run",
                  f"{len(a['predictions'])} zones scored, {len(a['patterns'])} patterns, "
                  f"{len(a['recommendations'])} recommendations", pid, actor=ACTOR)
        return dict(new=True, score=a["score"], band=a["band"])

    # ----------------------------------------------------------------- analysis
    def analyse(self, pid):
        """Work out the full picture without storing anything."""
        ia = InsuranceAgent().assess(pid)
        cs = ia["compliance"]
        ss = SafetyAgent().get_summary(pid)
        conn = get_connection()
        site_rows = [dict(r) for r in conn.execute(
            "SELECT risk_type, detected_at, zone, probability, impact, status FROM site_risks "
            "WHERE project_id = ?", (pid,))]
        total_checks = conn.execute(
            "SELECT COUNT(DISTINCT recorded_at) FROM site_observations WHERE project_id = ?", (pid,)).fetchone()[0]
        ppe_rows = [dict(r) for r in conn.execute(
            "SELECT scanned_at, helmet, vest, gloves, boots FROM ppe_scans WHERE project_id = ?", (pid,))]
        zone_names = [r[0] for r in conn.execute(
            "SELECT DISTINCT zone FROM site_observations WHERE project_id = ? AND zone IS NOT NULL", (pid,))]
        conn.close()

        has_data = bool(site_rows or ss.get("has_data") or cs.get("has_data") or ia["incidents"])
        if not has_data:
            return dict(has_data=False)

        comps = ia["components"]
        base = round(sum(WEIGHTS[k] * comps[k] for k in WEIGHTS))

        zones = self._zones(pid, site_rows, ss, cs, ia, zone_names)
        converging = [z for z in zones if len(z["flags"]) >= 3]
        two_flag = [z for z in zones if len(z["flags"]) == 2]
        bonus = min(10, 4 * len(converging) + len(two_flag))
        score = min(100, base + bonus)

        predictions = self._predict(site_rows, zones, ss, cs, ia)
        patterns = self._patterns(site_rows, total_checks, ss, cs, ia, ppe_rows)
        recs = self._recommendations(zones, predictions, patterns, ss, cs, ia)
        return dict(has_data=True, score=score, band=risk_label(score), health=100 - score,
                    components=comps, base_score=base, convergence_bonus=bonus, zones=zones,
                    converging=[z["zone"] for z in converging], predictions=predictions,
                    patterns=patterns, recommendations=recs, insurance=ia, compliance=cs, safety=ss)

    def _zones(self, pid, site_rows, ss, cs, ia, zone_names):
        site_pts = defaultdict(float)
        for r in site_rows:
            if r["status"] == "Open":
                site_pts[r["zone"]] += (r["probability"] or 0) * (r["impact"] or 0)
        safety_score = {z["zone"]: z["score"] for z in ss.get("zones", [])} if ss.get("has_data") else {}
        viol = cs.get("zone_violations", {}) if cs.get("has_data") else {}
        inc_pts = defaultdict(float)
        for i in ia["incidents"]:
            inc_pts[i["zone"]] += i["severity"] ** 2
        all_zones = sorted(set(zone_names) | set(site_pts) | set(safety_score) | set(viol) | set(inc_pts))
        zones = []
        for z in all_zones:
            if not z:
                continue
            comp = dict(site=to_100(site_pts.get(z, 0), 60), safety=safety_score.get(z, 0),
                        compliance=to_100(viol.get(z, 0), 2.5), incidents=to_100(inc_pts.get(z, 0), 30))
            score = round(sum(WEIGHTS[k] * comp[k] for k in WEIGHTS))
            flags = [k for k, v in comp.items() if v >= FLAG_AT[k]]
            zones.append(dict(zone=z, score=score, components=comp, flags=flags,
                              agents=[AGENT_OF[k] for k in flags]))
        zones.sort(key=lambda z: (-z["score"], z["zone"]))
        return zones

    # --------------------------------------------------------------- prediction
    def _predict(self, site_rows, zones, ss, cs, ia):
        newest = max((r["detected_at"] for r in site_rows), default=None)
        recent, before = Counter(), Counter()
        types_by_zone = defaultdict(Counter)
        if newest:
            t = _parse(newest)
            d1, d2 = (t - timedelta(hours=24)).strftime(TIME_FMT), (t - timedelta(hours=48)).strftime(TIME_FMT)
            for r in site_rows:
                if r["detected_at"] > d1:
                    recent[r["zone"]] += 1
                elif r["detected_at"] > d2:
                    before[r["zone"]] += 1
                if r["status"] == "Open":
                    types_by_zone[r["zone"]][r["risk_type"]] += (r["probability"] or 0) * (r["impact"] or 0)
        severe = defaultdict(list)
        for i in ia["incidents"]:
            if i["severity"] >= 4:
                severe[i["zone"]].append(i)
        insp = defaultdict(list)
        for i in cs.get("inspections", []):
            insp[i["zone"]].append(i)
        alerts = Counter(a["zone"] for a in ss.get("alerts", []) if a.get("status") == "Open")
        viol_cat = defaultdict(Counter)
        for v in cs.get("violations", []):
            viol_cat[v["zone"]][v["category"]] += 1

        out = []
        for z in zones:
            name, drivers, mods = z["zone"], [], 0
            if z["score"]:
                drivers.append(f"consolidated risk score {z['score']}/100")
            rec_n, prev_n = recent.get(name, 0), before.get(name, 0)
            if rec_n >= 2 and rec_n > prev_n:
                mods += min(10, 3 * (rec_n - prev_n))
                drivers.append(f"site hazards rising ({rec_n} in the last 24 h vs {prev_n} the day before)")
            sev = severe.get(name, [])
            if sev:
                mods += min(16, 8 * len(sev))
                drivers.append(f"{len(sev)} serious incident(s) here before ({sev[0]['incident_type']})")
            overdue = [i for i in insp.get(name, []) if i["status"] == "Overdue"]
            soon = [i for i in insp.get(name, []) if i["status"] == "Due soon"]
            if overdue:
                mods += 10
                drivers.append(f"{overdue[0]['type'].lower()} overdue by {-overdue[0]['days_left']} days")
            elif soon:
                mods += 4
                drivers.append(f"{soon[0]['type'].lower()} due soon")
            if alerts.get(name, 0) >= 2:
                mods += 6
                drivers.append(f"{alerts[name]} open safety alerts")
            likelihood = min(98, round(0.8 * z["score"] + mods))
            if z["flags"]:
                drivers.append("flagged by " + ", ".join(z["agents"]))

            # what kind of incident is most likely
            if sev:
                ptype = f"Repeat of: {sev[0]['incident_type']}"
            elif types_by_zone.get(name):
                ptype = SITE_TYPE_TO_INCIDENT.get(types_by_zone[name].most_common(1)[0][0], "General incident")
            elif viol_cat.get(name):
                ptype = CATEGORY_TO_INCIDENT.get(viol_cat[name].most_common(1)[0][0], "General incident")
            else:
                ptype = "General incident"
            out.append(dict(zone=name, likelihood=likelihood, band=likelihood_band(likelihood),
                            predicted_type=ptype, drivers=drivers, score=z["score"]))
        out.sort(key=lambda p: (-p["likelihood"], p["zone"]))
        return out

    # ----------------------------------------------------------------- patterns
    def _patterns(self, site_rows, total_checks, ss, cs, ia, ppe_rows):
        patterns = []

        # A. the same kind of hazard keeps coming back in the same zone
        seen = defaultdict(set)
        for r in site_rows:
            seen[(r["zone"], r["risk_type"])].add(r["detected_at"])
        need = max(4, round(0.25 * total_checks))
        rec = sorted(((len(v), k) for k, v in seen.items() if len(v) >= need), reverse=True)[:3]
        for n, (zone, rtype) in rec:
            patterns.append(dict(
                kind="Recurring hazard", zone=zone, evidence=n, severity="High" if n >= 2 * need else "Medium",
                title=f"{rtype} keep recurring in {zone}",
                detail=f"Seen in {n} of {total_checks} site checks. A one-off fix is not holding; look for a root cause."))

        # B. workers who keep missing PPE
        reps = ss.get("repeat_violators", []) if ss.get("has_data") else []
        if reps:
            names = ", ".join(f"{w['worker_id']} ({w['violations']})" for w in reps[:4])
            patterns.append(dict(
                kind="Repeat PPE offenders", zone=None, evidence=len(reps), severity="Medium",
                title=f"{len(reps)} worker(s) repeatedly miss PPE",
                detail=f"{names}. The same people account for a large share of PPE violations."))

        # C. the same rule failing in several zones = a system problem, not a one-off
        by_rule = defaultdict(set)
        titles = {}
        for c in cs.get("violations", []) + cs.get("at_risk", []):
            if c["zone"]:
                by_rule[c["rule_id"]].add(c["zone"])
                titles[c["rule_id"]] = c["title"]
        systemic = sorted(((len(z), r) for r, z in by_rule.items() if len(z) >= 2), reverse=True)[:2]
        for n, rule in systemic:
            patterns.append(dict(
                kind="Systemic rule failure", zone=None, evidence=n, severity="Medium",
                title=f"'{titles[rule]}' fails in {n} zones",
                detail="A rule failing across zones usually means a process or training gap, not a single mistake."))

        # D. same incident type again and again
        types = Counter(i["incident_type"] for i in ia["incidents"] if i["severity"] >= 2)
        for t, n in types.most_common(1):
            if n >= 2:
                patterns.append(dict(
                    kind="Repeat incident type", zone=None, evidence=n, severity="High" if n >= 3 else "Medium",
                    title=f"'{t}' has happened {n} times",
                    detail="Repeat incidents of one type point to a control that is not working."))

        # E. incident in a zone whose inspection has lapsed
        lapsed = {i["zone"]: i for i in cs.get("inspections", []) if i["status"] == "Overdue"}
        hit = [(i["zone"], lapsed[i["zone"]]) for i in ia["incidents"] if i["zone"] in lapsed and i["severity"] >= 3]
        for zone, insp in {z: x for z, x in hit}.items():
            patterns.append(dict(
                kind="Incident after missed inspection", zone=zone, evidence=1, severity="High",
                title=f"{zone}: incident on record and {insp['type'].lower()} is overdue",
                detail="Zones with a serious incident and a lapsed inspection are the most likely to repeat."))

        # F. PPE misses bunch up at certain hours (compared with how many scans were done then)
        scans, misses = Counter(), Counter()
        for r in ppe_rows:
            h = int(r["scanned_at"][11:13])
            scans[h] += 1
            if not (r["helmet"] and r["vest"] and r["gloves"] and r["boots"]):
                misses[h] += 1
        total_scans, total_miss = sum(scans.values()), sum(misses.values())
        if total_scans >= 40 and total_miss >= 20:
            overall = total_miss / total_scans
            best = None
            for h in range(0, 22):
                n_scans = sum(scans.get(x, 0) for x in range(h, h + 3))
                n_miss = sum(misses.get(x, 0) for x in range(h, h + 3))
                if n_scans >= 0.15 * total_scans and n_miss >= 10:
                    rate = n_miss / n_scans
                    if rate >= 1.4 * overall and (best is None or rate > best[0]):
                        best = (rate, h)
            if best:
                rate, h = best
                patterns.append(dict(
                    kind="Time-of-day pattern", zone=None, evidence=round(100 * rate), severity="Medium",
                    title=f"PPE misses peak between {h:02d}:00 and {h + 3:02d}:00",
                    detail=f"{round(100 * rate)}% of scans in that window have a missing item, against "
                           f"{round(100 * overall)}% overall. Schedule walk-rounds and toolbox talks then."))
        return patterns

    # ---------------------------------------------------------- recommendations
    def _recommendations(self, zones, predictions, patterns, ss, cs, ia):
        recs = []

        def add(priority, owner, zone, title, text, agents, key):
            recs.append(dict(priority=priority, owner=owner, zone=zone, title=title, text=text,
                             agents=agents, key=key, due_hours=SLA_HOURS[priority]))

        for z in zones:
            if len(z["flags"]) >= 3:
                add("Critical" if z["score"] >= 60 else "High", "Site Manager", z["zone"],
                    f"Senior safety review of {z['zone']}",
                    f"{z['zone']} is flagged by {len(z['flags'])} agents ({', '.join(z['agents'])}). Hold a joint "
                    f"review with the safety officer and restrict non-essential work until the main findings are fixed.",
                    z["agents"], f"converge|{z['zone']}")
        shown = 0
        for p in predictions:
            if p["band"] in ("Very high", "High") and shown < 2:
                shown += 1
                add("High", "Safety Officer", p["zone"], f"Pre-emptive toolbox talk and inspection in {p['zone']}",
                    f"{p['zone']} has the highest incident likelihood (index {p['likelihood']}): "
                    f"{p['predicted_type'].lower()} is the most likely type. Why: {'; '.join(p['drivers'][:3])}.",
                    ["Risk Intelligence Engine"], f"predict|{p['zone']}")
        for i in [x for x in cs.get("inspections", []) if x["status"] == "Overdue"][:3]:
            add("High", "Safety Officer", i["zone"], f"Complete the overdue {i['type'].lower()} in {i['zone']}",
                f"Due {i['due'][:10]}, now {-i['days_left']} days overdue. A lapsed inspection weakens both safety "
                f"and any insurance claim from this zone.", ["Compliance Agent"], f"insp|{i['type']}|{i['zone']}")
        strong = [v for v in cs.get("violations", [])
                  if v["severity"] in ("Critical", "High") and not v["rule_id"].startswith("INSP-")][:3]
        for v in strong:
            add("High", CATEGORY_OWNER.get(v["category"], "Safety Officer"), v["zone"],
                f"Fix: {v['title']} in {v['zone']}", f"{v['finding']}", ["Compliance Agent"],
                f"viol|{v['rule_id']}|{v['zone']}")
        reps = ss.get("repeat_violators", []) if ss.get("has_data") else []
        if reps:
            add("Medium", "Safety Officer", None, "Retrain repeat PPE violators",
                "Retrain and re-scan: " + ", ".join(w["worker_id"] for w in reps[:5]) + ".",
                ["Safety Agent"], "retrain")
        if ia["high_claims"]:
            add("High" if ia["high_claims"] >= 3 else "Medium", "Insurance Coordinator", None,
                f"Prepare documentation for {ia['high_claims']} high-risk claim(s)",
                "Open the Insurance tab, Claims, and build the claim packs. Complete files settle faster and are "
                "disputed less.", ["Insurance Agent"], "claims")
        for p in patterns:
            if p["severity"] == "High":
                add("Medium", "Site Manager", p["zone"], f"Find the root cause: {p['title']}", p["detail"],
                    ["Risk Intelligence Engine"], f"pattern|{p['kind']}|{p['title']}")
        if not recs:
            add("Low", "Site Manager", None, "Maintain current controls",
                "No agent is flagging a serious issue. Keep running inspections and the daily report.",
                ["Risk Intelligence Engine"], "maintain")

        seen, out = set(), []
        for r in sorted(recs, key=lambda r: PRIORITY_RANK[r["priority"]]):
            if r["key"] not in seen:
                seen.add(r["key"])
                out.append(r)
        return out[:12]

    # ------------------------------------------------------------------ summary
    def get_summary(self, pid):
        a = self.analyse(pid)
        if not a["has_data"]:
            return a
        conn = get_connection()
        hist = [dict(r) for r in conn.execute(
            "SELECT created_at, risk_score, risk_band, health_score, source FROM risk_snapshots "
            "WHERE project_id = ? ORDER BY created_at, snapshot_id", (pid,))]
        conn.close()
        a["history"] = hist
        a["change_7d"], a["trend"] = self._trend(a["score"], hist)
        return a

    @staticmethod
    def _trend(score, hist):
        if not hist:
            return 0, "Stable"
        cutoff = (datetime.now() - timedelta(days=7)).strftime(TIME_FMT)
        older = [h for h in hist if h["created_at"] <= cutoff]
        ref = older[-1] if older else hist[0]
        delta = score - ref["risk_score"]
        return delta, ("Worsening" if delta >= 3 else "Improving" if delta <= -3 else "Stable")
