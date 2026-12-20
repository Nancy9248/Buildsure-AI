"""
BuildSure AI - Agent Orchestrator (Milestone 4)

Runs the whole agent team in the right order, like a site foreman handing a
job from one specialist to the next:

    1 Site Risk Agent        finds hazards in the site readings
    2 Safety Agent           checks PPE and worker behaviour
    3 Compliance Agent       validates rules and inspections
    4 Insurance Agent        scores incidents, exposure and claims
    5 Risk Intelligence      consolidates everything, predicts, finds patterns
    6 Reporting Agent        writes the daily report and executive summary
    7 Notifications          opens mitigation workflows, escalates, sends alerts

Why the order matters: each stage reads what the earlier ones stored. If a
stage fails, it is retried once; if it still fails, the stages that depend on
it are skipped (so nothing is built on missing data) and the rest carry on.
Every run is stored in orchestration_runs and written to the audit log.

Run it from the dashboard ("Run all agents") or from the terminal:
    python run_pipeline.py
"""

import json
import time
from datetime import datetime

import audit
from compliance_agent import ComplianceAgent
from database import get_connection, init_db
from insurance_agent import InsuranceAgent
from notifications import WorkflowManager
from reporting_agent import ReportingAgent
from risk_engine import RiskEngine
from safety_agent import SafetyAgent

try:
    from site_risk_agent import SiteRiskAgent       # Milestone 1 agent (lives in the project folder)
except Exception:                                    # pragma: no cover
    SiteRiskAgent = None

ACTOR = "Orchestrator"
TIME_FMT = "%Y-%m-%d %H:%M:%S"

# stage name -> (depends on, short description)
STAGES = [
    ("Site Risk Agent", [], "Detect hazards and score site risk"),
    ("Safety Agent", [], "PPE violations, unsafe behaviour, safety alerts"),
    ("Compliance Agent", [], "Validate rules and track inspections"),
    ("Insurance Agent", ["Compliance Agent", "Safety Agent"], "Incident severity, exposure, claim risk"),
    ("Risk Intelligence Engine", ["Site Risk Agent", "Safety Agent", "Compliance Agent", "Insurance Agent"],
     "Consolidate, score, predict, find patterns"),
    ("Reporting Agent", ["Risk Intelligence Engine"], "Daily report and executive summary"),
    ("Notifications and Workflows", ["Risk Intelligence Engine"], "Open workflows, escalate, alert"),
]


class Orchestrator:
    def __init__(self, site_agent=None):
        self.site_agent = site_agent
        self.engine = RiskEngine()

    def _actions(self):
        site = self.site_agent or (SiteRiskAgent() if SiteRiskAgent else None)
        engine = self.engine
        return {
            "Site Risk Agent": (lambda pid: site.run(), site is not None),    # analyses every project
            "Safety Agent": (lambda pid: SafetyAgent().run(pid), True),
            "Compliance Agent": (lambda pid: ComplianceAgent().run(pid), True),
            "Insurance Agent": (lambda pid: InsuranceAgent().run(pid), True),
            "Risk Intelligence Engine": (lambda pid: engine.run(pid), True),
            "Reporting Agent": (lambda pid: ReportingAgent().run(pid), True),
            "Notifications and Workflows": (lambda pid: WorkflowManager().run(pid, engine), True),
        }

    def run(self, project_id=None, triggered_by="Dashboard", progress=None):
        """Run the full pipeline. `progress(stage_name, status)` is called as stages start and finish."""
        init_db()
        started = datetime.now()
        actions = self._actions()
        results, failed = [], set()
        for name, deps, desc in STAGES:
            step = dict(stage=name, description=desc, status="ok", seconds=0.0, detail="")
            blocked = [d for d in deps if d in failed]
            fn, available = actions[name]
            if blocked:
                step.update(status="skipped", detail="skipped because " + ", ".join(blocked) + " failed")
                failed.add(name)
            elif not available:
                step.update(status="skipped", detail="agent module not found in this folder")
                # a missing optional agent does not block later stages: its stored data is used as is
            else:
                if progress:
                    progress(name, "running")
                t0 = time.time()
                for attempt in (1, 2):
                    try:
                        out = fn(project_id)
                        step["detail"] = self._summarise(name, out) + (" (retried)" if attempt == 2 else "")
                        step["status"] = "ok"
                        break
                    except Exception as exc:
                        step.update(status="failed", detail=f"{type(exc).__name__}: {exc}"[:200])
                        if attempt == 1:
                            time.sleep(0.3)
                step["seconds"] = round(time.time() - t0, 2)
                if step["status"] == "failed":
                    failed.add(name)
            results.append(step)
            if progress:
                progress(name, step["status"])

        status = "failed" if len(failed) == len(STAGES) else "partial" if failed else "success"
        finished = datetime.now()
        conn = get_connection()
        cur = conn.execute(
            "INSERT INTO orchestration_runs (project_id, started_at, finished_at, status, steps, triggered_by) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (project_id, started.strftime(TIME_FMT), finished.strftime(TIME_FMT), status, json.dumps(results),
             triggered_by))
        conn.commit()
        run_id = cur.lastrowid
        conn.close()
        ok = sum(1 for s in results if s["status"] == "ok")
        audit.log("Agent orchestration run",
                  f"Run #{run_id} ({triggered_by}): {status}, {ok}/{len(STAGES)} stages ok in "
                  f"{(finished - started).total_seconds():.1f}s. " +
                  "; ".join(f"{s['stage']}: {s['status']}" for s in results),
                  project_id, actor=ACTOR)
        return dict(run_id=run_id, status=status, steps=results,
                    seconds=round((finished - started).total_seconds(), 1))

    @staticmethod
    def _summarise(name, out):
        """One plain-language line about what a stage produced."""
        try:
            if name in ("Site Risk Agent",):
                return "hazards updated"
            if name == "Safety Agent":
                return f"{sum(v['new_violations'] for v in out.values())} new PPE violations, " \
                       f"{sum(v['new_alerts'] for v in out.values())} new alerts"
            if name == "Compliance Agent":
                return f"{sum(v['new_checks'] for v in out.values())} new checks, " \
                       f"{sum(v['new_violations'] for v in out.values())} new violations"
            if name == "Insurance Agent":
                return f"{len(out)} project(s) assessed"
            if name == "Risk Intelligence Engine":
                return "scores: " + ", ".join(f"P{k} {v['score']}" for k, v in out.items())
            if name == "Reporting Agent":
                return f"{out['reports']} reports saved"
            if name == "Notifications and Workflows":
                return f"{out['opened']} workflows opened, {out['incidents']} incident escalations, " \
                       f"{out['escalated']} deadline escalations"
        except Exception:
            pass
        return "done"

    # ---------------------------------------------------------------------- query
    @staticmethod
    def history(limit=10):
        conn = get_connection()
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM orchestration_runs ORDER BY run_id DESC LIMIT ?", (limit,))]
        conn.close()
        for r in rows:
            r["steps"] = json.loads(r["steps"] or "[]")
        return rows
