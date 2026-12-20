"""
BuildSure AI - Safety Analytics (Milestone 2)
Draws the safety tabs inside the main BuildSure dashboard (app.py):
PPE compliance, accident-prone zones, worker safety analytics, alerts and
recommendations. It reuses the look of the Milestone 1 dashboard.
"""

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import ppe_photo
from database import get_connection
from safety_agent import HIGH_RISK_SCORE, SafetyAgent, risk_label

SITE_GRID = [
    ["Tower A", "Tower B", "Rooftop", "Crane Zone"],
    ["Foundation", "Basement", "Electrical Room", "Material Yard"],
]
SEV_COLOR = {"Critical": "#ef4444", "High": "#f97316", "Medium": "#facc15", "Low": "#22c55e"}
RISK_COLOR = {"Low": "#22c55e", "Moderate": "#f59e0b", "High": "#f97316", "Critical": "#ef4444"}


def _style(fig, height=320):
    fig.update_layout(height=height, margin=dict(l=10, r=10, t=40, b=10),
                      paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                      font=dict(color="#E5E7EB"))
    return fig


def _kpi(label, value, sub, color="#E5E7EB"):
    return (f'<div class="kpi"><div class="label">{label}</div>'
            f'<div class="value" style="color:{color}">{value}</div>'
            f'<div class="sub">{sub}</div></div>')


def _pill(text, color):
    return (f'<span style="background:{color}22;color:{color};border:1px solid {color}66;'
            f'padding:2px 10px;border-radius:999px;font-size:.75rem;font-weight:600">{text}</span>')


def _compliance_color(pct):
    return "#22c55e" if pct >= 90 else "#f59e0b" if pct >= 80 else "#ef4444"


def get_summary(project_id):
    """Run the agent's first pass if it has never run for this project, then summarise."""
    agent = SafetyAgent()
    s = agent.get_summary(project_id)
    if s["has_data"] and not s["alerts"]:
        agent.run(project_id)
        s = agent.get_summary(project_id)
    return s


