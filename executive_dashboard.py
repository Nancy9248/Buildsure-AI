"""
BuildSure AI - Executive, Risk Intelligence and Workflow dashboards (Milestone 4)

Three tabs of the main dashboard:
  render_executive(pid)     Executive Project Dashboard: score, trend, decisions, portfolio, reports, pipeline
  render_intelligence(pid)  Risk Intelligence Engine: consolidated view, prediction, patterns, recommendations
  render_workflows(pid)     Notification and Workflow module: mitigation workflows, alert outbox, channels
"""

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import audit
import reports
from database import get_connection, init_db
from insurance_agent import inr_short
from notifications import CHANNELS, Notifier, WorkflowManager
from orchestrator import STAGES, Orchestrator
from reporting_agent import KINDS, ReportingAgent
from risk_engine import AGENT_OF, LABELS, WEIGHTS, RiskEngine
from safety_dashboard import SEV_COLOR, SITE_GRID, _kpi, _pill, _style

BAND_COLOR = {"Low": "#22c55e", "Moderate": "#f59e0b", "High": "#f97316", "Critical": "#ef4444"}
LIKELIHOOD_COLOR = {"Low": "#22c55e", "Elevated": "#facc15", "High": "#f97316", "Very high": "#ef4444"}
STATUS_ICON = {"Sent": "✅ Sent", "Delivered": "📨 Delivered", "Simulated": "🧪 Simulated", "Failed": "❌ Failed"}
STEP_COLOR = {"ok": "#22c55e", "skipped": "#94a3b8", "failed": "#ef4444", "running": "#38bdf8"}
REPORT_HELP = {
    "daily": "What happened in the last 24 hours and the priorities for tomorrow.",
    "executive": "One page for the project director: score, where the risk is, decisions needed.",
    "health": "Every agent's scorecard, prediction, patterns, actions and score history.",
    "audit": "The audit trail with an integrity fingerprint, for auditors and insurers.",
    "portfolio": "All projects ranked side by side.",
}
engine = RiskEngine()


def _project(pid):
    conn = get_connection()
    row = conn.execute("SELECT * FROM projects WHERE project_id = ?", (pid,)).fetchone()
    conn.close()
    return row


def _card(html, color):
    st.markdown(f'<div class="rec" style="border-left:4px solid {color}">{html}</div>', unsafe_allow_html=True)


def _load(pid):
    init_db()                       # makes sure the Milestone 4 tables exist, even on an older database
    engine.ensure(pid)
    return engine.get_summary(pid)


