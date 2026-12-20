"""
BuildSure AI - Photo Hazard Analysis (Milestone 1 extension)
Upload a site photo -> a vision AI lists the visible hazards -> they can be
added to the project's risk register and flow into the same scoring.

The API key is read from the GEMINI_API_KEY environment variable or from a
.env file (project folder, current folder or the folder above). It is never shown or typed in the dashboard.
"""

import base64
import json
import os
from datetime import datetime
from pathlib import Path

import pandas as pd
import requests
import streamlit as st

from database import get_connection
from site_risk_agent import severity_label

API_URL = ("https://generativelanguage.googleapis.com/v1beta/models/"
           "gemini-2.5-flash:generateContent")
CATEGORIES = ["Fall Hazards", "Equipment Risks", "Electrical Hazards",
              "Environmental Risks", "Worker Safety"]
SEVERITY_COLORS = {
    "Low": "#22c55e", "Low-Medium": "#a3e635", "Medium": "#facc15",
    "Medium-High": "#fb923c", "High": "#f97316", "Critical": "#ef4444", "Extreme": "#b91c1c",
}

PROMPT = (
    "You are a construction site safety inspector. Look at this photo and list the most "
    "important safety hazards you can actually see (maximum 6). Do not invent hazards "
    "that are not visible. Return ONLY a JSON array. Each item must have: "
    '"category" (one of: Fall Hazards, Equipment Risks, Electrical Hazards, '
    'Environmental Risks, Worker Safety), '
    '"title" (maximum 6 words), '
    '"description" (one sentence saying what you see), '
    '"likelihood" (integer 1-5: how likely this hazard is to cause an incident), '
    '"impact" (integer 1-5: how severe the harm would be), '
    '"recommendation" (one sentence corrective action). '
    "If you see no hazards, return []."
)


KEY_NAMES = ("GEMINI_API_KEY", "GOOGLE_API_KEY")
ENV_FILE_NAMES = (".env", ".env.txt")          # Notepad sometimes saves it as .env.txt


def _env_locations():
    """Folders searched for the .env file: the project folder, the current folder, and one level up."""
    here = Path(__file__).resolve().parent
    folders = [here, Path.cwd(), here.parent]
    seen, result = set(), []
    for folder in folders:
        if folder not in seen:
            seen.add(folder)
            result.append(folder)
    return result


def _read_env_file(path):
    """Return {name: value} from one .env file (no extra package needed)."""
    values = {}
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        values[name.replace("export ", "").strip()] = value.strip().strip('"').strip("'")
    return values


def get_api_key():
    """Look for the key in the environment first, then in any .env file."""
    for name in KEY_NAMES:
        if os.environ.get(name):
            return os.environ[name]
    for folder in _env_locations():
        for file_name in ENV_FILE_NAMES:
            path = folder / file_name
            try:
                if path.is_file():
                    values = _read_env_file(path)
                    for name in KEY_NAMES:
                        if values.get(name):
                            return values[name]
            except OSError:
                pass
    return None


def key_diagnosis():
    """Plain-text report of where the key was looked for. Never includes the key itself."""
    lines = []
    for folder in _env_locations():
        for file_name in ENV_FILE_NAMES:
            path = folder / file_name
            if path.is_file():
                try:
                    names = ", ".join(_read_env_file(path).keys()) or "no variables"
                except OSError:
                    names = "could not be read"
                lines.append(f"FOUND   {path}   (variable names inside: {names})")
            else:
                lines.append(f"missing {path}")
    lines.append("Expected a line like:  GEMINI_API_KEY=your-key-here")
    return "\n".join(lines)


