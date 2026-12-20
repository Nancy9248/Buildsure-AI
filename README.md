# BuildSure AI - Agentic Construction Risk Intelligence Platform

Infosys internship project. A team of specialist AI agents that find construction
site risks and worker-safety problems before an accident happens.

| Milestone | Agent | Status |
|---|---|---|
| 1 | Site Risk Agent: hazard detection, risk scoring, risk dashboard | Done |
| 2 | Safety Agent: PPE detection, safety alerts, worker safety analytics, safety dashboard | Done |
| 3 | Compliance Agent and Insurance Agent: regulatory validation, inspection tracking, insurance risk assessment, claim documentation, compliance reports | Done |
| 4 | Reporting Agent, Risk Intelligence Engine, executive dashboards, agent orchestration, notifications and workflows, Docker deployment | Done |

## What it does

**Milestone 1 - Site Risk Agent**
- Reads site readings (simulated sensors) and flags unsafe conditions against safety rules.
- Scores every hazard as probability x impact (1-25) and rolls it up to zone and site scores (0-100).
- Dashboard tabs: Overview, Hazard Detection, Environmental Tracking, Site Activity.
- Analyse Site Photo: a vision AI lists the hazards in an uploaded photo and they can be added to the risk score.

**Milestone 2 - Safety Agent**
- PPE compliance detection: a vision AI checks each worker in a photo for hard hat, vest, gloves and boots. Items it cannot see are never counted as violations.
- Every missing item becomes a PPE violation; four alert rules raise safety alerts (missing hard hat, repeat violator, low zone compliance, severe unsafe behaviour).
- Worker safety analytics: worker risk leaderboard, repeat violators, unsafe behaviours, accident-prone zones.
- Safety recommendations for the safety officer.
- Dashboard tabs: Safety Analytics, PPE Photo Check.

**Milestone 3 - Compliance Agent and Insurance Agent**
- Compliance Agent: checks 16 simplified construction safety rules in every zone (fall protection, equipment, electrical, environmental, PPE, worker behaviour), labels each check Compliant / At risk / Non-compliant, tracks required inspections (with a "Mark inspected" button) and scores the project 0-100.
- Compliance report: PDF and CSV download with violations, at-risk items, inspection tracker and recommended actions.
- Insurance Agent: evaluates incident severity, analyses claim risk (why a claim may be disputed), estimates exposure in rupees and produces an insurance risk score (0-100) from incident history, open site risk, worker safety and compliance gaps.
- Claim documentation: one click prepares a claim pack (incident facts, evidence from BuildSure records, documents to attach) as a PDF.
- Dashboard tabs: Compliance, Insurance. Sidebar buttons: Run Compliance Agent, Run Insurance Agent.
- The rules are simplified for this project and follow the themes of Indian construction safety practice. They are not legal advice. Money figures and premium loading are simulated and illustrative.

**Milestone 4 - Reporting, Risk Intelligence, Orchestration and Deployment**
- Agent orchestration: one button (**Run all agents**) or `python run_pipeline.py` runs Site Risk, Safety, Compliance, Insurance, the Risk Intelligence Engine, the Reporting Agent and the workflow module in dependency order. A failing stage is retried once and the stages that depend on it are skipped; the rest carry on. Every run is stored and audited.
- Construction Risk Intelligence Engine: consolidates all agents into one project risk score (30% site hazards, 25% worker safety, 25% compliance, 20% incidents, plus up to 10 points when several agents flag the same zone), a zone-by-agent matrix, an incident likelihood index per zone for the next 7 days (rule-based, every reason shown, not a trained model), recurring risk patterns and prioritised operational recommendations with an owner and a deadline.
- Reporting Agent: daily site report, executive risk summary, project health report, audit-ready documentation (with a SHA-256 fingerprint of the audit trail) and a portfolio summary. The daily report and executive summary are generated and saved as PDFs automatically on every pipeline run (`generated_reports` folder).
- Executive dashboards: Executive tab (risk score, health, 7-day trend, likely hotspot, decisions for management, portfolio ranking, reports, pipeline status), Risk Intelligence tab, plus the existing Safety, Compliance and Insurance dashboards.
- Notifications and workflows: High and Critical recommendations become mitigation workflows with a checklist, owner and deadline. Missed deadlines and severe incidents escalate up the chain (Safety Officer, Site Manager, Project Director, Managing Director). Alerts go to an in-app outbox; Slack, Teams and Email are sent for real when configured in `.env`; SMS is simulated (SMS gateways are paid).
- Deployment: `Dockerfile` and `docker-compose.yml` (`docker compose up --build`), `run.bat` / `run.sh` one-command start, health check, persistent data volume, `.env.example`, `DEPLOYMENT.md`.
- Quality check: `python test_platform.py` runs 11 automated checks on a throw-away database (pipeline success, no duplicates, planted patterns found, audit coverage, failure isolation, escalation, database integrity).