# =============================================================================
# Executive Project Dashboard
# =============================================================================
def render_executive(pid):
    a = _load(pid)
    st.markdown("#### 🏢 Executive Project Dashboard")
    if "exec_flash" in st.session_state:
        st.success(st.session_state.pop("exec_flash"))
    if not a["has_data"]:
        st.warning("No data yet. In the terminal run:  python seed_data.py")
        return
    wf = WorkflowManager().stats(pid)
    col = BAND_COLOR[a["band"]]
    top = a["predictions"][0] if a["predictions"] else None
    arrow = {"Worsening": "▲", "Improving": "▼", "Stable": "■"}[a["trend"]]
    tcol = {"Worsening": "#ef4444", "Improving": "#22c55e", "Stable": "#94a3b8"}[a["trend"]]
    k = st.columns(5)
    k[0].markdown(_kpi("Project Risk Score", f"{a['score']}/100", f"{a['band']} risk", col), unsafe_allow_html=True)
    k[1].markdown(_kpi("Project Health", f"{a['health']}/100", "100 minus risk", "#38bdf8"), unsafe_allow_html=True)
    k[2].markdown(_kpi("7-Day Trend", f"{arrow} {a['change_7d']:+d}", a["trend"], tcol), unsafe_allow_html=True)
    k[3].markdown(_kpi("Likely Hotspot", top["zone"] if top else "-",
                       f"likelihood {top['likelihood']} · {top['band']}" if top else "", "#f59e0b"),
                  unsafe_allow_html=True)
    k[4].markdown(_kpi("Open Actions", wf["open"] + wf["in_progress"],
                       f"{wf['overdue']} past deadline, {wf['escalated']} escalated", "#a855f7"),
                  unsafe_allow_html=True)
    st.write("")

    sub = st.tabs(["Project Dashboard", "Portfolio", "Reports", "Agent Pipeline"])

    # -------------------------------------------------------------- project
    with sub[0]:
        left, right = st.columns([2, 3])
        with left:
            gauge = go.Figure(go.Indicator(
                mode="gauge+number", value=a["score"], domain={"x": [0, 1], "y": [0, 1]},
                title={"text": f"Project Risk · {a['band']}"},
                gauge={"axis": {"range": [0, 100]}, "bar": {"color": col}, "bgcolor": "rgba(0,0,0,0)",
                       "steps": [{"range": [0, 30], "color": "#14532d"}, {"range": [30, 55], "color": "#713f12"},
                                 {"range": [55, 75], "color": "#7c2d12"}, {"range": [75, 100], "color": "#7f1d1d"}]}))
            st.plotly_chart(_style(gauge, 270), key="exec_gauge")
            st.caption(f"Base score {a['base_score']} from the four agents, plus {a['convergence_bonus']} "
                       f"for zones several agents flag at once.")
        with right:
            hist = a["history"]
            fig = go.Figure()
            sim = [h for h in hist if h["source"] != "engine"]
            live = [h for h in hist if h["source"] == "engine"]
            if sim:
                fig.add_trace(go.Scatter(x=[h["created_at"] for h in sim], y=[h["risk_score"] for h in sim],
                                         mode="lines+markers", name="Simulated history",
                                         line=dict(color="#64748b", dash="dot"), marker=dict(size=5)))
            if live:
                joined = ([sim[-1]] if sim else []) + live
                fig.add_trace(go.Scatter(x=[h["created_at"] for h in joined], y=[h["risk_score"] for h in joined],
                                         mode="lines+markers", name="Calculated by the engine",
                                         line=dict(color="#f97316", width=3), marker=dict(size=7)))
            fig.add_hline(y=55, line_dash="dash", line_color="#ef4444", annotation_text="high risk")
            fig.update_yaxes(range=[0, 100], title="Project risk score")
            fig.update_layout(title="Risk Trend", legend=dict(orientation="h", y=-0.2))
            st.plotly_chart(_style(fig, 290), key="exec_trend")

        c1, c2 = st.columns([2, 3])
        with c1:
            st.markdown("##### What Drives the Score")
            vals = [a["components"][x] for x in WEIGHTS]
            fig = go.Figure(go.Bar(
                y=[f"{LABELS[x]} ({int(WEIGHTS[x] * 100)}%)" for x in WEIGHTS], x=vals, orientation="h",
                marker_color=["#ef4444" if v >= 60 else "#f59e0b" if v >= 35 else "#22c55e" for v in vals],
                text=vals, textposition="outside"))
            fig.update_xaxes(range=[0, 115])
            fig.update_yaxes(autorange="reversed")
            st.plotly_chart(_style(fig, 260), key="exec_comp")
        with c2:
            st.markdown("##### 🎯 Decisions and Actions for Management")
            for r in [r for r in a["recommendations"] if r["priority"] in ("Critical", "High")][:5] \
                    or a["recommendations"][:3]:
                c = SEV_COLOR[r["priority"]]
                _card(f'{_pill(r["priority"], c)} &nbsp;<b>{r["title"]}</b><br>'
                      f'<span style="color:#94A3B8">Owner: {r["owner"]} · within {r["due_hours"]} h · '
                      f'from {", ".join(r["agents"])}</span>', c)
        st.caption("Sensor, PPE, inspection, incident and claim records are simulated; money figures are estimates.")

    # ------------------------------------------------------------ portfolio
    with sub[1]:
        rows = []
        conn = get_connection()
        projects = [dict(r) for r in conn.execute("SELECT project_id, project_name, location FROM projects "
                                                 "ORDER BY project_id")]
        conn.close()
        for p in projects:
            engine.ensure(p["project_id"])
            s = engine.get_summary(p["project_id"])
            if s["has_data"]:
                w = WorkflowManager().stats(p["project_id"])
                rows.append(dict(Project=p["project_name"], City=p["location"], Risk=s["score"], Band=s["band"],
                                 Trend=s["trend"], Compliance=s["compliance"]["score"],
                                 Exposure=inr_short(s["insurance"]["exposure"]),
                                 Hotspot=s["predictions"][0]["zone"] if s["predictions"] else "-",
                                 OpenActions=w["open"] + w["in_progress"], pid=p["project_id"]))
        rows.sort(key=lambda r: -r["Risk"])
        st.markdown("##### 🏗️ Projects Ranked by Risk")
        fig = go.Figure(go.Bar(
            y=[r["Project"] for r in rows], x=[r["Risk"] for r in rows], orientation="h",
            marker_color=[BAND_COLOR[r["Band"]] for r in rows], text=[f'{r["Risk"]} · {r["Band"]}' for r in rows],
            textposition="outside"))
        fig.update_xaxes(range=[0, 115], title="Project risk score")
        fig.update_yaxes(autorange="reversed")
        st.plotly_chart(_style(fig, 80 + 70 * len(rows)), key="exec_portfolio")
        st.dataframe(pd.DataFrame(rows).drop(columns=["pid"]), hide_index=True)
        st.caption("The project selected in the sidebar is the one shown in the other tabs.")

    # -------------------------------------------------------------- reports
    with sub[2]:
        st.markdown("##### 📑 Reporting Agent")
        st.caption("Reports are also generated and saved automatically every time the pipeline runs "
                   "(daily report and executive summary). Build any of them on demand here.")
        proj = _project(pid)
        cols = st.columns(len(KINDS))
        for col_, (kind, label) in zip(cols, KINDS.items()):
            with col_:
                st.markdown(f"**{label}**")
                st.caption(REPORT_HELP[kind])
                slot = f"report_{kind}_{pid}"
                if st.button("Generate", key=f"gen_{kind}_{pid}"):
                    doc = ReportingAgent().build(pid, kind)
                    data = reports.to_pdf(doc)
                    st.session_state[slot] = (data if data else reports.to_text(doc).encode("utf-8"),
                                              "PDF" if data else "TXT", doc["title"], doc.get("headline", ""))
                if slot in st.session_state:
                    data, fmt, title, headline = st.session_state[slot]
                    st.download_button(f"⬇ Download ({fmt})", data, key=f"dl_{kind}_{pid}",
                                       file_name=f"{kind}_report_project_{pid}.{fmt.lower()}",
                                       mime="application/pdf" if fmt == "PDF" else "text/plain",
                                       on_click=reports.log_report,
                                       args=(pid, label, title, fmt, headline, None, "Reporting Agent"))
        conn = get_connection()
        audit_rows = [dict(r) for r in conn.execute(
            "SELECT logged_at, actor, action, details FROM audit_log WHERE project_id = ? ORDER BY log_id", (pid,))]
        conn.close()
        st.download_button("⬇ Export the full audit log for this project (CSV)",
                           pd.DataFrame(audit_rows).to_csv(index=False).encode("utf-8"),
                           file_name=f"audit_log_project_{pid}.csv", mime="text/csv", key=f"audit_csv_{pid}",
                           on_click=audit.log, args=("Audit log exported", f"{len(audit_rows)} entries as CSV", pid,
                                                      "Reporting Agent"))
        st.markdown("##### Report history")
        conn = get_connection()
        hist = [dict(r) for r in conn.execute(
            "SELECT generated_at, report_type, title, format, summary, file_path FROM reports "
            "WHERE project_id = ? ORDER BY report_id DESC LIMIT 25", (pid,))]
        conn.close()
        if hist:
            st.dataframe(pd.DataFrame([{
                "Generated": h["generated_at"], "Type": h["report_type"], "Format": h["format"],
                "Summary": h["summary"] or "", "Saved copy": (h["file_path"] or "").replace("\\", "/").split("/")[-1]
                or "download only"} for h in hist]), hide_index=True)
        else:
            st.info("No reports yet. Run the pipeline or generate one above.")

    # ------------------------------------------------------------- pipeline
    with sub[3]:
        _render_pipeline()


