"""
BuildSure AI - Compliance Dashboard (Milestone 3)
The Compliance tab of the main dashboard: score, violations, inspection
tracker and the compliance report (PDF and CSV).
"""

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import reports
from compliance_agent import DISCLAIMER, ComplianceAgent
from database import get_connection
from safety_dashboard import SEV_COLOR, SITE_GRID, _kpi, _pill, _style

STATUS_COLOR = {"Compliant": "#22c55e", "At risk": "#f59e0b", "Non-compliant": "#ef4444"}
BAND_COLOR = {"Compliant": "#22c55e", "Needs attention": "#f59e0b", "Non-compliant": "#f97316",
              "Critical": "#ef4444"}
INSP_ICON = {"Overdue": "🔴 Overdue", "Due soon": "🟠 Due soon", "On track": "🟢 On track"}


def _project(pid):
    conn = get_connection()
    row = conn.execute("SELECT * FROM projects WHERE project_id = ?", (pid,)).fetchone()
    conn.close()
    return row


def render(pid):
    agent = ComplianceAgent()
    agent.ensure(pid)
    s = agent.get_summary(pid)
    st.markdown("#### 📜 Compliance Monitoring")
    if "compliance_flash" in st.session_state:
        st.success(st.session_state.pop("compliance_flash"))
    if not s["has_data"]:
        st.warning("No compliance data yet. In the terminal run:  python seed_data.py")
        return

    c = s["counts"]
    color = BAND_COLOR[s["band"]]
    k = st.columns(5)
    k[0].markdown(_kpi("Compliance Score", f"{s['score']}/100", s["band"], color), unsafe_allow_html=True)
    k[1].markdown(_kpi("Compliant Checks", c["Compliant"], f"of {s['total']} rule checks", "#22c55e"),
                  unsafe_allow_html=True)
    k[2].markdown(_kpi("Violations", c["Non-compliant"], "policy violations now", "#ef4444"),
                  unsafe_allow_html=True)
    k[3].markdown(_kpi("At Risk", c["At risk"], "broke a rule earlier today", "#f59e0b"),
                  unsafe_allow_html=True)
    k[4].markdown(_kpi("Overdue Inspections", s["overdue"], "required inspections", "#a855f7"),
                  unsafe_allow_html=True)
    st.write("")

    sub = st.tabs(["Overview", "Violations", "Inspections", "Compliance Report"])

    # ---------------------------------------------------------------- overview
    with sub[0]:
        left, right = st.columns([3, 2])
        with left:
            st.markdown("##### 🗺️ Violations by Zone")
            zv = s["zone_violations"]
            z = [[zv.get(zn, 0) for zn in row] for row in SITE_GRID]
            text = [[f"{zn}<br><b>{zv.get(zn, 0)}</b>" for zn in row] for row in SITE_GRID]
            fig = go.Figure(go.Heatmap(
                z=z, text=text, texttemplate="%{text}", textfont=dict(size=15, color="white"),
                colorscale=[[0, "#15803d"], [0.25, "#65a30d"], [0.5, "#f59e0b"], [0.75, "#f97316"],
                            [1, "#dc2626"]],
                zmin=0, zmax=max(4, max(zv.values(), default=0)), showscale=False, xgap=6, ygap=6,
                hovertemplate="%{text} violations<extra></extra>"))
            fig.update_xaxes(visible=False)
            fig.update_yaxes(visible=False, autorange="reversed")
            st.plotly_chart(_style(fig, 330), key="comp_map")
            st.caption("Each tile shows how many rules are broken in that zone right now.")
        with right:
            st.markdown("##### 📊 Checks by Category")
            cats = sorted(s["by_category"])
            fig = go.Figure()
            for status in ("Compliant", "At risk", "Non-compliant"):
                fig.add_trace(go.Bar(y=cats, x=[s["by_category"][c_][status] for c_ in cats],
                                     name=status, orientation="h", marker_color=STATUS_COLOR[status]))
            fig.update_layout(barmode="stack", legend=dict(orientation="h", y=-0.15))
            fig.update_yaxes(autorange="reversed")
            st.plotly_chart(_style(fig, 330), key="comp_cats")

        st.markdown("##### 🤖 Compliance Recommendations")
        for prio, text in s["recommendations"]:
            col = SEV_COLOR.get(prio, "#94a3b8")
            st.markdown(f'<div class="rec" style="border-left:4px solid {col}">'
                        f'{_pill(prio, col)} &nbsp;{text}</div>', unsafe_allow_html=True)
        st.caption(DISCLAIMER)

    # -------------------------------------------------------------- violations
    with sub[1]:
        st.markdown("##### 🚨 Policy Violations")
        if not s["violations"]:
            st.success("No policy violations right now.")
        for v in s["violations"][:40]:
            col = SEV_COLOR.get(v["severity"], "#94a3b8")
            st.markdown(
                f'<div class="rec" style="border-left:4px solid {col}">{_pill(v["severity"], col)} '
                f'&nbsp;<b>{v["title"]}</b> <span style="color:#94A3B8">({v["zone"]} · {v["rule_id"]})</span><br>'
                f'{v["finding"]}</div>', unsafe_allow_html=True)
        if s["at_risk"]:
            st.markdown("##### ⚠️ At Risk")
            df = pd.DataFrame([{"Rule": a["title"], "Zone": a["zone"], "Finding": a["finding"]}
                               for a in s["at_risk"]])
            st.dataframe(df, hide_index=True)

    # ------------------------------------------------------------- inspections
    with sub[2]:
        st.markdown("##### 🔍 Inspection Tracker")
        st.caption("Required inspections and when each is due. Record an inspection when it is done and "
                   "the agent re-checks the project.")
        df = pd.DataFrame([{"Status": INSP_ICON[i["status"]], "Inspection": i["type"], "Zone": i["zone"],
                            "Every (days)": i["interval"], "Last done": i["last"][:10],
                            "Due": i["due"][:10], "Inspector": i["inspector"]} for i in s["inspections"]])
        st.dataframe(df, hide_index=True)
        todo = [i for i in s["inspections"] if i["status"] != "On track"]
        if todo:
            labels = {i["id"]: f"{i['type']} - {i['zone']} ({i['status']})" for i in todo}
            pick = st.selectbox("Record an inspection as done", list(labels), format_func=labels.get,
                                key="insp_pick")
            if st.button("✅ Mark inspected now"):
                agent.mark_inspected(pid, pick)
                st.session_state["compliance_flash"] = (
                    f"Inspection recorded: {labels[pick].split(' (')[0]}. Compliance re-checked and logged.")
                st.rerun()
        else:
            st.success("All required inspections are on track.")

    # ------------------------------------------------------------------ report
    with sub[3]:
        proj = _project(pid)
        doc = reports.compliance_document(proj, s)
        st.markdown("##### 📄 Compliance Report")
        st.caption("Audit-ready summary for the project: score, violations, inspection tracker and actions.")
        st.markdown(f"**{proj['project_name']}**: score **{s['score']}/100** ({s['band']}), "
                    f"{c['Non-compliant']} violations, {c['At risk']} at risk, {s['overdue']} overdue inspections.")
        summary = f"score {s['score']}/100, {c['Non-compliant']} violations"
        left, right = st.columns(2)
        pdf = reports.to_pdf(doc)
        if pdf:
            left.download_button("⬇ Download compliance report (PDF)", pdf,
                                 file_name=f"compliance_report_project_{pid}.pdf", mime="application/pdf",
                                 on_click=reports.log_report,
                                 args=(pid, "Compliance report", doc["title"], "PDF", summary))
        else:
            left.download_button("⬇ Download compliance report (text)", reports.to_text(doc).encode("utf-8"),
                                 file_name=f"compliance_report_project_{pid}.txt", mime="text/plain",
                                 on_click=reports.log_report,
                                 args=(pid, "Compliance report", doc["title"], "TXT", summary))
            st.caption("Install fpdf2 (pip install fpdf2) to get the PDF version.")
        df = pd.DataFrame([{"rule": x["rule_id"], "title": x["title"], "zone": x["zone"],
                            "status": x["status"], "severity": x["severity"], "observed": x["observed"],
                            "required": x["limit_text"], "finding": x["finding"], "checked_at": x["checked_at"]}
                           for x in s["checks"]])
        right.download_button("⬇ Download all checks (CSV)", df.to_csv(index=False).encode("utf-8"),
                              file_name=f"compliance_checks_project_{pid}.csv", mime="text/csv",
                              on_click=reports.log_report,
                              args=(pid, "Compliance checks export", "All compliance checks", "CSV", summary))
        with st.expander("Preview the report text"):
            st.text(reports.to_text(doc))