**Audit log (all milestones)**
Every important action is recorded with a timestamp: agent runs, photo analyses, PPE photo scans, violations, alerts, compliance violations, inspections, claim assessments, claim documents, generated reports, risk scores, incident predictions, recurring patterns, workflows, escalations, notifications and orchestration runs. The Audit Log tab can export it as CSV. The seed scripts never wipe it.

## Setup (Windows, VS Code)

1. Open a terminal inside the `buildsure-ai` folder.
2. Create and fill the environment (first time only):
   ```
   python -m venv venv
   venv\Scripts\python.exe -m pip install -r requirements.txt
   ```
3. Photo analysis needs a free Gemini API key. Create a file named `.env` (not `.env.txt`) in this folder:
   ```
   GEMINI_API_KEY=your-key-here
   ```
   Never share this file or put it on GitHub. Use public photos only: free-tier data may be used by Google.
4. Create the simulated data (it can be re-run any time):
   ```
   venv\Scripts\python.exe seed_data.py
   ```
5. Start the dashboard:
   ```
   venv\Scripts\python.exe -m streamlit run app.py
   ```
   It opens at http://localhost:8501.

Shortcut: `run.bat` (Windows) or `sh run.sh` (Mac/Linux) does steps 2, 4 and 5 for you. See `DEPLOYMENT.md` for Docker, real Slack/Email alerts and scheduled daily reports.

First thing to do in the dashboard: click **Run all agents** in the sidebar.

Optional text reports in the terminal: `python site_risk_agent.py`, `python safety_agent.py`, `python compliance_agent.py` and `python insurance_agent.py`.

## Project files

| File | Purpose |
|---|---|
| `app.py` | The dashboard (all tabs) |
| `database.py` | SQLite schema (follows the project brief) and migrations |
| `seed_data.py` | Simulated site readings for 3 projects; also runs `seed_safety.py` |
| `seed_safety.py` | Simulated workers, PPE scans and unsafe behaviours |
| `site_risk_agent.py` | Milestone 1 agent |
| `safety_agent.py` | Milestone 2 agent: violations, alerts, scoring, recommendations |
| `safety_dashboard.py` | Safety Analytics and PPE Photo Check tabs |
| `ppe_photo.py` | Vision-AI PPE check and saving of scans |
| `photo_hazards.py` | Vision-AI hazard analysis (Milestone 1) and API key loading |
| `compliance_agent.py` | Milestone 3 agent: rule checks, inspections, compliance score |
| `insurance_agent.py` | Milestone 3 agent: incident severity, claim risk, exposure, insurance risk score |
| `seed_m3.py` | Simulated inspections, incidents and insurance claims |
| `compliance_dashboard.py` | Compliance tab |
| `insurance_dashboard.py` | Insurance tab |
| `reports.py` | PDF and text report builder (compliance report, insurance assessment, claim pack) |
| `audit.py` | Audit log: writing entries, the Audit Log tab, CSV export |
| `risk_engine.py` | Milestone 4: Risk Intelligence Engine (score, prediction, patterns, recommendations) |
| `reporting_agent.py` | Milestone 4: Reporting Agent (daily, executive, health, audit and portfolio reports) |
| `orchestrator.py` | Milestone 4: runs the agents in dependency order with retry and failure isolation |
| `notifications.py` | Milestone 4: Notifier (In-app, Email, SMS, Slack, Teams) and WorkflowManager (mitigation workflows, escalation) |
| `executive_dashboard.py` | Milestone 4: Executive, Risk Intelligence and Workflows tabs |
| `config.py` | Reads optional settings (webhooks, email) from the environment and `.env` |
| `seed_m4.py` | Simulated two-week risk-score history for the trend chart |
| `run_pipeline.py` | Run the whole pipeline from the terminal (for scheduling) |
| `test_platform.py` | Automated platform checks |
| `Dockerfile`, `docker-compose.yml`, `entrypoint.sh`, `run.bat`, `run.sh`, `.env.example`, `DEPLOYMENT.md` | Deployment |

## Honest scope

- Sensor readings, PPE history, unsafe-behaviour records, inspections, incidents and insurance claims are simulated (no live cameras, sensors or insurer systems).
- PPE detection from uploaded photos and photo hazard analysis use a real vision AI; scores from photos are AI estimates.
- Video-based detection is future work.
- Incident likelihood is a transparent rule-based early-warning index, not a trained machine-learning model.
- SMS alerts are simulated. Slack, Teams and Email are real only when you configure them. The Docker setup has been written to follow standard practice but was not built inside the development sandbox; use `run.bat` if Docker is not installed.
- SQLite is used locally; the tables are designed to port to PostgreSQL.

## Tech stack (all free)

Python, SQLite, Streamlit, Plotly, Pandas, Requests, fpdf2, Docker, Gemini API (free tier).
