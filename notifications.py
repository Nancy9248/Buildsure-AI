"""
BuildSure AI - Notification and Workflow Module (Milestone 4)

Two parts that work together:

  Notifier         sends alerts through In-app, Email, SMS, Slack and Teams and keeps
                   every message in an outbox (the notifications table) with its status.
  WorkflowManager  turns the Risk Intelligence Engine's recommendations into risk
                   mitigation workflows (owner, deadline, checklist) and escalates
                   them up the chain when the deadline passes.

Delivery is free and optional:
  * In-app    always works (the dashboard outbox).
  * Slack / Teams / Email  are sent for real when you add the settings to .env
    (see config.py). Without them the message is stored with status "Simulated".
  * SMS       is always "Simulated": SMS gateways are paid services. The message
    is built and stored exactly as it would be sent.

To avoid spamming a channel, new workflows from one pipeline run are sent as ONE
digest message per channel, not one message per workflow. Escalations are sent
individually because they need someone's attention now.
Every notification and every workflow change is written to the audit log.
"""

import json
import smtplib
from datetime import datetime, timedelta
from email.message import EmailMessage

import audit
import config
from database import get_connection, init_db

try:
    import requests
except ImportError:                      # requests is in requirements.txt; stay safe anyway
    requests = None

NOTIFY_ACTOR = "Notification Module"
WORKFLOW_ACTOR = "Workflow Module"
TIME_FMT = "%Y-%m-%d %H:%M:%S"

# which channels carry which severity (In-app always shows everything)
ROUTES = {
    "Critical": ["In-app", "Email", "SMS", "Slack", "Teams"],
    "High": ["In-app", "Email", "Slack"],
    "Medium": ["In-app"],
    "Low": ["In-app"],
}
CHANNELS = ["In-app", "Email", "SMS", "Slack", "Teams"]
SLA_HOURS = {"Critical": 12, "High": 24, "Medium": 72, "Low": 168}
PRIORITY_RANK = {"Critical": 0, "High": 1, "Medium": 2, "Low": 3}
ESCALATION_CHAIN = ["Site Manager", "Project Director", "Managing Director"]
MAX_LEVEL = 3

STEP_TEMPLATES = {
    "converge": ["Restrict non-essential work in the zone", "Joint review: site manager and safety officer",
                 "Fix the main findings", "Re-run the agents and confirm the score has dropped", "Sign off and close"],
    "predict": ["Hold a toolbox talk with the crews in the zone", "Inspect the zone against the checklist",
                "Fix anything found", "Record the inspection"],
    "insp": ["Book the inspector", "Carry out the inspection", "Record it in the Compliance tab (Mark inspected)",
             "Confirm the compliance score updated"],
    "viol": ["Make the area safe", "Fix the cause", "Re-check with the Compliance Agent", "Close"],
    "retrain": ["List the workers to retrain", "Run the retraining session", "Re-scan PPE compliance", "Close"],
    "claims": ["Open the Claims tab", "Prepare documentation for each high-risk claim",
               "Attach photos and witness statements", "Submit to the insurer"],
    "pattern": ["Gather the evidence", "Find the root cause", "Agree a permanent fix", "Check it holds for a week"],
    "incident": ["Make the area safe and look after anyone injured", "Notify the project director",
                 "Preserve the evidence", "File the insurance claim", "Hold an investigation and record the cause"],
}
DEFAULT_STEPS = ["Assign an owner", "Do the work", "Verify the result", "Close"]


def _now():
    return datetime.now().strftime(TIME_FMT)


def _rows(sql, params=()):
    conn = get_connection()
    try:
        return [dict(r) for r in conn.execute(sql, params)]
    finally:
        conn.close()


def chain_for(owner):
    """Who handles a workflow at each escalation level: its owner, then up the chain."""
    return [owner] + [r for r in ESCALATION_CHAIN if r != owner]


