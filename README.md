# 🏗️ BuildSure AI — Agentic Construction Risk Intelligence Platform

<p align="center">
  <strong>A multi-agent AI platform that detects construction site hazards, monitors worker PPE safety, validates compliance rules, evaluates insurance exposure, and generates executive risk intelligence before accidents happen.</strong>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.10%2B-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python" />
  <img src="https://img.shields.io/badge/Streamlit-Dashboard-FF4B4B?style=for-the-badge&logo=streamlit&logoColor=white" alt="Streamlit" />
  <img src="https://img.shields.io/badge/SQLite-Audit%20Log-003B57?style=for-the-badge&logo=sqlite&logoColor=white" alt="SQLite" />
  <img src="https://img.shields.io/badge/Docker-Ready-2496ED?style=for-the-badge&logo=docker&logoColor=white" alt="Docker" />
  <img src="https://img.shields.io/badge/Gemini-Vision%20AI-4285F4?style=for-the-badge&logo=google&logoColor=white" alt="Gemini Vision AI" />
  <img src="https://img.shields.io/badge/License-MIT-22C55E?style=for-the-badge" alt="License: MIT" />
</p>

> **Repository:** https://github.com/Nancy9248/Buildsure-AI

---

## 📑 Table of Contents

- [Overview](#-overview)
- [System Architecture](#-system-architecture)
- [Milestones & Agent Capabilities](#-milestones--agent-capabilities)
- [Composite Risk Scoring Model](#-composite-risk-scoring-model)
- [Dashboard Walkthrough (13 Tabs)](#-dashboard-walkthrough-13-tabs)
- [Quick Start](#-quick-start)
- [Optional Integrations (.env)](#-optional-integrations-env)
- [Automated Verification](#-automated-verification)
- [Project Structure](#-project-structure)
- [Tech Stack](#-tech-stack)
- [Security & Honest Scope](#-security--honest-scope)
- [License](#-license)
- [Author](#-author)

---

## 🎯 Overview

Construction sites generate fragmented safety signals across environmental sensors, PPE checks, inspection logs, and incident reports. **BuildSure AI** unifies these streams under an orchestrated team of specialist agents backed by a single SQLite database and an immutable-style audit trail.

Key highlights:
- **Multi-agent orchestration** across 7 dependency-ordered stages with automatic retry and failure isolation.
- **Vision-AI site analysis** using Google Gemini (free tier) for both hazard detection and PPE compliance checks from uploaded site photos.
- **Explainable risk intelligence** combining four domain scores, multi-agent hotspot convergence, 7-day rule-based incident likelihood indices, and recurring pattern detection.
- **Audit-ready reporting** with automatic PDF generation (daily, executive, health, portfolio, and compliance/claim packs) stamped with a **SHA-256 fingerprint** of the audit log.
- **Actionable workflows & alerting** with mitigation checklists, deadline escalation up the management chain, and optional Slack, Teams, and SMTP email delivery.
- **Containerized deployment** via Docker Compose plus one-click startup scripts (`run.bat` / `run.sh`).

---

## 🏛️ System Architecture

The `Orchestrator` executes stages in strict dependency order. If a stage fails, it is retried once; downstream dependents are skipped safely while independent branches continue running.

```mermaid
flowchart TD
    S1["Site Risk Agent<br/>(Hazards & Zone Scoring)"]
    S2["Safety Agent<br/>(PPE, Behaviour & Alerts)"]
    S3["Compliance Agent<br/>(16 Rules & Inspections)"]
    S4["Insurance Agent<br/>(Severity, Exposure & Claims)"]
    S5["Risk Intelligence Engine<br/>(Composite Score, 7-Day Index & Patterns)"]
    S6["Reporting Agent<br/>(PDFs, Executive & Audit Reports)"]
    S7["Notifications & Workflows<br/>(Checklists, Escalation & Alerts)"]
    DB[("SQLite Database<br/>+ Persistent Audit Log")]
    UI["Streamlit Dashboard<br/>(13 Interactive Tabs)"]

    S1 --> S5
    S2 --> S4
    S3 --> S4
    S2 --> S5
    S3 --> S5
    S4 --> S5
    S5 --> S6
    S5 --> S7

    S1 & S2 & S3 & S4 & S5 & S6 & S7 <--> DB
    DB --> UI
```

---

## 🚀 Milestones & Agent Capabilities

| Milestone | Module / Agents | Key Outcomes | Status |
|---|---|---|---|
| **1** | **Site Risk Agent** | Sensor-rule hazard detection, `P × I` scoring, zone rollups, vision-AI site photo hazard analysis | ✅ Done |
| **2** | **Safety Agent** | Vision-AI PPE compliance check (hard hat, vest, gloves, boots), 4 alert rules, worker risk leaderboard | ✅ Done |
| **3** | **Compliance & Insurance Agents** | 16 safety rules, inspection tracker, PDF/CSV compliance reports, claim risk analysis, exposure estimates, claim packs | ✅ Done |
| **4** | **Intelligence, Reporting, Orchestration & Deployment** | 7-stage orchestrator, composite risk engine, automated PDF reporting, workflows & escalation, notifications, Docker, test suite | ✅ Done |

### Detailed Feature Breakdown

<details>
<summary><strong>Milestone 1 — Site Risk Agent</strong></summary>

- Evaluates simulated sensor observations against configurable safety thresholds to flag unsafe conditions.
- Scores each hazard using **Probability × Impact (1–25)** and rolls up to zone and project scores (**0–100**).
- **Analyse Site Photo:** Sends an uploaded image to Gemini Vision AI to identify visible hazards and optionally feed them into the live risk score.
- Dashboard views: **Overview**, **Hazard Detection**, **Environmental Tracking**, **Site Activity**, **Analyse Site Photo**.
</details>

<details>
<summary><strong>Milestone 2 — Safety Agent</strong></summary>

- **PPE Photo Check:** Uses Gemini Vision AI to check each visible worker for hard hat, vest, gloves, and boots. Items occluded from view are explicitly marked unverified and never counted as violations.
- Automatically converts missing PPE into violations and evaluates four alert rules: missing hard hat, repeat violator, low zone compliance, and severe unsafe behaviour.
- Tracks worker risk leaderboards, repeat violators, unsafe behaviours, and accident-prone zones, paired with safety officer recommendations.
- Dashboard views: **Safety Analytics**, **PPE Photo Check**.
</details>

<details>
<summary><strong>Milestone 3 — Compliance & Insurance Agents</strong></summary>

- **Compliance Agent:** Audits 16 simplified construction safety rules across fall protection, equipment, electrical, environmental, PPE, and worker behaviour; classifies checks as *Compliant*, *At risk*, or *Non-compliant*; tracks required inspections (with one-click **Mark inspected**); computes a 0–100 compliance score.
- **Compliance Export:** Generates downloadable PDF and CSV compliance reports listing violations, at-risk items, inspection status, and recommended actions.
- **Insurance Agent:** Assesses incident severity, evaluates claim dispute risk, estimates simulated financial exposure (in INR), and computes a 0–100 insurance risk score combining incident history, open site risk, worker safety, and compliance gaps.
- **Claim Pack Generator:** One-click PDF claim documentation bundling incident facts, correlated BuildSure records, and required attachments.
- *Disclaimer:* Rules reflect general Indian construction safety themes for educational/project demonstration and are not legal advice; financial figures and premium loadings are simulated.
</details>

<details>
<summary><strong>Milestone 4 — Risk Intelligence, Reporting, Orchestration & Workflows</strong></summary>

- **Agent Orchestrator (`orchestrator.py`):** One-click (**Run all agents**) or CLI (`python run_pipeline.py`) execution with dependency ordering, retry-on-failure, downstream skip isolation, and run persistence.
- **Risk Intelligence Engine (`risk_engine.py`):** Consolidates all four domain agents into a single project score, builds a zone-by-agent matrix, computes a transparent 7-day incident likelihood index per zone, surfaces recurring risk patterns, and assigns prioritized recommendations with owners and deadlines.
- **Reporting Agent (`reporting_agent.py`):** Produces daily site reports, executive risk summaries, project health reports, portfolio summaries, and audit-ready documentation with a **SHA-256 hash** of the audit trail. Daily and executive PDFs are saved automatically on each pipeline run.
- **Notifications & Workflows (`notifications.py`):** Promotes *High* and *Critical* recommendations into tracked mitigation workflows with checklists, owners, and deadlines. Missed deadlines and severe incidents escalate across *Safety Officer → Site Manager → Project Director → Managing Director*.
- **Deployment & Testing:** Includes `Dockerfile`, `docker-compose.yml`, `entrypoint.sh`, health checks, persistent Docker volume, `run.bat`/`run.sh`, and `test_platform.py` (11 automated checks).
</details>

### Persistent Audit Log (All Milestones)
Every significant action — agent runs, photo analyses, PPE scans, violations, alerts, compliance checks, inspections, claim assessments, claim packs, generated reports, risk scores, predictions, recurring patterns, workflows, escalations, notifications, and pipeline runs — is timestamped in `audit_log`. It survives reseeds and supports CSV export directly from the **Audit Log** tab.

---

## 📐 Composite Risk Scoring Model

The Risk Intelligence Engine computes a unified project score (0–100) as a weighted combination of all four domain agents plus a convergence bonus when multiple agents simultaneously flag the same zone:

| Component | Weight |
|---|---|
| Site Hazards (`Site Risk Agent`) | **30%** |
| Worker Safety (`Safety Agent`) | **25%** |
| Regulatory Compliance (`Compliance Agent`) | **25%** |
| Incidents & Exposure (`Insurance Agent`) | **20%** |
| Multi-Agent Zone Convergence Bonus | **up to +10 pts** |

All 7-day incident likelihood indicators are transparent, rule-based early-warning indices showing every contributing reason (not black-box ML predictions).

---

## 🖥️ Dashboard Walkthrough (13 Tabs)

| Category | Tabs |
|---|---|
| **Executive & Intelligence** | `🏢 Executive` · `🧠 Risk Intelligence` · `🔔 Workflows` |
| **Site Risk (M1)** | `📊 Overview` · `🚧 Hazard Detection` · `🌦️ Environmental Tracking` · `📡 Site Activity` · `📷 Analyse Site Photo` |
| **Worker Safety (M2)** | `🦺 Safety Analytics` · `🪖 PPE Photo Check` |
| **Compliance & Insurance (M3)** | `📜 Compliance` · `🛡️ Insurance` |
| **Governance** | `🧾 Audit Log` |

---

## ⚡ Quick Start

### Option 1 — One-Command Launch (No Docker)
- **Windows:** Double-click `run.bat` (or run `.\run.bat` in PowerShell/CMD).
- **macOS / Linux:** Run `sh run.sh`.

These scripts create a virtual environment, install dependencies, seed simulated data on first run, execute the pipeline, and launch the dashboard at **http://localhost:8501**.

### Option 2 — Manual Setup (Windows PowerShell)
```powershell
python -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements.txt
.\venv\Scripts\python.exe seed_data.py
.\venv\Scripts\python.exe -m streamlit run app.py
```

### Option 3 — Docker Compose
```bash
docker compose up --build
```
Then open **http://localhost:8501**. Data and generated PDFs persist in the `buildsure-data` Docker volume, with an active health check at `/_stcore/health`.

> **First step in the UI:** Click **🚀 Run all agents** in the sidebar to populate all dashboards, workflows, and reports.

See [`DEPLOYMENT.md`](DEPLOYMENT.md) for scheduled daily pipeline runs (Windows Task Scheduler / cron) and production notes.

---

## ⚙️ Optional Integrations (`.env`)

Copy `.env.example` to `.env` and fill in only the features you want to enable. **Never commit `.env` to Git.**

| Variable | Purpose |
|---|---|
| `GEMINI_API_KEY` | Enables Gemini Vision AI for **Analyse Site Photo** and **PPE Photo Check** |
| `SLACK_WEBHOOK_URL` | Enables live Slack incoming webhook alerts |
| `TEAMS_WEBHOOK_URL` | Enables live Microsoft Teams webhook alerts |
| `SMTP_USER`, `SMTP_PASSWORD`, `ALERT_EMAIL_TO` | Enables live email alerts (use a Gmail **App Password**, not your login password) |
| `BUILDSURE_DB` | Custom SQLite database path *(Docker uses `/data/buildsure.db`)* |
| `BUILDSURE_REPORT_DIR` | Custom output directory for auto-generated PDF reports |

Without external credentials configured, alerts are safely logged in the in-app outbox as `Simulated`. SMS is always simulated.

---

## ✅ Automated Verification

Run the self-contained test suite (builds a temporary database so your local data is untouched):

```powershell
python test_platform.py
```

It runs **11 checks** covering:
1. Full pipeline completion across all stages (`ok`)
2. Idempotency (repeat runs create no duplicate rows)
3. Planted trouble zones ranked highest by the prediction engine
4. Every workflow recorded in the audit log
5. Every notification recorded in the audit log
6. Automatic generation of daily & executive PDF reports (`>= 6` files across 3 projects)
7. Safe isolation (no live external alerts dispatched during tests)
8. Failure isolation (failed stage skips dependents without crashing independent branches)
9. Automatic deadline escalation to senior roles
10. Foreign-key database integrity (no broken links)
11. Audit log persistence across reseeds

---

## 📂 Project Structure

| File / Folder | Purpose |
|---|---|
| `app.py` | Main Streamlit dashboard, sidebar controls, and all 13 tabs |
| `database.py` | SQLite schema, foreign-key integrity, and migrations |
| `orchestrator.py` | 7-stage dependency-ordered pipeline with retry & failure isolation |
| `risk_engine.py` | Composite scoring, 7-day likelihood index, recurring patterns, recommendations |
| `reporting_agent.py` | Daily, executive, health, portfolio, and SHA-256 audit-ready PDF reports |
| `notifications.py` | `Notifier` (In-app, Email, SMS, Slack, Teams) & `WorkflowManager` (escalation) |
| `executive_dashboard.py` | Executive, Risk Intelligence, and Workflows tabs |
| `site_risk_agent.py` | Milestone 1: hazard detection and site/zone risk scoring |
| `photo_hazards.py` | Milestone 1: Gemini Vision AI site hazard analysis & API key loader |
| `safety_agent.py` | Milestone 2: PPE violations, alert rules, worker risk analytics |
| `safety_dashboard.py` | Milestone 2: Safety Analytics and PPE Photo Check tabs |
| `ppe_photo.py` | Milestone 2: Gemini Vision AI PPE compliance scanner |
| `compliance_agent.py` | Milestone 3: 16 safety rule checks, inspections, compliance scoring |
| `compliance_dashboard.py` | Milestone 3: Compliance tab |
| `insurance_agent.py` | Milestone 3: incident severity, claim dispute risk, exposure estimates |
| `insurance_dashboard.py` | Milestone 3: Insurance tab |
| `reports.py` | PDF and text builders for compliance reports and claim packs |
| `audit.py` | Audit logging helpers, Audit Log tab, and CSV export |
| `config.py` | Environment / `.env` loader for optional alert integrations |
| `seed_data.py`, `seed_safety.py`, `seed_m3.py`, `seed_m4.py` | Simulated datasets for 3 construction projects |
| `run_pipeline.py` | CLI entry point for automated/scheduled pipeline execution |
| `test_platform.py`, `test_vision.py` | 11 automated platform checks & standalone Gemini Vision test script |
| `site1.jpg`, `site2.jpg`, `site3.jpg` | Sample construction site photos for vision testing |
| `.streamlit/config.toml` | Custom dark UI theme configuration |
| `Dockerfile`, `docker-compose.yml`, `entrypoint.sh` | Containerized deployment setup |
| `run.bat`, `run.sh` | One-command local startup scripts |
| `.env.example`, `.gitignore`, `.dockerignore` | Safe config template and secret/artifact exclusions |

---

## 🛠️ Tech Stack

| Layer | Technologies |
|---|---|
| **Language & Data** | Python, SQLite, Pandas |
| **Frontend & Visualization** | Streamlit, Plotly |
| **AI / Vision** | Google Gemini Vision API (`gemini-2.5-flash`, free tier) |
| **Reporting** | `fpdf2` (PDF generation), SHA-256 audit fingerprinting |
| **Alerts & HTTP** | Requests, `smtplib` (Slack, Teams, Email) |
| **Deployment** | Docker, Docker Compose, Shell / Batch automation |

---

## 🔒 Security & Honest Scope

### Security Practices
- Actual secrets (`.env`, `.streamlit/secrets.toml`), local databases (`buildsure.db`), virtual environments (`venv/`), caches (`__pycache__/`), and generated PDFs (`generated_reports/`) are **strictly excluded via `.gitignore` and `.dockerignore`**.
- Only the blank `.env.example` template is tracked in version control.
- Use public/non-confidential site photos when testing with free-tier Vision AI APIs.

### Honest Scope & Limitations
- Sensor readings, PPE history, unsafe-behaviour logs, inspections, incidents, and insurance claims are **simulated** (no live IoT sensors, CCTV feeds, or insurer APIs).
- Site hazard and PPE photo analyses use real Vision AI; outputs are AI estimates requiring human review.
- The 7-day incident likelihood index is a **rule-based early-warning indicator**, not a trained ML model.
- Video-stream analysis is planned future work.
- SMS delivery is simulated; Slack, Teams, and Email are live only when credentials are configured.
- SQLite is used for local single-team deployment; schema is structured for straightforward migration to PostgreSQL.
- The dashboard does not include authentication — deploy behind a reverse proxy or VPN before exposing it on a shared network.

---

## 📄 License

This project is licensed under the **MIT License**.

```text
MIT License

Copyright (c) 2026 Tarushi Tapaswy

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

---

## 👩 Author

**Tarushi Tapaswy**  
- Developer & Author of **BuildSure AI**  

