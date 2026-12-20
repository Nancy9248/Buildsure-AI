"""
BuildSure AI - automated platform check (Milestone 4)

Run it with:   python test_platform.py

It builds a throw-away database in a temporary folder (your real buildsure.db is
never touched), seeds it, runs the whole agent pipeline twice and checks that:
  1  every stage of the pipeline succeeds
  2  running again changes nothing (no duplicates)
  3  the engine finds the patterns planted in the simulated data
  4  every workflow and notification is in the audit log
  5  a failing agent is isolated: later stages that depend on it are skipped
  6  missed deadlines escalate up the chain
  7  the database has no broken links and the audit log is never wiped
Prints PASS or FAIL for each check and exits with an error code if any fail.
"""

import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
TMP = tempfile.mkdtemp(prefix="buildsure_test_")
os.environ["BUILDSURE_DB"] = str(Path(TMP) / "test.db")
os.environ["BUILDSURE_REPORT_DIR"] = str(Path(TMP) / "reports")
for name in ("SLACK_WEBHOOK_URL", "TEAMS_WEBHOOK_URL", "SMTP_USER", "SMTP_PASSWORD", "ALERT_EMAIL_TO"):
    os.environ[name] = ""                       # tests must never send real messages
sys.path.insert(0, str(HERE))

results = []


def check(name, ok, detail=""):
    results.append(ok)
    print(("PASS  " if ok else "FAIL  ") + name + (f"  ({detail})" if detail else ""))


def count(conn, table, where="1=1", params=()):
    return conn.execute(f"SELECT COUNT(*) FROM {table} WHERE {where}", params).fetchone()[0]


def main():
    print("Test database:", os.environ["BUILDSURE_DB"], "\n")
    subprocess.run([sys.executable, str(HERE / "seed_data.py")], check=True, capture_output=True,
                   env=os.environ.copy(), cwd=HERE)

    from database import get_connection
    from orchestrator import STAGES, Orchestrator
    from notifications import WorkflowManager
    from risk_engine import RiskEngine

    run1 = Orchestrator().run(triggered_by="Test")
    check("1 pipeline: all stages ok", run1["status"] == "success" and
          all(s["status"] == "ok" for s in run1["steps"]),
          ", ".join(f"{s['stage']}={s['status']}" for s in run1["steps"] if s["status"] != "ok"))

    conn = get_connection()
    tables = ["compliance_checks", "ppe_violations", "alerts", "workflows", "risk_snapshots", "reports"]
    before = {t: count(conn, t) for t in tables}
    conn.close()
    run2 = Orchestrator().run(triggered_by="Test")
    conn = get_connection()
    after = {t: count(conn, t) for t in tables}
    conn.close()
    grew = {t: (before[t], after[t]) for t in tables if after[t] != before[t] and t != "reports"}
    check("2 second run adds no duplicates", run2["status"] == "success" and not grew, str(grew) if grew else "")

    # planted patterns: the likeliest zone should be one the simulated data deliberately made risky
    from seed_data import PROJECTS
    from safety_agent import SafetyAgent
    engine, ok_all, detail = RiskEngine(), True, []
    conn = get_connection()
    for pid in [r[0] for r in conn.execute("SELECT project_id FROM projects ORDER BY project_id")]:
        a = engine.analyse(pid)
        planted = {PROJECTS[pid - 1][3]} | set(SafetyAgent().get_summary(pid)["accident_zones"]) | {
            r[0] for r in conn.execute("SELECT zone FROM safety_incidents WHERE project_id = ? "
                                       "AND CAST(severity AS INTEGER) >= 4", (pid,))}
        top = a["predictions"][0]["zone"]
        ok_all &= top in planted
        detail.append(f"P{pid}: {top}")
    conn.close()
    check("3 top predicted zone is a planted trouble zone", ok_all, "; ".join(detail))

    conn = get_connection()
    n_wf = count(conn, "workflows")
    n_wf_log = count(conn, "audit_log", "action = 'Workflow opened'")
    n_notif = count(conn, "notifications")
    n_notif_log = count(conn, "audit_log", "action LIKE 'Notification %'")
    check("4a every workflow is in the audit log", n_wf == n_wf_log, f"{n_wf} workflows, {n_wf_log} log entries")
    check("4b every notification is in the audit log", n_notif == n_notif_log,
          f"{n_notif} notifications, {n_notif_log} log entries")
    files = list(Path(os.environ["BUILDSURE_REPORT_DIR"]).glob("*"))
    check("4c automated reports were saved", len(files) >= 6, f"{len(files)} files")
    statuses = {r[0] for r in conn.execute("SELECT DISTINCT status FROM notifications WHERE channel != 'In-app'")}
    check("4d no real message was sent from the test", statuses <= {"Simulated"}, str(statuses))
    conn.close()

    # fault isolation
    import compliance_agent
    original = compliance_agent.ComplianceAgent.run
    compliance_agent.ComplianceAgent.run = lambda self, project_id=None: (_ for _ in ()).throw(RuntimeError("boom"))
    try:
        broken = Orchestrator().run(triggered_by="Test (fault)")
    finally:
        compliance_agent.ComplianceAgent.run = original
    st = {s["stage"]: s["status"] for s in broken["steps"]}
    check("5 failing agent is isolated", broken["status"] == "partial" and st["Compliance Agent"] == "failed"
          and st["Insurance Agent"] == "skipped" and st["Safety Agent"] == "ok",
          str(st) if broken["status"] != "partial" else "")

    wm = WorkflowManager()
    moved = wm.advance_demo_clock(48)
    conn = get_connection()
    top_level = conn.execute("SELECT MAX(escalation_level) FROM workflows").fetchone()[0]
    conn.close()
    check("6 missed deadlines escalate", len(moved) > 0 and top_level >= 1, f"{len(moved)} escalated")

    conn = get_connection()
    fk = conn.execute("PRAGMA foreign_key_check").fetchall()
    audit_before = count(conn, "audit_log")
    conn.close()
    check("7a no broken database links", not fk)
    subprocess.run([sys.executable, str(HERE / "seed_data.py")], check=True, capture_output=True,
                   env=os.environ.copy(), cwd=HERE)
    conn = get_connection()
    check("7b audit log survives a reseed", count(conn, "audit_log") > audit_before,
          f"{audit_before} -> {count(conn, 'audit_log')}")
    conn.close()

    print(f"\n{sum(results)}/{len(results)} checks passed")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
