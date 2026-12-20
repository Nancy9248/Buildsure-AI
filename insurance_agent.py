"""
BuildSure AI - Insurance Agent (Milestone 3)

Assesses insurance exposure, evaluates incident severity, analyses claim risk,
produces an insurance risk score and prepares claim documentation.

How the project insurance risk score (0-100) is built:
    35%  incident history        (how many incidents, and how severe)
    25%  open site risk          (hazards found by the Site Risk Agent)
    20%  worker safety           (PPE compliance, accident zones, repeat violators)
    20%  compliance gaps         (100 minus the Compliance Agent's score)
Higher = riskier = more expensive to insure.

All money figures are simulated estimates in Indian rupees, and the premium
loading is illustrative, not an insurer's quote.
"""

import json
import math
from datetime import datetime, timedelta

import audit
from compliance_agent import ComplianceAgent
from database import get_connection, init_db
from safety_agent import SafetyAgent, risk_label

ACTOR = "Insurance Agent"
TIME_FMT = "%Y-%m-%d %H:%M:%S"
WEIGHTS = dict(incidents=0.35, site=0.25, safety=0.20, compliance=0.20)
LABELS = dict(incidents="Incident history", site="Open site risk", safety="Worker safety",
              compliance="Compliance gaps")
SEVERITY_NAMES = {1: "Near miss", 2: "Minor", 3: "Moderate", 4: "Major", 5: "Severe"}
CLAIM_BANDS = [(80, "Critical"), (60, "High"), (35, "Moderate"), (0, "Low")]


def to_100(total, k):
    return round(100 * (1 - math.exp(-total / k)))


def claim_band(score):
    for floor, name in CLAIM_BANDS:
        if score >= floor:
            return name
    return "Low"


def inr(x):
    """Indian digit grouping: 1234567 -> Rs 12,34,567 (rupee sign)."""
    x = int(round(x or 0))
    s = str(abs(x))
    if len(s) > 3:
        head, tail, parts = s[:-3], s[-3:], []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        s = ",".join(parts + [tail])
    return ("-" if x < 0 else "") + "₹" + s


def inr_short(x):
    x = x or 0
    if x >= 1e7:
        return f"₹{x / 1e7:.2f} crore"
    if x >= 1e5:
        return f"₹{x / 1e5:.1f} lakh"
    return inr(x)


def _parse(ts):
    return datetime.strptime(ts, TIME_FMT)