def _render_pipeline():
    st.markdown("##### 🚀 Agent Orchestration")
    st.caption("The Orchestrator runs the agents in dependency order. Start it from the sidebar: "
               "**Run all agents**. If a stage fails it is retried once, and stages that depend on it are skipped.")
    runs = Orchestrator.history(10)
    last = runs[0] if runs else None
    by_name = {s["stage"]: s for s in last["steps"]} if last else {}
    boxes = []
    for i, (name, deps, desc) in enumerate(STAGES):
        s = by_name.get(name)
        status = s["status"] if s else "not run"
        color = STEP_COLOR.get(status, "#475569")
        detail = (s["detail"] if s else "") or desc
        needs = ("needs " + ", ".join(deps)) if deps else "starts first"
        boxes.append(
            f'<div style="flex:1 1 150px;min-width:150px;background:#111A2E;border:1px solid {color};'
            f'border-top:4px solid {color};border-radius:10px;padding:10px 12px">'
            f'<div style="font-size:.7rem;color:#94A3B8">STAGE {i + 1} · {status.upper()}'
            f'{" · " + str(s["seconds"]) + "s" if s else ""}</div>'
            f'<div style="font-weight:700;margin:2px 0">{name}</div>'
            f'<div style="font-size:.78rem;color:#CBD5E1">{detail}</div>'
            f'<div style="font-size:.7rem;color:#64748B;margin-top:4px">{needs}</div></div>')
    st.markdown('<div style="display:flex;gap:10px;flex-wrap:wrap">' + "".join(boxes) + "</div>",
                unsafe_allow_html=True)
    if last:
        st.caption(f"Last run: #{last['run_id']} at {last['started_at']} · {last['status']} · "
                   f"triggered by {last['triggered_by']}")
        st.markdown("##### Run history")
        st.dataframe(pd.DataFrame([{
            "Run": r["run_id"], "Started": r["started_at"], "Result": r["status"], "By": r["triggered_by"],
            "Stages ok": f"{sum(1 for s in r['steps'] if s['status'] == 'ok')}/{len(r['steps'])}"}
            for r in runs]), hide_index=True)
    else:
        st.info("The pipeline has not been run yet. Click **Run all agents** in the sidebar.")


