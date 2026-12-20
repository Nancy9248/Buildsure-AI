"""
BuildSure AI - PPE Photo Check (Milestone 2)
Upload a site photo -> a vision AI checks every visible worker for hard hat,
vest, gloves and boots -> the result is saved as PPE scans, the Safety Agent
turns missing items into violations and alerts, and EVERY record is written
to the audit log.

Uses the same API key set-up as photo_hazards.py (GEMINI_API_KEY in your .env).
"""

import base64
import json

import requests
import streamlit as st

import audit
from database import get_connection
from photo_hazards import API_URL, _mime, get_api_key, key_diagnosis
from safety_agent import PPE_ITEMS, PPE_LABEL, SafetyAgent

ACTOR = "PPE Photo Check"

PROMPT = (
    "You are a construction site safety inspector. Look at this photo and check every "
    "person you can clearly see (maximum 8) for personal protective equipment. Return ONLY "
    "a JSON array with one object per person. Each object must have: "
    '"person" (a short description, e.g. "worker in blue shirt, left"), '
    '"helmet" (true if a hard hat is worn, false if the head is visible without one, '
    "null if you cannot tell), "
    '"vest" (true / false / null for a high-visibility vest), '
    '"gloves" (true / false / null; use null if hands are not visible), '
    '"boots" (true / false / null; use null if feet are not visible). '
    "Never guess: use null when something is hidden or too small to see. "
    "If no people are visible, return []."
)


def _post(api_key, raw, thinking_off):
    cfg = {"responseMimeType": "application/json", "maxOutputTokens": 4096, "temperature": 0.1}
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


def detect_ppe(raw, api_key):
    """Return one dict per person: item -> 1 (worn) / 0 (missing) / None (cannot tell)."""
    resp = _post(api_key, raw, thinking_off=True)
    if resp.status_code == 400:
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
        raise RuntimeError("The AI reply could not be read. Please click Check again.")

    people = []
    for n, it in enumerate(items if isinstance(items, list) else [], start=1):
        if not isinstance(it, dict):
            continue
        person = {"person": str(it.get("person") or f"Person {n}")[:80]}
        for item in PPE_ITEMS:
            v = it.get(item)
            person[item] = None if v is None else (1 if v is True or str(v).lower() == "true" else 0)
        people.append(person)
    return people[:8]


def already_saved(project_id, filename):
    conn = get_connection()
    n = conn.execute(
        "SELECT COUNT(*) FROM ppe_scans WHERE project_id = ? AND source = 'photo' "
        "AND evidence LIKE ?", (project_id, f"photo {filename}:%")).fetchone()[0]
    conn.close()
    return n > 0


def save_scans(project_id, zone, filename, people, worker_ids):
    """Store each person as a PPE scan, audit it, then let the Safety Agent react."""
    from datetime import datetime
    when = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn = get_connection()
    saved = []
    for person, worker_id in zip(people, worker_ids):
        unverified = [i for i in PPE_ITEMS if person[i] is None]
        flags = [1 if person[i] is None else person[i] for i in PPE_ITEMS]   # unknown = benefit of the doubt
        evidence = f"photo {filename}: {person['person']}"
        if unverified:
            evidence += f"; not visible: {', '.join(unverified)}"
        cur = conn.execute(
            "INSERT INTO ppe_scans (project_id, worker_id, zone, scanned_at, helmet, vest, gloves, "
            "boots, source, evidence) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'photo', ?)",
            (project_id, worker_id, zone, when, *flags, evidence))
        saved.append((cur.lastrowid, person, worker_id, flags, unverified))
    conn.commit()
    conn.close()

    for scan_id, person, worker_id, flags, unverified in saved:           # one audit entry per scan
        missing = [PPE_LABEL[i] for i, f in zip(PPE_ITEMS, flags) if f == 0]
        audit.log("PPE photo scan recorded",
                  f"scan #{scan_id} | {person['person']} | worker {worker_id or 'unidentified'} | "
                  f"zone {zone} | missing: {', '.join(missing) or 'none'}"
                  + (f" | not visible: {', '.join(unverified)}" if unverified else "")
                  + f" | photo {filename}",
                  project_id, actor=ACTOR)
    result = SafetyAgent().run(project_id)[project_id]                     # violations + alerts (audited inside)
    return len(saved), result


def render(project_id, zones, workers):
    st.markdown("#### 📷 PPE Photo Check")
    st.caption("Upload a photo of workers on site. The AI checks each person's hard hat, vest, "
               "gloves and boots. Items it cannot see are not counted as violations.")
    if "ppe_flash" in st.session_state:
        st.success(st.session_state.pop("ppe_flash"))

    api_key = get_api_key()
    if not api_key:
        st.warning("PPE photo check is not set up on this computer yet: no API key was found.")
        st.code(key_diagnosis())
        return

    upload = st.file_uploader("Photo of workers", type=["jpg", "jpeg", "png", "webp"], key="ppe_upload")
    zone = st.selectbox("Which zone is this photo from?", zones, key="ppe_zone")
    if upload is None:
        st.info("Upload a photo that shows workers. Use public photos, not confidential ones.")
        return

    raw = upload.getvalue()
    sig = f"{project_id}:{upload.name}:{len(raw)}"
    left, right = st.columns([1, 2])
    left.image(raw, width=320)

    with right:
        if st.button("🦺 Check PPE"):
            with st.spinner("Checking each worker..."):
                try:
                    people = detect_ppe(raw, api_key)
                    st.session_state["ppe_result"] = {"sig": sig, "people": people}
                    audit.log("PPE photo analysed",
                              f"{upload.name}: {len(people)} people checked in {zone}",
                              project_id, actor=ACTOR)
                except Exception as e:
                    st.error(str(e))

        res = st.session_state.get("ppe_result")
        if not (res and res["sig"] == sig):
            return
        people = res["people"]
        if not people:
            st.info("No people were clearly visible in this photo.")
            return

        st.markdown(f"**{len(people)} people checked**")
        choices = ["Unidentified"] + list(workers)
        worker_ids = []
        for n, p in enumerate(people):
            cells = []
            for item in PPE_ITEMS:
                v = p[item]
                icon = "❓" if v is None else ("✅" if v else "❌")
                cells.append(f"{icon} {PPE_LABEL[item]}")
            st.markdown(f'<div class="rec"><b>{p["person"]}</b><br>{" &nbsp; ".join(cells)}</div>',
                        unsafe_allow_html=True)
            pick = st.selectbox("Assign to a worker (optional)", choices, key=f"ppe_who_{n}")
            worker_ids.append(None if pick == "Unidentified" else pick)

        if already_saved(project_id, upload.name):
            st.info("This photo has already been saved to the project.")
        elif st.button("➕ Save scans and run the Safety Agent"):
            n, result = save_scans(project_id, zone, upload.name, people, worker_ids)
            st.session_state["ppe_flash"] = (
                f"Saved {n} scans. Safety Agent added {result['new_violations']} violations "
                f"and {result['new_alerts']} alerts. Everything is recorded in the audit log.")
            st.session_state.pop("ppe_result", None)
            st.rerun()