class InsuranceAgent:
    # ------------------------------------------------------------------ running
    def run(self, project_id=None):
        """Assess one project (or all), save results, audit everything. Returns {project_id: result}."""
        init_db()
        conn = get_connection()
        ids = [project_id] if project_id else [
            r["project_id"] for r in conn.execute("SELECT project_id FROM projects ORDER BY project_id")]
        conn.close()
        return {pid: self._run_project(pid) for pid in ids}

    def ensure(self, project_id):
        conn = get_connection()
        n = conn.execute("SELECT COUNT(*) FROM insurance_assessments WHERE project_id = ?",
                         (project_id,)).fetchone()[0]
        conn.close()
        if n == 0:
            self.run(project_id)

    def _run_project(self, pid):
        ComplianceAgent().ensure(pid)
        a = self.assess(pid)

        conn = get_connection()
        changed = []
        for c in a["claims"]:
            row = conn.execute("SELECT risk_score, claim_risk, risk_flags FROM insurance_cases WHERE case_id = ?",
                               (c["case_id"],)).fetchone()
            flags = " | ".join(c["flags"])
            if row["risk_score"] != c["risk_score"] or row["risk_flags"] != flags:
                conn.execute("UPDATE insurance_cases SET risk_score = ?, claim_risk = ?, risk_flags = ? "
                             "WHERE case_id = ?", (c["risk_score"], c["risk_band"], flags, c["case_id"]))
                changed.append(c)

        last = conn.execute("SELECT risk_score, exposure_inr FROM insurance_assessments WHERE project_id = ? "
                            "ORDER BY assessment_id DESC LIMIT 1", (pid,)).fetchone()
        stored = False
        if not last or last["risk_score"] != a["score"] or round(last["exposure_inr"] or 0) != round(a["exposure"]):
            conn.execute(
                "INSERT INTO insurance_assessments (project_id, assessed_at, risk_score, risk_band, "
                "exposure_inr, premium_loading_pct, components) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (pid, datetime.now().strftime(TIME_FMT), a["score"], a["band"], a["exposure"],
                 a["premium_loading"], json.dumps(a["components"])))
            stored = True
        conn.commit()
        conn.close()

        for c in changed:                      # every assessed claim is audited
            audit.log("Claim risk assessed",
                      f"IC-{c['case_id']:04d} {c['claim_type']} | {c['incident_type']} in {c['zone']} | "
                      f"claim risk {c['risk_score']} ({c['risk_band']}) | "
                      f"{'; '.join(c['flags']) or 'no red flags'}",
                      pid, actor=ACTOR)
        if stored:
            audit.log("Insurance risk assessed",
                      f"Insurance risk score {a['score']}/100 ({a['band']}); exposure "
                      f"{inr_short(a['exposure'])}; premium loading +{a['premium_loading']}% (illustrative)",
                      pid, actor=ACTOR)
        audit.log("Insurance Agent run",
                  f"{len(a['claims'])} claims checked, {len(changed)} updated. Score {a['score']}/100",
                  pid, actor=ACTOR)
        return dict(score=a["score"], claims_updated=len(changed), assessment_saved=stored)

    # ------------------------------------------------------------------ assessing
    def incidents(self, pid):
        conn = get_connection()
        rows = [dict(r) for r in conn.execute(
            "SELECT incident_id, incident_type, severity, incident_date, zone, description, worker_id, "
            "injured, estimated_cost, status FROM safety_incidents WHERE project_id = ? "
            "ORDER BY incident_date DESC", (pid,))]
        conn.close()
        for r in rows:
            r["severity"] = int(r["severity"] or 1)
        return rows

    def assess(self, pid):
        """Work out the project's insurance picture without changing anything."""
        conn = get_connection()
        cs = ComplianceAgent().get_summary(pid)
        ss = SafetyAgent().get_summary(pid)
        incidents = self.incidents(pid)
        site_total = conn.execute(
            "SELECT COALESCE(SUM(probability * impact), 0) FROM site_risks WHERE project_id = ? "
            "AND status = 'Open'", (pid,)).fetchone()[0]
        cases = [dict(r) for r in conn.execute(
            "SELECT c.case_id, c.claim_type, c.status, c.estimated_cost, c.documentation_status, "
            "c.opened_at, c.incident_id FROM insurance_cases c WHERE c.project_id = ? ORDER BY c.case_id",
            (pid,))]
        by_id = {i["incident_id"]: i for i in incidents}

        # components, each 0-100
        sev_points = sum(i["severity"] ** 2 for i in incidents)
        comp_incidents = to_100(sev_points, 60)
        comp_site = to_100(site_total, 250)
        if ss["has_data"]:
            comp_safety = min(100, round((100 - ss["compliance"]) * 4 + 12 * len(ss["accident_zones"])
                                         + 6 * len(ss["repeat_violators"])))
        else:
            comp_safety = 0
        comp_compliance = 100 - cs["score"] if cs["has_data"] else 0
        components = dict(incidents=comp_incidents, site=comp_site, safety=comp_safety,
                          compliance=comp_compliance)
        score = round(sum(WEIGHTS[k] * v for k, v in components.items()))

        # claims
        now_ref = max([_parse(i["incident_date"]) for i in incidents], default=datetime.now())
        claims = []
        for c in cases:
            inc = by_id.get(c["incident_id"])
            if not inc:
                continue
            claims.append(self._claim_risk(conn, pid, c, inc, cs, now_ref))
        conn.close()

        open_claims = [c for c in claims if c["status"] != "Settled"]
        open_cost = sum(c["estimated_cost"] or 0 for c in open_claims)
        costs = [i["estimated_cost"] for i in incidents if i["estimated_cost"]]
        avg_cost = sum(costs) / len(costs) if costs else 0
        expected_new = avg_cost * len(incidents) * score / 100       # simple estimate of next-month losses
        exposure = open_cost + expected_new
        loading = round(score * 0.4)                                  # illustrative premium loading, %

        return dict(
            score=score, band=risk_label(score), components=components, exposure=exposure,
            open_claims_cost=open_cost, expected_new=expected_new, premium_loading=loading,
            incidents=incidents, claims=claims,
            open_claims=len(open_claims), high_claims=sum(1 for c in open_claims if c["risk_score"] >= 60),
            avg_cost=avg_cost, severity_counts={SEVERITY_NAMES[k]: sum(1 for i in incidents if i["severity"] == k)
                                                for k in SEVERITY_NAMES},
            recommendations=self._recommendations(components, cs, incidents, claims, ss),
            compliance=cs,
        )

    def _claim_risk(self, conn, pid, case, inc, cs, now_ref):
        """How likely this claim is to be disputed or to cost more than planned."""
        flags = []
        score = inc["severity"] * 10                                  # 10-50 from severity

        serious = [v for v in cs.get("violations", [])
                   if v["zone"] == inc["zone"] and v["severity"] in ("Critical", "High")]
        if serious:
            score += 20
            flags.append(f"{len(serious)} serious compliance violation(s) open in {inc['zone']}: "
                         "an insurer may dispute cover")

        when = _parse(inc["incident_date"])
        lo, hi = (when - timedelta(hours=48)).strftime(TIME_FMT), when.strftime(TIME_FMT)
        ppe = conn.execute(
            "SELECT COUNT(*) FROM ppe_violations WHERE project_id = ? AND zone = ? AND timestamp BETWEEN ? AND ?",
            (pid, inc["zone"], lo, hi)).fetchone()[0]
        if ppe:
            score += 15
            flags.append(f"{ppe} PPE violation(s) recorded in {inc['zone']} in the 48 hours before the incident")

        overdue = [i for i in cs.get("inspections", []) if i["zone"] == inc["zone"] and i["status"] == "Overdue"]
        if overdue:
            score += 10
            flags.append(f"{overdue[0]['type']} in {inc['zone']} is overdue")

        age = (now_ref - when).days
        if case["status"] != "Settled" and age > 21:
            score += 5
            flags.append(f"claim has been open for {age} days")
        if case["documentation_status"] != "Prepared":
            score += 10
            flags.append("claim documentation not prepared yet")

        score = min(100, score)
        return dict(case_id=case["case_id"], claim_type=case["claim_type"], status=case["status"],
                    estimated_cost=case["estimated_cost"], documentation_status=case["documentation_status"],
                    incident_id=inc["incident_id"], incident_type=inc["incident_type"],
                    severity=inc["severity"], zone=inc["zone"], incident_date=inc["incident_date"],
                    injured=inc["injured"], worker_id=inc["worker_id"], description=inc["description"],
                    risk_score=score, risk_band=claim_band(score), flags=flags)

    def _recommendations(self, comp, cs, incidents, claims, ss):
        recs = []
        if comp["compliance"] >= 25 and cs.get("violations"):
            zones = sorted({v["zone"] for v in cs["violations"] if v["severity"] in ("Critical", "High")})
            recs.append(("High", "Close the serious compliance violations"
                                 + (f" in {', '.join(zones[:3])}" if zones else "")
                                 + ". Open violations are the main reason insurers dispute claims."))
        undocumented = [c for c in claims if c["status"] != "Settled" and c["documentation_status"] != "Prepared"]
        if undocumented:
            recs.append(("High", f"Prepare documentation for {len(undocumented)} open claim(s) "
                                 "(Claims tab). Complete files settle faster and are disputed less."))
        severe = [i for i in incidents if i["severity"] >= 4]
        if severe:
            zone = max({i["zone"] for i in severe}, key=lambda z: sum(1 for i in severe if i["zone"] == z))
            recs.append(("High", f"{len(severe)} major or severe incident(s) on record, most in {zone}. "
                                 f"A targeted safety review of {zone} is the fastest way to lower the premium."))
        if ss.get("has_data") and ss["repeat_violators"]:
            recs.append(("Medium", "Retrain repeat PPE violators: " +
                         ", ".join(w["worker_id"] for w in ss["repeat_violators"][:3]) + "."))
        if comp["site"] >= 40:
            recs.append(("Medium", "Reduce open site hazards before the next insurance renewal review."))
        recs.append(("Low", "Share the compliance report and audit log with the insurer as evidence of control."))
        return recs

    # ------------------------------------------------------------------ summary
    def get_summary(self, pid):
        a = self.assess(pid)
        conn = get_connection()
        a["history"] = [dict(r) for r in conn.execute(
            "SELECT assessed_at, risk_score, risk_band, exposure_inr FROM insurance_assessments "
            "WHERE project_id = ? ORDER BY assessment_id", (pid,))]
        conn.close()
        return a

    # ------------------------------------------------------------ claim documents
    def claim_document(self, pid, case_id):
        """Everything BuildSure knows about one claim, ready for the insurer. Does not change anything."""
        a = self.assess(pid)
        claim = next((c for c in a["claims"] if c["case_id"] == case_id), None)
        if not claim:
            return None
        conn = get_connection()
        when = _parse(claim["incident_date"])
        lo, hi = (when - timedelta(hours=48)).strftime(TIME_FMT), (when + timedelta(hours=24)).strftime(TIME_FMT)
        ppe = [dict(r) for r in conn.execute(
            "SELECT timestamp, ppe_item, worker_id FROM ppe_violations WHERE project_id = ? AND zone = ? "
            "AND timestamp BETWEEN ? AND ? ORDER BY timestamp", (pid, claim["zone"], lo, hi))]
        alerts = [dict(r) for r in conn.execute(
            "SELECT created_at, alert_type, severity FROM alerts WHERE project_id = ? AND zone = ? "
            "AND created_at BETWEEN ? AND ? ORDER BY created_at", (pid, claim["zone"], lo, hi))]
        proj = conn.execute("SELECT project_name, location FROM projects WHERE project_id = ?", (pid,)).fetchone()
        n_audit = conn.execute("SELECT COUNT(*) FROM audit_log WHERE project_id = ?", (pid,)).fetchone()[0]
        conn.close()

        cs = a["compliance"]
        zone_viol = [v for v in cs.get("violations", []) if v["zone"] == claim["zone"]]
        zone_insp = [i for i in cs.get("inspections", []) if i["zone"] == claim["zone"]]

        sections = []
        sections.append(("Claim summary", [
            f"Claim reference: IC-{case_id:04d}",
            f"Project: {proj['project_name']} ({proj['location']})",
            f"Claim type: {claim['claim_type']}    Status: {claim['status']}",
            f"Estimated claim value: {inr(claim['estimated_cost'])} (simulated estimate)",
            f"Claim risk: {claim['risk_score']}/100 ({claim['risk_band']})",
        ]))
        sections.append(("Incident details", [
            f"Incident: {claim['incident_type']} (severity {claim['severity']}/5, "
            f"{SEVERITY_NAMES[claim['severity']]})",
            f"Date and time: {claim['incident_date']}",
            f"Location: {claim['zone']}",
            f"Injury: {'Yes' if claim['injured'] else 'No'}"
            + (f"    Worker: {claim['worker_id']}" if claim["worker_id"] else ""),
            f"What happened: {claim['description']}",
        ]))
        ev = []
        ev.append(f"PPE violations in {claim['zone']} from 48 hours before to 24 hours after the incident: "
                  f"{len(ppe)}" + ("" if not ppe else " (" + "; ".join(
                      f"{p['timestamp'][5:16]} {p['ppe_item'] or 'item'}" for p in ppe[:5]) + ")"))
        ev.append(f"Safety alerts raised in {claim['zone']} in the same period: {len(alerts)}"
                  + ("" if not alerts else " (" + "; ".join(f"{x['alert_type']}" for x in alerts[:4]) + ")"))
        ev.append(f"Compliance violations currently open in {claim['zone']}: {len(zone_viol)}"
                  + ("" if not zone_viol else " (" + "; ".join(v["title"] for v in zone_viol[:3]) + ")"))
        for i in zone_insp:
            ev.append(f"Inspection: {i['type']} last done {i['last'][:10]} by {i['inspector']} "
                      f"(every {i['interval']} days, status {i['status']})")
        ev.append(f"Audit log entries for this project: {n_audit} (export from the Audit Log tab)")
        sections.append(("Evidence from BuildSure records", ev))
        sections.append(("Claim risk flags", claim["flags"] or ["No red flags."]))
        checklist = ["Signed incident report", "Site photographs of the location", "Witness statements",
                     "Inspection records for the zone", "PPE issue register and toolbox-talk records",
                     "Worker training records"]
        if claim["injured"]:
            checklist.insert(2, "Medical or first-aid report")
        if "Equipment" in claim["claim_type"]:
            checklist.append("Equipment maintenance and service log")
        sections.append(("Documents to attach", ["[ ] " + c for c in checklist]))
        actions = ["Close the open compliance violations in this zone before the insurer review."] if zone_viol else []
        actions += ["Send the claim with the documents above within your policy's notice period."]
        sections.append(("Recommended next steps", actions))
        return dict(case_id=case_id, title=f"Claim documentation IC-{case_id:04d}", sections=sections,
                    claim=claim, project=proj["project_name"])

    def mark_documented(self, pid, case_id):
        conn = get_connection()
        conn.execute("UPDATE insurance_cases SET documentation_status = 'Prepared' WHERE case_id = ? "
                     "AND project_id = ?", (case_id, pid))
        conn.commit()
        conn.close()
        audit.log("Claim documentation generated", f"IC-{case_id:04d} documentation pack prepared",
                  pid, actor=ACTOR)
        self.run(pid)


def print_report(agent):
    for pid, res in agent.run().items():
        a = agent.assess(pid)
        print(f"\nProject {pid}: insurance risk score {a['score']}/100 ({a['band']})")
        print(f"  components: {a['components']}")
        print(f"  exposure {inr_short(a['exposure'])}  (open claims {inr_short(a['open_claims_cost'])}), "
              f"premium loading +{a['premium_loading']}%")
        print(f"  incidents: {len(a['incidents'])}  claims: {len(a['claims'])}  high-risk open claims: {a['high_claims']}")
        for c in a["claims"][:3]:
            print(f"    IC-{c['case_id']:04d} {c['claim_type']} risk {c['risk_score']} ({c['risk_band']}): "
                  f"{'; '.join(c['flags'][:2])}")


if __name__ == "__main__":
    print_report(InsuranceAgent())