def _mime(raw):
    if raw[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if raw[8:12] == b"WEBP":
        return "image/webp"
    return "image/jpeg"


def _post(api_key, raw, thinking_off):
    cfg = {"responseMimeType": "application/json", "maxOutputTokens": 4096, "temperature": 0.2}
    if thinking_off:
        cfg["thinkingConfig"] = {"thinkingBudget": 0}
    body = {
        "contents": [{"parts": [
            {"inline_data": {"mime_type": _mime(raw), "data": base64.b64encode(raw).decode("utf-8")}},
            {"text": PROMPT},
        ]}],
        "generationConfig": cfg,
    }
    return requests.post(API_URL, headers={"x-goog-api-key": api_key,
                                           "Content-Type": "application/json"},
                         json=body, timeout=90)


def _clamp(value, default=3):
    try:
        return max(1, min(5, int(value)))
    except (TypeError, ValueError):
        return default


def analyse_photo(raw, api_key):
    """Send the photo to the vision model and return a cleaned list of hazards."""
    resp = _post(api_key, raw, thinking_off=True)
    if resp.status_code == 400:           # some model versions reject the thinking setting
        resp = _post(api_key, raw, thinking_off=False)
    if resp.status_code != 200:
        raise RuntimeError(f"Vision API error {resp.status_code}: {resp.text[:300]}")
    try:
        text = resp.json()["candidates"][0]["content"]["parts"][0]["text"].strip()
        if text.startswith("```"):
            text = text.strip("`")
            text = text[4:] if text.lower().startswith("json") else text
        items = json.loads(text)
    except Exception:
        raise RuntimeError("The AI reply could not be read. Please click Analyse again.")

    hazards = []
    for it in items if isinstance(items, list) else []:
        category = it.get("category")
        if category not in CATEGORIES:
            category = "Worker Safety"
        p, i = _clamp(it.get("likelihood")), _clamp(it.get("impact"))
        hazards.append({
            "category": category,
            "title": str(it.get("title", "Hazard"))[:60],
            "description": str(it.get("description", "")),
            "probability": p,
            "impact": i,
            "score": p * i,
            "severity": severity_label(p * i),
            "recommendation": str(it.get("recommendation", "Inspect and correct this condition.")),
        })
    return sorted(hazards, key=lambda h: -h["score"])


def save_hazards(project_id, zone, filename, hazards):
    """Write the photo's hazards into the project's risk register (site_risks)."""
    conn = get_connection()
    tag = f"(from photo {filename})"
    conn.execute(
        "DELETE FROM site_risks WHERE project_id = ? AND metric LIKE 'photo:%' "
        "AND description LIKE ?", (project_id, f"%{tag}"))
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn.executemany(
        "INSERT INTO site_risks (project_id, risk_type, severity, detected_at, zone, "
        "description, probability, impact, status, metric, recommendation) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'Open', ?, ?)",
        [(project_id, h["category"], h["severity"], now, zone,
          f"{h['title']}: {h['description']} {tag}", h["probability"], h["impact"],
          "photo:" + h["title"], h["recommendation"]) for h in hazards],
    )
    conn.commit()
    conn.close()


def render(project_id, zones):
    st.markdown("#### 📷 Analyse Site Photo")
    st.caption("Upload a site photo. A vision AI lists the hazards it can see, and you can "
               "add them to this project's risk score.")
    if "photo_flash" in st.session_state:
        st.success(st.session_state.pop("photo_flash"))

    api_key = get_api_key()
    if not api_key:
        st.warning("Photo analysis is not set up on this computer yet: no API key was found.")
        st.code(key_diagnosis())
        return

    upload = st.file_uploader("Site photo", type=["jpg", "jpeg", "png", "webp"])
    zone = st.selectbox("Which zone is this photo from?", zones)
    if upload is None:
        st.info("Upload a construction site photo to begin. Use public photos, not confidential ones.")
        return

    raw = upload.getvalue()
    sig = f"{project_id}:{upload.name}:{len(raw)}"
    left, right = st.columns([1, 2])
    left.image(raw, width=320)

    with right:
        if st.button("🔍 Analyse photo"):
            with st.spinner("Inspecting the photo..."):
                try:
                    st.session_state["photo_result"] = {
                        "sig": sig, "hazards": analyse_photo(raw, api_key)}
                except Exception as e:
                    st.error(str(e))

        res = st.session_state.get("photo_result")
        if res and res["sig"] == sig:
            hazards = res["hazards"]
            if not hazards:
                st.info("No hazards were detected in this photo.")
            else:
                st.markdown(f"**{len(hazards)} hazards detected** (AI-assessed, highest risk first)")
                for h in hazards:
                    color = SEVERITY_COLORS.get(h["severity"], "#94a3b8")
                    st.markdown(
                        f'<div class="rec" style="border-left:4px solid {color}">'
                        f'<span style="background:{color}22;color:{color};border:1px solid {color}66;'
                        f'padding:2px 10px;border-radius:999px;font-size:.75rem;font-weight:600">'
                        f'{h["severity"]} · {h["score"]}</span> &nbsp;<b>{h["title"]}</b> '
                        f'<span style="color:#94A3B8">({h["category"]})</span><br>'
                        f'{h["description"]}<br>'
                        f'<span style="color:#94A3B8">Recommended action:</span> {h["recommendation"]}</div>',
                        unsafe_allow_html=True)
                if st.button("➕ Add these hazards to the project risk score"):
                    save_hazards(project_id, zone, upload.name, hazards)
                    st.session_state["photo_flash"] = (
                        f"Added {len(hazards)} hazards to {zone}. The zone map and scores are updated.")
                    st.session_state.pop("photo_result", None)
                    st.rerun()
