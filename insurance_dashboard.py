"""
BuildSure AI - Insurance Dashboard (Milestone 3)
The Insurance tab of the main dashboard: insurance risk score, exposure,
incidents, claim risk and claim documentation.
"""

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import reports
from database import get_connection
from insurance_agent import LABELS, SEVERITY_NAMES, WEIGHTS, InsuranceAgent, inr, inr_short
from safety_dashboard import SEV_COLOR, _kpi, _pill, _style

BAND_COLOR = {"Low": "#22c55e", "Moderate": "#f59e0b", "High": "#f97316", "Critical": "#ef4444"}
SEV_NUM_COLOR = {1: "#22c55e", 2: "#a3e635", 3: "#facc15", 4: "#f97316", 5: "#ef4444"}


def _project(pid):
    conn = get_connection()
    row = conn.execute("SELECT * FROM projects WHERE project_id = ?", (pid,)).fetchone()
    conn.close()
    return row


def render(pid):
    agent = InsuranceAgent()
    agent.ensure(pid)
    a = agent.get_summary(pid)
    st.markdown("#### 🛡️ Insurance Risk Assessment")
    if "insurance_flash" in st.session_state:
        st.success(st.session_state.pop("insurance_flash"))
    if not a["incidents"]:
        st.warning("No incident data yet. In the terminal run:  python seed_data.py")
        return

    col = BAND_COLOR[a["band"]]
    k = st.columns(5)
    k[0].markdown(_kpi("Insurance Risk Score", f"{a['score']}/100", f"{a['band']} risk", col),
                  unsafe_allow_html=True)
    k[1].markdown(_kpi("Estimated Exposure", inr_short(a["exposure"]), "open claims + expected losses",
                       "#38bdf8"), unsafe_allow_html=True)
    k[2].markdown(_kpi("Open Claims", a["open_claims"], f"{inr_short(a['open_claims_cost'])} claimed",
                       "#f59e0b"), unsafe_allow_html=True)
    k[3].markdown(_kpi("High-Risk Claims", a["high_claims"], "likely to be disputed", "#ef4444"),
                  unsafe_allow_html=True)
    k[4].markdown(_kpi("Premium Loading", f"+{a['premium_loading']}%", "illustrative, not a quote",
                       "#a855f7"), unsafe_allow_html=True)
    st.write("")

    sub = st.tabs(["Overview", "Incidents", "Claims", "Assessment Report"])

    # ---------------------------------------------------------------- overview
    with sub[0]:
        left, right = st.columns([2, 3])
        with left:
            gauge = go.Figure(go.Indicator(
                mode="gauge+number", value=a["score"], domain={"x": [0, 1], "y": [0, 1]},
                title={"text": f"Insurance Risk · {a['band']}"},
                gauge={"axis": {"range": [0, 100]}, "bar": {"color": col}, "bgcolor": "rgba(0,0,0,0)",
                       "steps": [{"range": [0, 30], "color": "#14532d"}, {"range": [30, 55], "color": "#713f12"},
                                 {"range": [55, 75], "color": "#7c2d12"}, {"range": [75, 100], "color": "#7f1d1d"}]}))
            st.plotly_chart(_style(gauge, 280), key="ins_gauge")
        with right:
            st.markdown("##### What Drives the Score")
            keys = list(WEIGHTS)
            vals = [a["components"][x] for x in keys]
            fig = go.Figure(go.Bar(
                y=[f"{LABELS[x]} ({int(WEIGHTS[x] * 100)}%)" for x in keys], x=vals, orientation="h",
                marker_color=["#ef4444" if v >= 60 else "#f59e0b" if v >= 35 else "#22c55e" for v in vals],
                text=vals, textposition="outside"))
            fig.update_xaxes(range=[0, 110], title="Component score (0-100)")
            fig.update_yaxes(autorange="reversed")
            st.plotly_chart(_style(fig, 280), key="ins_comp")
        st.caption("The score combines four things the other agents already measure. Higher = riskier = "
                   "more expensive to insure.")

        st.markdown("##### 🤖 Insurance Recommendations")
        for prio, text in a["recommendations"]:
            c = SEV_COLOR.get(prio, "#94a3b8")
            st.markdown(f'<div class="rec" style="border-left:4px solid {c}">{_pill(prio, c)} &nbsp;{text}</div>',
                        unsafe_allow_html=True)

    # --------------------------------------------------------------- incidents
    with sub[1]:
        c1, c2 = st.columns(2)
        with c1:
            st.markdown("##### ⚠️ Incidents by Severity")
            names = list(SEVERITY_NAMES.values())
            counts = [a["severity_counts"][n] for n in names]
            fig = go.Figure(go.Bar(x=names, y=counts, marker_color=[SEV_NUM_COLOR[i] for i in SEVERITY_NAMES],
                                   text=counts, textposition="outside"))
            fig.update_yaxes(title="Incidents")
            st.plotly_chart(_style(fig, 300), key="ins_sev")
        with c2:
            st.markdown("##### 🚩 Incident Cost by Zone")
            by_zone = {}
            for i in a["incidents"]:
                by_zone[i["zone"]] = by_zone.get(i["zone"], 0) + (i["estimated_cost"] or 0)
            items = sorted(by_zone.items(), key=lambda kv: kv[1])
            fig = go.Figure(go.Bar(x=[v / 1e5 for _, v in items], y=[z for z, _ in items], orientation="h",
                                   marker_color="#f97316", text=[inr_short(v) for _, v in items],
                                   textposition="outside"))
            fig.update_xaxes(title="Estimated cost (lakh)")
            st.plotly_chart(_style(fig, 300), key="ins_zone")
        st.markdown("##### Incident Log")
        df = pd.DataFrame([{"Date": i["incident_date"][:16], "Incident": i["incident_type"],
                            "Severity": f"{i['severity']} · {SEVERITY_NAMES[i['severity']]}", "Zone": i["zone"],
                            "Injury": "Yes" if i["injured"] else "No", "Worker": i["worker_id"] or "-",
                            "Est. cost": inr(i["estimated_cost"]), "What happened": i["description"]}
                           for i in a["incidents"]])
        st.dataframe(df, hide_index=True)

    # ------------------------------------------------------------------ claims
    with sub[2]:
        st.markdown("##### 📑 Claims and Claim Risk")
        st.caption("Claim risk shows how likely each claim is to be disputed. Prepare the documentation "
                   "pack to close the gaps.")
        proj = _project(pid)
        if not a["claims"]:
            st.info("No claims on record.")
        for cl in sorted(a["claims"], key=lambda x: -x["risk_score"]):
            colr = BAND_COLOR[cl["risk_band"]]
            flags = "".join(f"<li>{f}</li>" for f in cl["flags"]) or "<li>No red flags.</li>"
            badge = _pill("Risk %d · %s" % (cl["risk_score"], cl["risk_band"]), colr)
            st.markdown(
                f'<div class="rec" style="border-left:4px solid {colr}">{badge} '
                f'&nbsp;<b>IC-{cl["case_id"]:04d}</b> {cl["claim_type"]} '
                f'<span style="color:#94A3B8">({cl["status"]} · {inr(cl["estimated_cost"])} · '
                f'documentation: {cl["documentation_status"]})</span><br>'
                f'{cl["incident_type"]} in {cl["zone"]} on {cl["incident_date"][:10]}'
                f'<ul style="margin:6px 0 0 18px">{flags}</ul></div>', unsafe_allow_html=True)
            b1, b2, _ = st.columns([2, 2, 4])
            if b1.button("📝 Prepare documentation", key=f"prep_{cl['case_id']}",
                         disabled=cl["documentation_status"] == "Prepared"):
                agent.mark_documented(pid, cl["case_id"])
                st.session_state["insurance_flash"] = (
                    f"Documentation prepared for IC-{cl['case_id']:04d} and logged in the audit log.")
                st.rerun()
            if cl["documentation_status"] == "Prepared":
                pdoc = reports.claim_document(proj, agent.claim_document(pid, cl["case_id"]))
                pdf = reports.to_pdf(pdoc)
                data, name, mime = (pdf, f"claim_IC-{cl['case_id']:04d}.pdf", "application/pdf") if pdf else \
                    (reports.to_text(pdoc).encode("utf-8"), f"claim_IC-{cl['case_id']:04d}.txt", "text/plain")
                b2.download_button("⬇ Download claim pack", data, file_name=name, mime=mime,
                                   key=f"dl_{cl['case_id']}", on_click=reports.log_report,
                                   args=(pid, "Claim documentation", pdoc["title"], "PDF" if pdf else "TXT",
                                         f"claim risk {cl['risk_score']}"))

    # ------------------------------------------------------------------ report
    with sub[3]:
        proj = _project(pid)
        doc = reports.insurance_document(proj, a)
        st.markdown("##### 📄 Insurance Risk Assessment Report")
        st.markdown(f"**{proj['project_name']}**: insurance risk **{a['score']}/100** ({a['band']}), "
                    f"exposure **{inr_short(a['exposure'])}**, {a['open_claims']} open claims.")
        summary = f"score {a['score']}/100, exposure {inr_short(a['exposure'])}"
        pdf = reports.to_pdf(doc)
        if pdf:
            st.download_button("⬇ Download assessment (PDF)", pdf, file_name=f"insurance_assessment_project_{pid}.pdf",
                               mime="application/pdf", on_click=reports.log_report,
                               args=(pid, "Insurance assessment", doc["title"], "PDF", summary))
        else:
            st.download_button("⬇ Download assessment (text)", reports.to_text(doc).encode("utf-8"),
                               file_name=f"insurance_assessment_project_{pid}.txt", mime="text/plain",
                               on_click=reports.log_report,
                               args=(pid, "Insurance assessment", doc["title"], "TXT", summary))
            st.caption("Install fpdf2 (pip install fpdf2) to get the PDF version.")
        if a["history"]:
            st.markdown("##### Assessment history")
            hist = pd.DataFrame([{"Assessed at": h["assessed_at"], "Score": h["risk_score"],
                                  "Band": h["risk_band"], "Exposure": inr_short(h["exposure_inr"])}
                                 for h in reversed(a["history"])])
            st.dataframe(hist, hide_index=True)
        st.caption("Money figures are simulated estimates in rupees. The premium loading is illustrative, "
                   "not an insurer's quote.")
