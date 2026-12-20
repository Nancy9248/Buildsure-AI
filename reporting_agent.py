"""
BuildSure AI - Reporting Agent (Milestone 4)

Aggregates the findings of all agents into documents people can act on:
  * Daily site report            what happened in the last 24 hours and what to do tomorrow
  * Executive risk summary       one page for the project director
  * Project health report        every agent's scorecard, trend, patterns and actions
  * Audit-ready documentation    the audit trail with a fingerprint, for auditors and insurers
  * Portfolio summary            all projects side by side

Each document is a plain dictionary (title, subtitle, sections) that reports.py
turns into PDF or text. The Orchestrator generates the daily report and the
executive summary automatically after every pipeline run and saves the PDFs in
the generated_reports folder; the dashboard can also build any of them on demand.
"""

import hashlib
from collections import Counter
from datetime import datetime, timedelta

import audit
import config
import reports
from database import get_connection
from insurance_agent import inr, inr_short
from risk_engine import AGENT_OF, LABELS, WEIGHTS, RiskEngine

ACTOR = "Reporting Agent"
TIME_FMT = "%Y-%m-%d %H:%M:%S"
KINDS = {
    "daily": "Daily site report",
    "executive": "Executive risk summary",
    "health": "Project health report",
    "audit": "Audit-ready documentation",
    "portfolio": "Portfolio summary",
}
SIM_NOTE = ("Sensor, PPE, inspection, incident and claim records are simulated for this project; "
            "money figures are illustrative estimates.")


def _rows(sql, params=()):
    conn = get_connection()
    try:
        return [dict(r) for r in conn.execute(sql, params)]
    finally:
        conn.close()


def _project(pid):
    rows = _rows("SELECT * FROM projects WHERE project_id = ?", (pid,))
    return rows[0] if rows else dict(project_name=f"Project {pid}", location="")


def _parse(ts):
    return datetime.strptime(ts, TIME_FMT)


def _latest(pid):
    """Newest reading time for the project: reports look back from here, like the agents do."""
    r = _rows("SELECT MAX(t) AS t FROM (SELECT MAX(recorded_at) AS t FROM site_observations WHERE project_id = ? "
              "UNION ALL SELECT MAX(scanned_at) FROM ppe_scans WHERE project_id = ?)", (pid, pid))
    t = r[0]["t"] if r else None
    return _parse(t) if t else datetime.now()


def _stamp():
    return datetime.now().strftime("%d %b %Y %H:%M")


def _trend_line(a):
    d = a.get("change_7d", 0)
    sign = "+" if d > 0 else ""
    word = {"Worsening": "worsening", "Improving": "improving", "Stable": "stable"}[a.get("trend", "Stable")]
    return f"{word} ({sign}{d} points vs about 7 days ago)"


