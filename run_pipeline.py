"""
BuildSure AI - run the whole agent pipeline from the terminal (Milestone 4)

    python run_pipeline.py            all projects
    python run_pipeline.py 2          just project 2

Runs Site Risk, Safety, Compliance, Insurance, the Risk Intelligence Engine,
the Reporting Agent and the notification/workflow module in order, prints a
short status table and saves the reports in the generated_reports folder.

This is the file to schedule for automatic daily reporting, for example with
Windows Task Scheduler or cron (see DEPLOYMENT.md).
"""

import sys

from orchestrator import Orchestrator


def main():
    pid = int(sys.argv[1]) if len(sys.argv) > 1 else None
    print("BuildSure AI pipeline", f"(project {pid})" if pid else "(all projects)")
    result = Orchestrator().run(pid, triggered_by="Command line",
                                progress=lambda name, status: print(f"  {name:<30} {status}") if status != "running" else None)
    print()
    for s in result["steps"]:
        print(f"  [{s['status']:<7}] {s['stage']:<30} {s['seconds']:>5}s  {s['detail']}")
    print(f"\nRun #{result['run_id']}: {result['status']} in {result['seconds']}s")
    return 0 if result["status"] in ("success", "partial") else 1


if __name__ == "__main__":
    sys.exit(main())
