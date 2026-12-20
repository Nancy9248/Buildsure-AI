"""
BuildSure AI - Audit log
Records key actions (agent runs, photo analyses, hazards added) with a timestamp
so every risk decision can be traced. Matches the 'Audit Logs' shared service
in the project architecture.
"""

import sqlite3
from datetime import datetime

import pandas as pd
import streamlit as st

from database import DB_PATH, get_connection


def _init():
    conn = get_connection()
    conn.execute(
        """CREATE TABLE IF NOT EXISTS audit_log (
            log_id     INTEGER PRIMARY KEY AUTOINCREMENT,
            logged_at  TEXT NOT NULL,
            project_id INTEGER,
            actor      TEXT NOT NULL,
            action     TEXT NOT NULL,
            details    TEXT
        )"""
    )
    conn.commit()
    conn.close()


def log(action, details="", project_id=None, actor="Site Risk Agent"):
    """Write one audit entry. Logging must never break the app."""
    try:
        _init()
        conn = get_connection()
        conn.execute(
            "INSERT INTO audit_log (logged_at, project_id, actor, action, details) "
            "VALUES (?, ?, ?, ?, ?)",
            (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), project_id, actor, action, details),
        )
        conn.commit()
        conn.close()
    except Exception:
        pass


def install(agent, photo_module):
    """Wrap the agent run and the photo actions so they are logged automatically."""
    orig_run = agent.run

    def run(project_id=None):
        results = orig_run(project_id)
        for pid, count in results.items():
            log("Agent run", f"Analysed site readings: {count} hazard events recorded", pid)
        return results

    agent.run = run

    # the photo module stays loaded between page refreshes, so wrap it only once
    if not getattr(photo_module, "_audit_installed", False):
        orig_analyse = photo_module.analyse_photo
        orig_save = photo_module.save_hazards

        def analyse_photo(raw, api_key):
            hazards = orig_analyse(raw, api_key)
            log("Photo analysed", f"Vision AI found {len(hazards)} hazards", actor="Vision AI")
            return hazards

        def save_hazards(project_id, zone, filename, hazards):
            orig_save(project_id, zone, filename, hazards)
            log("Photo hazards added",
                f"{len(hazards)} hazards from {filename} added to {zone}",
                project_id, actor="User")

        photo_module.analyse_photo = analyse_photo
        photo_module.save_hazards = save_hazards
        photo_module._audit_installed = True


def render(project_id):
    st.markdown("#### 🧾 Audit Log")
    st.caption("Every agent run and photo-based change is recorded with a timestamp, "
               "so each risk decision can be traced back.")
    _init()
    conn = sqlite3.connect(DB_PATH)
    try:
        df = pd.read_sql_query(
            "SELECT logged_at AS Time, actor AS Actor, action AS Action, details AS Details "
            "FROM audit_log WHERE project_id = ? OR project_id IS NULL "
            "ORDER BY log_id DESC LIMIT 200",
            conn, params=(project_id,))
    finally:
        conn.close()
    if df.empty:
        st.info("No audit entries yet. Click 'Run Site Risk Agent' in the sidebar to create one.")
        return
    st.dataframe(df, hide_index=True)
    st.download_button("⬇ Download audit log (CSV)", df.to_csv(index=False).encode("utf-8"),
                       "buildsure_audit_log.csv", "text/csv")