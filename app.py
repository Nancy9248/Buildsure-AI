"""
BuildSure AI - Construction Risk Intelligence Dashboard (Milestones 1, 2, 3 and 4)
Run with:  streamlit run app.py
"""

import random
import sqlite3
from datetime import datetime

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import audit
import compliance_dashboard
import executive_dashboard
import insurance_dashboard
import photo_hazards
import safety_dashboard
from database import DB_PATH, get_connection
from seed_data import BASE_BAD_CHANCE, HOTSPOT_BAD_CHANCE, METRICS, PROJECTS
from compliance_agent import ComplianceAgent
from insurance_agent import InsuranceAgent
from orchestrator import Orchestrator
from safety_agent import SafetyAgent
from site_risk_agent import HIGH_RISK_ZONE_SCORE, RULES, SiteRiskAgent, violates

st.set_page_config(page_title="BuildSure AI", page_icon="🏗️", layout="wide")

# ---------------------------------------------------------------------------
# Look and feel
# ---------------------------------------------------------------------------
st.markdown(
    """
<style>
.block-container {padding-top: 4.5rem;}
.kpi {background:#111A2E;border:1px solid #1F2A44;border-radius:14px;padding:16px 18px;}
.kpi .label {color:#94A3B8;font-size:0.78rem;text-transform:uppercase;letter-spacing:.07em;}
.kpi .value {font-size:2.3rem;font-weight:800;line-height:1.25;}
.kpi .sub {color:#94A3B8;font-size:.8rem;}
.live {background:#10241a;border:1px solid #166534;color:#86efac;padding:6px 14px;
       border-radius:999px;font-size:.8rem;white-space:nowrap;}
.dot {display:inline-block;width:8px;height:8px;border-radius:50%;background:#22c55e;
      margin-right:6px;animation:pulse 1.6s infinite;}
@keyframes pulse {0%{opacity:1} 50%{opacity:.25} 100%{opacity:1}}
.rec {background:#111A2E;border:1px solid #1F2A44;border-radius:10px;padding:12px 16px;margin-bottom:10px;}
</style>
""",
    unsafe_allow_html=True,
)