class ReportingAgent:
    def __init__(self):
        self.engine = RiskEngine()

    # ------------------------------------------------------------------- build
    def build(self, pid, kind):
        """Return the document (dictionary) for one report kind."""
        return {"daily": self.daily_site_report, "executive": self.executive_summary,
                "health": self.project_health_report, "audit": self.audit_documentation,
                "portfolio": self.portfolio_summary}[kind](pid)

    def generate(self, pid, kind, save=True):
        """Build, optionally save (PDF, or text if fpdf2 is missing) and record a report."""
        doc = self.build(pid, kind)
        data = reports.to_pdf(doc)
        fmt = "PDF" if data else "TXT"
        path = None
        if save:
            stamp = datetime.now().strftime("%Y%m%d")
            name = f"{kind}_project{pid}_{stamp}.{fmt.lower()}"
            path = config.report_dir() / name
            path.write_bytes(data if data else reports.to_text(doc).encode("utf-8"))
        reports.log_report(pid, KINDS[kind], doc["title"], fmt, doc.get("headline", ""),
                           file_path=str(path) if path else None, actor=ACTOR, replace_today=save)
        return dict(doc=doc, data=data, fmt=fmt, path=str(path) if path else None)

    def run(self, project_id=None):
        """Automated reporting: daily report and executive summary for each project."""
        conn = get_connection()
        ids = [project_id] if project_id else [r[0] for r in conn.execute(
            "SELECT project_id FROM projects ORDER BY project_id")]
        conn.close()
        made = 0
        for pid in ids:
            for kind in ("daily", "executive"):
                self.generate(pid, kind, save=True)
                made += 1
        audit.log("Reporting Agent run", f"{made} reports generated and saved for {len(ids)} project(s)",
                  project_id, actor=ACTOR)
        return dict(reports=made)

    # ------------------------------------------------------------- daily report
    def daily_site_report(self, pid):
        proj, a = _project(pid), self.engine.get_summary(pid)
        latest = _latest(pid)
        day = (latest - timedelta(hours=24)).strftime(TIME_FMT)
        week = (latest - timedelta(days=7)).strftime(TIME_FMT)

        hazards = _rows("SELECT risk_type, zone FROM site_risks WHERE project_id = ? AND detected_at > ?", (pid, day))
        ppe = _rows("SELECT ppe_item, zone FROM ppe_violations WHERE project_id = ? AND timestamp > ?", (pid, day))
        beh = _rows("SELECT severity FROM unsafe_behaviors WHERE project_id = ? AND detected_at > ?", (pid, day))
        alerts = _rows("SELECT alert_type, severity, zone, message FROM alerts WHERE project_id = ? AND "
                       "created_at > ? ORDER BY created_at DESC", (pid, day))
        incidents = _rows("SELECT incident_date, incident_type, severity, zone, estimated_cost FROM safety_incidents "
                          "WHERE project_id = ? AND incident_date > ? ORDER BY incident_date DESC", (pid, week))
        wf = _rows("SELECT status, due_at FROM workflows WHERE project_id = ?", (pid,))
        open_wf = [w for w in wf if w["status"] != "Done"]
        cs = a["compliance"]

        if not a["has_data"]:
            return dict(title="Daily Site Report", subtitle=proj["project_name"], headline="No data yet",
                        sections=[dict(heading="Status", lines=["No data yet. Run python seed_data.py."])])

        sections = [
            dict(heading="Headline", lines=[
                f"Project risk score {a['score']}/100 ({a['band']}), {_trend_line(a)}.",
                f"Compliance score {cs['score']}/100 ({cs['band']}); "
                f"{cs['counts'].get('Non-compliant', 0)} violation(s), {cs['overdue']} overdue inspection(s).",
                f"Report covers the 24 hours up to the latest reading ({latest:%d %b %Y %H:%M})."]),
            dict(heading="Last 24 hours at a glance", table=dict(
                columns=["Measure", "Count", "Detail"], widths=[34, 12, 54],
                rows=[["New site hazard readings", len(hazards), ", ".join(
                    f"{k} {v}" for k, v in Counter(h["risk_type"] for h in hazards).most_common(3)) or "none"],
                      ["PPE violations", len(ppe), ", ".join(
                          f"{k} {v}" for k, v in Counter(p["ppe_item"] for p in ppe).most_common(3)) or "none"],
                      ["Unsafe behaviours", len(beh), f"{sum(1 for b in beh if b['severity'] >= 4)} life-threatening"],
                      ["Safety alerts raised", len(alerts), ", ".join(
                          f"{k} {v}" for k, v in Counter(x["severity"] for x in alerts).most_common()) or "none"],
                      ["Open mitigation workflows", len(open_wf), f"{sum(1 for w in open_wf if w['due_at'] and w['due_at'] < datetime.now().strftime(TIME_FMT))} past deadline"]])),
            dict(heading="Zone watchlist", table=dict(
                columns=["Zone", "Risk", "Incident likelihood", "Flagged by"], widths=[26, 12, 30, 42],
                rows=[[z["zone"], z["score"], f"{p['likelihood']} ({p['band']})", ", ".join(z["agents"]) or "-"]
                      for z, p in ((z, next(p for p in a["predictions"] if p["zone"] == z["zone"]))
                                   for z in a["zones"][:4])])),
        ]
        sections.append(dict(heading="Incidents in the last 7 days", lines=[] if incidents else ["None recorded."],
                             table=dict(columns=["Date", "Incident", "Severity", "Zone", "Est. cost"],
                                        widths=[22, 34, 14, 18, 20],
                                        rows=[[i["incident_date"][:10], i["incident_type"], i["severity"], i["zone"],
                                               inr(i["estimated_cost"])] for i in incidents]) if incidents else None))
        due = [i for i in cs["inspections"] if i["status"] != "On track"]
        sections.append(dict(heading="Inspections needing attention", lines=[] if due else ["All on track."],
                             table=dict(columns=["Inspection", "Zone", "Due", "Status"], widths=[40, 22, 20, 18],
                                        rows=[[i["type"], i["zone"], i["due"][:10], i["status"]] for i in due])
                             if due else None))
        sections.append(dict(heading="Priorities for tomorrow", lines=[
            f"[{r['priority']}] {r['title']} - owner: {r['owner']}, within {r['due_hours']} h."
            for r in a["recommendations"][:6]]))
        sections.append(dict(heading="Note", lines=[SIM_NOTE, "Every check and action is recorded in the audit log."]))
        for s in sections:
            if s.get("table") is None:
                s.pop("table", None)
        return dict(title="Daily Site Report", subtitle=f"{proj['project_name']} - {proj['location']}  |  {_stamp()}",
                    headline=f"risk {a['score']}/100 ({a['band']}), {len(alerts)} alerts in 24 h", sections=sections)

    # ------------------------------------------------------ executive summary
    def executive_summary(self, pid):
        proj, a = _project(pid), self.engine.get_summary(pid)
        if not a["has_data"]:
            return dict(title="Executive Risk Summary", subtitle=proj["project_name"], headline="No data yet",
                        sections=[dict(heading="Status", lines=["No data yet."])])
        ia, cs = a["insurance"], a["compliance"]
        wf = _rows("SELECT status, priority FROM workflows WHERE project_id = ?", (pid,))
        open_wf = [w for w in wf if w["status"] != "Done"]
        top = a["zones"][:3]
        verdict = {"Low": "The project is under control.",
                   "Moderate": "The project needs attention in a few areas.",
                   "High": "The project carries high risk and needs management action this week.",
                   "Critical": "The project is at critical risk and needs immediate management action."}[a["band"]]
        decisions = [r for r in a["recommendations"] if r["priority"] in ("Critical", "High")][:5] or \
                    a["recommendations"][:3]
        sections = [
            dict(heading="Bottom line", lines=[
                f"{verdict} Project risk score {a['score']}/100 ({a['band']}), {_trend_line(a)}.",
                f"Estimated insurance exposure {inr_short(ia['exposure'])}; {ia['open_claims']} open claim(s), "
                f"{ia['high_claims']} likely to be disputed."]),
            dict(heading="Scorecard", table=dict(
                columns=["Area", "Agent", "Risk (0-100)", "Weight"], widths=[34, 34, 20, 14],
                rows=[[LABELS[k], AGENT_OF[k], a["components"][k], f"{int(WEIGHTS[k] * 100)}%"] for k in WEIGHTS]
                + [["Convergence bonus", "Risk Intelligence Engine", f"+{a['convergence_bonus']}", "-"],
                   ["PROJECT RISK SCORE", "", a["score"], ""]])),
            dict(heading="Where the risk is", table=dict(
                columns=["Zone", "Risk", "Incident likelihood", "Likely incident"], widths=[24, 12, 30, 40],
                rows=[[z["zone"], z["score"], f"{p['likelihood']} ({p['band']})", p["predicted_type"]]
                      for z in top for p in a["predictions"] if p["zone"] == z["zone"]])),
            dict(heading="Recurring patterns", lines=[f"- {p['title']}" for p in a["patterns"][:5]] or ["None found."]),
            dict(heading="Decisions and actions needed", table=dict(
                columns=["Priority", "Action", "Owner", "Within"], widths=[14, 54, 22, 10],
                rows=[[r["priority"], r["title"], r["owner"], f"{r['due_hours']} h"] for r in decisions])),
            dict(heading="Workflow status", lines=[
                f"{len(open_wf)} mitigation workflow(s) open, {len(wf) - len(open_wf)} completed."]),
            dict(heading="Note", lines=[SIM_NOTE]),
        ]
        return dict(title="Executive Risk Summary",
                    subtitle=f"{proj['project_name']} - {proj['location']}  |  {_stamp()}",
                    headline=f"risk {a['score']}/100 ({a['band']}), exposure {inr_short(ia['exposure'])}",
                    sections=sections)

    # ----------------------------------------------------------- health report
    def project_health_report(self, pid):
        proj, a = _project(pid), self.engine.get_summary(pid)
        if not a["has_data"]:
            return dict(title="Project Health Report", subtitle=proj["project_name"], headline="No data yet",
                        sections=[dict(heading="Status", lines=["No data yet."])])
        ia, cs, ss = a["insurance"], a["compliance"], a["safety"]
        hist = a["history"][-8:]
        sections = [
            dict(heading="Overall health", lines=[
                f"Project health {a['health']}/100 (risk {a['score']}/100, {a['band']}). Trend: {_trend_line(a)}."]),
            dict(heading="Site Risk Agent", lines=[
                f"Site hazard component {a['components']['site']}/100 from open hazards (probability x impact)."]),
            dict(heading="Safety Agent", lines=[
                (f"PPE compliance {ss['compliance']}% over {ss['scans']} scans; {ss['violations']} missing items; "
                 f"{ss['open_alerts']} open alerts; accident-prone zones: {', '.join(ss['accident_zones']) or 'none'}; "
                 f"repeat violators: {len(ss['repeat_violators'])}.") if ss.get("has_data") else "No safety data."]),
            dict(heading="Compliance Agent", lines=[
                f"Compliance score {cs['score']}/100 ({cs['band']}). {cs['counts'].get('Compliant', 0)} compliant, "
                f"{cs['counts'].get('At risk', 0)} at risk, {cs['counts'].get('Non-compliant', 0)} non-compliant; "
                f"{cs['overdue']} overdue inspection(s)."]),
            dict(heading="Insurance Agent", lines=[
                f"Insurance risk {ia['score']}/100 ({ia['band']}); exposure {inr(ia['exposure'])}; "
                f"{ia['open_claims']} open claims ({ia['high_claims']} high risk); "
                f"{len(ia['incidents'])} incidents on record."]),
            dict(heading="Incident prediction (next 7 days)", table=dict(
                columns=["Zone", "Likelihood", "Band", "Likely incident", "Why"], widths=[18, 14, 14, 30, 34],
                rows=[[p["zone"], p["likelihood"], p["band"], p["predicted_type"], "; ".join(p["drivers"][:2])]
                      for p in a["predictions"][:5]])),
            dict(heading="Recurring patterns", lines=[f"- {p['title']}: {p['detail']}" for p in a["patterns"]]
                 or ["None found."]),
            dict(heading="Recommended actions", table=dict(
                columns=["Priority", "Action", "Owner", "Within"], widths=[14, 54, 22, 10],
                rows=[[r["priority"], r["title"], r["owner"], f"{r['due_hours']} h"]
                      for r in a["recommendations"]])),
            dict(heading="Risk score history", table=dict(
                columns=["Date", "Risk score", "Band", "Source"], widths=[34, 22, 22, 22],
                rows=[[h["created_at"][:16], h["risk_score"], h["risk_band"],
                       "simulated history" if h["source"] != "engine" else "engine"] for h in hist])
                 if hist else None),
            dict(heading="Method", lines=[
                "Project risk = 30% site hazards + 25% worker safety + 25% compliance gaps + 20% incidents, plus up to "
                "10 points when several agents flag the same zone. Incident likelihood is a rule-based early-warning "
                "index (zone score + worsening trend + past serious incidents + lapsed inspections + open alerts), "
                "not a trained model.", SIM_NOTE]),
        ]
        for s in sections:
            if s.get("table") is None:
                s.pop("table", None)
        return dict(title="Project Health Report",
                    subtitle=f"{proj['project_name']} - {proj['location']}  |  {_stamp()}",
                    headline=f"health {a['health']}/100", sections=sections)

    # ---------------------------------------------------------- audit document
    def audit_documentation(self, pid):
        proj = _project(pid)
        rows = _rows("SELECT log_id, logged_at, actor, action, details FROM audit_log WHERE project_id = ? "
                     "ORDER BY log_id", (pid,))
        digest = hashlib.sha256("\n".join(
            "|".join(str(r[k]) for k in ("log_id", "logged_at", "actor", "action", "details")) for r in rows
        ).encode("utf-8")).hexdigest()
        by_actor = Counter(r["actor"] for r in rows)
        by_action = Counter((r["actor"], r["action"]) for r in rows)
        first = rows[0]["logged_at"] if rows else "-"
        last = rows[-1]["logged_at"] if rows else "-"
        sections = [
            dict(heading="Purpose and scope", lines=[
                "This document records every action the BuildSure AI agents took on this project: agent runs, "
                "violations, predictions, claim assessments, reports and workflow changes. It is intended for "
                "auditors, insurers and management.",
                f"Entries: {len(rows)}   First: {first}   Latest: {last}"]),
            dict(heading="Integrity fingerprint", lines=[
                "SHA-256 of all entries listed for this project (log id, time, actor, action, details):",
                digest[:32], digest[32:],
                "Recompute the hash from the audit_log table to confirm the record has not been altered."]),
            dict(heading="Activity by agent", table=dict(
                columns=["Agent / actor", "Entries"], widths=[60, 20],
                rows=[[k, v] for k, v in by_actor.most_common()])) if rows else dict(heading="Activity by agent",
                                                                                     lines=["No entries."]),
            dict(heading="Actions recorded", table=dict(
                columns=["Actor", "Action", "Count"], widths=[34, 50, 12],
                rows=[[k[0], k[1], v] for k, v in by_action.most_common(25)])) if rows else
            dict(heading="Actions recorded", lines=["No entries."]),
            dict(heading="Latest 30 entries", table=dict(
                columns=["Time", "Actor", "Action", "Details"], widths=[22, 22, 26, 50],
                rows=[[r["logged_at"][:16], r["actor"], r["action"], (r["details"] or "")[:110]]
                      for r in rows[-30:][::-1]])) if rows else dict(heading="Latest 30 entries", lines=["None."]),
            dict(heading="Note", lines=[SIM_NOTE]),
        ]
        return dict(title="Audit-Ready Documentation",
                    subtitle=f"{proj['project_name']} - {proj['location']}  |  {_stamp()}",
                    headline=f"{len(rows)} audit entries, fingerprint {digest[:12]}", sections=sections)

    # --------------------------------------------------------------- portfolio
    def portfolio_summary(self, pid=None):
        projs = _rows("SELECT project_id, project_name, location FROM projects ORDER BY project_id")
        data = []
        for p in projs:
            a = self.engine.get_summary(p["project_id"])
            if a["has_data"]:
                data.append((p, a))
        data.sort(key=lambda x: -x[1]["score"])
        rows = [[p["project_name"], p["location"], a["score"], a["band"], a["trend"],
                 a["compliance"]["score"], inr_short(a["insurance"]["exposure"]),
                 (a["predictions"][0]["zone"] if a["predictions"] else "-")] for p, a in data]
        worst = data[0] if data else None
        sections = [
            dict(heading="Bottom line", lines=[
                (f"{worst[0]['project_name']} carries the highest risk ({worst[1]['score']}/100, {worst[1]['band']})."
                 if worst else "No data."),
                f"{len(data)} project(s) monitored. Total estimated insurance exposure "
                f"{inr_short(sum(a['insurance']['exposure'] for _, a in data))}."]),
            dict(heading="Projects ranked by risk", table=dict(
                columns=["Project", "City", "Risk", "Band", "Trend", "Compl.", "Exposure", "Hotspot"],
                widths=[34, 16, 10, 14, 16, 12, 18, 18], rows=rows)) if rows else dict(heading="Projects",
                                                                                      lines=["None."]),
            dict(heading="Note", lines=[SIM_NOTE]),
        ]
        return dict(title="Portfolio Risk Summary", subtitle=f"All projects  |  {_stamp()}",
                    headline=f"{len(data)} projects ranked", sections=sections)