def render_analytics(project_id):
    """The 'Safety Analytics' tab: overview, worker analytics and alerts."""
    s = get_summary(project_id)
    st.markdown("#### 🦺 Safety Analytics")
    if not s["has_data"]:
        st.warning("No safety data yet. In the terminal run:  python seed_data.py")
        return

    comp = s["compliance"]
    day = s["compliance_24h"]
    k1, k2, k3, k4, k5 = st.columns(5)
    k1.markdown(_kpi("PPE Compliance", f"{comp}%", "all scans this week", _compliance_color(comp)),
                unsafe_allow_html=True)
    k2.markdown(_kpi("Last 24 Hours", f"{day}%" if day is not None else "-", "latest PPE scans",
                     _compliance_color(day) if day is not None else "#94A3B8"), unsafe_allow_html=True)
    k3.markdown(_kpi("PPE Violations", s["violations"], "missing items found", "#f59e0b"),
                unsafe_allow_html=True)
    k4.markdown(_kpi("Open Alerts", s["open_alerts"], "raised by the Safety Agent", "#ef4444"),
                unsafe_allow_html=True)
    k5.markdown(_kpi("Accident-Prone Zones", len(s["accident_zones"]), f"zone score ≥ {HIGH_RISK_SCORE}",
                     "#a855f7"), unsafe_allow_html=True)
    st.write("")

    sub = st.tabs(["Overview", "Worker Analytics", "Alerts"])

    # ---------------------------------------------------------------- overview
    with sub[0]:
        left, right = st.columns([3, 2])
        with left:
            st.markdown("##### 🗺️ Zone Safety Map")
            score = {z["zone"]: z["score"] for z in s["zones"]}
            z = [[score.get(zn, 0) for zn in row] for row in SITE_GRID]
            text = [[f"{zn}<br><b>{score.get(zn, 0)}</b>" for zn in row] for row in SITE_GRID]
            fig = go.Figure(go.Heatmap(
                z=z, text=text, texttemplate="%{text}", textfont=dict(size=15, color="white"),
                colorscale=[[0, "#15803d"], [0.3, "#65a30d"], [0.5, "#f59e0b"],
                            [0.75, "#f97316"], [1, "#dc2626"]],
                zmin=0, zmax=100, showscale=False, xgap=6, ygap=6, hovertemplate="%{text}<extra></extra>"))
            fig.update_xaxes(visible=False)
            fig.update_yaxes(visible=False, autorange="reversed")
            st.plotly_chart(_style(fig, 330), key="safety_map")
            st.caption("Each tile is a site zone, coloured by its safety risk score (0-100) from PPE "
                       "misses and unsafe behaviour.")
        with right:
            gauge = go.Figure(go.Indicator(
                mode="gauge+number", value=comp, domain={"x": [0, 1], "y": [0, 1]},
                title={"text": "PPE Compliance (%)"},
                gauge={"axis": {"range": [0, 100]}, "bar": {"color": _compliance_color(comp)},
                       "bgcolor": "rgba(0,0,0,0)",
                       "steps": [{"range": [0, 80], "color": "#7f1d1d"},
                                 {"range": [80, 90], "color": "#713f12"},
                                 {"range": [90, 100], "color": "#14532d"}]}))
            st.plotly_chart(_style(gauge, 250), key="safety_gauge")
            if s["accident_zones"]:
                st.error("Accident-prone zones: " + ", ".join(s["accident_zones"]))
            else:
                st.success("No accident-prone zones right now.")

        st.divider()
        c1, c2 = st.columns(2)
        with c1:
            st.markdown("##### 📈 Daily PPE Compliance")
            days = [d for d, _ in s["trend"]]
            vals = [v for _, v in s["trend"]]
            fig = go.Figure(go.Scatter(x=days, y=vals, mode="lines+markers",
                                       line=dict(color="#38bdf8", width=2), marker=dict(size=7)))
            fig.add_hline(y=85, line_dash="dash", line_color="#ef4444", annotation_text="target 85%")
            fig.update_yaxes(range=[max(0, min(vals) - 10), 100], title="Compliance %")
            st.plotly_chart(_style(fig, 320), key="safety_trend")
        with c2:
            st.markdown("##### 🪖 Most Often Missing PPE")
            names = list(s["missing_by_item"].keys())
            counts = list(s["missing_by_item"].values())
            fig = go.Figure(go.Bar(x=names, y=counts, marker_color="#f97316", text=counts,
                                   textposition="outside"))
            fig.update_yaxes(title="Times missing")
            st.plotly_chart(_style(fig, 320), key="safety_missing")

        st.markdown("##### 🤖 Safety Recommendations")
        st.caption("Top priorities for the safety officer.")
        for prio, text in s["recommendations"]:
            color = SEV_COLOR.get(prio, "#94a3b8")
            st.markdown(f'<div class="rec" style="border-left:4px solid {color}">'
                        f'{_pill(prio, color)} &nbsp;{text}</div>', unsafe_allow_html=True)

    # --------------------------------------------------------- worker analytics
    with sub[1]:
        st.markdown("##### 👷 Worker Risk Leaderboard")
        st.caption("Score 0-100 from missed PPE and unsafe behaviour. Higher = riskier.")
        if s["workers_ranked"]:
            df = pd.DataFrame(s["workers_ranked"])
            df["Risk level"] = df["score"].apply(risk_label)
            df = df.rename(columns={"worker_id": "Worker", "role": "Role", "violations": "PPE items missed",
                                    "behaviors": "Unsafe behaviours", "score": "Risk score",
                                    "most_missed": "Most missed"})
            st.dataframe(df[["Worker", "Role", "Risk score", "Risk level", "PPE items missed",
                             "Unsafe behaviours", "Most missed"]], hide_index=True)
        if s["repeat_violators"]:
            st.warning("Repeat violators: " + ", ".join(w["worker_id"] for w in s["repeat_violators"]))

        c1, c2 = st.columns(2)
        with c1:
            st.markdown("##### ⚠️ Unsafe Behaviours This Week")
            beh = list(s["behaviors_by_type"].items())[::-1]
            fig = go.Figure(go.Bar(x=[b[1] for b in beh], y=[b[0] for b in beh], orientation="h",
                                   marker_color="#a855f7", text=[b[1] for b in beh],
                                   textposition="outside"))
            st.plotly_chart(_style(fig, 340), key="safety_behaviours")
        with c2:
            st.markdown("##### 🚩 Zone Detail")
            zdf = pd.DataFrame(s["zones"]).rename(columns={
                "zone": "Zone", "checks": "Scans", "compliance": "Compliance %",
                "behaviors": "Unsafe behaviours", "score": "Risk score"})
            st.dataframe(zdf, hide_index=True)

    # ------------------------------------------------------------------ alerts
    with sub[2]:
        st.markdown("##### 🚨 Safety Alerts")
        sev = s["alert_severity"]
        st.caption("Open alerts: " + ("  |  ".join(f"{k} {v}" for k, v in sev.items()) or "none"))
        for a in s["alerts"][:40]:
            color = SEV_COLOR.get(a["severity"], "#94a3b8")
            st.markdown(
                f'<div class="rec" style="border-left:4px solid {color}">{_pill(a["severity"], color)} '
                f'&nbsp;<b>{a["alert_type"]}</b> '
                f'<span style="color:#94A3B8">({a["zone"] or "-"} · {a["created_at"]})</span><br>'
                f'{a["message"]}</div>', unsafe_allow_html=True)
        if len(s["alerts"]) > 40:
            st.caption(f"Showing the newest 40 of {len(s['alerts'])} alerts.")


def render_ppe(project_id, zones):
    """The 'PPE Photo Check' tab."""
    conn = get_connection()
    workers = [r["worker_id"] for r in conn.execute(
        "SELECT worker_id FROM workers WHERE project_id = ? ORDER BY worker_id", (project_id,))]
    conn.close()
    ppe_photo.render(project_id, zones, workers)