LEVEL_COLORS = {"Low": "#22c55e", "Moderate": "#f59e0b", "High": "#f97316", "Critical": "#ef4444"}
SEVERITY_COLORS = {
    "Low": "#22c55e", "Low-Medium": "#a3e635", "Medium": "#facc15",
    "Medium-High": "#fb923c", "High": "#f97316", "Critical": "#ef4444", "Extreme": "#b91c1c",
}
TYPE_COLORS = {
    "Fall Hazards": "#ef4444", "Equipment Risks": "#f97316",
    "Electrical Hazards": "#3b82f6", "Environmental Risks": "#94a3b8",
    "Worker Safety": "#a855f7",
}
BAND_COLORS = ["#22c55e", "#a3e635", "#facc15", "#fb923c", "#f97316", "#ef4444", "#991b1b"]
SITE_GRID = [
    ["Tower A", "Tower B", "Rooftop", "Crane Zone"],
    ["Foundation", "Basement", "Electrical Room", "Material Yard"],
]
SITE_ZONES = [z for row in SITE_GRID for z in row]
ENV_METRICS = {
    "wind_speed_kmh": "Wind speed (km/h)",
    "heat_index_c": "Heat index (°C)",
    "rainfall_mm_hr": "Rainfall (mm/hr)",
    "dust_pm10": "Dust PM10 (µg/m³)",
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def query(sql, params=()):
    conn = sqlite3.connect(DB_PATH)
    try:
        return pd.read_sql_query(sql, conn, params=params)
    finally:
        conn.close()


def band_index(score):
    """Position of a probability x impact score in the PDF's heat map legend."""
    for i, top in enumerate((4, 6, 9, 12, 16, 20)):
        if score <= top:
            return i
    return 6


def discrete_scale(colors):
    n = len(colors)
    scale = []
    for i, c in enumerate(colors):
        scale.append([i / n, c])
        scale.append([(i + 1) / n, c])
    return scale


def kpi_card(label, value, sub, color="#E5E7EB"):
    return (
        f'<div class="kpi"><div class="label">{label}</div>'
        f'<div class="value" style="color:{color}">{value}</div>'
        f'<div class="sub">{sub}</div></div>'
    )


def bar_html(label, pct, color):
    return (
        '<div style="margin-bottom:14px">'
        '<div style="display:flex;justify-content:space-between;font-size:.9rem;margin-bottom:4px">'
        f'<span>{label}</span><span style="color:{color};font-weight:700">{pct}%</span></div>'
        '<div style="background:#1F2A44;border-radius:6px;height:8px">'
        f'<div style="width:{pct}%;background:{color};height:8px;border-radius:6px"></div>'
        '</div></div>'
    )


def pill(text, color):
    return (
        f'<span style="background:{color}22;color:{color};border:1px solid {color}66;'
        f'padding:2px 10px;border-radius:999px;font-size:.75rem;font-weight:600">{text}</span>'
    )


def style(fig, height=320):
    fig.update_layout(
        height=height,
        margin=dict(l=10, r=10, t=40, b=10),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(color="#E5E7EB"),
    )
    return fig


def simulate_new_round():
    """Add one fresh round of simulated readings (like a new inspection cycle)."""
    hotspot_by_name = {p[0]: p[3] for p in PROJECTS}
    conn = get_connection()
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    rows = []
    for p in conn.execute("SELECT project_id, project_name FROM projects").fetchall():
        hotspot = hotspot_by_name.get(p["project_name"])
        for metric, spec in METRICS.items():
            for zone in spec["zones"]:
                chance = HOTSPOT_BAD_CHANCE if zone == hotspot else BASE_BAD_CHANCE
                value = spec["bad"]() if random.random() < chance else spec["normal"]()
                rows.append((p["project_id"], zone, spec["category"], metric,
                             round(float(value), 1), spec["unit"], ts))
    conn.executemany(
        "INSERT INTO site_observations "
        "(project_id, zone, category, metric, value, unit, recorded_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        rows,
    )
    conn.commit()
    conn.close()


# ---------------------------------------------------------------------------
# Sidebar
# ---------------------------------------------------------------------------
agent = SiteRiskAgent()
safety_agent = SafetyAgent()
compliance_agent = ComplianceAgent()
insurance_agent = InsuranceAgent()
audit.install(agent, photo_hazards)
projects = query("SELECT * FROM projects ORDER BY project_id")
if projects.empty:
    st.error("No data found. Run  python seed_data.py  first.")
    st.stop()

with st.sidebar:
    st.markdown("## 🏗️ BuildSure AI")
    st.caption("Agentic Construction Risk Intelligence Platform")
    names = {int(r.project_id): r.project_name for r in projects.itertuples()}
    pid = st.selectbox("Project", list(names.keys()), format_func=lambda i: names[i])
    st.divider()
    if st.button("🚀 Run all agents", type="primary",
                 help="Runs Site Risk, Safety, Compliance, Insurance, the Risk Intelligence Engine, "
                      "the Reporting Agent and the workflow module in order."):
        with st.spinner("Orchestrator running the agent pipeline..."):
            result = Orchestrator(site_agent=agent).run(triggered_by="Dashboard")
        ok = sum(1 for st_ in result["steps"] if st_["status"] == "ok")
        if result["status"] == "success":
            st.toast(f"All {ok} stages finished in {result['seconds']}s", icon="🚀")
        else:
            st.toast(f"Pipeline finished with problems: {ok}/{len(result['steps'])} stages ok. "
                     f"See Executive > Agent Pipeline.", icon="⚠️")
    st.caption("Or run one agent at a time:")
    if st.button("▶ Run Site Risk Agent"):
        with st.spinner("Agent analysing site readings..."):
            agent.run()
        st.toast("Site Risk Agent finished analysing all projects", icon="✅")
    if st.button("🦺 Run Safety Agent"):
        with st.spinner("Safety Agent checking PPE scans and behaviour..."):
            safety_agent.run()
        st.toast("Safety Agent finished: violations and alerts updated", icon="🦺")
    if st.button("📜 Run Compliance Agent"):
        with st.spinner("Compliance Agent validating rules and inspections..."):
            compliance_agent.run()
        st.toast("Compliance Agent finished: violations and inspections updated", icon="📜")
    if st.button("🛡️ Run Insurance Agent"):
        with st.spinner("Insurance Agent assessing incidents and claims..."):
            insurance_agent.run()
        st.toast("Insurance Agent finished: risk scores and claims updated", icon="🛡️")
    if st.button("📡 Simulate new site readings"):
        with st.spinner("Collecting new readings and re-running the agent..."):
            simulate_new_round()
            agent.run()
        st.toast("New readings analysed - dashboard updated", icon="📡")
    st.divider()
    st.caption("Milestone 1 · Site Risk Agent")
    st.caption("Milestone 2 · Safety Agent")
    st.caption("Milestone 3 · Compliance and Insurance Agents")
    st.caption("Milestone 4 · Reporting Agent, Risk Intelligence Engine, orchestration and workflows")
    st.caption("Sensor, PPE, behaviour, inspection and incident records are simulated; photos are analysed by a vision AI.")
    st.caption("Built by **Tarushi Tapaswy**")

# ---------------------------------------------------------------------------
# Load data for the selected project
# ---------------------------------------------------------------------------
pid = int(pid)
if query("SELECT COUNT(*) AS n FROM site_risks WHERE project_id = ?", (pid,))["n"].iloc[0] == 0:
    agent.run()

proj = projects[projects["project_id"] == pid].iloc[0]
s = agent.get_summary(pid)
risks = query("SELECT * FROM site_risks WHERE project_id = ?", (pid,))
risks["score"] = risks["probability"] * risks["impact"]
open_risks = risks[risks["status"] == "Open"].copy()
latest = query(
    "SELECT MAX(recorded_at) AS t FROM site_observations WHERE project_id = ?", (pid,)
)["t"].iloc[0]

# ---------------------------------------------------------------------------
# Header + KPI cards
# ---------------------------------------------------------------------------
st.markdown(
    '<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:14px">'
    '<div><div style="font-size:1.9rem;font-weight:800;line-height:1.3">⚠️ Construction Risk Intelligence Dashboard</div>'
    f'<div style="color:#94A3B8">{proj.project_name} · {proj.location} · Started {proj.start_date}</div></div>'
    f'<div class="live"><span class="dot"></span>Live Monitoring · last reading {latest}</div></div>',
    unsafe_allow_html=True,
)

level_color = LEVEL_COLORS[s["risk_level"]]
k1, k2, k3, k4 = st.columns(4)
k1.markdown(kpi_card("Active Risks", s["active_risks"], "open in the last 24 hours", "#f59e0b"),
            unsafe_allow_html=True)
k2.markdown(kpi_card("High-Risk Zones", len(s["high_risk_zones"]),
                     f"zone score ≥ {HIGH_RISK_ZONE_SCORE}", "#ef4444"), unsafe_allow_html=True)
k3.markdown(kpi_card("Hazards Detected", s["hazards_detected"], "distinct unsafe conditions", "#38bdf8"),
            unsafe_allow_html=True)
k4.markdown(kpi_card("Site Risk Score", f'{s["project_score"]}/100', f'{s["risk_level"]} risk level',
                     level_color), unsafe_allow_html=True)
st.write("")

(tab_exec, tab1, tab2, tab3, tab4, tab5, tab6, tab7, tab8, tab9,
 tab_intel, tab_work, tab10) = st.tabs(
    ["🏢 Executive", "📊 Overview", "🚧 Hazard Detection", "🌦️ Environmental Tracking",
     "📡 Site Activity", "📷 Analyse Site Photo", "🦺 Safety Analytics",
     "🪖 PPE Photo Check", "📜 Compliance", "🛡️ Insurance",
     "🧠 Risk Intelligence", "🔔 Workflows", "🧾 Audit Log"]
)

# ---------------------------------------------------------------------------
# Executive, Risk Intelligence and Workflows (Milestone 4)
# ---------------------------------------------------------------------------
with tab_exec:
    executive_dashboard.render_executive(pid)

with tab_intel:
    executive_dashboard.render_intelligence(pid)

with tab_work:
    executive_dashboard.render_workflows(pid)

# ---------------------------------------------------------------------------
# Tab 1 - Overview
# ---------------------------------------------------------------------------
with tab1:
    left, right = st.columns([3, 2])

    with left:
        st.markdown("#### 🗺️ Construction Site Risk Map")
        z = [[s["zone_scores"].get(zn, 0) for zn in row] for row in SITE_GRID]
        text = [[f"{zn}<br><b>{s['zone_scores'].get(zn, 0)}</b>" for zn in row] for row in SITE_GRID]
        fig = go.Figure(go.Heatmap(
            z=z, text=text, texttemplate="%{text}", textfont=dict(size=15, color="white"),
            colorscale=[[0, "#15803d"], [0.3, "#65a30d"], [0.5, "#f59e0b"],
                        [0.75, "#f97316"], [1, "#dc2626"]],
            zmin=0, zmax=100, showscale=False, xgap=6, ygap=6,
            hovertemplate="%{text}<extra></extra>",
        ))
        fig.update_xaxes(visible=False)
        fig.update_yaxes(visible=False, autorange="reversed")
        st.plotly_chart(style(fig, 330), key="site_map")
        st.caption("Each tile is a site zone, coloured by its risk score (0-100).")

    with right:
        gauge = go.Figure(go.Indicator(
            mode="gauge+number",
            value=s["project_score"],
            number={"suffix": "/100"},
            title={"text": f"Site Risk Score · {s['risk_level']}"},
            gauge={
                "axis": {"range": [0, 100]},
                "bar": {"color": level_color},
                "bgcolor": "rgba(0,0,0,0)",
                "steps": [
                    {"range": [0, 30], "color": "#14532d"},
                    {"range": [30, 55], "color": "#713f12"},
                    {"range": [55, 75], "color": "#7c2d12"},
                    {"range": [75, 100], "color": "#7f1d1d"},
                ],
            },
        ))
        st.plotly_chart(style(gauge, 250), key="gauge")
        st.markdown("#### Risk Distribution by Type")
        st.markdown(
            "".join(bar_html(t, s["type_share"].get(t, 0), c) for t, c in TYPE_COLORS.items()),
            unsafe_allow_html=True,
        )

    st.divider()
    c_left, c_right = st.columns(2)

    with c_left:
        st.markdown("#### 🔥 Risk Heat Map · Probability × Impact")
        impact_labels = ["1 Negligible", "2 Minor", "3 Moderate", "4 Major", "5 Catastrophic"]
        prob_labels = ["1 Rare", "2 Unlikely", "3 Possible", "4 Likely", "5 Almost certain"]
        zb = [[band_index((p + 1) * (i + 1)) for i in range(5)] for p in range(5)]
        txt = [[str(s["heatmap"][p][i]) if s["heatmap"][p][i] else "" for i in range(5)]
               for p in range(5)]
        fig = go.Figure(go.Heatmap(
            z=zb, x=impact_labels, y=prob_labels, text=txt, texttemplate="%{text}",
            textfont=dict(size=18, color="white"),
            colorscale=discrete_scale(BAND_COLORS), zmin=0, zmax=6, showscale=False,
            xgap=3, ygap=3,
            hovertemplate="Probability: %{y}<br>Impact: %{x}<br>Open hazards: %{text}<extra></extra>",
        ))
        fig.update_xaxes(title="Impact →")
        fig.update_yaxes(title="Probability →")
        st.plotly_chart(style(fig, 380), key="heatmap")
        st.caption("Numbers show how many open hazards sit in each cell. Colours follow the risk bands "
                   "from green (low) to dark red (extreme).")

    with c_right:
        st.markdown("#### 🚩 High-Risk Zone Identification")
        items = sorted(s["zone_scores"].items(), key=lambda kv: kv[1])
        colors = ["#ef4444" if v >= HIGH_RISK_ZONE_SCORE else "#f59e0b" if v >= 30 else "#22c55e"
                  for _, v in items]
        fig = go.Figure(go.Bar(
            x=[v for _, v in items], y=[k for k, _ in items], orientation="h",
            marker_color=colors, text=[v for _, v in items], textposition="outside",
        ))
        fig.add_vline(x=HIGH_RISK_ZONE_SCORE, line_dash="dash", line_color="#ef4444",
                      annotation_text="high-risk", annotation_position="top")
        fig.update_xaxes(range=[0, 110], title="Zone risk score")
        st.plotly_chart(style(fig, 380), key="zone_bars")

# ---------------------------------------------------------------------------
# Tab 2 - Hazard Detection + Recommendations
# ---------------------------------------------------------------------------
with tab2:
    st.markdown("#### 🚧 Hazard Detection Panel")
    if open_risks.empty:
        st.info("No open hazards in the last 24 hours. 🎉")
    else:
        all_types = sorted(open_risks["risk_type"].unique())
        all_zones = sorted(open_risks["zone"].unique())
        f1, f2 = st.columns(2)
        pick_types = f1.multiselect("Category", all_types, default=all_types)
        pick_zones = f2.multiselect("Zone", all_zones, default=all_zones)
        view = open_risks[open_risks["risk_type"].isin(pick_types) & open_risks["zone"].isin(pick_zones)]

        if view.empty:
            st.info("No hazards match these filters.")
        else:
            counts = view.groupby(["zone", "metric"]).size().rename("occurrences").reset_index()
            top = view.sort_values(["score", "detected_at"], ascending=False).drop_duplicates(["zone", "metric"])
            merged = top.merge(counts, on=["zone", "metric"]).sort_values(
                ["score", "occurrences"], ascending=False)

            table = merged[["severity", "score", "zone", "description", "occurrences",
                            "detected_at", "recommendation"]].rename(columns={
                "severity": "Severity", "score": "Score", "zone": "Zone",
                "description": "Hazard", "occurrences": "Times seen (24h)",
                "detected_at": "Worst reading at", "recommendation": "Recommended action"})
            st.dataframe(table, hide_index=True)

            st.markdown("#### 🤖 AI Risk Recommendations")
            st.caption("Top priorities for the site manager, highest risk first.")
            for r in merged.head(5).itertuples():
                color = SEVERITY_COLORS.get(r.severity, "#94a3b8")
                badge = pill(f"{r.severity} · {r.score}", color)
                st.markdown(
                    f'<div class="rec" style="border-left:4px solid {color}">'
                    f'{badge} &nbsp;<b>{r.zone}</b> — {r.description}<br>'
                    f'<span style="color:#94A3B8">Recommended action:</span> {r.recommendation}</div>',
                    unsafe_allow_html=True,
                )

# ---------------------------------------------------------------------------
# Tab 3 - Environmental Tracking
# ---------------------------------------------------------------------------
with tab3:
    st.markdown("#### 🌦️ Environmental Risk Tracking")
    st.caption("Highest reading across all zones at each check, against the safe limit (red dashed line).")
    keys = list(ENV_METRICS.keys())
    env = query(
        "SELECT recorded_at, metric, MAX(value) AS value FROM site_observations "
        "WHERE project_id = ? AND metric IN (?, ?, ?, ?) GROUP BY recorded_at, metric",
        (pid, *keys),
    )
    cols = st.columns(2)
    for i, metric in enumerate(keys):
        d = env[env["metric"] == metric]
        fig = go.Figure(go.Scatter(
            x=d["recorded_at"], y=d["value"], mode="lines+markers",
            line=dict(color="#38bdf8", width=2), marker=dict(size=5),
        ))
        fig.add_hline(y=RULES[metric]["limit"], line_dash="dash", line_color="#ef4444",
                      annotation_text="safe limit")
        fig.update_layout(title=ENV_METRICS[metric])
        cols[i % 2].plotly_chart(style(fig, 300), key=f"env_{metric}")

# ---------------------------------------------------------------------------
# Tab 4 - Site Activity
# ---------------------------------------------------------------------------
with tab4:
    st.markdown("#### 📈 Hazard Events Over Time")
    if risks.empty:
        st.info("No hazard events recorded yet.")
    else:
        trend = risks.groupby("detected_at").agg(events=("risk_id", "count")).reset_index()
        fig = go.Figure(go.Bar(x=trend["detected_at"], y=trend["events"], marker_color="#f97316"))
        fig.update_yaxes(title="Unsafe readings")
        st.plotly_chart(style(fig, 300), key="trend")

    st.markdown("#### 📡 Latest Site Readings")
    obs = query(
        "SELECT zone, category, metric, value, unit, recorded_at "
        "FROM site_observations WHERE project_id = ?", (pid,))
    latest_ts = obs["recorded_at"].max()
    cur = obs[obs["recorded_at"] == latest_ts].copy()
    cur["Status"] = cur.apply(
        lambda r: "⚠️ Unsafe" if violates(r["value"], RULES[r["metric"]]) else "✅ Safe", axis=1)
    cur["metric"] = cur["metric"].str.replace("_", " ").str.title()
    cur = cur.sort_values(["Status", "zone"], ascending=[False, True])
    st.caption(f"Readings taken at {latest_ts}")
    st.dataframe(
        cur[["Status", "zone", "category", "metric", "value", "unit"]].rename(columns={
            "zone": "Zone", "category": "Category", "metric": "Reading",
            "value": "Value", "unit": "Unit"}),
        hide_index=True,
    )

# ---------------------------------------------------------------------------
# Tab 5 - Analyse Site Photo (vision AI)
# ---------------------------------------------------------------------------
with tab5:
    photo_hazards.render(pid, SITE_ZONES)

# ---------------------------------------------------------------------------
# Tab 6 - Safety Analytics (Milestone 2)
# ---------------------------------------------------------------------------
with tab6:
    safety_dashboard.render_analytics(pid)

# ---------------------------------------------------------------------------
# Tab 7 - PPE Photo Check (Milestone 2)
# ---------------------------------------------------------------------------
with tab7:
    safety_dashboard.render_ppe(pid, SITE_ZONES)

# ---------------------------------------------------------------------------
# Tab 8 - Compliance (Milestone 3)
# ---------------------------------------------------------------------------
with tab8:
    compliance_dashboard.render(pid)

# ---------------------------------------------------------------------------
# Tab 9 - Insurance (Milestone 3)
# ---------------------------------------------------------------------------
with tab9:
    insurance_dashboard.render(pid)

# ---------------------------------------------------------------------------
# Tab 10 - Audit Log (Milestones 1, 2, 3 and 4)
# ---------------------------------------------------------------------------
with tab10:
    audit.render(pid)