# =============================================================================
class Notifier:
    # ------------------------------------------------------------- configuration
    @staticmethod
    def configured(channel):
        if channel == "In-app":
            return True
        if channel == "Slack":
            return bool(config.get("SLACK_WEBHOOK_URL"))
        if channel == "Teams":
            return bool(config.get("TEAMS_WEBHOOK_URL"))
        if channel == "Email":
            return all(config.get(k) for k in ("SMTP_USER", "SMTP_PASSWORD", "ALERT_EMAIL_TO"))
        return False                        # SMS has no free provider

    def channel_status(self):
        out = {}
        for ch in CHANNELS:
            if ch == "In-app":
                out[ch] = ("Live", "Dashboard outbox")
            elif ch == "SMS":
                out[ch] = ("Simulated", "No free SMS gateway; messages are built and stored")
            elif self.configured(ch):
                out[ch] = ("Live", "Delivers for real")
            else:
                out[ch] = ("Simulated", "Not configured (add settings to .env)")
        return out

    # ------------------------------------------------------------------- sending
    def _deliver(self, channel, subject, message):
        """Try to deliver one message. Returns (status, detail). Never raises."""
        if channel == "In-app":
            return "Delivered", "Shown in the dashboard"
        if channel == "SMS":
            return "Simulated", "No SMS provider; message stored only"
        if not self.configured(channel):
            return "Simulated", "Channel not configured"
        try:
            if channel in ("Slack", "Teams"):
                if requests is None:
                    return "Failed", "requests package missing"
                url = config.get("SLACK_WEBHOOK_URL" if channel == "Slack" else "TEAMS_WEBHOOK_URL")
                resp = requests.post(url, json={"text": f"*{subject}*\n{message}"}, timeout=8)
                if 200 <= resp.status_code < 300:
                    return "Sent", f"HTTP {resp.status_code}"
                return "Failed", f"HTTP {resp.status_code}"
            if channel == "Email":
                msg = EmailMessage()
                user = config.get("SMTP_USER")
                msg["Subject"], msg["From"] = subject, user
                msg["To"] = config.get("ALERT_EMAIL_TO")
                msg.set_content(message)
                port = int(config.get("SMTP_PORT", "587") or 587)
                host = config.get("SMTP_HOST", "smtp.gmail.com")
                password = (config.get("SMTP_PASSWORD") or "").replace(" ", "")   # Gmail shows app passwords in 4-letter groups
                if port == 465:                      # port 465 is "SSL from the start"; 587 upgrades with STARTTLS
                    smtp = smtplib.SMTP_SSL(host, port, timeout=10)
                else:
                    smtp = smtplib.SMTP(host, port, timeout=10)
                with smtp:
                    if port != 465:
                        smtp.starttls()
                    smtp.login(user, password)
                    smtp.send_message(msg)
                return "Sent", "Email accepted by the mail server"
        except Exception as exc:                            # network, login, bad URL...
            hints = {
                "SMTPAuthenticationError": "login refused: use a Gmail App Password, not your normal password",
                "SMTPServerDisconnected": "server closed the connection: check SMTP_HOST and SMTP_PORT (587), "
                                          "and that your network or antivirus allows outgoing email",
                "TimeoutError": "no answer from the server: network may block this port",
                "gaierror": "server name not found: check SMTP_HOST",
                "SSLError": "secure connection failed: use port 587 (or 465)",
                "ConnectionRefusedError": "server refused the connection: check SMTP_PORT",
            }
            name = type(exc).__name__
            # only the error type and a fixed hint are stored: the error text could contain a secret
            return "Failed", f"{name}: {hints[name]}" if name in hints else name
        return "Failed", "Unknown channel"

    def notify(self, project_id, severity, subject, message, channels=None, workflow_id=None,
               recipient=None, dedupe_key=None):
        """Send one message on every channel its severity routes to. Returns the stored rows."""
        init_db()
        out = []
        for ch in (channels or ROUTES.get(severity, ["In-app"])):
            if dedupe_key:
                key = f"{dedupe_key}|{ch}"
                if _rows("SELECT 1 FROM notifications WHERE dedupe_key = ?", (key,)):
                    continue
            else:
                key = None
            status, detail = self._deliver(ch, subject, message)
            conn = get_connection()
            cur = conn.execute(
                "INSERT INTO notifications (project_id, created_at, channel, recipient, severity, subject, "
                "message, status, detail, workflow_id, dedupe_key) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (project_id, _now(), ch, recipient, severity, subject, message, status, detail, workflow_id, key))
            conn.commit()
            nid = cur.lastrowid
            conn.close()
            audit.log(f"Notification {status.lower()}",
                      f"#{nid} {ch} to {recipient or 'team'}: {subject} ({detail})", project_id,
                      actor=NOTIFY_ACTOR)
            out.append(dict(notification_id=nid, channel=ch, status=status))
        return out

    def send_test(self, channel):
        """Send a test alert so you can check a channel is set up correctly."""
        status, detail = self._deliver(channel, "BuildSure AI test alert",
                                       "This is a test alert from BuildSure AI. If you can read this, the channel works.")
        conn = get_connection()
        conn.execute(
            "INSERT INTO notifications (project_id, created_at, channel, recipient, severity, subject, message, "
            "status, detail) VALUES (NULL, ?, ?, ?, 'Low', ?, ?, ?, ?)",
            (_now(), channel, "You", "BuildSure AI test alert", "Test alert", status, detail))
        conn.commit()
        conn.close()
        audit.log(f"Notification {status.lower()}", f"Test alert on {channel} ({detail})", None, actor=NOTIFY_ACTOR)
        return status, detail

    # --------------------------------------------------------------------- query
    @staticmethod
    def outbox(project_id=None, limit=200):
        if project_id:
            return _rows("SELECT * FROM notifications WHERE project_id = ? OR project_id IS NULL "
                         "ORDER BY notification_id DESC LIMIT ?", (project_id, limit))
        return _rows("SELECT * FROM notifications ORDER BY notification_id DESC LIMIT ?", (limit,))


# =============================================================================
class WorkflowManager:
    def __init__(self):
        self.notifier = Notifier()

    # ------------------------------------------------------------------ creating
    def run(self, project_id=None, engine=None):
        """Create workflows from the latest recommendations, escalate incidents and overdue work."""
        from risk_engine import RiskEngine
        init_db()
        engine = engine or RiskEngine()
        ids = [project_id] if project_id else [r["project_id"] for r in _rows(
            "SELECT project_id FROM projects ORDER BY project_id")]
        total = dict(opened=0, escalated=0, incidents=0)
        for pid in ids:
            a = engine.analyse(pid)
            if not a["has_data"]:
                continue
            total["opened"] += len(self.sync_from_recommendations(pid, a["recommendations"]))
            total["incidents"] += len(self.escalate_incidents(pid))
            total["escalated"] += len(self.escalate_overdue(pid))
        return total

    def _project_name(self, pid):
        r = _rows("SELECT project_name FROM projects WHERE project_id = ?", (pid,))
        return r[0]["project_name"] if r else f"Project {pid}"

    def _create(self, pid, title, zone, priority, owner, recommendation, agents, key, level=0, steps_key="default"):
        steps = [dict(step=s, done=False) for s in STEP_TEMPLATES.get(steps_key, DEFAULT_STEPS)]
        due = (datetime.now() + timedelta(hours=SLA_HOURS[priority])).strftime(TIME_FMT)
        conn = get_connection()
        cur = conn.execute(
            "INSERT INTO workflows (project_id, created_at, title, zone, priority, owner_role, status, due_at, "
            "escalation_level, steps, recommendation, source_agents, dedupe_key) "
            "VALUES (?, ?, ?, ?, ?, ?, 'Open', ?, ?, ?, ?, ?, ?)",
            (pid, _now(), title, zone, priority, owner, due, level, json.dumps(steps), recommendation,
             ", ".join(agents) if isinstance(agents, (list, tuple)) else agents, key))
        conn.commit()
        wid = cur.lastrowid
        conn.close()
        audit.log("Workflow opened", f"#{wid} [{priority}] {title}. Owner: {owner}, due {due}.", pid,
                  actor=WORKFLOW_ACTOR)
        return wid

    def sync_from_recommendations(self, pid, recs):
        """Open a workflow for each new Critical/High/Medium recommendation. Returns the new workflow ids."""
        new = []
        recent_done = (datetime.now() - timedelta(hours=24)).strftime(TIME_FMT)
        for r in recs:
            if r["priority"] == "Low":
                continue
            existing = _rows("SELECT status, closed_at FROM workflows WHERE project_id = ? AND dedupe_key = ?",
                             (pid, r["key"]))
            if any(w["status"] != "Done" or (w["closed_at"] or "") > recent_done for w in existing):
                continue
            steps_key = r["key"].split("|")[0]
            wid = self._create(pid, r["title"], r["zone"], r["priority"], r["owner"], r["text"], r["agents"],
                               r["key"], steps_key=steps_key)
            new.append(dict(workflow_id=wid, title=r["title"], priority=r["priority"], owner=r["owner"],
                            zone=r["zone"]))
            self.notifier.notify(
                pid, r["priority"], f"[{r['priority']}] {r['title']}",
                f"{r['text']} Owner: {r['owner']}. Due within {r['due_hours']} h.",
                channels=["In-app"], workflow_id=wid, recipient=r["owner"])
        if new:
            top = min(new, key=lambda w: PRIORITY_RANK[w["priority"]])["priority"]
            external = [c for c in ROUTES[top] if c != "In-app"]
            if external:
                lines = [f"- [{w['priority']}] {w['title']} ({w['owner']})"
                         for w in sorted(new, key=lambda w: PRIORITY_RANK[w["priority"]])[:5]]
                more = f"\n...and {len(new) - 5} more in the dashboard." if len(new) > 5 else ""
                self.notifier.notify(
                    pid, top, f"BuildSure AI: {len(new)} new risk action(s) for {self._project_name(pid)}",
                    "New mitigation workflows opened:\n" + "\n".join(lines) + more,
                    channels=external, recipient="Site Manager and Safety Officer")
        return new

    def escalate_incidents(self, pid):
        """Severe incidents (severity 4-5) get an immediate escalation workflow."""
        new = []
        for inc in _rows("SELECT incident_id, incident_type, severity, zone, incident_date, description, "
                         "estimated_cost FROM safety_incidents WHERE project_id = ? AND CAST(severity AS INTEGER) >= 4 "
                         "AND COALESCE(status, 'Open') != 'Closed'", (pid,)):
            inc["severity"] = int(inc["severity"])
            key = f"incident|{inc['incident_id']}"
            if _rows("SELECT 1 FROM workflows WHERE project_id = ? AND dedupe_key = ?", (pid, key)):
                continue
            priority = "Critical" if inc["severity"] >= 5 else "High"
            level = 2 if inc["severity"] >= 5 else 1
            chain = chain_for("Safety Officer")
            title = f"Incident escalation: {inc['incident_type']} in {inc['zone']}"
            text = (f"{inc['description']} Severity {inc['severity']}/5 on {inc['incident_date'][:10]}. "
                    f"Escalated to {chain[min(level, len(chain) - 1)]}.")
            wid = self._create(pid, title, inc["zone"], priority, "Safety Officer", text, "Insurance Agent", key,
                               level=level, steps_key="incident")
            new.append(wid)
            audit.log("Incident escalated", f"Incident #{inc['incident_id']} ({inc['incident_type']}, severity "
                      f"{inc['severity']}) escalated to {chain[min(level, len(chain) - 1)]}", pid,
                      actor=WORKFLOW_ACTOR)
            self.notifier.notify(pid, priority, f"[{priority}] {title}", text, workflow_id=wid,
                                 recipient=chain[min(level, len(chain) - 1)])
        return new

    # ---------------------------------------------------------------- escalation
    def escalate_overdue(self, project_id=None, now=None):
        """Raise the escalation level of every unfinished workflow that has passed its deadline."""
        now = now or datetime.now()
        sql = "SELECT * FROM workflows WHERE status != 'Done' AND due_at < ? AND escalation_level < ?"
        params = [now.strftime(TIME_FMT), MAX_LEVEL]
        if project_id:
            sql += " AND project_id = ?"
            params.append(project_id)
        done = []
        for w in _rows(sql, params):
            level = w["escalation_level"] + 1
            chain = chain_for(w["owner_role"])
            who = chain[min(level, len(chain) - 1)]
            new_due = (now + timedelta(hours=max(4, SLA_HOURS[w["priority"]] // 2))).strftime(TIME_FMT)
            conn = get_connection()
            conn.execute("UPDATE workflows SET escalation_level = ?, due_at = ? WHERE workflow_id = ?",
                         (level, new_due, w["workflow_id"]))
            conn.commit()
            conn.close()
            audit.log("Workflow escalated",
                      f"#{w['workflow_id']} {w['title']}: deadline missed, escalated to level {level} ({who})",
                      w["project_id"], actor=WORKFLOW_ACTOR)
            severity = "Critical" if level >= 2 else "High"
            self.notifier.notify(
                w["project_id"], severity, f"ESCALATION L{level}: {w['title']}",
                f"{w['title']} missed its deadline and is now with {who}. Original owner: {w['owner_role']}. "
                f"{w['recommendation'] or ''}".strip(),
                workflow_id=w["workflow_id"], recipient=who, dedupe_key=f"esc|{w['workflow_id']}|{level}")
            done.append(w["workflow_id"])
        return done

    def advance_demo_clock(self, hours, project_id=None):
        """Demo helper: pretend `hours` have passed by moving every open deadline earlier, then escalate."""
        conn = get_connection()
        rows = conn.execute("SELECT workflow_id, due_at FROM workflows WHERE status != 'Done'" +
                            (" AND project_id = ?" if project_id else ""),
                            (project_id,) if project_id else ()).fetchall()
        for r in rows:
            due = datetime.strptime(r["due_at"], TIME_FMT) - timedelta(hours=hours)
            conn.execute("UPDATE workflows SET due_at = ? WHERE workflow_id = ?", (due.strftime(TIME_FMT), r["workflow_id"]))
        conn.commit()
        conn.close()
        audit.log("Demo clock advanced", f"Deadlines moved {hours} h earlier to demonstrate escalation",
                  project_id, actor=WORKFLOW_ACTOR)
        return self.escalate_overdue(project_id)

    # --------------------------------------------------------------- user actions
    def complete_step(self, workflow_id, who="Site manager"):
        rows = _rows("SELECT * FROM workflows WHERE workflow_id = ?", (workflow_id,))
        if not rows or rows[0]["status"] == "Done":
            return False
        w = rows[0]
        steps = json.loads(w["steps"] or "[]")
        step = next((s for s in steps if not s["done"]), None)
        if not step:
            return False
        step["done"] = True
        all_done = all(s["done"] for s in steps)
        status = "Done" if all_done else "In progress"
        conn = get_connection()
        conn.execute("UPDATE workflows SET steps = ?, status = ?, closed_at = ? WHERE workflow_id = ?",
                     (json.dumps(steps), status, _now() if all_done else None, workflow_id))
        conn.commit()
        conn.close()
        audit.log("Workflow step completed", f"#{workflow_id} {w['title']}: '{step['step']}' done by {who}",
                  w["project_id"], actor=WORKFLOW_ACTOR)
        if all_done:
            audit.log("Workflow closed", f"#{workflow_id} {w['title']} completed", w["project_id"],
                      actor=WORKFLOW_ACTOR)
            self.notifier.notify(w["project_id"], "Low", f"Closed: {w['title']}",
                                 "All mitigation steps are complete.", channels=["In-app"],
                                 workflow_id=workflow_id, recipient=w["owner_role"])
        return True

    # --------------------------------------------------------------------- query
    @staticmethod
    def workflows(project_id, include_done=True):
        sql = "SELECT * FROM workflows WHERE project_id = ?"
        if not include_done:
            sql += " AND status != 'Done'"
        rows = _rows(sql, (project_id,))
        now = _now()
        for w in rows:
            w["steps"] = json.loads(w["steps"] or "[]")
            w["progress"] = round(100 * sum(1 for s in w["steps"] if s["done"]) / len(w["steps"])) if w["steps"] else 0
            w["overdue"] = w["status"] != "Done" and (w["due_at"] or "9") < now
            chain = chain_for(w["owner_role"])
            w["handler"] = chain[min(w["escalation_level"], len(chain) - 1)]
        rows.sort(key=lambda w: (w["status"] == "Done", PRIORITY_RANK.get(w["priority"], 9), w["due_at"] or ""))
        return rows

    def stats(self, project_id):
        ws = self.workflows(project_id)
        return dict(total=len(ws), open=sum(1 for w in ws if w["status"] == "Open"),
                    in_progress=sum(1 for w in ws if w["status"] == "In progress"),
                    done=sum(1 for w in ws if w["status"] == "Done"),
                    overdue=sum(1 for w in ws if w["overdue"]),
                    escalated=sum(1 for w in ws if w["escalation_level"] > 0 and w["status"] != "Done"))