# =============================================================================
# Risk Intelligence Engine
# =============================================================================
def render_intelligence(pid):
    a = _load(pid)
    st.markdown("#### 🧠 Construction Risk Intelligence Engine")
    if not a["has_data"]:
        st.warning("No data yet. In the terminal run:  python seed_data.py")
        return
    high = [p for p in a["predictions"] if p["band"] in ("High", "Very high")]
    k = st.columns(5)
    k[0].markdown(_kpi("Project Risk Score", f"{a['score']}/100", a["band"], BAND_COLOR[a["band"]]),
                  unsafe_allow_html=True)
    k[1].markdown(_kpi("Converging Zones", len(a["converging"]), "flagged by 3+ agents", "#ef4444"),
                  unsafe_allow_html=True)
    k[2].markdown(_kpi("High-Likelihood Zones", len(high), "incident likely in 7 days", "#f97316"),
                  unsafe_allow_html=True)
    k[3].markdown(_kpi("Recurring Patterns", len(a["patterns"]), "found in the data", "#a855f7"),
                  unsafe_allow_html=True)
    k[4].markdown(_kpi("Recommendations", len(a["recommendations"]), "prioritised actions", "#38bdf8"),
                  unsafe_allow_html=True)
    st.write("")
    sub = st.tabs(["Consolidated View", "Incident Prediction", "Recurring Patterns", "Recommendations"])

    with sub[0]:
        st.markdown("##### 🧩 Every Agent's View of Every Zone")
        zs = a["zones"]
        cols = ["site", "safety", "compliance", "incidents"]
        z = [[zz["components"][c] for c in cols] + [zz["score"]] for zz in zs]
        fig = go.Figure(go.Heatmap(
            z=z, x=[AGENT_OF[c].replace(" Agent", "") for c in cols] + ["Overall"], y=[zz["zone"] for zz in zs],
            text=z, texttemplate="%{text}", textfont=dict(size=14, color="white"),
            colorscale=[[0, "#15803d"], [0.3, "#65a30d"], [0.5, "#f59e0b"], [0.75, "#f97316"], [1, "#dc2626"]],
            zmin=0, zmax=100, showscale=False, xgap=4, ygap=4,
            hovertemplate="%{y} · %{x}: %{z}<extra></extra>"))
        fig.update_yaxes(autorange="reversed")
        fig.update_xaxes(side="top")
        st.plotly_chart(_style(fig, 120 + 42 * len(zs)), key="intel_zone_matrix")
        st.caption("Each cell is that agent's risk score for the zone (0-100). A zone flagged by several agents "
                   "at once is a convergence: the strongest signal that something is really wrong there.")
        for zz in [z_ for z_ in zs if len(z_["flags"]) >= 2][:4]:
            c = "#ef4444" if len(zz["flags"]) >= 3 else "#f59e0b"
            badge = _pill("%d agents agree" % len(zz["flags"]), c)
            _card(f'{badge} &nbsp;<b>{zz["zone"]}</b> '
                  f'(overall {zz["score"]}) is flagged by {", ".join(zz["agents"])}.', c)
        st.markdown(f"**How the score is built:** " + " + ".join(
            f"{int(WEIGHTS[k] * 100)}% {LABELS[k].lower()}" for k in WEIGHTS) +
            f", plus up to 10 points for convergence (now +{a['convergence_bonus']}).")

    with sub[1]:
        st.markdown("##### 🔮 Where Is the Next Incident Most Likely?")
        preds = sorted(a["predictions"], key=lambda p: p["likelihood"])
        fig = go.Figure(go.Bar(
            x=[p["likelihood"] for p in preds], y=[p["zone"] for p in preds], orientation="h",
            marker_color=[LIKELIHOOD_COLOR[p["band"]] for p in preds],
            text=[f'{p["likelihood"]} · {p["band"]}' for p in preds], textposition="outside"))
        fig.update_xaxes(range=[0, 115], title="Incident likelihood index (next 7 days)")
        st.plotly_chart(_style(fig, 330), key="intel_pred")
        for p in sorted(a["predictions"], key=lambda p: -p["likelihood"])[:4]:
            c = LIKELIHOOD_COLOR[p["band"]]
            why = "".join(f"<li>{d}</li>" for d in p["drivers"])
            _card(f'{_pill(p["band"] + " · " + str(p["likelihood"]), c)} &nbsp;<b>{p["zone"]}</b> · most likely: '
                  f'{p["predicted_type"]}<ul style="margin:6px 0 0 18px">{why}</ul>', c)
        st.caption("A transparent early-warning index, not a trained model: the zone's consolidated score plus "
                   "points for a worsening trend, past serious incidents, lapsed inspections and open alerts. "
                   "Every number has a reason you can read above.")

    with sub[2]:
        st.markdown("##### 🔁 Recurring Risk Patterns")
        if not a["patterns"]:
            st.info("No recurring patterns found yet.")
        for p in a["patterns"]:
            c = SEV_COLOR[p["severity"]]
            _card(f'{_pill(p["kind"], c)} &nbsp;<b>{p["title"]}</b><br>'
                  f'<span style="color:#94A3B8">{p["detail"]}</span>', c)
        st.caption("Patterns are things that keep happening, which usually means a root cause rather than bad luck.")

    with sub[3]:
        st.markdown("##### ✅ Operational Recommendations")
        st.caption("Prioritised across all agents, each with an owner and a deadline. "
                   "High and Critical items become mitigation workflows automatically (Workflows tab).")
        for r in a["recommendations"]:
            c = SEV_COLOR[r["priority"]]
            _card(f'{_pill(r["priority"], c)} &nbsp;<b>{r["title"]}</b><br>{r["text"]}<br>'
                  f'<span style="color:#94A3B8">Owner: {r["owner"]} · within {r["due_hours"]} h · '
                  f'from {", ".join(r["agents"])}</span>', c)


# =============================================================================
# Notification and Workflow module
# =============================================================================
def render_workflows(pid):
    wm, notifier = WorkflowManager(), Notifier()
    init_db()
    engine.ensure(pid)
    st.markdown("#### 🔔 Notifications and Risk Mitigation Workflows")
    if "wf_flash" in st.session_state:
        st.success(st.session_state.pop("wf_flash"))
    stats = wm.stats(pid)
    k = st.columns(5)
    k[0].markdown(_kpi("Open", stats["open"], "not started", "#f59e0b"), unsafe_allow_html=True)
    k[1].markdown(_kpi("In Progress", stats["in_progress"], "being worked on", "#38bdf8"), unsafe_allow_html=True)
    k[2].markdown(_kpi("Completed", stats["done"], "all steps done", "#22c55e"), unsafe_allow_html=True)
    k[3].markdown(_kpi("Past Deadline", stats["overdue"], "need escalation", "#ef4444"), unsafe_allow_html=True)
    k[4].markdown(_kpi("Escalated", stats["escalated"], "moved up the chain", "#a855f7"), unsafe_allow_html=True)
    st.write("")
    sub = st.tabs(["Mitigation Workflows", "Alert Outbox", "Channels"])

    with sub[0]:
        b1, b2, _ = st.columns([2, 3, 4])
        if b1.button("🔄 Check deadlines", key=f"chk_{pid}"):
            n = len(wm.escalate_overdue(pid))
            st.session_state["wf_flash"] = f"{n} workflow(s) escalated." if n else "No deadlines missed."
            st.rerun()
        if b2.button("⏩ Simulate 24 h passing (demo)", key=f"demo_{pid}"):
            n = len(wm.advance_demo_clock(24, pid))
            st.session_state["wf_flash"] = f"Demo: 24 hours passed. {n} workflow(s) missed their deadline and were escalated."
            st.rerun()
        show_done = st.checkbox("Show completed workflows", value=False, key=f"showdone_{pid}")
        ws = wm.workflows(pid, include_done=show_done)
        if not ws:
            st.info("No workflows yet. Click **Run all agents** in the sidebar.")
        for w in ws:
            c = SEV_COLOR.get(w["priority"], "#94a3b8")
            lvl_text = "Escalated L%d to %s" % (w["escalation_level"], w["handler"])
            level = f' &nbsp;{_pill(lvl_text, "#a855f7")}' if w["escalation_level"] else ""
            late = f' &nbsp;{_pill("Past deadline", "#ef4444")}' if w["overdue"] else ""
            done_steps = sum(1 for s in w["steps"] if s["done"])
            steps = "".join(f'<li>{"✅" if s["done"] else "⬜"} {s["step"]}</li>' for s in w["steps"])
            _card(f'{_pill(w["priority"], c)} &nbsp;<b>#{w["workflow_id"]} {w["title"]}</b>{level}{late}<br>'
                  f'<span style="color:#94A3B8">With: {w["handler"]} · due {w["due_at"][:16]} · '
                  f'{w["status"]} · {done_steps}/{len(w["steps"])} steps</span>'
                  f'<div style="background:#1F2A44;border-radius:6px;height:6px;margin:8px 0">'
                  f'<div style="width:{w["progress"]}%;background:{c};height:6px;border-radius:6px"></div></div>'
                  f'<ul style="margin:0 0 0 18px;list-style:none;padding-left:0">{steps}</ul>', c)
            if w["status"] != "Done" and st.button("✅ Complete next step", key=f"step_{w['workflow_id']}"):
                wm.complete_step(w["workflow_id"])
                st.session_state["wf_flash"] = f"Step recorded for workflow #{w['workflow_id']} and logged in the audit log."
                st.rerun()

    with sub[1]:
        rows = notifier.outbox(pid)
        st.markdown("##### 📤 Alert Outbox")
        st.caption("Every alert is stored here with its delivery status. In-app messages are delivered here; "
                   "Slack, Teams and Email go out for real when configured; SMS is always simulated.")
        if not rows:
            st.info("No alerts yet.")
        else:
            pick = st.multiselect("Channel", CHANNELS, default=CHANNELS, key=f"ch_{pid}")
            df = pd.DataFrame([{"Time": r["created_at"], "Channel": r["channel"], "To": r["recipient"] or "-",
                                "Severity": r["severity"], "Subject": r["subject"],
                                "Status": STATUS_ICON.get(r["status"], r["status"]), "Detail": r["detail"]}
                               for r in rows if r["channel"] in pick])
            st.dataframe(df, hide_index=True)

    with sub[2]:
        st.markdown("##### 📡 Channels")
        status = notifier.channel_status()
        st.dataframe(pd.DataFrame([{"Channel": ch, "State": ("🟢 " if s == "Live" else "🧪 ") + s, "Note": note}
                                   for ch, (s, note) in status.items()]), hide_index=True)
        c1, c2 = st.columns([2, 2])
        ch = c1.selectbox("Send a test alert on", [c for c in CHANNELS if c != "In-app"], key=f"testch_{pid}")
        if c2.button("📨 Send test alert", key=f"test_{pid}"):
            res, detail = notifier.send_test(ch)
            st.session_state["wf_flash"] = f"Test alert on {ch}: {res} ({detail})."
            st.rerun()
        with st.expander("How to switch on real Slack, Teams or Email alerts (free)"):
            st.markdown(
                "Add lines like these to your `.env` file, save, and restart the app:\n"
                "```\nSLACK_WEBHOOK_URL=your-slack-incoming-webhook-address\n"
                "TEAMS_WEBHOOK_URL=your-teams-webhook-address\n"
                "SMTP_USER=your.address@gmail.com\nSMTP_PASSWORD=your-gmail-app-password\n"
                "ALERT_EMAIL_TO=who.should.get.alerts@example.com\n```\n"
                "For Gmail use an *app password* (Google Account → Security → 2-Step Verification → App passwords), "
                "never your normal password. Never share or screenshot these lines.")
